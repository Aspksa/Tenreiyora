"""Local extractive context compression; original SQLite messages are not edited."""
import re
from contextlib import closing

RECENT_BUDGET = 12000
OLDER_BUDGET = 4000
MARKER = "[Сокращённый фрагмент истории]\n"
TERMS = re.compile(r"[\w-]{4,}", re.UNICODE)

def terms(text):
    return set(TERMS.findall(text.casefold())) 

def excerpt(text, limit, query):
    if len(text) <= limit:
        return text
    if limit <= len(MARKER)+16:
        return text[:limit]
    room = limit-len(MARKER)-5
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    # Keep exact excerpts, never invent a summary or facts.
    candidates = sorted(enumerate(lines), key=lambda x:(-len(terms(x[1]) & query), x[0]))
    selected = []
    remaining = room
    for index,line in candidates:
        if not (terms(line) & query) or remaining < 40:
            continue
        fragment = line[:min(remaining-1, 420)]
        selected.append((index,fragment))
        remaining -= len(fragment)+1
        if len(selected) >= 5:
            break
    if selected:
        body = "\n".join(line for _,line in sorted(selected))
        return (MARKER+body)[:limit]
    left = room*2//3
    return (MARKER+text[:left]+"\n…\n"+text[-(room-left):])[:limit]

def history(connect, current, before=None):
    query = terms(current)
    with closing(connect()) as db:
        if before is None:
            rows = db.execute("SELECT id,role,content FROM messages WHERE status='complete' ORDER BY id DESC LIMIT 64").fetchall()
        else:
            rows = db.execute("SELECT id,role,content FROM messages WHERE status='complete' AND id<? ORDER BY id DESC LIMIT 64",(before,)).fetchall()
    # Recent turns take precedence; short recent turns stay verbatim.
    recent = []
    budget = RECENT_BUDGET
    consumed = 0
    for row in rows[:8]:
        if budget < 200:
            break
        value = excerpt(row["content"],budget,query)
        recent.append((row["id"],{"role":row["role"],"content":value}))
        budget -= len(value)
        consumed += 1
    # Prefer older relevant messages, while keeping their original order.
    older = rows[consumed:]
    ranked = sorted(older,key=lambda r:(len(terms(r["content"]) & query),r["id"]),reverse=True)
    budget = OLDER_BUDGET
    extra = []
    for row in ranked[:12]:
        if budget < 100:
            break
        value = excerpt(row["content"],min(500,budget),query)
        extra.append((row["id"],{"role":row["role"],"content":value}))
        budget -= len(value)
    result = [message for _,message in sorted(extra+recent,key=lambda item:item[0])]
    while result and result[0]["role"] == "assistant":
        result.pop(0)
    return result
