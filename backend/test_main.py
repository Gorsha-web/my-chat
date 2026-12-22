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

def get_tok(username, password, role="user", admin_headers=None):
    if admin_headers and username != "admin":
        client.post("/api/users", json={"username": username, "password": password, "role": role}, headers=admin_headers)
    res = client.post("/api/login", json={"username": username, "password": password})
    return res.json()["access_token"]

def test_login_default_admin():
    res = client.post("/api/login", json={"username": "admin", "password": "admin"})
    assert res.status_code == 200
    assert "access_token" in res.json()

def test_dim_edit_xss_and_reactions():
    tok = get_tok("admin", "admin")
    headers = {"Authorization": f"Bearer {tok}"}
    room = client.post("/api/rooms", json={"name": "DimTestRoom"}, headers=headers).json()
    rid = room["id"]
    with client.websocket_connect(f"/ws/{rid}/admin?token={tok}") as ws:
        ws.receive_json()
        ws.send_json({"type": "message", "text": "<b>Привет</b><script>alert(1)</script>"})
        msg = ws.receive_json()
        assert msg["text"] == "<b>Привет</b>alert(1)"
        mid = msg["id"]
        ws.send_json({"type": "edit", "msg_id": mid, "text": "Новый текст"})
        edited = ws.receive_json()
        assert edited["type"] == "edit" and edited["old_text"] == "<b>Привет</b>alert(1)"
        ws.send_json({"type": "dim", "msg_id": mid})
        assert ws.receive_json()["is_dimmed"] is True
        ws.send_json({"type": "react", "msg_id": mid, "emoji": "👍"})
        assert ws.receive_json()["type"] == "reaction"
    msgs = client.get(f"/api/rooms/{rid}/messages", headers=headers).json()
    assert msgs[0]["reactions"] == {"👍": ["admin"]}
    client.delete(f"/api/rooms/{rid}", headers=headers)

def test_cannot_spoof_ws_or_edit_foreign():
    admin_tok = get_tok("admin", "admin")
    headers = {"Authorization": f"Bearer {admin_tok}"}
    bad_tok = get_tok("intruder", "1234", "user", headers)
    room = client.post("/api/rooms", json={"name": "SecRoom"}, headers=headers).json()
    rid = room["id"]
    with client.websocket_connect(f"/ws/{rid}/admin?token={admin_tok}") as ws_admin:
        ws_admin.receive_json()
        ws_admin.send_json({"type": "message", "text": "Секрет админа"})
        mid = ws_admin.receive_json()["id"]
    with client.websocket_connect(f"/ws/{rid}/intruder?token={bad_tok}") as ws_bad:
        ws_bad.receive_json()
        ws_bad.send_json({"type": "edit", "msg_id": mid, "text": "Взломано"})
        ws_bad.send_json({"type": "dim", "msg_id": mid})
    msgs = client.get(f"/api/rooms/{rid}/messages", headers=headers).json()
    assert msgs[0]["text"] == "Секрет админа"
    uid = [u["id"] for u in client.get("/api/users", headers=headers).json() if u["username"] == "intruder"][0]
    client.delete(f"/api/users/{uid}", headers=headers)
    client.delete(f"/api/rooms/{rid}", headers=headers)

def test_cannot_bypass_moderation_stub():
    admin_tok = get_tok("admin", "admin")
    headers = {"Authorization": f"Bearer {admin_tok}"}
    bad_tok = get_tok("bad_user", "1234", "user", headers)
    room = client.post("/api/rooms", json={"name": "ModBypassRoom"}, headers=headers).json()
    rid = room["id"]
    with client.websocket_connect(f"/ws/{rid}/bad_user?token={bad_tok}") as ws_u:
        ws_u.receive_json()
        ws_u.send_json({"type": "message", "text": "Нарушение"})
        mid = ws_u.receive_json()["id"]
    with client.websocket_connect(f"/ws/{rid}/admin?token={admin_tok}") as ws_a:
        ws_a.receive_json()
        ws_a.send_json({"type": "hide", "msg_id": mid})
        assert ws_a.receive_json()["is_moderated"] is True
    with client.websocket_connect(f"/ws/{rid}/bad_user?token={bad_tok}") as ws_u:
        ws_u.receive_json()
        ws_u.send_json({"type": "edit", "msg_id": mid, "text": "Обход"})
        assert ws_u.receive_json()["type"] == "error"
    uid = [u["id"] for u in client.get("/api/users", headers=headers).json() if u["username"] == "bad_user"][0]
    client.delete(f"/api/users/{uid}", headers=headers)
    client.delete(f"/api/rooms/{rid}", headers=headers)


