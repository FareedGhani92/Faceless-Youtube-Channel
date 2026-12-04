"""GET /api/title_lab?subject=...&title=... — live Title Lab (Vercel Python function).

1. Pulls what people actually type into the YouTube search box for the subject.
2. Scores the draft title with the same rules the FACT-FACTORY pipeline uses
   before every upload (src/seo.py): length, subject, curiosity, no shouting,
   plus a bonus for words real searchers use.
3. If a GROQ_API_KEY environment variable is set on Vercel, an LLM writes six
   alternatives that are scored the same way; off-subject ones are rejected.

Standard library only. Adapted in part from YAAS (MIT, raunakpatil).
"""
import json
import os
import re
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler

UA = {"User-Agent": "fact-factory-showcase/1.0 (portfolio demo)"}
CURIOSITY = ("why", "how", "what", "secret", "never", "truth", "impossible",
             "hidden", "actually", "really", "if", "nobody", "strange", "only",
             "first", "?")
STOP = {"the", "a", "an", "of", "to", "and", "why", "how", "for", "in", "on",
        "is", "was", "what", "who", "his", "her", "its", "that", "this", "with",
        "from", "by", "at", "as", "vs", "became", "made", "real", "story",
        "facts", "fact", "did", "does", "do", "are", "were", "be", "than", "into"}


def words(text: str) -> list:
    return [w.lower() for w in re.findall(r"[A-Za-z0-9']+", text or "")]


def core(text: str) -> set:
    return {w for w in words(text) if w not in STOP and len(w) > 2}


def suggestions(subject: str) -> list:
    base = " ".join([w for w in words(subject) if w not in STOP][:3])
    if not base:
        return []
    out, seen = [], set()
    for q in (base, f"why {base}", f"how {base}"):
        url = ("https://suggestqueries.google.com/complete/search?"
               + urllib.parse.urlencode({"client": "firefox", "ds": "yt", "q": q, "hl": "en"}))
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=6) as r:
                data = json.loads(r.read().decode("utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            break
        for s in data[1]:
            if isinstance(s, str) and s.lower() not in seen:
                seen.add(s.lower())
                out.append(s)
    return out[:15]


def score(title: str, subject: str, searches: list) -> dict:
    """0-100 title score with a readable breakdown."""
    t = (title or "").lower()
    kw = core(subject)
    letters = [c for c in title or "" if c.isalpha()]
    caps = sum(c.isupper() for c in letters) / max(1, len(letters))
    search_words = set().union(*(core(q) for q in searches)) if searches else set()
    extra = sorted((core(title) & search_words) - kw)
    checks = [
        {"label": "25-70 characters", "points": 30, "ok": 25 <= len(title or "") <= 70,
         "tip": f"{len(title or '')} characters; long titles are cut off in the Shorts feed."},
        {"label": "Names the subject", "points": 35,
         "ok": not kw or sum(1 for w in kw if w in t) >= max(1, len(kw) // 2),
         "tip": "Put the real subject in the title."},
        {"label": "Curiosity hook", "points": 15,
         "ok": any(w in t for w in CURIOSITY) or any(c.isdigit() for c in title or ""),
         "tip": "Add a why/how, a number or a curiosity word."},
        {"label": "Not shouting", "points": 5, "ok": caps < 0.6,
         "tip": "Mostly-caps titles read as spam."},
        {"label": "Uses words people search", "points": 15, "ok": bool(extra),
         "tip": "Borrow a word from the YouTube search suggestions."},
    ]
    total = sum(c["points"] for c in checks[:4] if c["ok"]) + min(15, 5 * len(extra))
    return {"title": title, "score": min(total, 100), "checks": checks, "search_words": extra}


def ai_alternatives(subject: str, title: str, searches: list) -> list:
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        return []
    prompt = (
        "You package YouTube Shorts for a fact channel.\n"
        f"Subject: {subject}\nCurrent title: {title}\n"
        f"What people search on YouTube: {json.dumps(searches)}\n\n"
        "Write 6 alternative titles mixing a question, a bold true claim, a number, "
        "a curiosity gap and a search-optimised one. Name the subject, under 70 "
        "characters, no ALL CAPS, no emojis, nothing untrue.\n"
        'Return ONLY JSON: {"titles": ["..."]}'
    )
    body = json.dumps({
        "model": os.environ.get("GROQ_MODEL", "openai/gpt-oss-20b"),
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.8, "max_tokens": 900,
        "response_format": {"type": "json_object"},
    }).encode()
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/chat/completions", data=body,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", **UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            text = json.loads(r.read())["choices"][0]["message"]["content"]
        titles = json.loads(text[text.find("{"): text.rfind("}") + 1]).get("titles", [])
    except Exception:  # noqa: BLE001
        return []
    keep = core(subject) | core(title)
    out = []
    for t in titles[:8]:
        t = str(t).strip().strip('"')
        if t and len(t) <= 90 and core(t) & keep:
            out.append(score(t, subject, searches))
    return sorted(out, key=lambda s: -s["score"])


def run(subject: str, title: str) -> dict:
    subject, title = subject.strip()[:120], (title.strip() or subject.strip())[:120]
    searches = suggestions(subject)
    return {"subject": subject, "searches": searches,
            "draft": score(title, subject, searches),
            "alternatives": ai_alternatives(subject, title, searches),
            "ai_enabled": bool(os.environ.get("GROQ_API_KEY", "").strip())}


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        subject = (q.get("subject") or [""])[0]
        title = (q.get("title") or [""])[0]
        if not subject.strip():
            status, payload = 400, {"error": "Add a subject, e.g. ?subject=Greenland shark"}
        else:
            status, payload = 200, run(subject, title)
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "s-maxage=3600")
        self.end_headers()
        self.wfile.write(body)
