import time
from fastapi import Request
from datetime import datetime, timezone
import os, uuid, json, html
from html.parser import HTMLParser
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Depends, HTTPException, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.orm import Session
from sqlalchemy import text
from contextlib import asynccontextmanager
from .database import engine, Base, get_db, SessionLocal
from . import models, auth

os.makedirs("backend/uploads", exist_ok=True)

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE messages ADD COLUMN IF NOT EXISTS is_moderated BOOLEAN DEFAULT FALSE"))
        conn.execute(text("ALTER TABLE messages ADD COLUMN IF NOT EXISTS is_pinned BOOLEAN DEFAULT FALSE"))
        conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen TIMESTAMP NULL"))
    db = SessionLocal()
    try:
        if not db.query(models.User).filter(models.User.username == "admin").first():
            admin_user = models.User(username="admin", hashed_password=auth.get_password_hash("admin"), role="admin")
            db.add(admin_user)
        if not db.query(models.Room).first():
            db.add(models.Room(name="Общий чат"))
        try:
            db.commit()
        except Exception:
            db.rollback()
    finally:
        db.close()
    yield

app = FastAPI(lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

os.makedirs("uploads", exist_ok=True)
app.mount("/uploads", StaticFiles(directory="backend/uploads"), name="uploads")

class LoginRequest(BaseModel):
    username: str
    password: str

class UserCreate(BaseModel):
    username: str
    password: str
    role: str = "user"

class PasswordChange(BaseModel):
    password: str

class RoomCreate(BaseModel):
    name: str

LOGIN_ATTEMPTS: dict[str, list[float]] = {}
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SEC = 60

def check_rate_limit(key: str):
    now = time.time()
    recent = [t for t in LOGIN_ATTEMPTS.get(key, []) if now - t < LOGIN_WINDOW_SEC]
    LOGIN_ATTEMPTS[key] = recent
    if len(recent) >= MAX_LOGIN_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Слишком много попыток входа. Повторите через 1 минуту")

@app.post("/api/login")
def login(data: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "unknown"
    rl_key = f"{ip}:{data.username.strip()}"
    check_rate_limit(rl_key)
    user = db.query(models.User).filter(models.User.username == data.username.strip()).first()
    if not user or not auth.verify_password(data.password, user.hashed_password):
        LOGIN_ATTEMPTS.setdefault(rl_key, []).append(time.time())
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    LOGIN_ATTEMPTS.pop(rl_key, None)
    user.last_seen = datetime.now(timezone.utc)
    db.commit()
    token = auth.create_access_token({"sub": user.username, "role": user.role})
    return {"access_token": token, "username": user.username, "role": user.role}

@app.get("/api/admin/backup")
def download_backup(db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_admin)):
    users = [{"id": u.id, "username": u.username, "role": u.role, "last_seen": u.last_seen.isoformat() if u.last_seen else None} for u in db.query(models.User).all()]
    rooms = [{"id": r.id, "name": r.name} for r in db.query(models.Room).all()]
    msgs = [{"id": m.id, "room_id": m.room_id, "username": m.username, "content": m.content, "image_url": m.image_url, "is_dimmed": bool(m.is_dimmed), "is_moderated": bool(m.is_moderated), "is_pinned": bool(getattr(m, "is_pinned", False)), "created_at": m.created_at.isoformat() if m.created_at else None} for m in db.query(models.Message).all()]
    reacts = [{"id": rc.id, "message_id": rc.message_id, "username": rc.username, "emoji": rc.emoji} for rc in db.query(models.Reaction).all()]
    return {"exported_at": datetime.now(timezone.utc).isoformat(), "users": users, "rooms": rooms, "messages": msgs, "reactions": reacts}

@app.get("/api/directory")
def get_directory(db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_user)):
    online_users = {u for conns in manager.rooms.values() for _, u in conns}
    users = db.query(models.User).order_by(models.User.id.asc()).all()
    return [{"id": u.id, "username": u.username, "role": u.role, "is_online": u.username in online_users, "last_seen": u.last_seen.strftime("%d.%m.%Y %H:%M") if u.last_seen else None} for u in users]

@app.get("/api/users")
def list_users(db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_staff)):
    return [{"id": u.id, "username": u.username, "role": u.role} for u in db.query(models.User).all()]

@app.post("/api/users")
def create_user(data: UserCreate, db: Session = Depends(get_db), staff: models.User = Depends(auth.get_current_staff)):
    uname = data.username.strip()
    if len(uname) < 2:
        raise HTTPException(status_code=400, detail="Логин должен содержать минимум 2 символа")
    if len(data.password or "") < 4:
        raise HTTPException(status_code=400, detail="Пароль должен содержать минимум 4 символа")
    data.username = uname
    if staff.role != "admin" and data.role != "user":
        raise HTTPException(status_code=403, detail="Модератор может создавать только обычных пользователей (user)")
    if db.query(models.User).filter(models.User.username == uname).first():
        raise HTTPException(status_code=400, detail="Пользователь уже существует")
    user = models.User(username=data.username, hashed_password=auth.get_password_hash(data.password), role=data.role)
    db.add(user)
    db.commit()
    return {"id": user.id, "username": user.username, "role": user.role}

