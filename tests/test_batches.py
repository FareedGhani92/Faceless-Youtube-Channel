import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from src import scheduled_batch as s

PKT = ZoneInfo('Asia/Karachi')
BATCHES = [{'name': 'gta6', 'time': '11:00', 'count': 3, 'niches': ['gta6']},
           {'name': 'main', 'time': '18:00', 'count': 3}]


class TwoBatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); root = Path(self.tmp.name)
        self.out = root / 'output'; self.out.mkdir()
        real_get = s.config.get
        self.p = [patch.object(s, 'STATE', root / 'state.json'), patch.object(s, 'LOCK', root / 'lock'),
                  patch.object(s, 'PRIORITY', root / 'prio.json'),
                  patch.object(s.config, 'DATA_DIR', root), patch.object(s.config, 'OUTPUT_DIR', self.out),
                  patch('src.channel_stats.refresh'), patch('src.engagement.process_pending'),
                  patch.object(s, '_probe_priority'),
                  patch.object(s.config, 'get', side_effect=lambda k, d=None: BATCHES if k == 'schedule.batches' else real_get(k, d))]
        for x in self.p: x.start()
        s.save({'days': {'2026-11-19': [{'done': True, 'youtube_id': x} for x in 'abc']}})

    def tearDown(self):
        for x in reversed(self.p): x.stop()
        self.tmp.cleanup()

    def at(self, h, m=0, d=20):
        return patch.object(s, 'local_now', return_value=datetime(2026, 11, d, h, m, tzinfo=PKT))

    def test_new_batch_does_not_backfill_past_release(self):
        with self.at(22, 55, d=19), patch.object(s.pipeline, 'produce_one') as make:
            s.run()
        make.assert_not_called()

    def test_gta_batch_prepares_at_ten_for_eleven(self):
        with self.at(22, 55, d=19), patch.object(s.pipeline, 'produce_one'):
            s.run()
        with self.at(10, 5), patch.object(s.pipeline, 'produce_one', return_value={'ok': True, 'youtube_id': 'g'}) as make:
            s.run()
        self.assertEqual(make.call_count, 3)
        for c in make.call_args_list:
            self.assertEqual(c.kwargs['schedule_batch'], 'gta6')
            self.assertEqual(c.kwargs['niche'], 'gta6')
            self.assertEqual(c.kwargs['publish_at'], '2026-11-20T11:00:00+05:00')
        state = json.loads(s.STATE.read_text())
        self.assertNotIn('2026-11-20', state['days'])          # 6 PM batch not due yet
        self.assertEqual(len(state['batches']['gta6']['2026-11-20']), 3)

    def test_evening_runs_main_only_and_ignores_gta_sidecars(self):
        s.save({'days': {'2026-11-19': [{'done': True}] * 3},
                'batches': {'gta6': {'2026-11-20': [{'done': True, 'youtube_id': 'g'}] * 3}}})
        (self.out / 'g.json').write_text(json.dumps({'schedule_day': '2026-11-20', 'schedule_slot': 0,
                                                    'schedule_batch': 'gta6', 'youtube_id': 'g'}))
        with self.at(17, 5), patch.object(s.pipeline, 'produce_one', return_value={'ok': True, 'youtube_id': 'm'}) as make:
            s.run()
        self.assertEqual([c.kwargs['schedule_batch'] for c in make.call_args_list], ['main'] * 3)
        self.assertEqual({c.kwargs['publish_at'] for c in make.call_args_list}, {'2026-11-20T18:00:00+05:00'})


if __name__ == '__main__':
    unittest.main()
