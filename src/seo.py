"""Title Lab + SEO score for each Short.

title_lab(script)  - the LLM writes 6 alternative titles using what people
                     actually type into YouTube search, each is scored, and the
                     best one replaces the script title if it beats it.
score(...)         - transparent 100-point check of title / description / tags,
                     logged with every upload so weak packaging is visible.

Adapted from YAAS - YouTube Agentic AI Studio (MIT License,
https://github.com/raunakpatil/youtube-agentic-ai-studio): apis/seo.py and the
Title Lab in studio/review.py. Changes: Shorts-only rules, search-match bonus,
subject-drift guard, runs unattended.
"""
from __future__ import annotations

import json
import re

from . import config

_CURIOSITY = ("why", "how", "what", "secret", "never", "truth", "impossible",
              "hidden", "actually", "really", "if", "nobody", "strange", "only",
              "first", "?")
_STOP = {"the", "a", "an", "of", "to", "and", "why", "how", "for", "in", "on",
         "is", "was", "what", "who", "his", "her", "its", "that", "this", "with",
         "from", "by", "at", "as", "vs", "became", "made", "real", "story",
         "facts", "fact", "did", "does", "do", "are", "were", "be", "than", "into"}


def _words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Za-z0-9']+", text or "")]


def _core(text: str) -> set[str]:
    return {w for w in _words(text) if w not in _STOP and len(w) > 2}


# --------------------------------------------------------------------------
# Score
# --------------------------------------------------------------------------
def score(title: str, description: str, tags: list, keyword: str = "") -> dict:
    """100-point Shorts packaging score. Every failed check carries a tip."""
    title, description = title or "", description or ""
    tags = [t for t in (tags or []) if str(t).strip()]
    kw = _core(keyword)
    tl, dl = title.lower(), description.lower()

    def has_kw(text: str) -> bool:
        if not kw:
            return True
        return sum(1 for w in kw if w in text) >= max(1, len(kw) // 2)

    letters = [c for c in title if c.isalpha()]
    caps = sum(c.isupper() for c in letters) / max(1, len(letters))
    tag_chars = sum(len(t) for t in tags) + max(0, len(tags) - 1)
    hashtags = re.findall(r"#\w+", description)
    checks = [
        ("Title 25-70 chars", 15, 25 <= len(title) <= 70,
         f"{len(title)} chars; long titles get cut off in the Shorts feed."),
        ("Subject in title", 20, has_kw(tl), f"Name '{keyword}' in the title."),
        ("Curiosity hook", 10, any(w in tl for w in _CURIOSITY) or any(c.isdigit() for c in title),
         "Add a why/how, a number or a curiosity word."),
        ("Not shouting", 5, caps < 0.6, "Mostly-caps titles read as spam."),
        ("Subject early in description", 15, has_kw(dl[:200]),
         "Mention the subject in the first two lines."),
        ("Description 150+ chars", 5, len(description) >= 150,
         f"{len(description)} chars."),
        ("8-20 tags", 10, 8 <= len(tags) <= 20, f"{len(tags)} tags."),
        ("Tags under 500 chars", 5, tag_chars <= 500, f"{tag_chars}/500 chars."),
        ("1-15 hashtags incl. #Shorts", 10,
         1 <= len(hashtags) <= 15 and "#shorts" in dl,
         "Use a few hashtags including #Shorts (over 15 and all are ignored)."),
        ("Call to action", 5, any(w in dl for w in ("subscribe", "comment", "follow")),
         "Ask viewers to comment or subscribe."),
    ]
    total = sum(w for _, w, ok, _ in checks if ok)
    return {"score": total,
            "grade": "A" if total >= 85 else "B" if total >= 70 else "C" if total >= 50 else "D",
            "failed": [f"{label}: {tip}" for label, _, ok, tip in checks if not ok]}


def title_points(title: str, keyword: str, searches: list[str]) -> int:
    """Title-only score (0-100) plus a bonus for matching real search phrases."""
    s = score(title, "", [], keyword)
    pts = 0
    t = (title or "").lower()
    kw = _core(keyword)
    if 25 <= len(title) <= 70:
        pts += 30
    if not kw or sum(1 for w in kw if w in t) >= max(1, len(kw) // 2):
        pts += 35
    if any(w in t for w in _CURIOSITY) or any(c.isdigit() for c in title):
        pts += 15
    if not any("shouting" in f.lower() for f in s["failed"]):
        pts += 5
    # Search match: words people actually type next to this subject.
    search_words = set().union(*(_core(q) for q in searches)) if searches else set()
    extra = (_core(title) & search_words) - kw
    pts += min(15, 5 * len(extra))
    return min(pts, 100)


# --------------------------------------------------------------------------
# Title Lab
# --------------------------------------------------------------------------
def _searches(subject: str) -> list[str]:
    from . import trends
    core = " ".join(w for w in _words(subject) if w not in _STOP)
    core = " ".join(core.split()[:3])
    out: list[str] = []
    for q in (core, f"why {core}", f"how {core}"):
        try:
            out += trends.youtube_suggestions(q)
        except Exception:  # noqa: BLE001
            break
    seen, uniq = set(), []
    for s in out:
        if s.lower() not in seen:
            seen.add(s.lower())
            uniq.append(s)
    return uniq[:15]


def title_lab(script: dict, subject: str) -> dict:
    """Return {"title", "score", "previous", "previous_score", "candidates"}.
    Never raises: on any failure the current title is kept."""
    current = script.get("title", "")
    searches = _searches(subject)
    cur_pts = title_points(current, subject, searches)
    result = {"title": current, "score": cur_pts, "previous": current,
              "previous_score": cur_pts, "searches": searches, "candidates": []}
    try:
        from .script_writer import _chat, _extract_json
        user = (
            "You package YouTube Shorts for a fact channel.\n"
            f"Subject: {subject}\nCurrent title: {current}\n"
            f"Narration (the only facts you may use):\n{script.get('narration', '')}\n\n"
            f"What people actually search on YouTube: {json.dumps(searches)}\n\n"
            "Write 6 alternative titles. Mix styles: question, bold true claim, "
            "number, curiosity gap, search-optimised. Rules: name the subject; "
            "every claim must be supported by the narration; under 70 characters; "
            "no ALL CAPS (one emphasised word is fine); no emojis; no clickbait lies.\n"
            'Return ONLY JSON: {"titles": ["...", "..."]}'
        )
        raw = _chat([{"role": "system", "content": "You write accurate, irresistible "
                                                   "YouTube Shorts titles."},
                     {"role": "user", "content": user}])
        titles = _extract_json(raw).get("titles", [])
    except Exception as e:  # noqa: BLE001
        print(f"[seo] title lab skipped: {e}")
        return result

    subject_words = _core(subject) | _core(current)
    for t in titles[:8]:
        t = str(t.get("title", "") if isinstance(t, dict) else t).strip().strip('"')
        if not t or len(t) > 90:
            continue
        if not _core(t) & subject_words:
            continue                      # drifted off the real subject
        pts = title_points(t, subject, searches)
        result["candidates"].append({"title": t, "score": pts})
    result["candidates"].sort(key=lambda c: -c["score"])
    if result["candidates"] and result["candidates"][0]["score"] > cur_pts:
        best = result["candidates"][0]
        result["title"], result["score"] = best["title"], best["score"]
    return result