class UserUpdate(BaseModel):
    username: str
    role: str
    password: str = ""

@app.put("/api/users/{user_id}")
def update_user(user_id: int, data: UserUpdate, db: Session = Depends(get_db), staff: models.User = Depends(auth.get_current_staff)):
    u = db.query(models.User).filter(models.User.id == user_id).first()
    if not u: raise HTTPException(404, "Пользователь не найден")
    if staff.role != "admin" and (u.role != "user" or data.role != "user"): raise HTTPException(403, "Недостаточно прав")
    if u.username == "admin" and (data.username.strip() != "admin" or data.role != "admin"): raise HTTPException(400, "Нельзя изменить логин или роль admin")
    uname = data.username.strip()
    if len(uname) < 2: raise HTTPException(400, "Логин минимум 2 символа")
    if db.query(models.User).filter(models.User.username == uname, models.User.id != user_id).first(): raise HTTPException(400, "Логин занят")
    if data.role not in ("user", "moderator", "admin"): raise HTTPException(400, "Неверная роль")
    old_name = u.username
    if old_name != uname:
        db.query(models.Message).filter(models.Message.username == old_name).update({models.Message.username: uname})
        db.query(models.Message).filter(models.Message.reply_to_user == old_name).update({models.Message.reply_to_user: uname})
        db.query(models.Reaction).filter(models.Reaction.username == old_name).update({models.Reaction.username: uname})
    u.username, u.role = uname, data.role
    if data.password.strip():
        if len(data.password.strip()) < 4: raise HTTPException(400, "Пароль минимум 4 символа")
        u.hashed_password = auth.get_password_hash(data.password.strip())
    db.commit()
    return {"id": u.id, "username": u.username, "role": u.role}

@app.put("/api/users/{user_id}/password")
def change_password(user_id: int, data: PasswordChange, db: Session = Depends(get_db), staff: models.User = Depends(auth.get_current_staff)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if staff.role != "admin" and user.role != "user":
        raise HTTPException(status_code=403, detail="Модератор может менять пароль только обычным пользователям")
    if len(data.password or "") < 4:
        raise HTTPException(status_code=400, detail="Пароль должен содержать минимум 4 символа")
    user.hashed_password = auth.get_password_hash(data.password)
    db.commit()
    return {"status": "ok"}

@app.delete("/api/users/{user_id}")
def delete_user(user_id: int, db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_admin)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    if user.username == "admin":
        raise HTTPException(status_code=400, detail="Главного администратора admin нельзя удалить")
    db.delete(user)
    db.commit()
    return {"status": "ok"}

@app.get("/api/rooms")
def list_rooms(db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_user)):
    return [{"id": r.id, "name": r.name} for r in db.query(models.Room).all()]

@app.post("/api/rooms")
def create_room(data: RoomCreate, db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_user)):
    if db.query(models.Room).filter(models.Room.name == data.name).first():
        raise HTTPException(status_code=400, detail="Комната с таким названием уже есть")
    room = models.Room(name=data.name)
    db.add(room)
    db.commit()
    return {"id": room.id, "name": room.name}

@app.delete("/api/rooms/{room_id}")
def delete_room(room_id: int, db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_admin)):
    room = db.query(models.Room).filter(models.Room.id == room_id).first()
    if not room:
        raise HTTPException(status_code=404, detail="Комната не найдена")
    db.delete(room)
    db.commit()
    return {"status": "ok"}

@app.get("/api/rooms/{room_id}/messages")
def get_messages(room_id: int, db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_user)):
    msgs = db.query(models.Message).filter(models.Message.room_id == room_id).order_by(models.Message.id.asc()).all()
    mids = [m.id for m in msgs]
    rmap = {}
    if mids:
        for r in db.query(models.Reaction).filter(models.Reaction.message_id.in_(mids)).all():
            rmap.setdefault(r.message_id, {}).setdefault(r.emoji, []).append(r.username)
    return [{"id": m.id, "user": m.username, "text": m.content, "image_url": m.image_url, "time": m.created_at.strftime("%H:%M"), "is_dimmed": bool(m.is_dimmed), "is_moderated": bool(m.is_moderated), "is_pinned": bool(getattr(m, "is_pinned", False)), "is_edited": bool(m.is_edited), "old_text": m.old_content, "reply_to_user": m.reply_to_user, "reply_to_text": m.reply_to_text, "reactions": rmap.get(m.id, {})} for m in msgs]

