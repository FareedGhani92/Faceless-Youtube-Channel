"""Durable daily slots: prepare before 18:00, catch up and retry after wake."""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timedelta, time
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config, pipeline

STATE = config.DATA_DIR / 'scheduled_batches.json'
LOCK = config.DATA_DIR / 'scheduled_batch.lock'


def local_now():
    return datetime.now(ZoneInfo('Asia/Karachi'))


def target_date(now, release=time(18)):
    # Prepare up to one hour early so accepted uploads can go public on time.
    start = (datetime.combine(now.date(), release) - timedelta(hours=1)).time()
    return now.date() if now.time() >= start else now.date() - timedelta(days=1)


def batches():
    """Daily release batches from config (schedule.batches).

    The 'main' batch keeps the legacy state key so existing history and
    tests are unaffected. Each batch may pin its own niche list.
    """
    rows = config.get('schedule.batches') or []
    if not rows:
        rows = [{'name': 'main', 'time': '18:00',
                 'count': int(config.get('schedule.videos_per_day', 3))}]
    out = []
    for row in rows:
        hh, mm = str(row.get('time', '18:00')).split(':')
        out.append({'name': row.get('name', 'main'), 'release': time(int(hh), int(mm)),
                    'count': int(row.get('count', 3)), 'niches': row.get('niches') or None})
    return out


def save(state):
    temp = STATE.with_suffix('.tmp')
    temp.write_text(json.dumps(state, indent=2))
    temp.replace(STATE)


@contextmanager
def lock():
    import fcntl
    with LOCK.open('a') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def records(day, batch='main'):
    rows = []
    for path in sorted(config.OUTPUT_DIR.glob('*.json')):
        try:
            meta = json.loads(path.read_text())
        except (ValueError, OSError):
            continue
        if meta.get('schedule_batch', 'main') != batch:
            continue
        stamp = meta.get('schedule_day') or (str(meta.get('created', ''))[:8] if batch == 'main' else '')
        if stamp.replace('-', '') == day.replace('-', ''):
            rows.append((path, meta))
    return rows


def reconcile(day, slots, batch='main'):
    rows = records(day, batch)
    uploaded = [(p, m) for p, m in rows if m.get('youtube_id') and 'FAKE' not in str(m['youtube_id'])]
    # Explicit slot IDs take precedence; legacy uploads fill remaining slots.
    for path, meta in uploaded:
        index = meta.get('schedule_slot')
        if isinstance(index, int) and 0 <= index < len(slots):
            slots[index].update(done=True, youtube_id=meta['youtube_id'])
    used = {s.get('youtube_id') for s in slots}
    for path, meta in uploaded:
        if meta['youtube_id'] in used:
            continue
        free = next((s for s in slots if not s.get('done')), None)
        if free is not None:
            free.update(done=True, youtube_id=meta['youtube_id'])
            used.add(meta['youtube_id'])
    return rows


PRIORITY = config.DATA_DIR / 'priority_topics.json'
PRIORITY_MAX_ATTEMPTS = 2


def _priority_rows():
    try:
        return json.loads(PRIORITY.read_text())
    except (OSError, ValueError):
        return []


def _probe_priority():
    """Check queued topics have research hours before render time, so a bad
    pick shows up early (result stored on the row as 'probe')."""
    rows = _priority_rows()
    changed = False
    for row in rows:
        if 'probe' in row:
            continue
        try:
            from . import research
            got = research.research(row['title'], max_chars=2400)
            row['probe'] = {'found': got['found'], 'sources': got['sources'][:2],
                            'chars': len(got['facts'])}
        except Exception as exc:  # noqa: BLE001
            row['probe'] = {'found': False, 'error': str(exc)[:200]}
        changed = True
    if changed:
        PRIORITY.write_text(json.dumps(rows, indent=2))
    # One-off research checks for candidate titles (data/probe_titles.json).
    todo_path = config.DATA_DIR / 'probe_titles.json'
    try:
        todo = json.loads(todo_path.read_text())
    except (OSError, ValueError):
        todo = []
    if todo:
        from . import research
        out_path = config.DATA_DIR / 'probe_results.json'
        try:
            results = json.loads(out_path.read_text())
        except (OSError, ValueError):
            results = {}
        import time as _t
        for title in todo:
            _t.sleep(2)
            try:
                got = research.research(title, max_chars=2400)
                results[title] = {'found': got['found'], 'sources': got['sources'][:1],
                                  'facts_start': got['facts'][:160]}
            except Exception as exc:  # noqa: BLE001
                results[title] = {'found': False, 'error': str(exc)[:200]}
        out_path.write_text(json.dumps(results, indent=1, ensure_ascii=False))
        todo_path.write_text('[]')


def _priority(day, index, batch='main'):
    """Hand-picked topic for this day/slot, if one is queued and still viable.

    After PRIORITY_MAX_ATTEMPTS failures the slot falls back to the normal
    topic rotation so a bad pick can never block the 18:00 release.
    """
    for row in _priority_rows():
        if row.get('day') == day and row.get('slot') == index \
                and row.get('batch', 'main') == batch \
                and row.get('attempts', 0) < PRIORITY_MAX_ATTEMPTS:
            return row
    return None


