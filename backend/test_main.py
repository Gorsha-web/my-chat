from fastapi.testclient import TestClient
from backend.main import app

def test_login_default_admin():
    with TestClient(app) as client:
        res = client.post("/api/login", json={"username": "admin", "password": "admin"})
        assert res.status_code == 200
        data = res.json()
        assert data["username"] == "admin"
        assert data["role"] == "admin"
        assert "access_token" in data


def test_dim_and_edit_message():
    res = client.post("/api/login", json={"username": "admin", "password": "admin"})
    token = res.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    room = client.post("/api/rooms", json={"name": "DimTestRoom"}, headers=headers).json()
    rid = room["id"]
    with client.websocket_connect(f"/ws/{rid}/admin") as ws:
        ws.receive_json()  # online event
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
