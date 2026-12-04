"""Daily batch — produce (and upload) the day's videos in one run.

This is what the scheduler calls. It reads schedule.videos_per_day from
config.yaml and makes that many videos one-by-one, rotating styles. A failure on
one video does not stop the others.

Scheduler behaviour (--scheduled):
  - Prepares the daily videos from 17:00 Pakistan time for publication at 18:00.
  - After a missed release, publishes when the laptop is awake and online.
  - Persists each upload slot and retries failures without repeating accepted uploads.

Usage:
    python daily.py                # make schedule.videos_per_day videos now
    python daily.py --count 1      # override the count
    python daily.py --scheduled    # scheduler mode (guarded + opens a report)
"""
import argparse
import random
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from src import config, pipeline, topics

ROOT = Path(__file__).resolve().parent
MARKER = ROOT / "data" / "last_batch.txt"


def _today() -> str:
    return datetime.now().strftime("%Y%m%d")


def _already_done_today() -> bool:
    try:
        return MARKER.read_text(encoding="utf-8").strip() == _today()
    except Exception:
        return False


def _claim_today() -> None:
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    MARKER.write_text(_today(), encoding="utf-8")


def _campaign_niches(count: int) -> list[str]:
    """Niches forced into today's batch by an active schedule.campaign.

    Returns e.g. ['football'] when the campaign is running, [] once it has
    expired (today > until) or is disabled — so reversion is automatic.
    """
    c = config.get("schedule.campaign")
    if not isinstance(c, dict) or not (c.get("niche") or c.get("niches")):
        return []
    # YAML `until: null` -> None; str(None) would be the truthy "None", so
    # normalise to "" first or an open-ended campaign silently disables itself.
    _raw = c.get("until")
    until = str(_raw).strip() if _raw else ""
    if until:  # omit `until` (or set it null) for an open-ended campaign
        try:
            if datetime.now().date() > datetime.strptime(until, "%Y-%m-%d").date():
                return []  # window has passed — campaign over, no cleanup needed
        except ValueError:
            return []      # malformed date -> inactive, never force by accident
    # `niches: [a, b, c]` assigns one distinct niche per slot (a fixed line-up,
    # e.g. wildlife + history + space every day). `niche` + `slots_per_day`
    # repeats a single niche instead. The list form wins when both are present.
    listed = c.get("niches")
    if isinstance(listed, list) and listed:
        out = [str(n) for n in listed if n]
        while len(out) < count:          # fewer niches than slots -> cycle them
            out.append(out[len(out) % len(listed)])
        return out[:count]
    slots = max(0, int(c.get("slots_per_day", 1)))
    return ([c["niche"]] * slots)[:count]


def _missed_a_day() -> bool:
    """True if a whole scheduled day was skipped (Mac off/asleep at 18:00).

    marker == today      -> already done
    marker == yesterday  -> normal; wait for today's 18:00
    marker <  yesterday  -> at least one full day was lost, so don't wait for
                            18:00 — publish as soon as the machine is back.
    """
    try:
        last = MARKER.read_text(encoding="utf-8").strip()
        if not last:
            return False
        last_d = datetime.strptime(last, "%Y%m%d").date()
    except Exception:
        return False  # no//bad marker -> fall through to the normal time gate
    return last_d < (datetime.now().date() - timedelta(days=1))


def _before_scheduled_time() -> bool:
    """True if 'now' is earlier than today's scheduled start time (e.g. 18:00)."""
    times = config.get("schedule.times", ["18:00"]) or ["18:00"]
    try:
        hh, mm = map(int, str(times[0]).split(":"))
    except Exception:
        hh, mm = 18, 0
    now = datetime.now()
    return now < now.replace(hour=hh, minute=mm, second=0, microsecond=0)


def _open_report() -> None:
    try:
        subprocess.run([sys.executable, "check_batch.py", "--open"], cwd=str(ROOT))
    except Exception as e:  # noqa: BLE001
        print(f"[daily] report step failed: {e}")


