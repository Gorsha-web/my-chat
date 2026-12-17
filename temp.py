import os, sys, subprocess
from pathlib import Path

# Исправляем тест на последовательные блоки with (как в test_cannot_edit_or_dim_foreign_message)
test_path = Path("backend/test_main.py")
txt = test_path.read_text(encoding="utf-8")
marker = "def test_cannot_bypass_moderation_stub():"
if marker in txt:
    txt = txt.split(marker)[0].rstrip() + """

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
"""
    test_path.write_text(txt, encoding="utf-8")

os.environ["DATABASE_URL"] = "sqlite:///./test_local.db"
py_exe = str(Path(".venv/Scripts/python.exe")) if Path(".venv/Scripts/python.exe").exists() else sys.executable

print("=== PYTEST ===")
p1 = subprocess.run([py_exe, "-m", "pytest", "-v", "backend"], capture_output=True, text=True, timeout=25)
print(p1.stdout or p1.stderr)

if Path("test_local.db").exists():
    Path("test_local.db").unlink()

print("=== VITEST ===")
p2 = subprocess.run(["npx", "--prefix", "frontend", "vitest", "run"], shell=True, capture_output=True, text=True, timeout=25)
print(p2.stdout or p2.stderr)

if p1.returncode == 0 and p2.returncode == 0:
    print("=== GIT PUSH ===")
    subprocess.run(["git", "add", "."], check=True)
    subprocess.run(["git", "commit", "-m", "fix(security): prevent bypassing moderation stub via edit or dim"], check=True)
    p3 = subprocess.run(["git", "push", "origin", "main"], capture_output=True, text=True, timeout=30)
    print(p3.stdout or p3.stderr)
else:
    print("TESTS FAILED - CHECK OUTPUT ABOVE")
