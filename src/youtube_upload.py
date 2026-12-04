"""Upload finished videos to YouTube via the Data API v3.

Requires a one-time OAuth authorization (run `python authorize.py`) which
creates credentials/token.json. After that this runs fully unattended, using
the refresh token to stay logged in.

Quota note: each upload costs ~1600 units of the default 10,000/day quota, so
3 uploads/day is comfortably within the free allowance.
"""
from __future__ import annotations

from pathlib import Path

from . import config

# upload-only — the safest scope (can add videos, cannot read or delete anything).
# Scopes requested at AUTHORIZE time. readonly is what lets stats.py read view
# counts; upload alone gets 403 on any read.
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    # Audience geography / demographics live in the separate YouTube ANALYTICS
    # API — youtube.readonly alone returns view counts but no viewer data.
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    # Lets the channel post the first comment on each Short and add it to a
    # series playlist (see src/engagement.py). Older tokens without it keep
    # uploading normally; those extras are simply skipped.
    "https://www.googleapis.com/auth/youtube.force-ssl",
]


def get_service():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    if not config.TOKEN_FILE.exists():
        raise RuntimeError(
            "Not authorized yet. Run `python authorize.py` once to sign in "
            "(needs credentials/client_secret.json from Google Cloud)."
        )
    # Load with the scopes the TOKEN ACTUALLY HAS, not the scopes we would like.
    # Passing a wider list than the token was granted makes the refresh fail with
    # `invalid_scope`, which silently breaks uploads until the user re-consents.
    # A token granted only `youtube.upload` keeps working; running authorize.py
    # again upgrades it to include readonly.
    creds = Credentials.from_authorized_user_file(str(config.TOKEN_FILE))
    if not creds.valid:
        if creds.expired and creds.refresh_token:
            creds.refresh(Request())
            config.TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
        else:
            raise RuntimeError("Stored token invalid; re-run `python authorize.py`.")
    return build("youtube", "v3", credentials=creds)


_RETRYABLE_HTTP = {500, 502, 503, 504, 429}


def _upload_with_retry(request, max_attempts: int = 6):
    """Drive a resumable upload to completion, retrying transient failures.

    next_chunk() resumes from the last byte the server acknowledged, so a
    timeout or dropped connection is recovered by simply calling it again
    (with backoff) rather than re-uploading. Non-transient errors propagate.
    """
    import time
    from googleapiclient.errors import HttpError

    response = None
    attempt = 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                print(f"[upload] {int(status.progress() * 100)}%")
        except HttpError as e:
            code = getattr(getattr(e, "resp", None), "status", None)
            if code in _RETRYABLE_HTTP and attempt < max_attempts:
                attempt += 1
                wait = min(2 ** attempt, 60)
                print(f"[upload] transient HTTP {code} — retry {attempt}/{max_attempts} in {wait}s")
                time.sleep(wait)
                continue
            raise
        except (TimeoutError, ConnectionError, OSError) as e:
            if attempt < max_attempts:
                attempt += 1
                wait = min(2 ** attempt, 60)
                print(f"[upload] transient {type(e).__name__} — retry {attempt}/{max_attempts} in {wait}s")
                time.sleep(wait)
                continue
            raise
    return response


def upload(video_path: Path, meta: dict, thumbnail: Path | None = None,
           publish_at: str | None = None) -> str:
    """Upload a video and (optionally) set its thumbnail. Supports scheduled release via publish_at."""
    from googleapiclient.http import MediaFileUpload

    youtube = get_service()

    tags = list(meta.get("tags", [])) + list(config.get("upload.tags_extra", []))
    # YouTube rejects the whole upload if tags exceed 500 characters.
    kept, seen = [], set()
    for t in tags:
        t = str(t).strip()
        if not t or t.lower() in seen or len(", ".join(kept + [t])) > 490:
            continue
        kept.append(t)
        seen.add(t.lower())
    tags = kept
    status = {
        "privacyStatus": config.get("upload.privacy", "private"),
        "selfDeclaredMadeForKids": bool(config.get("upload.made_for_kids", False)),
    }
    if publish_at:
        # YouTube Data API v3 requires privacyStatus to be 'private' when publishAt is set.
        # YouTube will automatically transition the video to public at publishAt.
        status["privacyStatus"] = "private"
        status["publishAt"] = publish_at

    body = {
        "snippet": {
            "title": meta["title"][:100],
            "description": meta.get("description", "")[:4900],
            "tags": tags[:30],
            "categoryId": str(config.get("upload.category_id", "28")),
        },
        "status": status,
    }

    # 10 MB chunks (not -1) so a resumable upload can RESUME after a dropped
    # connection instead of restarting the whole file — critical for unattended
    # runs on flaky networks (a whole-file upload that times out is lost).
    media = MediaFileUpload(str(video_path), chunksize=10 * 1024 * 1024,
                            resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = _upload_with_retry(request)
    video_id = response["id"]
    sched_msg = f" [scheduled for {publish_at}]" if publish_at else ""
    print(f"[upload] done -> https://youtu.be/{video_id}{sched_msg}")

    if thumbnail and Path(thumbnail).exists():
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(str(thumbnail)),
            ).execute()
            print("[upload] thumbnail set")
        except Exception as e:  # noqa: BLE001
            print(f"[upload] thumbnail failed (channel may need verification): {e}")

    # Viewer interaction (first comment + series playlist). Never fails the upload.
    try:
        from . import engagement
        engagement.queue(video_id, {**meta, "publish_at": publish_at})
    except Exception as e:  # noqa: BLE001
        print(f"[engage] skipped: {e}")

    return video_id
