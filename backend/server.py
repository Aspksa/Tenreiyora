"""Tenreiyora local HTTP and SQLite core; no third-party Python packages."""
import json
import logging
import sqlite3
import threading
import time
import webbrowser
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

if __package__:
    from . import cloud_settings, chat, storage
else:
    import cloud_settings, chat, storage

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DB = DATA / "tenreiyora.sqlite3"
WEB = ROOT / "web"
VERSION = "0.5.0"

def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=10000")
    db.execute("PRAGMA synchronous=FULL")
    return db

def init_db():
    DATA.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as db, db:
        storage.verify(db)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("""CREATE TABLE IF NOT EXISTS messages (
          id INTEGER PRIMARY KEY, role TEXT NOT NULL CHECK(role IN ('user','assistant')),
          content TEXT NOT NULL, created_at TEXT NOT NULL)""")
        cloud_settings.init(db)
        columns = {row[1] for row in db.execute("PRAGMA table_info(messages)")}
        if "status" not in columns:
            db.execute("ALTER TABLE messages ADD COLUMN status TEXT NOT NULL DEFAULT 'complete' CHECK(status IN ('complete','streaming','interrupted'))")
        if "reply_to" not in columns:
            db.execute("ALTER TABLE messages ADD COLUMN reply_to INTEGER")
        db.execute("CREATE INDEX IF NOT EXISTS idx_messages_status_id ON messages(status,id DESC)")
        db.execute("PRAGMA user_version=5")

