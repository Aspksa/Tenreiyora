"""Small, in-memory exact-context response cache; no secrets or history written to disk."""
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import OrderedDict

TTL = 300
CAPACITY = 32
MAX_CHARS = 50000
_SALT = secrets.token_bytes(32)
_LOCK = threading.Lock()
_ENTRIES = OrderedDict()

def fingerprint(model, key, messages, max_tokens):
    payload = json.dumps([model, messages, max_tokens, "chat-v1"],ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()
    scope = hmac.new(_SALT,key.encode(),hashlib.sha256).digest()
    return hmac.new(scope,payload,hashlib.sha256).digest()

def lookup(identity):
    with _LOCK:
        value = _ENTRIES.get(identity)
        if value is None:
            return None
        until,text = value
        if time.monotonic() >= until:
            _ENTRIES.pop(identity,None)
            return None
        _ENTRIES.move_to_end(identity)
        return text

def remember(identity, text):
    if not text or len(text)>MAX_CHARS:
        return
    with _LOCK:
        _ENTRIES[identity]=(time.monotonic()+TTL,text)
        _ENTRIES.move_to_end(identity)
        while len(_ENTRIES)>CAPACITY:
            _ENTRIES.popitem(last=False)

def clear():
    with _LOCK:
        _ENTRIES.clear()
