"""Tenreiyora local HTTP and SQLite core; no third-party Python packages."""
import json
import logging
import sqlite3
import webbrowser
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from . import cloud_settings
else:
    import cloud_settings

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
DB = DATA / "tenreiyora.sqlite3"
WEB = ROOT / "web"
VERSION = "0.2.0"

def connect():
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA busy_timeout=10000")
    return db

def init_db():
    DATA.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as db, db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("""CREATE TABLE IF NOT EXISTS messages (
          id INTEGER PRIMARY KEY, role TEXT NOT NULL CHECK(role IN ('user','assistant')),
          content TEXT NOT NULL, created_at TEXT NOT NULL)""")
        cloud_settings.init(db)
        db.execute("PRAGMA user_version=2")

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
                rows = db.execute("SELECT * FROM (SELECT * FROM messages ORDER BY id DESC LIMIT 200) ORDER BY id").fetchall()
            return self.json(200, [dict(row) for row in rows])
        static = {"/": ("index.html", "text/html; charset=utf-8"),
                  "/app.js": ("app.js", "text/javascript; charset=utf-8"),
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
        if path != "/api/messages" and path not in {"/api/settings/cloud/" + x for x in ("key", "refresh", "selection", "clear")}:
            return self.json(404, {"error": "Not found"})
        if self.headers.get_content_type() != "application/json":
            return self.json(415, {"error": "Expected JSON"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                return self.json(413, {"error": "Invalid body size"})
            payload = json.loads(self.rfile.read(size))
            if path.startswith("/api/settings/cloud/"):
                try:
                    return self.json(200, cloud_settings.action(connect, path.rsplit("/", 1)[-1], payload))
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

def main():
    init_db()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        handlers=[logging.StreamHandler(), logging.FileHandler(DATA / "core.log", encoding="utf-8")])
    if not (WEB / "app.js").is_file():
        raise SystemExit("Build frontend first: npm run build")
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        logging.info("Tenreiyora %s — %s", VERSION, url)
        webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            logging.info("Stopped")

if __name__ == "__main__":
    main()