def main():
    ap = argparse.ArgumentParser(description="Produce the daily batch of videos.")
    ap.add_argument("--count", type=int, default=None,
                    help="How many videos (default: schedule.videos_per_day).")
    ap.add_argument("--no-upload", action="store_true",
                    help="Render only, never upload (overrides config).")
    ap.add_argument("--scheduled", action="store_true",
                    help="Scheduler mode: skip if already run today or before the "
                         "scheduled time; opens a report afterwards.")
    args = ap.parse_args()

    if args.scheduled:
        if args.no_upload:
            raise SystemExit("Use daily.py --no-upload without --scheduled for local previews.")
        from src.scheduled_batch import run
        run()
        return

    count = args.count or int(config.get("schedule.videos_per_day", 3))
    do_upload = False if args.no_upload else None
    active_styles = config.get("content_styles.active", ["footage"]) or ["footage"]

    # Build the batch's style order: shuffle so every batch includes each active
    # style, but the order (and the extra slot when count > #styles) varies day to
    # day — over time this gives an even mix instead of always the same split.
    pool = active_styles[:]
    random.shuffle(pool)
    batch_styles = [pool[i % len(pool)] for i in range(count)]

    # Campaign slots (e.g. football) are forced to the front of the batch; the
    # rest fall through to the normal random-niche draw. Empty once expired.
    forced = _campaign_niches(count)
    if forced:
        print(f"[daily] fixed line-up today: {', '.join(forced)}")

    # Staggered upload release times to avoid self-cannibalization in the YouTube Shorts feed.
    # Spacing out releases (e.g. every 4 hours) allows each Short its own seed test window.
    stagger = config.get("schedule.stagger_uploads", True)
    interval_hours = float(config.get("schedule.stagger_interval_hours", 4.0))
    publish_slots = []
    if stagger and do_upload is not False and config.get("upload.enabled", False):
        from datetime import timezone
        now_utc = datetime.now(timezone.utc)
        # First video goes public IMMEDIATELY; subsequent videos are scheduled
        publish_slots.append(None)
        for i in range(1, count):
            slot_dt = now_utc + timedelta(hours=i * interval_hours)
            publish_slots.append(slot_dt.strftime("%Y-%m-%dT%H:%M:%SZ"))
        print(f"[daily] release slots (UTC): {publish_slots}")
    else:
        publish_slots = [None] * count

    print(f"=== DAILY BATCH: {count} video(s) | styles: {batch_styles} ===")
    results = []
    for i in range(count):
        style = batch_styles[i]
        slot_publish_at = publish_slots[i]
        if i < len(forced):
            # Pin this slot's niche and pre-pick its title (produce_one ignores a
            # niche arg when title is None, so we resolve the topic here).
            title, niche = topics.next_topic(force_niche=forced[i])
            print(f"\n--- video {i + 1}/{count} (style: {style}, niche: {niche}) ---")
            results.append(pipeline.produce_one(title=title, niche=niche,
                                                do_upload=do_upload, style=style,
                                                publish_at=slot_publish_at))
        else:
            print(f"\n--- video {i + 1}/{count} (style: {style}) ---")
            results.append(pipeline.produce_one(do_upload=do_upload, style=style,
                                                publish_at=slot_publish_at))

    ok = sum(1 for r in results if r["ok"])
    print(f"\n=== BATCH COMPLETE: {ok}/{count} succeeded ===")
    for r in results:
        if r["ok"]:
            print(f"  OK   {r['title']}  {r.get('url', '(local)')}")
        else:
            print(f"  FAIL {r.get('title')}: {r.get('error')}")

    # Drain any previously-failed uploads with whatever quota is left today.
    # This is what stops a dead token or a network blip from permanently
    # losing a video: it gets retried every day until it lands.
    if ok > 0 and not args.no_upload and config.get("upload.enabled", False):
        try:
            import upload_backlog
            upload_backlog.main_auto()
        except Exception as e:  # noqa: BLE001 - never let the drain break the batch
            print(f"[daily] backlog drain skipped: {e}")

    if ok == 0:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
