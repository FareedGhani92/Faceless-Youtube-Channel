"""Periodic stats snapshot written by the scheduler (data/stats_snapshot.json).

Lets results be reviewed without running stats.py by hand. Costs ~1 API unit
per 50 videos, refreshed at most every six hours.
"""
from __future__ import annotations

import json
import time

from . import config

SNAPSHOT = config.DATA_DIR / "stats_snapshot.json"
MAX_AGE_S = 6 * 3600


def refresh(force: bool = False) -> None:
    try:
        if not force and SNAPSHOT.exists() and time.time() - SNAPSHOT.stat().st_mtime < MAX_AGE_S:
            return
        local = {}
        for jf in config.OUTPUT_DIR.glob("*.json"):
            try:
                meta = json.loads(jf.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            yid = meta.get("youtube_id")
            if yid and "FAKE" not in str(yid):
                local[yid] = meta
        if not local:
            return
        from .youtube_upload import get_service
        yt = get_service()
        ids = list(local)
        rows = []
        for i in range(0, len(ids), 50):
            resp = yt.videos().list(part="statistics,snippet,contentDetails",
                                    id=",".join(ids[i:i + 50])).execute()
            for item in resp.get("items", []):
                s = item.get("statistics", {})
                m = local.get(item["id"], {})
                rows.append({
                    "id": item["id"],
                    "title": item["snippet"]["title"],
                    "published": item["snippet"]["publishedAt"],
                    "niche": m.get("niche"),
                    "hook": m.get("hook"),
                    "duration_s": m.get("duration_s"),
                    "views": int(s.get("viewCount", 0)),
                    "likes": int(s.get("likeCount", 0)),
                    "comments": int(s.get("commentCount", 0)),
                })
        tmp = SNAPSHOT.with_suffix(".tmp")
        tmp.write_text(json.dumps({"taken": time.strftime("%Y-%m-%d %H:%M:%S"),
                                   "videos": rows}, indent=1, ensure_ascii=False),
                       encoding="utf-8")
        tmp.replace(SNAPSHOT)
        print(f"[stats] snapshot saved ({len(rows)} videos)")
    except Exception as e:  # noqa: BLE001 - stats must never block publishing
        import traceback
        print(f"[stats] snapshot skipped: {e}")
        try:
            (config.DATA_DIR / "stats_snapshot_error.txt").write_text(
                time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc(), encoding="utf-8")
        except OSError:
            pass
