import os
from fastapi.testclient import TestClient
from backend.database import Base, engine, SessionLocal
from backend.main import app
from backend import models, auth

Base.metadata.drop_all(bind=engine)
Base.metadata.create_all(bind=engine)
db = SessionLocal()
if not db.query(models.User).filter(models.User.username == "admin").first():
    db.add(models.User(username="admin", hashed_password=auth.get_password_hash("admin"), role="admin"))
    db.commit()
db.close()

client = TestClient(app)

def test_login_default_admin():
    res = client.post("/api/login", json={"username": "admin", "password": "admin"})
    assert res.status_code == 200
    assert "access_token" in res.json()

def test_dim_and_edit_message():
    res = client.post("/api/login", json={"username": "admin", "password": "admin"})
    token = res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    room = client.post("/api/rooms", json={"name": "DimTestRoom"}, headers=headers).json()
    rid = room["id"]
    with client.websocket_connect(f"/ws/{rid}/admin") as ws:
        ws.receive_json()
        ws.send_json({"type": "message", "text": "Исходный текст"})
        msg = ws.receive_json()
        mid = msg["id"]
        ws.send_json({"type": "edit", "msg_id": mid, "text": "Новый текст"})
        edited = ws.receive_json()
        assert edited["type"] == "edit" and edited["old_text"] == "Исходный текст"
        ws.send_json({"type": "dim", "msg_id": mid})
        dimmed = ws.receive_json()
        assert dimmed["type"] == "dim" and dimmed["is_dimmed"] is True
    client.delete(f"/api/rooms/{rid}", headers=headers)

def test_cannot_edit_or_dim_foreign_message():
    res = client.post("/api/login", json={"username": "admin", "password": "admin"})
    headers = {"Authorization": f"Bearer {res.json()['access_token']}"}
    room = client.post("/api/rooms", json={"name": "SecRoom"}, headers=headers).json()
    rid = room["id"]
    with client.websocket_connect(f"/ws/{rid}/admin") as ws_admin:
        ws_admin.receive_json()
        ws_admin.send_json({"type": "message", "text": "Секрет админа"})
        mid = ws_admin.receive_json()["id"]
    with client.websocket_connect(f"/ws/{rid}/intruder") as ws_bad:
        ws_bad.receive_json()
        ws_bad.send_json({"type": "edit", "msg_id": mid, "text": "Взломано"})
        ws_bad.send_json({"type": "dim", "msg_id": mid})
    msgs = client.get(f"/api/rooms/{rid}/messages", headers=headers).json()
    assert msgs[0]["text"] == "Секрет админа"
    assert msgs[0]["is_dimmed"] is False
    client.delete(f"/api/rooms/{rid}", headers=headers)


def test_reply_and_moderator_permissions():
    admin_res = client.post("/api/login", json={"username": "admin", "password": "admin"})
    admin_headers = {"Authorization": f"Bearer {admin_res.json()['access_token']}"}
    room = client.post("/api/rooms", json={"name": "ModTestRoom"}, headers=admin_headers).json()
    rid = room["id"]

    # 1. Тест цитирования ответа
    with client.websocket_connect(f"/ws/{rid}/admin") as ws:
        ws.receive_json()
        ws.send_json({"type": "message", "text": "Исходный вопрос", "reply_to_user": "ivan", "reply_to_text": "Привет"})
        msg = ws.receive_json()
        assert msg["reply_to_user"] == "ivan" and msg["reply_to_text"] == "Привет"

    # 2. Тест роли moderator (может создавать пользователей, но не может удалять комнаты/пользователей)
    client.post("/api/users", json={"username": "mod_user", "password": "123", "role": "moderator"}, headers=admin_headers)
    mod_res = client.post("/api/login", json={"username": "mod_user", "password": "123"})
    mod_headers = {"Authorization": f"Bearer {mod_res.json()['access_token']}"}

    created = client.post("/api/users", json={"username": "sub_user", "password": "123", "role": "user"}, headers=mod_headers)
    assert created.status_code == 200
    sub_id = created.json()["id"]

    del_room = client.delete(f"/api/rooms/{rid}", headers=mod_headers)
    assert del_room.status_code == 403

    del_user = client.delete(f"/api/users/{sub_id}", headers=mod_headers)
    assert del_user.status_code == 403

    # Очистка от имени admin
    client.delete(f"/api/users/{sub_id}", headers=admin_headers)
    mod_id = [u["id"] for u in client.get("/api/users", headers=admin_headers).json() if u["username"] == "mod_user"][0]
    client.delete(f"/api/users/{mod_id}", headers=admin_headers)
    client.delete(f"/api/rooms/{rid}", headers=admin_headers)

def test_cannot_bypass_moderation_stub():
    admin_res = client.post("/api/login", json={"username": "admin", "password": "admin"})
    headers = {"Authorization": f"Bearer {admin_res.json()['access_token']}"}
    room = client.post("/api/rooms", json={"name": "ModBypassRoom"}, headers=headers).json()
    rid = room["id"]

    with client.websocket_connect(f"/ws/{rid}/bad_user") as ws_user:
        ws_user.receive_json()
        ws_user.send_json({"type": "message", "text": "Нарушение 1"})
        mid = ws_user.receive_json()["id"]
        ws_user.send_json({"type": "edit", "msg_id": mid, "text": "Нарушение 2"})
        ws_user.receive_json()

    with client.websocket_connect(f"/ws/{rid}/admin") as ws_admin:
        ws_admin.receive_json()
        ws_admin.send_json({"type": "hide", "msg_id": mid})
        hidden = ws_admin.receive_json()
        assert hidden["type"] == "hide" and hidden["is_moderated"] is True

    with client.websocket_connect(f"/ws/{rid}/bad_user") as ws_user:
        ws_user.receive_json()
        ws_user.send_json({"type": "edit", "msg_id": mid, "text": "Обход заглушки"})
        assert ws_user.receive_json()["type"] == "error"
        ws_user.send_json({"type": "dim", "msg_id": mid})
        assert ws_user.receive_json()["type"] == "error"

    msgs = client.get(f"/api/rooms/{rid}/messages", headers=headers).json()
    assert len(msgs) == 1
    assert "Сообщение скрыто администрацией" in msgs[0]["text"]
    assert msgs[0]["old_text"] is None
    assert msgs[0]["is_moderated"] is True
    client.delete(f"/api/rooms/{rid}", headers=headers)
