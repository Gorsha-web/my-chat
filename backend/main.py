import os, uuid, json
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

@app.post("/api/login")
def login(data: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.username == data.username).first()
    if not user or not auth.verify_password(data.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")
    token = auth.create_access_token({"sub": user.username, "role": user.role})
    return {"access_token": token, "username": user.username, "role": user.role}

@app.get("/api/users")
def list_users(db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_staff)):
    return [{"id": u.id, "username": u.username, "role": u.role} for u in db.query(models.User).all()]

@app.post("/api/users")
def create_user(data: UserCreate, db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_staff)):
    if db.query(models.User).filter(models.User.username == data.username).first():
        raise HTTPException(status_code=400, detail="Пользователь уже существует")
    user = models.User(username=data.username, hashed_password=auth.get_password_hash(data.password), role=data.role)
    db.add(user)
    db.commit()
    return {"id": user.id, "username": user.username, "role": user.role}

@app.put("/api/users/{user_id}/password")
def change_password(user_id: int, data: PasswordChange, db: Session = Depends(get_db), _: models.User = Depends(auth.get_current_staff)):
    user = db.query(models.User).filter(models.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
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
    return [{"id": m.id, "user": m.username, "text": m.content, "image_url": m.image_url, "time": m.created_at.strftime("%H:%M"), "is_dimmed": bool(m.is_dimmed), "is_moderated": bool(m.is_moderated), "is_edited": bool(m.is_edited), "old_text": m.old_content, "reply_to_user": m.reply_to_user, "reply_to_text": m.reply_to_text} for m in msgs]

@app.post("/api/upload")
async def upload_image(file: UploadFile = File(...), _: models.User = Depends(auth.get_current_user)):
    ext = os.path.splitext(file.filename or "image.png")[1] or ".png"
    filename = f"{uuid.uuid4().hex}{ext}"
    filepath = os.path.join("backend/uploads", filename)
    with open(filepath, "wb") as f:
        f.write(await file.read())
    return {"url": f"/uploads/{filename}"}

class RoomConnectionManager:
    def __init__(self):
        self.rooms: dict[int, list[tuple[WebSocket, str]]] = {}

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

manager = RoomConnectionManager()

@app.websocket("/ws/{room_id}/{username}")
async def websocket_endpoint(websocket: WebSocket, room_id: int, username: str):
    await manager.connect(room_id, websocket, username)
    try:
        while True:
            raw = await websocket.receive_text()
            payload = json.loads(raw)
            ev_type = payload.get("type", "message")
            if ev_type == "typing":
                await manager.broadcast(room_id, json.dumps({"type": "typing", "user": username}))
                continue
            if ev_type == "edit":
                db = SessionLocal()
                try:
                    msg = db.query(models.Message).filter(models.Message.id == payload.get("msg_id"), models.Message.username == username).first()
                    if msg and getattr(msg, "is_moderated", False):
                        await websocket.send_text(json.dumps({"type": "error", "detail": "Сообщение скрыто модератором"}))
                    elif msg:
                        if not msg.old_content: msg.old_content = msg.content
                        msg.content = payload.get("text", msg.content)
                        msg.is_edited = True
                        db.commit()
                        await manager.broadcast(room_id, json.dumps({"type": "edit", "msg_id": msg.id, "text": msg.content, "old_text": msg.old_content}))
                finally:
                    db.close()
                continue
            if ev_type == "hide":
                db = SessionLocal()
                try:
                    caller = db.query(models.User).filter(models.User.username == username).first()
                    if caller and caller.role in ("admin", "moderator"):
                        msg = db.query(models.Message).filter(models.Message.id == payload.get("msg_id")).first()
                        if msg:
                            msg.content = "🚫 <i>Сообщение скрыто администрацией за нарушение правил</i>"
                            msg.image_url = None
                            msg.old_content = None
                            msg.is_edited = False
                            msg.is_dimmed = True
                            msg.is_moderated = True
                            db.commit()
                            await manager.broadcast(room_id, json.dumps({"type": "hide", "msg_id": msg.id, "text": msg.content, "is_moderated": True}))
                finally:
                    db.close()
                continue
            if ev_type == "dim":
                db = SessionLocal()
                try:
                    msg = db.query(models.Message).filter(models.Message.id == payload.get("msg_id"), models.Message.username == username).first()
                    if msg and getattr(msg, "is_moderated", False):
                        await websocket.send_text(json.dumps({"type": "error", "detail": "Сообщение скрыто модератором"}))
                    elif msg:
                        msg.is_dimmed = not bool(msg.is_dimmed)
                        db.commit()
                        await manager.broadcast(room_id, json.dumps({"type": "dim", "msg_id": msg.id, "is_dimmed": msg.is_dimmed}))
                finally:
                    db.close()
                continue
            if ev_type == "react":
                await manager.broadcast(room_id, json.dumps({"type": "reaction", "msg_id": payload.get("msg_id"), "emoji": payload.get("emoji"), "user": username}))
                continue
            db = SessionLocal()
            try:
                msg = models.Message(room_id=room_id, username=username, content=payload.get("text", ""), image_url=payload.get("image_url"), reply_to_user=payload.get("reply_to_user"), reply_to_text=payload.get("reply_to_text"))
                db.add(msg)
                db.commit()
                db.refresh(msg)
                out = json.dumps({"type": "message", "id": msg.id, "user": msg.username, "text": msg.content, "image_url": msg.image_url, "time": msg.created_at.strftime("%H:%M"), "reply_to_user": msg.reply_to_user, "reply_to_text": msg.reply_to_text})
            finally:
                db.close()
            await manager.broadcast(room_id, out)
    except WebSocketDisconnect:
        await manager.disconnect(room_id, websocket)
