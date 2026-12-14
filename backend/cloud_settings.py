"""Cloud.ru settings. Secrets protected with Windows user-scoped DPAPI."""
import base64
import ctypes
import json
import os
import threading
from contextlib import closing
from ctypes import wintypes
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

URL = "https://foundation-models.api.cloud.ru/v1/models"
LOCK = threading.RLock()

class SettingsError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status

class Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.c_void_p)]

def protect(data, decrypt=False):
    if os.name != "nt":
        raise SettingsError("Защищённое хранение ключа доступно в Windows.", 503)
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buf, ctypes.c_void_p))
    target = Blob()
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise SettingsError("Не удалось открыть защищённый ключ Windows. Введите ключ заново.", 503)
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        if target.pbData:
            if decrypt:
                ctypes.memset(target.pbData, 0, target.cbData)
            kernel.LocalFree(target.pbData)

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def catalog(key):
    try:
        req = Request(URL, headers={"Authorization": "Bearer " + key, "Accept": "application/json"})
        with build_opener(NoRedirect()).open(req, timeout=15) as response:
            raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError("Oversize")
            payload = json.loads(raw)
        data = payload["data"]
        if not isinstance(data, list):
            raise ValueError("Invalid catalog")
        return sorted({x["id"] for x in data if isinstance(x, dict)
                       and isinstance(x.get("id"), str) and 0 < len(x["id"]) <= 512})
    except HTTPError as exc:
        if exc.code in (401, 403):
            raise SettingsError("Cloud.ru отклонил ключ или доступ.", 403) from None
        if exc.code == 429:
            raise SettingsError("Cloud.ru ограничил частоту запросов. Повторите позже.", 429) from None
        raise SettingsError("Cloud.ru вернул ошибку HTTP " + str(exc.code), 502) from None
    except (URLError, OSError, ValueError, KeyError, TypeError):
        raise SettingsError("Не удалось загрузить список моделей Cloud.ru.", 502) from None

def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS cloud_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
    legacy = db.execute("SELECT value FROM cloud_settings WHERE name='selected'").fetchone()
    if legacy:
        previous = json.loads(legacy[0])
        models = json.loads(read(db, "models", "[]"))
        valid = {value for value in previous.values() if value in models}
        model = previous.get("chat", "")
        if model not in models:
            model = next(iter(valid)) if len(valid) == 1 else ""
        if not db.execute("SELECT 1 FROM cloud_settings WHERE name='model'").fetchone():
            write(db, "model", model)
        db.execute("DELETE FROM cloud_settings WHERE name='selected'")

def read(db, name, default=""):
    row = db.execute("SELECT value FROM cloud_settings WHERE name=?", (name,)).fetchone()
    return row[0] if row else default

def write(db, name, value):
    db.execute("INSERT INTO cloud_settings(name,value) VALUES (?,?) ON CONFLICT(name) DO UPDATE SET value=excluded.value", (name,value))

def status(db):
    values = dict(db.execute("SELECT name,value FROM cloud_settings WHERE name IN ('secret','models','model')").fetchall())
    return {"has_key": bool(values.get("secret")), "models": json.loads(values.get("models","[]")),
            "model": values.get("model","")}

def get(connect):
    with LOCK, closing(connect()) as db:
        return status(db)

def action(connect, action_name, payload):
    if not isinstance(payload, dict):
        raise SettingsError("Ожидается объект JSON.")
    # Network catalog checks must not hold the settings lock.
    if action_name == "refresh":
        with LOCK, closing(connect()) as db:
            secret = read(db, "secret")
        if not secret:
            raise SettingsError("Сначала сохраните API-ключ.")
        key = protect(base64.b64decode(secret), decrypt=True).decode()
        models = catalog(key)
        with LOCK, closing(connect()) as db, db:
            if read(db, "secret") != secret:
                raise SettingsError("Ключ изменился. Обновите список повторно.",409)
            write(db, "models", json.dumps(models))
            if read(db, "model") not in models:
                write(db, "model", "")
            return status(db)
    with LOCK, closing(connect()) as db, db:
        if action_name == "key":
            key = payload.get("key")
            if not isinstance(key, str) or not 1 <= len(key.strip()) <= 4096 or not key.strip().isascii() or any(ord(c) < 33 or ord(c) > 126 for c in key.strip()):
                raise SettingsError("Введите действительный API-ключ.")
            key = key.strip()
            encrypted = base64.b64encode(protect(key.encode())).decode("ascii")
            models = catalog(key)
            write(db, "secret", encrypted)
            write(db, "models", json.dumps(models))
            if read(db, "model") not in models:
                write(db, "model", "")
        elif action_name == "selection":
            model = payload.get("model")
            if not isinstance(model, str) or "module" in payload:
                raise SettingsError("Выберите одну общую модель.")
            state = status(db)
            if not state["has_key"] or (model and model not in state["models"]):
                raise SettingsError("Модель недоступна для сохранённого ключа.")
            write(db, "model", model)
        elif action_name == "clear":
            db.execute("DELETE FROM cloud_settings")
        else:
            raise SettingsError("Неизвестный параметр.", 404)
        return status(db)