def test_upload_validation():
    tok = get_tok("admin", "admin")
    headers = {"Authorization": f"Bearer {tok}"}
    bad_ext = client.post("/api/upload", files={"file": ("hack.html", b"<script>alert(1)</script>", "text/html")}, headers=headers)
    assert bad_ext.status_code == 400
    too_big = client.post("/api/upload", files={"file": ("big.png", b"0" * (5 * 1024 * 1024 + 10), "image/png")}, headers=headers)
    assert too_big.status_code == 400


def test_pin_and_moderator_restrictions():
    admin_tok = get_tok("admin", "admin")
    ah = {"Authorization": f"Bearer {admin_tok}"}
    mod_tok = get_tok("mod_sec", "1234", "moderator", ah)
    mh = {"Authorization": f"Bearer {mod_tok}"}

    assert client.post("/api/users", json={"username": "evil_adm", "password": "1234", "role": "admin"}, headers=mh).status_code == 403
    admin_id = [u["id"] for u in client.get("/api/users", headers=ah).json() if u["username"] == "admin"][0]
    assert client.put(f"/api/users/{admin_id}/password", json={"password": "hack"}, headers=mh).status_code == 403

    room = client.post("/api/rooms", json={"name": "PinRoom"}, headers=ah).json()
    rid = room["id"]
    with client.websocket_connect(f"/ws/{rid}/mod_sec?token={mod_tok}") as ws:
        ws.receive_json()
        ws.send_json({"type": "message", "text": "Важный регламент"})
        mid = ws.receive_json()["id"]
        ws.send_json({"type": "pin", "msg_id": mid})
        pin_ev = ws.receive_json()
        assert pin_ev["type"] == "pin" and pin_ev["pinned"]["id"] == mid

    msgs = client.get(f"/api/rooms/{rid}/messages", headers=ah).json()
    assert msgs[0]["is_pinned"] is True

    mod_id = [u["id"] for u in client.get("/api/users", headers=ah).json() if u["username"] == "mod_sec"][0]
    client.delete(f"/api/users/{mod_id}", headers=ah)
    client.delete(f"/api/rooms/{rid}", headers=ah)


def test_directory_and_online_status():
    ah = {"Authorization": f"Bearer {get_tok('admin', 'admin')}"}
    utok = get_tok("dir_user", "1234", "user", ah)
    uh = {"Authorization": f"Bearer {utok}"}
    res = client.get("/api/directory", headers=uh)
    assert res.status_code == 200
    items = res.json()
    me = [x for x in items if x["username"] == "dir_user"][0]
    assert me["role"] == "user" and me["last_seen"] is not None
    uid = me["id"]
    client.delete(f"/api/users/{uid}", headers=ah)


def test_brute_force_and_password_validation():
    ah = {"Authorization": f"Bearer {get_tok('admin', 'admin')}"}
    assert client.post("/api/users", json={"username": "short_u", "password": "12", "role": "user"}, headers=ah).status_code == 400
    for _ in range(5):
        r = client.post("/api/login", json={"username": "brute_target", "password": "wrong"})
        assert r.status_code == 401
    blocked = client.post("/api/login", json={"username": "brute_target", "password": "wrong"})
    assert blocked.status_code == 429


