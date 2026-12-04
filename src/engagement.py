"""Viewer-interaction features applied around each upload.

* A subscribe link (``?sub_confirmation=1``) in every description.
* A first comment from the channel that asks the Short's discussion question,
  so the comment section opens with something to answer. (The API cannot pin
  comments; pin the best ones by hand in YouTube Studio.)
* Each Short is added to a per-niche series playlist, which lets viewers binge
  the series and shows the playlist link under the Short.

Comments and playlist edits need the ``youtube.force-ssl`` OAuth scope. Tokens
created before this feature only have upload/readonly, so these steps are
skipped with a clear log line until ``python authorize.py`` is run again.
Nothing here can fail an upload: every error is logged and queued for retry.

Scheduled Shorts stay private until 18:00 PKT, and YouTube refuses comments on
private videos, so the work is queued in ``data/pending_engagement.json`` and
retried by the scheduler (every five minutes) until it succeeds.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

from . import config

FORCE_SSL = "https://www.googleapis.com/auth/youtube.force-ssl"
PENDING = config.DATA_DIR / "pending_engagement.json"
PLAYLISTS = config.DATA_DIR / "playlists.json"
CHANNEL = config.DATA_DIR / "channel.json"
MAX_ATTEMPTS = 40          # ~3 hours of 5-minute ticks after release

DEFAULT_SERIES = {
    "ai_tech_stories": "AI & Tech Stories in 30 Seconds",
    "business_cases": "Business Stories in 30 Seconds",
    "history_stories": "History in 30 Seconds",
    "wildlife": "Wild Animal Facts",
    "strange_history": "Strange but True History",
    "unsolved_mysteries": "Unsolved Mysteries in 30 Seconds",
    "space_science": "Space Facts in 30 Seconds",
    "football": "Football History in 30 Seconds",
    "sports_facts": "Sports Legends in 30 Seconds",
    "gaming": "Gaming History in 30 Seconds",
    "gta6": "GTA 6 in 30 Seconds",
}


def _enabled(key: str) -> bool:
    return bool(config.get(f"engagement.{key}", True))


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def has_write_scope() -> bool:
    data = _read(config.TOKEN_FILE, {})
    scopes = data.get("scopes") or []
    if isinstance(scopes, str):
        scopes = scopes.split()
    return FORCE_SSL in scopes


# ---------------------------------------------------------------------------
# Subscribe link (works with the existing readonly token)
# ---------------------------------------------------------------------------
def channel_id(youtube=None) -> str | None:
    cached = _read(CHANNEL, {}).get("id")
    if cached:
        return cached
    try:
        if youtube is None:
            from .youtube_upload import get_service
            youtube = get_service()
        items = youtube.channels().list(part="id", mine=True).execute().get("items", [])
        if items:
            _write(CHANNEL, {"id": items[0]["id"]})
            return items[0]["id"]
    except Exception as e:  # noqa: BLE001
        print(f"[engage] could not read channel id: {e}")
    return None


def subscribe_url(youtube=None) -> str | None:
    if not _enabled("subscribe_link"):
        return None
    cid = channel_id(youtube)
    return f"https://www.youtube.com/channel/{cid}?sub_confirmation=1" if cid else None


def series_name(niche: str) -> str | None:
    custom = config.get(f"series.{niche}.name")
    return custom or DEFAULT_SERIES.get(niche)


# ---------------------------------------------------------------------------
# Comment + playlist (need force-ssl)
# ---------------------------------------------------------------------------
def _comment_text(meta: dict, sub: str | None) -> str:
    q = (meta.get("engagement_question") or "").strip()
    lines = [f"💬 {q}" if q else "💬 What surprised you most here?"]
    lines.append("Answer below. I read every comment and the best ideas become the next Short.")
    if sub:
        lines.append(f"🔔 New Shorts every day at 11 AM and 6 PM PKT: {sub}")
    return "\n\n".join(lines)


def _post_comment(youtube, video_id: str, text: str) -> str:
    resp = youtube.commentThreads().insert(part="snippet", body={
        "snippet": {"videoId": video_id,
                    "topLevelComment": {"snippet": {"textOriginal": text}}}
    }).execute()
    return resp["id"]


def _playlist_id(youtube, niche: str) -> str | None:
    name = series_name(niche)
    if not name:
        return None
    cache = _read(PLAYLISTS, {})
    configured = config.get(f"series.{niche}.playlist_id")
    if configured:
        return configured
    if cache.get(niche):
        return cache[niche]
    # Reuse an existing playlist with the same title before creating one.
    req = youtube.playlists().list(part="snippet", mine=True, maxResults=50)
    while req is not None:
        resp = req.execute()
        for item in resp.get("items", []):
            if item["snippet"]["title"].strip().lower() == name.lower():
                cache[niche] = item["id"]
                _write(PLAYLISTS, cache)
                return item["id"]
        req = youtube.playlists().list_next(req, resp)
    created = youtube.playlists().insert(part="snippet,status", body={
        "snippet": {"title": name,
                    "description": f"Every {name} Short in order. New Shorts daily."},
        "status": {"privacyStatus": "public"},
    }).execute()
    cache[niche] = created["id"]
    _write(PLAYLISTS, cache)
    print(f"[engage] created playlist {name!r}")
    return created["id"]


def _add_to_playlist(youtube, playlist_id: str, video_id: str) -> None:
    youtube.playlistItems().insert(part="snippet", body={
        "snippet": {"playlistId": playlist_id,
                    "resourceId": {"kind": "youtube#video", "videoId": video_id}}
    }).execute()


# ---------------------------------------------------------------------------
# Queue
# ---------------------------------------------------------------------------
def queue(video_id: str, meta: dict) -> None:
    """Record post-upload work, then try it immediately."""
    if not (_enabled("first_comment") or _enabled("playlists")):
        return
    items = _read(PENDING, [])
    if not any(i["video_id"] == video_id for i in items):
        items.append({
            "video_id": video_id,
            "niche": meta.get("niche"),
            "engagement_question": meta.get("engagement_question"),
            "publish_at": meta.get("publish_at"),
            "comment_done": not _enabled("first_comment"),
            "playlist_done": not _enabled("playlists"),
            "attempts": 0,
        })
        _write(PENDING, items)
    process_pending()


def _released(item: dict) -> bool:
    at = item.get("publish_at")
    if not at:
        return True
    try:
        return datetime.fromisoformat(at) <= datetime.now(timezone.utc)
    except ValueError:
        return True


def process_pending() -> None:
    items = _read(PENDING, [])
    if not items:
        return
    if not has_write_scope():
        print("[engage] comments/playlists skipped: token lacks youtube.force-ssl. "
              "Run `python authorize.py` once to enable them.")
        return
    try:
        from .youtube_upload import get_service
        youtube = get_service()
    except Exception as e:  # noqa: BLE001
        print(f"[engage] YouTube unavailable, will retry: {e}")
        return
    sub = subscribe_url(youtube)
    keep = []
    for item in items:
        vid = item["video_id"]
        try:
            if not item.get("playlist_done"):
                pid = _playlist_id(youtube, item.get("niche") or "")
                if pid:
                    _add_to_playlist(youtube, pid, vid)
                    print(f"[engage] {vid} added to series playlist")
                item["playlist_done"] = True
            if not item.get("comment_done") and _released(item):
                _post_comment(youtube, vid, _comment_text(item, sub))
                print(f"[engage] {vid} first comment posted")
                item["comment_done"] = True
        except Exception as e:  # noqa: BLE001
            item["attempts"] = item.get("attempts", 0) + 1
            item["last_error"] = str(e)[:300]
            print(f"[engage] {vid} will retry ({item['attempts']}/{MAX_ATTEMPTS}): {e}")
        if not (item.get("comment_done") and item.get("playlist_done")) \
                and item.get("attempts", 0) < MAX_ATTEMPTS:
            keep.append(item)
    _write(PENDING, keep)