ALLOWED_IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024

@app.post("/api/upload")
async def upload_image(file: UploadFile = File(...), _: models.User = Depends(auth.get_current_user)):
    ext = os.path.splitext(file.filename or "image.png")[1].lower() or ".png"
    if ext not in ALLOWED_IMG_EXT or not (file.content_type or "").startswith("image/"):
        raise HTTPException(status_code=400, detail="Разрешены только изображения (PNG, JPG, GIF, WEBP)")
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="Размер изображения не должен превышать 5 МБ")
    is_valid_img = data.startswith(b"\x89PNG\r\n\x1a\n") or data.startswith(b"\xff\xd8\xff") or data.startswith((b"GIF87a", b"GIF89a")) or (len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP")
    if not is_valid_img:
        raise HTTPException(status_code=400, detail="Файл повреждён или не является настоящим изображением")
    filename = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join("backend/uploads", filename)
    with open(filepath, "wb") as f:
        f.write(data)
    return {"url": f"/uploads/{filename}"}

class RoomConnectionManager:
    def __init__(self):
        self.rooms: dict[int, list[tuple[WebSocket, str]]] = {}
        self.msg_times: dict[str, list[float]] = {}

    async def connect(self, room_id: int, websocket: WebSocket, username: str):
        await websocket.accept()
        self.rooms.setdefault(room_id, []).append((websocket, username))
        await self.broadcast_online(room_id)

    async def disconnect(self, room_id: int, websocket: WebSocket):
        if room_id in self.rooms:
            self.rooms[room_id] = [(ws, u) for ws, u in self.rooms[room_id] if ws != websocket]
            await self.broadcast_online(room_id)

    async def broadcast_online(self, room_id: int):
        users = sorted(list({u for _, u in self.rooms.get(room_id, [])}))
        await self.broadcast(room_id, json.dumps({"type": "online", "users": users}))

    async def broadcast(self, room_id: int, message: str):
        for ws, _ in list(self.rooms.get(room_id, [])):
            try:
                await ws.send_text(message)
            except Exception:
                pass


ALLOWED_TAGS = {"b", "strong", "i", "em", "s", "strike", "u", "code", "pre", "a", "span", "br", "div", "p"}
class SafeHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out = []
    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        if t not in ALLOWED_TAGS: return
        sa = []
        for k, v in attrs:
            kl = k.lower()
            if t == "a" and kl == "href" and v and (v.startswith("http://") or v.startswith("https://")):
                sa.append(f'href="{html.escape(v, quote=True)}" target="_blank" rel="noopener noreferrer"')
            elif kl == "class" and v:
                c = "".join(ch for ch in v if ch.isalnum() or ch in " -_")
                if c: sa.append(f'class="{c}"')
        self.out.append(f"<{t}{' ' + ' '.join(sa) if sa else ''}>")
    def handle_endtag(self, tag):
        t = tag.lower()
        if t in ALLOWED_TAGS and t != "br": self.out.append(f"</{t}>")
    def handle_data(self, data):
        self.out.append(html.escape(data))

def sanitize_html(raw: str) -> str:
    if not raw: return ""
    parser = SafeHTMLParser()
    parser.feed(raw)
    return "".join(parser.out)

manager = RoomConnectionManager()

@app.websocket("/ws/{room_id}/{username}")
async def websocket_endpoint(websocket: WebSocket, room_id: int, username: str, token: str | None = None):
    db = SessionLocal()
    try:
        au = auth.verify_ws_token(token, db)
    finally:
        db.close()
    if not au or au.username != username:
        await websocket.close(code=1008)
        return
    await manager.connect(room_id, websocket, au.username)
    ws_msg_times = manager.msg_times.setdefault(au.username, [])
    try:
        while True:
            payload = json.loads(await websocket.receive_text())
            db_u = SessionLocal()
            try:
                cur_u = db_u.query(models.User).filter(models.User.id == au.id).first()
            finally:
                db_u.close()
            if not cur_u:
                await websocket.close(code=1008)
                break
            au.username = cur_u.username
            ev = payload.get("type", "message")
            if ev == "typing":
                await manager.broadcast(room_id, json.dumps({"type": "typing", "user": au.username}))
                continue
            if ev == "edit":
                db = SessionLocal()
                try:
                    msg = db.query(models.Message).filter(models.Message.id == payload.get("msg_id"), models.Message.username == au.username).first()
                    if msg and getattr(msg, "is_moderated", False):
                        await websocket.send_text(json.dumps({"type": "error", "detail": "Сообщение скрыто модератором"}))
                    elif msg:
                        ct = sanitize_html(payload.get("text", msg.content))
                        if ct.strip():
                            if not msg.old_content: msg.old_content = msg.content
                            msg.content, msg.is_edited = ct, True
                            db.commit()
                            await manager.broadcast(room_id, json.dumps({"type": "edit", "msg_id": msg.id, "text": msg.content, "old_text": msg.old_content}))
                finally: db.close()
                continue
            if ev == "hide":
                db = SessionLocal()
                try:
                    caller = db.query(models.User).filter(models.User.username == au.username).first()
                    if caller and caller.role in ("admin", "moderator"):
                        msg = db.query(models.Message).filter(models.Message.id == payload.get("msg_id")).first()
                        if msg:
                            if msg.image_url and msg.image_url.startswith("/uploads/"):
                                old_path = os.path.join("backend/uploads", os.path.basename(msg.image_url))
                                if os.path.exists(old_path): os.remove(old_path)
                            msg.content, msg.image_url, msg.old_content = "🚫 <i>Сообщение скрыто администрацией за нарушение правил</i>", None, None
                            msg.is_edited, msg.is_dimmed, msg.is_moderated, msg.is_pinned = False, True, True, False
                            db.commit()
                            await manager.broadcast(room_id, json.dumps({"type": "hide", "msg_id": msg.id, "text": msg.content, "is_moderated": True}))
                finally: db.close()
                continue
            if ev == "pin":
                db = SessionLocal()
                try:
                    caller = db.query(models.User).filter(models.User.username == au.username).first()
                    if caller and caller.role in ("admin", "moderator"):
                        target_id = payload.get("msg_id")
                        db.query(models.Message).filter(models.Message.room_id == room_id, models.Message.is_pinned == True).update({"is_pinned": False})
                        pinned_data = None
                        if target_id:
                            msg = db.query(models.Message).filter(models.Message.id == target_id, models.Message.room_id == room_id).first()
                            if msg and not getattr(msg, "is_moderated", False):
                                msg.is_pinned = True
                                pinned_data = {"id": msg.id, "user": msg.username, "text": msg.content}
                        db.commit()
                        await manager.broadcast(room_id, json.dumps({"type": "pin", "pinned": pinned_data}))
                finally: db.close()
                continue
            if ev == "dim":
                db = SessionLocal()
                try:
                    msg = db.query(models.Message).filter(models.Message.id == payload.get("msg_id"), models.Message.username == au.username).first()
                    if msg and getattr(msg, "is_moderated", False):
                        await websocket.send_text(json.dumps({"type": "error", "detail": "Сообщение скрыто модератором"}))
                    elif msg:
                        msg.is_dimmed = not bool(msg.is_dimmed)
                        db.commit()
                        await manager.broadcast(room_id, json.dumps({"type": "dim", "msg_id": msg.id, "is_dimmed": msg.is_dimmed}))
                finally: db.close()
                continue
            if ev == "react":
                mid, em = payload.get("msg_id"), payload.get("emoji")
                if mid and em in ("👍", "❤️", "🔥", "😂"):
                    db = SessionLocal()
                    try:
                        ex = db.query(models.Reaction).filter(models.Reaction.message_id == mid, models.Reaction.username == au.username, models.Reaction.emoji == em).first()
                        if ex: db.delete(ex)
                        else: db.add(models.Reaction(message_id=mid, username=au.username, emoji=em))
                        db.commit()
                    finally: db.close()
                    await manager.broadcast(room_id, json.dumps({"type": "reaction", "msg_id": mid, "emoji": em, "user": au.username}))
                continue
            cm, iu = sanitize_html(payload.get("text", "")), payload.get("image_url")
            if not cm.strip() and not iu: continue
            now_ts = time.monotonic()
            ws_msg_times[:] = [t for t in ws_msg_times if now_ts - t < 5.0]
            if len(ws_msg_times) >= 3:
                await websocket.send_text(json.dumps({"type": "error", "detail": "Слишком частая отправка сообщений. Подождите пару секунд."}))
                continue
            ws_msg_times.append(now_ts)
            db = SessionLocal()
            try:
                msg = models.Message(room_id=room_id, username=au.username, content=cm, image_url=iu, reply_to_user=payload.get("reply_to_user"), reply_to_text=payload.get("reply_to_text"))
                db.add(msg); db.commit(); db.refresh(msg)
                out = json.dumps({"type": "message", "id": msg.id, "user": msg.username, "text": msg.content, "image_url": msg.image_url, "time": msg.created_at.strftime("%H:%M"), "reply_to_user": msg.reply_to_user, "reply_to_text": msg.reply_to_text, "reactions": {}})
            finally: db.close()
            await manager.broadcast(room_id, out)
    except WebSocketDisconnect:
        await manager.disconnect(room_id, websocket)
        db = SessionLocal()
        try:
            u = db.query(models.User).filter(models.User.username == au.username).first()
            if u: u.last_seen = datetime.now(timezone.utc); db.commit()
        finally: db.close()
