
from pathlib import Path
from collections import defaultdict
import sqlite3
import json
import time
import uuid
import mimetypes
import socket
import secrets

from fastapi import (
    FastAPI,
    WebSocket,
    WebSocketDisconnect,
    UploadFile,
    File,
    Header,
    HTTPException
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import uvicorn


# ==================================================
# CONFIGURATION
# ==================================================

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
UPLOAD_DIR = BASE_DIR / "uploads"
DB_PATH = BASE_DIR / "neartalk.db"

STATIC_DIR.mkdir(exist_ok=True)
UPLOAD_DIR.mkdir(exist_ok=True)

MAX_FILE_SIZE = 15 * 1024 * 1024

app = FastAPI(
    title="NearTalk",
    version="1.3.0"
)

# Allows a guest's local NearTalk page to call the host API.
# Use only on a trusted private network.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"]
)

app.mount(
    "/static",
    StaticFiles(directory=STATIC_DIR),
    name="static"
)

sessions = {}
connections = defaultdict(dict)


# ==================================================
# DATABASE
# ==================================================

def get_db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with get_db() as con:

        columns = [
            row["name"]
            for row in con.execute(
                "PRAGMA table_info(rooms)"
            ).fetchall()
        ]

        # Migrate the old password-based room table.
        if columns and "password_hash" in columns:
            con.execute(
                "ALTER TABLE rooms RENAME TO rooms_passworded_legacy"
            )

        con.execute("""
            CREATE TABLE IF NOT EXISTS rooms (
                code TEXT PRIMARY KEY,
                created_at REAL NOT NULL
            )
        """)

        con.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                room TEXT NOT NULL,
                username TEXT NOT NULL,
                kind TEXT NOT NULL,
                body TEXT NOT NULL,
                created_at REAL NOT NULL
            )
        """)


@app.on_event("startup")
def startup():
    init_db()


# ==================================================
# NETWORK IP DETECTION
# ==================================================

def get_local_ips():
    ips = set()

    # Get IP addresses associated with this computer.
    try:
        hostname = socket.gethostname()

        for item in socket.getaddrinfo(
            hostname,
            None,
            socket.AF_INET
        ):
            ip = item[4][0]

            if not ip.startswith("127."):
                ips.add(ip)

    except OSError:
        pass

    # Detect the active network interface.
    try:
        sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM
        )

        sock.connect(("192.0.2.1", 80))

        ip = sock.getsockname()[0]

        if ip and not ip.startswith("127."):
            ips.add(ip)

        sock.close()

    except OSError:
        pass

    return sorted(ips)


@app.get("/api/network")
def network_info():
    return {
        "ips": get_local_ips(),
        "port": 8000
    }


# ==================================================
# VALIDATION
# ==================================================

def validate_room(room):
    room = "".join(
        c for c in room.upper().strip()
        if c.isalnum() or c in "-_"
    )

    if not 3 <= len(room) <= 24:
        raise HTTPException(
            status_code=400,
            detail="Room code must contain 3-24 characters."
        )

    return room


def get_session(token):
    if not token or token not in sessions:
        raise HTTPException(
            status_code=401,
            detail="Please join a room first."
        )

    return sessions[token]


def auth_token(authorization):
    if not authorization:
        return None

    return authorization.removeprefix("Bearer ").strip()


# ==================================================
# REQUEST MODEL
# ==================================================

class RoomRequest(BaseModel):
    room: str = Field(min_length=3, max_length=24)
    username: str = Field(min_length=1, max_length=24)


def create_session(room, username, role):
    token = secrets.token_urlsafe(32)

    sessions[token] = {
        "room": room,
        "username": username,
        "role": role
    }

    return {
        "token": token,
        "room": room,
        "username": username,
        "role": role
    }


# ==================================================
# CREATE ROOM
# ==================================================

@app.post("/api/create")
def create_room(data: RoomRequest):

    room = validate_room(data.room)
    username = data.username.strip()

    if not username:
        raise HTTPException(
            400,
            "Please enter your name."
        )

    with get_db() as con:

        existing = con.execute(
            "SELECT code FROM rooms WHERE code=?",
            (room,)
        ).fetchone()

        if existing:
            raise HTTPException(
                409,
                "Room code already exists. Choose another code."
            )

        con.execute(
            "INSERT INTO rooms (code, created_at) VALUES (?, ?)",
            (room, time.time())
        )

    return create_session(
        room,
        username,
        "host"
    )


# ==================================================
# JOIN ROOM
# ==================================================

@app.post("/api/join")
def join_room(data: RoomRequest):

    room = validate_room(data.room)
    username = data.username.strip()

    if not username:
        raise HTTPException(
            400,
            "Please enter your name."
        )

    with get_db() as con:

        existing = con.execute(
            "SELECT code FROM rooms WHERE code=?",
            (room,)
        ).fetchone()

    if existing is None:
        raise HTTPException(
            404,
            "Room not found. Check the host IP and room code."
        )

    return create_session(
        room,
        username,
        "guest"
    )


# ==================================================
# CHAT HISTORY
# ==================================================

@app.get("/api/history")
def get_history(
    authorization: str | None = Header(default=None)
):

    session = get_session(
        auth_token(authorization)
    )

    with get_db() as con:

        rows = con.execute("""
            SELECT id, username, kind, body, created_at
            FROM messages
            WHERE room=?
            ORDER BY id DESC
            LIMIT 100
        """, (session["room"],)).fetchall()

    return {
        "messages": [
            dict(row)
            for row in reversed(rows)
        ]
    }


# ==================================================
# ONLINE USERS
# ==================================================

def online_users(room):
    return sorted(
        set(connections[room].values()),
        key=str.lower
    )


# ==================================================
# BROADCAST
# ==================================================

async def broadcast(room, payload):

    stale = []

    for ws in list(connections[room]):

        try:
            await ws.send_json(payload)

        except Exception:
            stale.append(ws)

    for ws in stale:
        connections[room].pop(ws, None)


# ==================================================
# WEBSOCKET CHAT
# ==================================================

@app.websocket("/ws")
async def websocket_chat(
    websocket: WebSocket,
    token: str
):

    session = sessions.get(token)

    if not session:
        await websocket.close(code=1008)
        return

    room = session["room"]
    username = session["username"]

    await websocket.accept()

    connections[room][websocket] = username

    await websocket.send_json({
        "type": "welcome",
        "room": room,
        "username": username
    })

    await broadcast(room, {
        "type": "presence",
        "users": online_users(room)
    })

    await broadcast(room, {
        "type": "system",
        "text": f"{username} joined the room"
    })

    try:

        while True:

            raw = await websocket.receive_text()

            if len(raw) > 4000:
                continue

            try:
                data = json.loads(raw)

            except json.JSONDecodeError:
                continue

            # Typing indicator
            if data.get("type") == "typing":

                await broadcast(room, {
                    "type": "typing",
                    "username": username,
                    "active": bool(data.get("active"))
                })

            # Text message
            elif data.get("type") == "message":

                message = str(
                    data.get("text", "")
                ).strip()[:2000]

                if not message:
                    continue

                created = time.time()

                with get_db() as con:

                    cursor = con.execute("""
                        INSERT INTO messages
                        (room, username, kind, body, created_at)
                        VALUES (?, ?, 'text', ?, ?)
                    """, (
                        room,
                        username,
                        message,
                        created
                    ))

                    message_id = cursor.lastrowid

                await broadcast(room, {
                    "type": "message",
                    "message": {
                        "id": message_id,
                        "username": username,
                        "kind": "text",
                        "body": message,
                        "created_at": created
                    }
                })

    except WebSocketDisconnect:
        pass

    finally:

        connections[room].pop(
            websocket,
            None
        )

        await broadcast(room, {
            "type": "presence",
            "users": online_users(room)
        })

        await broadcast(room, {
            "type": "system",
            "text": f"{username} left the room"
        })


# ==================================================
# FILE UPLOAD
# ==================================================

@app.post("/api/upload")
async def upload_file(
    file: UploadFile = File(...),
    authorization: str | None = Header(default=None)
):

    session = get_session(
        auth_token(authorization)
    )

    content = await file.read(
        MAX_FILE_SIZE + 1
    )

    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            413,
            "Maximum file size is 15 MB."
        )

    if not content:
        raise HTTPException(
            400,
            "Empty file."
        )

    original = Path(
        file.filename or "file"
    ).name

    safe_name = "".join(
        c for c in original
        if c.isalnum() or c in " ._-"
    )[:100].strip() or "file"

    file_id = uuid.uuid4().hex
    room = session["room"]

    room_dir = UPLOAD_DIR / room
    room_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    (room_dir / file_id).write_bytes(content)

    metadata = {
        "file_id": file_id,
        "filename": safe_name,
        "size": len(content),
        "content_type": (
            file.content_type
            or mimetypes.guess_type(safe_name)[0]
            or "application/octet-stream"
        )
    }

    body = json.dumps(metadata)
    created = time.time()

    with get_db() as con:

        cursor = con.execute("""
            INSERT INTO messages
            (room, username, kind, body, created_at)
            VALUES (?, ?, 'file', ?, ?)
        """, (
            room,
            session["username"],
            body,
            created
        ))

        message_id = cursor.lastrowid

    await broadcast(room, {
        "type": "message",
        "message": {
            "id": message_id,
            "username": session["username"],
            "kind": "file",
            "body": body,
            "created_at": created
        }
    })

    return {
        "ok": True,
        "file_id": file_id,
        "filename": safe_name
    }


# ==================================================
# FILE DOWNLOAD
# ==================================================

@app.get("/api/files/{file_id}")
def download_file(
    file_id: str,
    authorization: str | None = Header(default=None)
):

    session = get_session(
        auth_token(authorization)
    )

    room = session["room"]

    with get_db() as con:

        rows = con.execute("""
            SELECT body
            FROM messages
            WHERE room=? AND kind='file'
            ORDER BY id DESC
        """, (room,)).fetchall()

    for row in rows:

        metadata = json.loads(row["body"])

        if metadata.get("file_id") == file_id:

            path = UPLOAD_DIR / room / file_id

            if not path.is_file():
                raise HTTPException(
                    404,
                    "File unavailable."
                )

            return FileResponse(
                path,
                filename=metadata["filename"],
                media_type=metadata["content_type"]
            )

    raise HTTPException(
        404,
        "File not found."
    )


# ==================================================
# HOME PAGE
# ==================================================

@app.get("/", response_class=HTMLResponse)
def home():

    index_file = STATIC_DIR / "index.html"

    if not index_file.exists():
        raise HTTPException(
            500,
            "static/index.html is missing."
        )

    return index_file.read_text(
        encoding="utf-8"
    )


# ==================================================
# HEALTH CHECK
# ==================================================

@app.get("/api/health")
def health():

    return {
        "status": "online",
        "application": "NearTalk",
        "version": "1.3.0"
    }


# ==================================================
# START SERVER
# ==================================================

if __name__ == "__main__":

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=8000,
        reload=False,
        ws="websockets"
    )
