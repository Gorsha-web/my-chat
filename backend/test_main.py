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
