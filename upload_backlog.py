#!/usr/bin/env python3
"""Upload previously-rendered videos whose upload never succeeded.

Videos accumulate in output/ when an upload fails (dead token, network drop).
The MP4 is kept on disk in that case, so nothing needs re-rendering — only the
upload has to be retried.

YouTube allows ~6 uploads/day (videos.insert = 1600 units of a 10,000/day
quota), so this drains the backlog a few per day rather than all at once.
Run standalone, or let daily.py call it after each batch.

  python upload_backlog.py            # use remaining quota after today's batch
  python upload_backlog.py --max 2    # upload at most 2
  python upload_backlog.py --dry-run  # list what would be uploaded
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path

from src import config

ROOT = Path(__file__).resolve().parent

UPLOAD_COST = 1600          # units per videos.insert
DAILY_QUOTA = 10_000        # default YouTube Data API quota
SAFETY_MARGIN = 400         # leave room for thumbnail sets (50 each) etc.


def _pending() -> list[tuple[Path, dict]]:
    """(json_path, meta) for rendered videos that still need uploading."""
    out = []
    for jf in sorted(config.OUTPUT_DIR.glob("*.json")):
        try:
            meta = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - skip unreadable records
            continue
        yid = meta.get("youtube_id")
        if yid and "FAKE" not in str(yid):
            continue                      # already uploaded
        mp4 = jf.with_suffix(".mp4")
        if not mp4.exists():
            continue                      # nothing to upload
        out.append((jf, meta))
    return out


def _uploaded_today() -> int:
    """Count uploads that HAPPENED today, regardless of when the video was made.

    Must key off upload time, not the filename/created date: backlog videos are
    rendered days earlier, so counting by created date undercounts the day's
    real quota spend and lets the drain blow past the limit.
    """
    today = datetime.now().strftime("%Y%m%d")
    n = 0
    for jf in config.OUTPUT_DIR.glob("*.json"):
        try:
            meta = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        yid = meta.get("youtube_id")
        if not (yid and "FAKE" not in str(yid)):
            continue
        # uploaded_at is authoritative; fall back to created for older records
        stamp = str(meta.get("uploaded_at") or meta.get("created", ""))[:8]
        if stamp == today:
            n += 1
    return n


def _remaining_slots() -> int:
    """How many more uploads today's quota can absorb."""
    spent = _uploaded_today() * UPLOAD_COST
    left = DAILY_QUOTA - spent - SAFETY_MARGIN
    return max(0, left // UPLOAD_COST)


def main_auto(max_uploads: int | None = None) -> int:
    """Drain the backlog using leftover quota. Called by daily.py after a batch.

    Returns the number uploaded. Never raises — a backlog problem must not
    fail the day's fresh batch.
    """
    try:
        pending = _pending()
        slots = _remaining_slots()
        if max_uploads is not None:
            slots = min(slots, max_uploads)
        if not pending:
            print("[backlog] nothing pending.")
            return 0
        if slots <= 0:
            print(f"[backlog] {len(pending)} pending; daily quota used up, "
                  f"resuming tomorrow.")
            return 0
        return _do_uploads(pending[:slots], len(pending))
    except Exception as e:  # noqa: BLE001
        print(f"[backlog] drain error: {e}")
        return 0


def _do_uploads(batch, total_pending: int) -> int:
    from src import youtube_upload

    ok = 0
    for jf, meta in batch:
        mp4 = jf.with_suffix(".mp4")
        thumb = jf.with_suffix(".jpg")
        title = meta.get("title", jf.stem)
        try:
            print(f"[backlog] uploading: {title[:50]}")
            vid = youtube_upload.upload(mp4, meta, thumb if thumb.exists() else None)
            meta["youtube_id"] = vid
            meta["url"] = f"https://youtu.be/{vid}"
            meta["uploaded_at"] = datetime.now().strftime("%Y%m%d-%H%M%S")
            if config.get("upload.delete_local_after_upload", False):
                mp4.unlink(missing_ok=True)
                meta["video"] = None
                meta["local_deleted"] = True
            jf.write_text(json.dumps(meta, indent=2, ensure_ascii=False),
                          encoding="utf-8")
            ok += 1
        except Exception as e:  # noqa: BLE001 - one bad video must not stop the drain
            print(f"[backlog] FAILED {title[:40]}: {str(e)[:90]}")
    print(f"[backlog] uploaded {ok}/{len(batch)}; {total_pending - ok} still pending.")
    return ok


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--max", type=int, default=None,
                    help="cap uploads this run (default: whatever quota allows)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    pending = _pending()
    slots = _remaining_slots()
    if args.max is not None:
        slots = min(slots, args.max)

    print(f"[backlog] {len(pending)} pending | uploaded today: {_uploaded_today()} "
          f"| quota allows {slots} more now")

    if args.dry_run:
        for jf, meta in pending[:slots]:
            print(f"  would upload: {meta.get('title', jf.stem)[:50]}")
        return
    if not pending:
        print("[backlog] nothing pending — all caught up.")
        return
    if slots <= 0:
        print("[backlog] daily quota exhausted; will resume tomorrow.")
        return

    _do_uploads(pending[:slots], len(pending))


if __name__ == "__main__":
    main()
