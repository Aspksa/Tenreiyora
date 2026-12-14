"""Reuse verified HTTPS connections to the fixed Cloud.ru host when possible."""
import http.client
import ssl
import threading
import time
from contextlib import contextmanager
from urllib.request import Request, build_opener, getproxies, proxy_bypass

HOST = "foundation-models.api.cloud.ru"
PATH = "/v1/chat/completions"
IDLE = 25
_LOCK = threading.Lock()
_CONNECTION = None
_LAST = 0.0
_TLS = ssl.create_default_context()

def close():
    global _CONNECTION
    with _LOCK:
        if _CONNECTION is not None:
            _CONNECTION.close()
            _CONNECTION = None

@contextmanager
def open_chat(body, key, no_redirect):
    global _CONNECTION, _LAST
    headers = {"Authorization":"Bearer "+key, "Content-Type":"application/json",
               "Accept":"text/event-stream"}
    # Preserve the previous proxy behavior, including enterprise proxies.
    if getproxies().get("https") and not proxy_bypass(HOST):
        request = Request("https://"+HOST+PATH, data=body, headers=headers, method="POST")
        with build_opener(no_redirect()).open(request, timeout=90) as response:
            yield response
        return
    with _LOCK:
        if _CONNECTION is not None and time.monotonic()-_LAST > IDLE:
            _CONNECTION.close()
            _CONNECTION = None
        if _CONNECTION is None:
            _CONNECTION = http.client.HTTPSConnection(HOST, timeout=90, context=_TLS)
        conn = _CONNECTION
        response = None
        reusable = False
        try:
            # Never replay a POST automatically: it could already have been billed.
            conn.request("POST", PATH, body=body, headers=headers)
            response = conn.getresponse()
            yield response
            reusable = response.isclosed() and not response.will_close and conn.sock is not None
        finally:
            if response is not None:
                response.close()
            if reusable:
                _LAST = time.monotonic()
            else:
                conn.close()
                _CONNECTION = None
