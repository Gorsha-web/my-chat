import os
from fastapi.testclient import TestClient
from backend.database import Base, engine, SessionLocal
from backend.main import app
from backend import models, auth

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
