"""Topic selection with de-duplication and automatic pool expansion.

Picks an unused topic from the configured niche(s), records it as used so it
never repeats, and — when a niche runs low — asks the LLM to invent fresh
titles so the channel never runs out of ideas.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timezone

from . import config
from .script_writer import brainstorm_titles

POOL_PATH = config.DATA_DIR / "topic_pool.json"
USED_PATH = config.DATA_DIR / "topics_used.json"


def _load(path, default):
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default


def _save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def _used_titles() -> set[str]:
    used = _load(USED_PATH, [])
    return {u["title"].strip().lower() for u in used}


def mark_used(title: str, niche: str) -> None:
    used = _load(USED_PATH, [])
    used.append({
        "title": title,
        "niche": niche,
        "at": datetime.now(timezone.utc).isoformat(),
    })
    _save(USED_PATH, used)


BANNED_PATH = config.DATA_DIR / "banned_topics.txt"


def banned_words() -> list[str]:
    """Words/phrases from data/banned_topics.txt (one per line, # = comment).
    Idea from YAAS banned_topics.txt."""
    if not BANNED_PATH.exists():
        return []
    return [ln.strip().lower() for ln in BANNED_PATH.read_text(encoding="utf-8").splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]


def is_banned(title: str) -> bool:
    t = title.lower()
    return any(b in t for b in banned_words())


def _available(niche: str, pool: dict, used: set[str]) -> list[str]:
    return [t for t in pool.get(niche, [])
            if t.strip().lower() not in used and not is_banned(t)]


def next_topic(force_niche: str | None = None) -> tuple[str, str]:
    """Return (title, niche) for the next video, expanding the pool if needed.

    force_niche pins the draw to one niche (used by daily.py campaign slots);
    otherwise a niche is chosen at random from channel.niches.
    """
    if force_niche:
        niche = force_niche
    else:
        niches = config.get("channel.niches", ["ai_tech_stories"])
        if not niches:
            niches = ["ai_tech_stories"]
        niche = random.choice(niches)

    pool = _load(POOL_PATH, {})
    used = _used_titles()

    # Trend radar: for a share of videos, tie the topic to something people
    # are searching for right now (Google Trends PK/US, Wikipedia most-read).
    if config.get("trends.enabled", False) and random.random() < float(
            config.get("trends.share", 0.34)):
        try:
            from . import trends
            hot = trends.trend_title(niche, used)
            if hot and not is_banned(hot):
                print(f"[topics] trend pick for {niche}: {hot!r}")
                return hot, niche
        except Exception as e:  # noqa: BLE001 - trends must never block a run
            print(f"[topics] trend pick skipped: {e}")

    available = _available(niche, pool, used)

    # Running low? Ask the LLM for more titles in this niche.
    if len(available) < 3:
        try:
            fresh = brainstorm_titles(niche, existing=pool.get(niche, []), n=10)
            existing_lower = {t.strip().lower() for t in pool.get(niche, [])}
            new_titles = [t for t in fresh if t.strip().lower() not in existing_lower]
            if new_titles:
                pool.setdefault(niche, []).extend(new_titles)
                _save(POOL_PATH, pool)
                available = _available(niche, pool, used)
        except Exception as e:  # noqa: BLE001 - never let brainstorming block a run
            print(f"[topics] pool expansion skipped: {e}")

    if not available:
        # Last resort: reuse the least-recently-used title so a run never fails.
        all_titles = pool.get(niche, [])
        if not all_titles:
            raise RuntimeError(f"No topics configured for niche '{niche}'.")
        available = all_titles

    title = random.choice(available)
    return title, niche