def _priority_failed(pick):
    rows = _priority_rows()
    for row in rows:
        if row.get('day') == pick.get('day') and row.get('slot') == pick.get('slot') \
                and row.get('batch', 'main') == pick.get('batch', 'main'):
            row['attempts'] = row.get('attempts', 0) + 1
    PRIORITY.write_text(json.dumps(rows, indent=2))


def run():
    if not config.get('upload.enabled', False):
        print('[schedule] uploads disabled; no slots claimed.')
        return
    with lock() as acquired:
        if not acquired:
            print('[schedule] another batch is running.')
            return
        try:
            from . import channel_stats
            channel_stats.refresh()
        except Exception as exc:  # noqa: BLE001
            print(f'[stats] skipped: {exc}')
            (config.DATA_DIR / 'stats_snapshot_error.txt').write_text(repr(exc))
        try:
            _probe_priority()
        except Exception as exc:  # noqa: BLE001
            print(f'[priority] probe skipped: {exc}')
        state = json.loads(STATE.read_text()) if STATE.exists() else {'days': {}}
        for batch in batches():
            if batch['name'] == 'main':
                days = state.setdefault('days', {})
            else:
                days = state.setdefault('batches', {}).setdefault(batch['name'], {})
            _run_batch(state, days, batch)
        # Post queued first comments once scheduled Shorts go public at 18:00.
        try:
            from . import engagement
            engagement.process_pending()
        except Exception as exc:  # noqa: BLE001
            print(f'[engage] pending work skipped: {exc}')


def _run_batch(state, days, batch):
    now = local_now()
    due = target_date(now, batch['release'])
    name = batch['name']
    if days:
        start = datetime.strptime(max(days), '%Y-%m-%d').date()
    else:
        # Migrate the old marker without assuming a partial day succeeded.
        marker = config.DATA_DIR / 'last_batch.txt'
        try:
            start = min(datetime.strptime(marker.read_text().strip(), '%Y%m%d').date(), due)
        except (ValueError, OSError):
            start = due
    if not days and name != 'main':
        # A new batch starts with its next release, never a past one.
        today_release = datetime.combine(now.date(), batch['release'], now.tzinfo)
        start = now.date() if now < today_release else now.date() + timedelta(days=1)
    count = batch['count']
    while start <= due:
        day = start.isoformat()
        days.setdefault(day, [{} for _ in range(count)])
        start += timedelta(days=1)
    save(state)
    # Don't flood the channel (or blow the ~6 uploads/day API quota) after a
    # long outage: only the most recent missed day(s) are caught up; older
    # unfinished slots are marked skipped.
    keep_days = int(config.get('schedule.max_catchup_days', 1))
    oldest = (due - timedelta(days=keep_days)).isoformat()
    for day, slots in days.items():
        if day < oldest:
            for slot in slots:
                if not slot.get('done') and not slot.get('skipped'):
                    slot['skipped'] = True
    save(state)
    for day, slots in sorted(days.items()):
        if day > due.isoformat() or day < oldest:
            continue
        rows = reconcile(day, slots, name)
        save(state)
        for index, slot in enumerate(slots):
            if slot.get('done') or slot.get('skipped'):
                continue
            now = local_now()
            release = datetime.combine(datetime.strptime(day, '%Y-%m-%d').date(), batch['release'], now.tzinfo)
            publish_at = release.isoformat() if now < release else None
            # Reuse a finished render after an upload failure.
            pending = next(((p, m) for p, m in rows
                            if m.get('schedule_slot') == index
                            and not m.get('youtube_id') and p.with_suffix('.mp4').exists()), None)
            try:
                if pending:
                    from . import youtube_upload
                    path, meta = pending
                    video_id = youtube_upload.upload(path.with_suffix('.mp4'), meta,
                                                    Path(meta['thumbnail']) if meta.get('thumbnail') else None,
                                                    publish_at=publish_at)
                    meta.update(youtube_id=video_id, url=f'https://youtu.be/{video_id}',
                                uploaded_at=now.strftime('%Y%m%d-%H%M%S'), publish_at=publish_at)
                    path.write_text(json.dumps(meta, indent=2))
                    result = {'ok': True, **meta}
                else:
                    pick = _priority(day, index, name)
                    niche = pick and pick.get('niche')
                    if not niche and batch['niches']:
                        import random
                        niche = random.choice(batch['niches'])
                    result = pipeline.produce_one(do_upload=True, publish_at=publish_at,
                                                  schedule_day=day, schedule_slot=index,
                                                  schedule_batch=name,
                                                  title=pick and pick['title'],
                                                  niche=niche)
                    if pick and not result.get('ok'):
                        _priority_failed(pick)
                if result.get('ok') and result.get('youtube_id'):
                    slot.update(done=True, youtube_id=result['youtube_id'])
                    slot.pop('last_error', None)
                else:
                    slot['last_error'] = result.get('error', 'Upload did not complete')
            except Exception as exc:
                slot['last_error'] = str(exc)
            save(state)
        completed = sum(bool(s.get('done')) for s in slots)
        print(f'[schedule] {name} {day}: {completed}/{len(slots)} accepted by YouTube; missing slots retry next tick.')
        if completed == len(slots) and name == 'main':
            (config.DATA_DIR / 'last_batch.txt').write_text(day.replace('-', ''))
