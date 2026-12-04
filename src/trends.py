"""Trend radar + YouTube-search keywords for the Shorts pipeline.

Two jobs:
  1. trend_title(niche, used)  - turn what people are searching for RIGHT NOW
     (Google Trends Pakistan + US, Wikipedia most-read) into one evergreen,
     verifiable fact title that fits a channel niche.
  2. seo_tags(title, tags)     - add real YouTube search-box suggestions as tags.

Every source is keyless. Nothing here may block a run: any failure returns
None / the original tags and the normal topic pool is used instead.

Adapted from YAAS - YouTube Agentic AI Studio (MIT License,
https://github.com/raunakpatil/youtube-agentic-ai-studio): apis/trends.py and
apis/seo.py.
"""
from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import requests

from . import config

_UA = {"User-Agent": "faceless-youtube/0.2 (educational Shorts; trend radar)"}
_HT = {"ht": "https://trends.google.com/trending/rss"}
_WIKI_SKIP = ("Main_Page", "Special:", "Wikipedia:", "Portal:", "File:",
              "Deaths_in_", "List_of_", "XXX", "Pornhub")
CACHE_PATH = config.DATA_DIR / "trends_latest.json"
PICKS_PATH = config.DATA_DIR / "trend_picks.json"
CACHE_SECONDS = 3 * 3600

NICHE_DESC = {
    "football": "football (soccer) history: legendary players, clubs, World Cups, "
                "famous matches and records",
    "sports_facts": "sports history and records: cricket, athletics, Olympics, "
                    "boxing, tennis",
    "wildlife": "wildlife and nature: remarkable animal behaviour, predators, "
                "survival adaptations, record-holding species",
    "spiderman": "Spider-Man lore: characters, villains, Spider-Verse variants, "
                 "comic storylines, films and creators",
    "space_science": "space and astronomy: missions, planets, telescopes, "
                     "black holes and cosmic phenomena",
    "strange_history": "strange-but-true documented historical events",
    "unsolved_mysteries": "well-documented unsolved mysteries",
    "history_stories": "world history: empires, explorers, wars, discoveries",
    "ai_tech_stories": "technology and AI company stories and breakthroughs",
    "business_cases": "business and startup case studies",
}


# --------------------------------------------------------------------------
# HTTP helpers
# --------------------------------------------------------------------------
def _get(url: str, params: dict | None = None, timeout: float = 12) -> requests.Response:
    r = requests.get(url, params=params, timeout=timeout, headers=_UA)
    r.raise_for_status()
    return r


# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------
def google_trends(geo: str = "PK", limit: int = 20) -> list[dict]:
    """Google Trends daily search spikes for a country (RSS, keyless)."""
    r = _get("https://trends.google.com/trending/rss", params={"geo": geo})
    root = ET.fromstring(r.content)
    out = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        if not title:
            continue
        news = item.find("ht:news_item", _HT)
        headline = (news.findtext("ht:news_item_title", namespaces=_HT)
                    if news is not None else "") or ""
        out.append({"title": title, "detail": headline.strip(),
                    "source": f"Google Trends {geo}"})
    return out[:limit]


def wikipedia_most_read(limit: int = 25) -> list[dict]:
    """Yesterday's most-read English Wikipedia articles (keyless)."""
    day = datetime.now(timezone.utc) - timedelta(days=1)
    d = _get(f"https://en.wikipedia.org/api/rest_v1/feed/featured/{day:%Y/%m/%d}").json()
    out = []
    for a in d.get("mostread", {}).get("articles", []):
        raw = a.get("title", "")
        if raw.startswith(_WIKI_SKIP):
            continue
        out.append({"title": a.get("normalizedtitle") or raw.replace("_", " "),
                    "detail": a.get("description", ""),
                    "source": "Wikipedia most-read"})
    return out[:limit]


def youtube_suggestions(query: str, lang: str = "en") -> list[str]:
    """What people actually type into the YouTube search box."""
    if not query.strip():
        return []
    r = _get("https://suggestqueries.google.com/complete/search",
             params={"client": "firefox", "ds": "yt", "q": query, "hl": lang},
             timeout=8)
    data = json.loads(r.content.decode("utf-8", errors="replace"))
    return [s for s in data[1] if isinstance(s, str)]