def test_magic_bytes_and_delete_on_hide():
    tok = get_tok("admin", "admin")
    headers = {"Authorization": f"Bearer {tok}"}
    fake = client.post("/api/upload", files={"file": ("fake.png", b"not_a_real_image", "image/png")}, headers=headers)
    assert fake.status_code == 400
    valid_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    ok = client.post("/api/upload", files={"file": ("real.png", valid_png, "image/png")}, headers=headers)
    assert ok.status_code == 200
    img_url = ok.json()["url"]
    disk_path = "backend/uploads/" + img_url.split("/")[-1]
    assert os.path.exists(disk_path)
    rid = client.post("/api/rooms", json={"name": "ImgCleanRoom"}, headers=headers).json()["id"]
    with client.websocket_connect(f"/ws/{rid}/admin?token={tok}") as ws:
        ws.receive_json()
        ws.send_json({"type": "message", "text": "pic", "image_url": img_url})
        msg = ws.receive_json()
        ws.send_json({"type": "hide", "msg_id": msg["id"]})
        hidden = ws.receive_json()
        assert hidden["is_moderated"] is True
    assert not os.path.exists(disk_path)


def test_ws_rate_limit():
    admin_tok = get_tok("admin", "admin")
    u_tok = get_tok("spammer_u", "pass1234", admin_headers={"Authorization": f"Bearer {admin_tok}"})
    rid = client.post("/api/rooms", json={"name": "SpamRoom"}, headers={"Authorization": f"Bearer {admin_tok}"}).json()["id"]
    with client.websocket_connect(f"/ws/{rid}/spammer_u?token={u_tok}") as ws:
        ws.receive_json()
        for i in range(3):
            ws.send_json({"type": "message", "text": f"msg {i}"})
            assert ws.receive_json()["type"] == "message"
        ws.send_json({"type": "message", "text": "msg 4"})
        err = ws.receive_json()
        assert err["type"] == "error"


def test_admin_backup_security():
    admin_tok = get_tok("admin", "admin")
    u_tok = get_tok("backup_u", "pass1234", admin_headers={"Authorization": f"Bearer {admin_tok}"})
    assert client.get("/api/admin/backup", headers={"Authorization": f"Bearer {u_tok}"}).status_code == 403
    res = client.get("/api/admin/backup", headers={"Authorization": f"Bearer {admin_tok}"})
    assert res.status_code == 200
    body = res.json()
    assert "users" in body and "rooms" in body and "messages" in body
    assert all("hashed_password" not in u and "password" not in u for u in body["users"])


def test_admin_can_change_moderator_password():
    admin_tok = get_tok("admin", "admin")
    ah = {"Authorization": f"Bearer {admin_tok}"}
    mod = client.post("/api/users", json={"username": "mod_pw", "password": "oldpass", "role": "moderator"}, headers=ah).json()
    res = client.put(f"/api/users/{mod['id']}/password", json={"password": "newpass123"}, headers=ah)
    assert res.status_code == 200
    assert client.post("/api/login", json={"username": "mod_pw", "password": "oldpass"}).status_code == 401
    assert client.post("/api/login", json={"username": "mod_pw", "password": "newpass123"}).status_code == 200


def test_user_full_crud():
    ah = {"Authorization": f"Bearer {get_tok('admin', 'admin')}"}
    u = client.post("/api/users", json={"username": "crud_u1", "password": "1234", "role": "user"}, headers=ah).json()
    uid = u["id"]
    upd = client.put(f"/api/users/{uid}", json={"username": "crud_u2", "role": "moderator", "password": "5678"}, headers=ah)
    assert upd.status_code == 200 and upd.json()["username"] == "crud_u2" and upd.json()["role"] == "moderator"
    mh = {"Authorization": f"Bearer {get_tok('crud_u2', '5678')}"}
    assert client.put(f"/api/users/{uid}", json={"username": "crud_u2", "role": "admin"}, headers=mh).status_code == 403
    adm_id = [x["id"] for x in client.get("/api/users", headers=ah).json() if x["username"] == "admin"][0]
    assert client.put(f"/api/users/{adm_id}", json={"username": "hacked", "role": "admin"}, headers=ah).status_code == 400
    assert client.delete(f"/api/users/{uid}", headers=ah).status_code == 200
