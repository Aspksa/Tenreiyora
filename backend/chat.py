"""Bounded streaming chat and explicitly invoked local skills."""
import base64
import json
import re
import threading
from contextlib import closing
from datetime import datetime
from pathlib import PurePath
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

if __package__:
    from . import cloud_settings
else:
    import cloud_settings

LOCK = threading.Lock()
CHAT_URL = "https://foundation-models.api.cloud.ru/v1/chat/completions"
EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log", ".py", ".ts", ".js", ".css", ".html", ".xml", ".yaml", ".yml"}
SKILLS = {"/help": "Список локальных скиллов", "/time": "Местное время компьютера", "/count": "Подсчёт слов и символов"}

def normalize(payload):
    if not isinstance(payload, dict):
        raise cloud_settings.SettingsError("Некорректный запрос.")
    content = payload.get("content", "")
    attachments = payload.get("attachments", [])
    if not isinstance(content, str) or len(content) > 10000 or not isinstance(attachments, list) or len(attachments) > 3:
        raise cloud_settings.SettingsError("Допустимо до 10 000 символов и трёх файлов.")
    parts = [content.strip()]
    total = 0
    for item in attachments:
        if not isinstance(item, dict):
            raise cloud_settings.SettingsError("Некорректное вложение.")
        name, text = item.get("name"), item.get("text")
        if not isinstance(name, str) or len(name) > 255 or PurePath(name).suffix.lower() not in EXTENSIONS or not isinstance(text, str) or "\x00" in text:
            raise cloud_settings.SettingsError("Поддерживаются только текстовые файлы.")
        total += len(text)
        if total > 24000:
            raise cloud_settings.SettingsError("Общий размер текста вложений — до 24 000 символов.")
        name = name.replace("\r", " ").replace("\n", " ")
        parts.append(f"\n--- Вложение: {name} ---\n{text}\n--- Конец вложения ---")
    if not content.strip() and not attachments:
        raise cloud_settings.SettingsError("Введите сообщение или добавьте файл.")
    return "\n".join(parts).strip()

def local_skill(content):
    text = content.strip()
    command, _, arg = text.partition(" ")
    normalized = text.casefold().rstrip("?! .")
    if normalized in {"который час", "сколько времени", "сколько сейчас времени", "какое сейчас время", "покажи время", "текущее время", "what time is it"}:
        command = "/time"
    elif normalized in {"какие есть скиллы", "список скиллов", "покажи скиллы", "какие скиллы доступны"}:
        command = "/help"
    else:
        match = re.fullmatch(r"(?:посчитай|подсчитай) (?:слова|слова и символы|количество слов)(?: в тексте)?\s*:\s*([\s\S]+)", text, re.IGNORECASE)
        if match:
            command, arg = "/count", match.group(1)
    if command not in SKILLS:
        return None
    if command == "/help":
        return "### Локальные скиллы\n" + "\n".join(f"- `{k}` — {v}" for k,v in SKILLS.items())
    if command == "/time":
        return "Местное время: **" + datetime.now().astimezone().strftime("%d.%m.%Y %H:%M:%S %Z") + "**"
    return f"Слов: **{len(arg.split())}** · символов: **{len(arg)}**"

def credentials(connect):
    with cloud_settings.LOCK, closing(connect()) as db:
        state = cloud_settings.status(db)
        if not state["has_key"] or not state["model"] or state["model"] not in state["models"]:
            raise cloud_settings.SettingsError("Сохраните API-ключ и выберите общую модель в настройках.")
        encrypted = cloud_settings.read(db, "secret")
        return state["model"], cloud_settings.protect(base64.b64decode(encrypted), decrypt=True).decode()

def context(connect, current):
    # Bound history; always include the current message intact.
    budget = 24000
    result = []
    with closing(connect()) as db:
        rows = db.execute("SELECT role,content FROM messages WHERE status='complete' ORDER BY id DESC LIMIT 20").fetchall()
    for row in rows:
        if len(row["content"]) > budget:
            break
        result.append({"role": row["role"], "content": row["content"]})
        budget -= len(row["content"])
    result.reverse()
    # Avoid beginning with an orphaned assistant reply.
    while result and result[0]["role"] == "assistant":
        result.pop(0)
    return result + [{"role":"user","content":current}]

def stream(model, key, messages):
    req = Request(CHAT_URL, data=json.dumps({"model":model,"messages":messages,"stream":True,"max_tokens":2500}, ensure_ascii=False).encode(), headers={"Authorization":"Bearer "+key,"Content-Type":"application/json","Accept":"text/event-stream"}, method="POST")
    try:
        with build_opener(cloud_settings.NoRedirect()).open(req, timeout=90) as response:
            if "text/event-stream" not in response.headers.get("Content-Type",""):
                raise cloud_settings.SettingsError("Модель не вернула поток SSE.",502)
            complete = False
            for raw in response:
                if len(raw) > 2_000_000:
                    raise cloud_settings.SettingsError("Слишком большой фрагмент ответа.",502)
                line = raw.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                value = line[5:].strip()
                if value == "[DONE]":
                    complete = True
                    break
                event = json.loads(value)
                if event.get("error"):
                    raise cloud_settings.SettingsError("Cloud.ru прервал генерацию.",502)
                for choice in event.get("choices", [])[:1]:
                    delta = choice.get("delta") or {}
                    text = delta.get("content")
                    if isinstance(text,str) and text:
                        yield text
                    if choice.get("finish_reason"):
                        complete = True
            if not complete:
                raise cloud_settings.SettingsError("Поток Cloud.ru завершился преждевременно.",502)
    except HTTPError as exc:
        if exc.code in (401,403):
            raise cloud_settings.SettingsError("Cloud.ru отклонил API-ключ или доступ к модели.",403) from None
        if exc.code == 429:
            raise cloud_settings.SettingsError("Лимит Cloud.ru. Повторите вручную позже.",429) from None
        raise cloud_settings.SettingsError("Cloud.ru: HTTP "+str(exc.code),502) from None
    except (URLError, OSError, ValueError, TypeError, AttributeError):
        raise cloud_settings.SettingsError("Ошибка связи или формата ответа Cloud.ru.",502) from None

def resume_context(connect, user_id, partial):
    budget = 24000
    result = []
    with closing(connect()) as db:
        user = db.execute("SELECT content FROM messages WHERE id=? AND role='user'", (user_id,)).fetchone()
        if user is None:
            raise cloud_settings.SettingsError("Исходное сообщение не найдено.", 409)
        rows = db.execute("SELECT role,content FROM messages WHERE id<? AND status='complete' ORDER BY id DESC LIMIT 20", (user_id,)).fetchall()
    for row in rows:
        if len(row["content"]) > budget:
            break
        result.append({"role":row["role"],"content":row["content"]})
        budget -= len(row["content"])
    result.reverse()
    while result and result[0]["role"] == "assistant":
        result.pop(0)
    result.append({"role":"user","content":user["content"]})
    if partial:
        result.extend([{"role":"assistant","content":partial},
                       {"role":"user","content":"Продолжи предыдущий незавершённый ответ с места остановки. Не повторяй уже написанное."}])
    return result
