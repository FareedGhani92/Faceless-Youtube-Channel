#!/usr/bin/env python3
"""Rank uploaded videos by views, and summarise which niches perform best.

Needs the youtube.readonly scope — if you see a 403 / "insufficient
authentication scopes", re-run `python authorize.py` once to re-consent.

  python stats.py             # top 15 + per-niche averages
  python stats.py --top 30
"""
from __future__ import annotations

import argparse
import json
from collections import defaultdict

from src import config


def _local_records() -> dict[str, dict]:
    """youtube_id -> local metadata (niche, title, created)."""
    out = {}
    for jf in config.OUTPUT_DIR.glob("*.json"):
        try:
            meta = json.loads(jf.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        yid = meta.get("youtube_id")
        if yid and "FAKE" not in str(yid):
            out[yid] = meta
    return out


def fetch_stats(video_ids: list[str]) -> dict[str, dict]:
    """id -> {'views':int,'likes':int,'comments':int} via the YouTube API."""
    from src.youtube_upload import get_service

    yt = get_service()
    stats: dict[str, dict] = {}
    for i in range(0, len(video_ids), 50):          # API caps at 50 ids/call
        chunk = video_ids[i:i + 50]
        resp = yt.videos().list(part="statistics,snippet",
                                id=",".join(chunk)).execute()
        for item in resp.get("items", []):
            s = item.get("statistics", {})
            stats[item["id"]] = {
                "views": int(s.get("viewCount", 0)),
                "likes": int(s.get("likeCount", 0)),
                "comments": int(s.get("commentCount", 0)),
                "title": item["snippet"]["title"],
                "published": item["snippet"]["publishedAt"][:10],
            }
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args()

    local = _local_records()
    if not local:
        print("No uploaded videos recorded locally.")
        return

    try:
        stats = fetch_stats(list(local))
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "insufficient" in msg.lower() or "403" in msg:
            print("Read access denied — the stored token predates the "
                  "youtube.readonly scope.\nRun:  python authorize.py")
            return
        raise

    rows = []
    for yid, s in stats.items():
        meta = local.get(yid, {})
        rows.append((s["views"], s["likes"], yid, s["title"],
                     meta.get("niche", "?"), s["published"]))
    rows.sort(reverse=True)

    print(f"\n=== TOP {min(args.top, len(rows))} BY VIEWS "
          f"({len(rows)} videos) ===")
    print(f"{'views':>7} {'likes':>6}  {'niche':18} title")
    for v, lk, yid, title, niche, pub in rows[:args.top]:
        print(f"{v:>7} {lk:>6}  {niche:18} {title[:44]}")

    by_niche: dict[str, list[int]] = defaultdict(list)
    for v, _lk, _i, _t, niche, _p in rows:
        by_niche[niche].append(v)

    print("\n=== BY NICHE (what actually works) ===")
    print(f"{'niche':20} {'n':>3} {'total':>8} {'avg':>7} {'best':>7}")
    for niche, vals in sorted(by_niche.items(),
                              key=lambda kv: -sum(kv[1]) / len(kv[1])):
        print(f"{niche:20} {len(vals):>3} {sum(vals):>8} "
              f"{sum(vals)//len(vals):>7} {max(vals):>7}")

    total = sum(v for v, *_ in rows)
    print(f"\nTOTAL VIEWS: {total:,}   |   median: "
          f"{sorted(v for v, *_ in rows)[len(rows)//2]:,}")


if __name__ == "__main__":
    main()