class Handler(BaseHTTPRequestHandler):
    def local(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def respond(self, status, content, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(content)

    def json(self, status, payload):
        self.respond(status, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self):
        if not self.local():
            return self.json(403, {"error": "Invalid host"})
        path = urlsplit(self.path).path
        if path == "/api/health":
            with closing(connect()) as db:
                db.execute("SELECT 1").fetchone()
            return self.json(200, {"status": "ok", "version": VERSION, "database": "sqlite"})
        if path == "/api/settings/cloud":
            return self.json(200, cloud_settings.get(connect))
        if path == "/api/messages":
            with closing(connect()) as db:
                try:
                    query = parse_qs(urlsplit(self.path).query)
                    before = int(query.get("before", [str(2**63-1)])[0])
                    limit = min(60, max(1, int(query.get("limit", ["40"])[0])))
                    if not 0 < before <= 2**63-1:
                        raise ValueError()
                except ValueError:
                    return self.json(400, {"error":"Invalid pagination"})
                rows = db.execute("SELECT * FROM messages WHERE id<? ORDER BY id DESC LIMIT ?", (before, limit+1)).fetchall()
            return self.json(200, {"messages":[dict(row) for row in reversed(rows[:limit])], "has_more":len(rows)>limit})
        static = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                  "/app.css": ("app.css", "text/css; charset=utf-8"),
                  "/style.css": ("style.css", "text/css; charset=utf-8")}
        if path not in static:
            return self.json(404, {"error": "Not found"})
        name, mime = static[path]
        file = WEB / name
        if not file.is_file():
            return self.json(503, {"error": "Frontend not built: npm run build"})
        return self.respond(200, file.read_bytes(), mime)

    def do_POST(self):
        if not self.local() or self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_port}":
            return self.json(403, {"error": "Invalid origin"})
        path = urlsplit(self.path).path
        if path not in ("/api/messages", "/api/chat", "/api/chat/resume") and path not in {"/api/settings/cloud/" + x for x in ("key", "refresh", "selection", "clear")}:
            return self.json(404, {"error": "Not found"})
        if self.headers.get_content_type() != "application/json":
            return self.json(415, {"error": "Expected JSON"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (350000 if path == "/api/chat" else 65536):
                return self.json(413, {"error": "Invalid body size"})
            payload = json.loads(self.rfile.read(size))
            if path in ("/api/chat", "/api/chat/resume"):
                return self.chat_request(payload, resume=path.endswith("/resume"))
            if path.startswith("/api/settings/cloud/"):
                try:
                    action = path.rsplit("/",1)[-1]
                    state = cloud_settings.action(connect,action,payload)
                    if action in ("key","clear"):
                        chat.response_cache.clear()
                    return self.json(200,state)
                except cloud_settings.SettingsError as exc:
                    return self.json(exc.status, {"error": str(exc)})
            content = payload.get("content") if isinstance(payload, dict) else None
            if not isinstance(content, str) or not 1 <= len(content.strip()) <= 10000:
                return self.json(400, {"error": "Message must contain 1–10000 characters"})
        except (ValueError, UnicodeError):
            return self.json(400, {"error": "Invalid JSON"})
        with closing(connect()) as db, db:
            cursor = db.execute("INSERT INTO messages(role,content,created_at) VALUES (?,?,?)",
                                ("user", content.strip(), datetime.now(timezone.utc).isoformat()))
            row = db.execute("SELECT * FROM messages WHERE id=?", (cursor.lastrowid,)).fetchone()
        return self.json(201, dict(row))

    def begin_reply(self, content):
        now = datetime.now(timezone.utc).isoformat()
        with closing(connect()) as db, db:
            user_id = db.execute("INSERT INTO messages(role,content,created_at) VALUES ('user',?,?)", (content,now)).lastrowid
            reply_id = db.execute("INSERT INTO messages(role,content,created_at,status,reply_to) VALUES ('assistant','',?,'streaming',?)", (now,user_id)).lastrowid
            user = dict(db.execute("SELECT * FROM messages WHERE id=?", (user_id,)).fetchone())
            reply = dict(db.execute("SELECT * FROM messages WHERE id=?", (reply_id,)).fetchone())
        return user, reply

    def save_reply(self, reply_id, answer, status):
        with closing(connect()) as db, db:
            db.execute("UPDATE messages SET content=?,status=? WHERE id=?", (answer,status,reply_id))
            return dict(db.execute("SELECT * FROM messages WHERE id=?", (reply_id,)).fetchone())

    def checkpoint_reply(self, reply_id, answer):
        # No redundant SELECT for checkpoints; final replies still return full records.
        with closing(connect()) as db, db:
            db.execute("UPDATE messages SET content=? WHERE id=? AND status='streaming'",(answer,reply_id))

    def chat_request(self, payload, resume=False):
        if not chat.LOCK.acquire(blocking=False):
            return self.json(409, {"error":"Другой запрос уже выполняется."})
        reply = None
        answer = ""
        completed = False
        try:
            try:
                local = None
                cached = None
                if resume:
                    if not isinstance(payload,dict) or type(payload.get("id")) is not int or payload.get("consent") is not True:
                        raise cloud_settings.SettingsError("Некорректное продолжение.")
                    with closing(connect()) as db:
                        row = db.execute("SELECT * FROM messages ORDER BY id DESC LIMIT 1").fetchone()
                    if not row or row["id"] != payload["id"] or row["role"] != "assistant" or row["status"] != "interrupted" or not row["reply_to"]:
                        raise cloud_settings.SettingsError("Продолжить можно только последний прерванный ответ.",409)
                    model,key = chat.credentials(connect)
                    answer = row["content"]
                    messages = chat.resume_context(connect,row["reply_to"],answer)
                    reply = self.save_reply(row["id"],answer,"streaming")
                    user = None
                else:
                    content = chat.normalize(payload)
                    local = chat.local_skill(content) if not payload.get("attachments") else None
                    if local is None:
                        if payload.get("consent") is not True:
                            raise cloud_settings.SettingsError("Требуется явная отправка сообщения в Cloud.ru.")
                        model,key = chat.credentials(connect)
                        messages = chat.context(connect,content)
                        cached = chat.cached(model,key,messages)
                    user,reply = self.begin_reply(content)
            except cloud_settings.SettingsError as exc:
                return self.json(exc.status,{"error":str(exc)})
            self.send_response(200)
            self.send_header("Content-Type","application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Connection","close")
            self.end_headers()
            self.close_connection = True
            def emit(event):
                self.wfile.write((json.dumps(event,ensure_ascii=False)+"\n").encode())
                self.wfile.flush()
            if user:
                emit({"type":"user","message":user})
            origin = "local" if local is not None else ("cache" if cached is not None else "cloud")
            emit({"type":"start","message":reply,"source":origin})
            source = iter([local]) if local is not None else (iter([cached]) if cached is not None else chat.stream(model,key,messages,cacheable=not resume))
            received = False
            pending = ""
            last_flush = time.monotonic()

            def flush():
                nonlocal pending, last_flush
                if pending:
                    # All displayed text remains durable before emission.
                    self.checkpoint_reply(reply["id"],answer)
                    emit({"type":"delta","text":pending})
                    pending = ""
                    last_flush = time.monotonic()

            try:
                for part in source:
                    first = not received
                    if first and resume and answer:
                        part = "\n\n" + part
                    received = True
                    answer += part
                    pending += part
                    # First text immediately; coalesce only subsequent arriving chunks.
                    if first or len(pending) >= 256 or time.monotonic()-last_flush >= 0.04:
                        flush()
                if not received:
                    raise cloud_settings.SettingsError("Модель не вернула текст.",502)
                flush()
            except cloud_settings.SettingsError as exc:
                saved = self.save_reply(reply["id"],answer,"interrupted")
                emit({"type":"interrupted","message":saved})
                emit({"type":"error","error":str(exc),"source":"cloud" if local is None else "local"})
                return
            finally:
                if hasattr(source,"close"):
                    source.close()
            saved = self.save_reply(reply["id"],answer,"complete")
            completed = True
            emit({"type":"done","message":saved})
        except (BrokenPipeError,ConnectionResetError):
            return
        finally:
            try:
                if reply and not completed:
                    self.save_reply(reply["id"],answer,"interrupted")
            finally:
                chat.LOCK.release()

def recover_pending():
    with closing(connect()) as db, db:
        db.execute("UPDATE messages SET status='interrupted' WHERE status='streaming'")

def run():
    if DB.is_file():
        with closing(connect()) as db:
            storage.verify(db)
            version = db.execute("PRAGMA user_version").fetchone()[0]
        if version < 5:
            storage.backup(connect, DATA, force=True)
    init_db()
    recover_pending()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(DATA / "core.log", encoding="utf-8")])
    try:
        storage.backup(connect, DATA)
    except Exception:
        logging.exception("Initial backup failed")
    if not (WEB / "app.js").is_file():
        raise SystemExit("Build frontend first: npm run build")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        logging.info("Tenreiyora %s — %s", VERSION, url)
        webbrowser.open(url)
        stop = threading.Event()
        worker = threading.Thread(target=storage.backup_loop,args=(connect,DATA,stop),daemon=True)
        worker.start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            logging.info("Stopped")
        finally:
            stop.set()
            worker.join()

def main():
    try:
        with storage.instance(DATA):
            run()
    except (RuntimeError, sqlite3.DatabaseError) as exc:
        raise SystemExit(str(exc) + " Check data/backups; do not delete the original database.") from None

if __name__ == "__main__":
    main()