def trending_items(force: bool = False) -> list[dict]:
    """All sources merged, cached on disk for 3 hours (one fetch per batch).

    The cache file (data/trends_latest.json) doubles as a readable report of
    what was trending when the batch was made.
    """
    if not force and CACHE_PATH.exists():
        try:
            cached = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
            if time.time() - cached.get("fetched_at", 0) < CACHE_SECONDS:
                return cached.get("items", [])
        except Exception:  # noqa: BLE001
            pass

    items: list[dict] = []
    errors: dict[str, str] = {}
    for geo in config.get("trends.geos", ["PK", "US"]):
        try:
            items += google_trends(geo)
        except Exception as e:  # noqa: BLE001
            errors[f"google_{geo}"] = str(e)[:200]
    try:
        items += wikipedia_most_read()
    except Exception as e:  # noqa: BLE001
        errors["wikipedia"] = str(e)[:200]

    seen, uniq = set(), []
    for it in items:
        k = it["title"].strip().lower()
        if k and k not in seen:
            seen.add(k)
            uniq.append(it)

    try:
        CACHE_PATH.write_text(json.dumps({
            "fetched_at": int(time.time()),
            "fetched": datetime.now().isoformat(timespec="seconds"),
            "errors": errors, "items": uniq,
        }, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return uniq


# --------------------------------------------------------------------------
# 1) Trend-aware topic
# --------------------------------------------------------------------------
def _log_pick(entry: dict) -> None:
    try:
        picks = json.loads(PICKS_PATH.read_text(encoding="utf-8")) if PICKS_PATH.exists() else []
    except Exception:  # noqa: BLE001
        picks = []
    picks.append(entry)
    PICKS_PATH.write_text(json.dumps(picks[-300:], indent=2, ensure_ascii=False),
                          encoding="utf-8")


# Generic one-word trends ("car", "watch", "weather") are not subjects; a
# Short built on them drifts into random news (seen live: "car" -> a fox rescue).
_GENERIC = {"car", "cars", "watch", "weather", "news", "live", "today", "score",
            "result", "results", "time", "game", "match", "video", "movie", "song",
            "bond", "gold", "price", "rate", "lottery", "nc lottery", "school",
            "holiday", "wa", "map", "app", "update"}


def _specific(item: dict) -> bool:
    t = item["title"].strip().lower()
    if t in _GENERIC or len(t) < 4:
        return False
    if " " not in t and not item["title"][:1].isupper() and len(t) < 6:
        return False
    return True


def _prompt(niche: str, items: list[dict], used: set[str]) -> list[dict]:
    lines = "\n".join(
        f"- {it['title']}" + (f" ({it['detail'][:90]})" if it.get("detail") else "")
        for it in items[:60])
    recent = "\n".join(f"- {t}" for t in list(used)[-40:])
    desc = NICHE_DESC.get(niche, niche.replace("_", " "))
    user = (
        f"Our YouTube Shorts channel makes 30-second FACT videos about {desc}.\n\n"
        f"These subjects are trending in searches right now:\n{lines}\n\n"
        "Pick ONE trending subject that genuinely belongs to that niche and write "
        "one Short title that ties into it with an EVERGREEN, VERIFIABLE fact or "
        "story (history, records, origins, how/why it works). The trend is the "
        "hook; the content must still be true if watched next year.\n\n"
        "RULES:\n"
        "- The trend must be a specific named person, team, place, species, "
        "event, film or object, never a generic word.\n"
        "- Name the real, specific subject in the title. Under 70 characters.\n"
        "- Facts must be documented on Wikipedia. No rumours or predictions.\n"
        "- Never cover live/current results, today's news, transfers, injuries, "
        "or anyone's recent death.\n"
        "- Skip politics, elections, religion, crime, disasters, tragedies, "
        "adult content, gambling and private people.\n"
        "- If no trending subject truly fits the niche, return null. A forced "
        "fit is worse than none.\n\n"
        f"Do not repeat these recent titles:\n{recent}\n\n"
        'Return STRICT JSON: {"trend": "<trending subject or null>", '
        '"title": "<title or null>"}'
    )
    return [
        {"role": "system", "content": "You are a careful, factual YouTube Shorts "
                                      "producer. You only use real, checkable subjects."},
        {"role": "user", "content": user},
    ]


def trend_title(niche: str, used: set[str]) -> str | None:
    """Return a trend-linked title for this niche, or None to use the pool."""
    if niche not in NICHE_DESC:
        return None
    items = [it for it in trending_items() if _specific(it)]
    if not items:
        return None
    from .script_writer import _chat, _extract_json

    raw = _chat(_prompt(niche, items, used))
    data = _extract_json(raw)
    title = str(data.get("title") or "").strip().strip('"')
    trend = str(data.get("trend") or "").strip()
    if not title or title.lower() in ("null", "none") or not trend or trend.lower() == "null":
        return None
    if len(title) > 90 or title.lower() in used:
        return None
    titles = {it["title"].lower() for it in items}
    if trend.lower() not in titles:
        return None  # model invented or reworded a "trend" that isn't in the list
    if not set(re.findall(r"[a-z0-9]+", trend.lower())) & set(re.findall(r"[a-z0-9]+", title.lower())):
        return None  # title doesn't actually mention the trending subject
    _log_pick({"at": datetime.now().isoformat(timespec="seconds"),
               "niche": niche, "trend": trend, "title": title})
    return title


# --------------------------------------------------------------------------
# 2) YouTube-search tags
# --------------------------------------------------------------------------
_STOP = {"the", "a", "an", "of", "to", "and", "why", "how", "for", "in", "on",
         "is", "was", "what", "who", "his", "her", "its", "that", "this", "with",
         "from", "by", "at", "as", "vs", "became", "made", "real", "story", "facts"}


def _core(title: str, n: int = 3) -> str:
    words = [w for w in re.findall(r"[A-Za-z0-9']+", title) if w.lower() not in _STOP]
    return " ".join(words[:n])


def seo_tags(title: str, tags: list[str], max_new: int = 6,
             char_budget: int = 450) -> list[str]:
    """Add real YouTube autocomplete phrases for the subject to the tag list."""
    core = _core(title)
    if not core:
        return list(tags)
    core_words = {w.lower() for w in core.split()}
    suggestions: list[str] = []
    for q in (core, _core(title, 2)):
        try:
            suggestions += youtube_suggestions(q)
        except Exception:  # noqa: BLE001
            break
    out = list(tags)
    have = {t.lower() for t in out}
    added = 0
    for s in suggestions:
        s = s.strip()
        if added >= max_new or not s or s.lower() in have or len(s) > 60:
            continue
        if not core_words & set(s.lower().split()):
            continue
        if len(", ".join(out + [s])) > char_budget:
            break
        out.append(s)
        have.add(s.lower())
        added += 1
    return out
