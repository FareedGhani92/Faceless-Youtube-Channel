import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from src import engagement as e
from src import scheduled_batch as s
from src import research as r


class EngagementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); root = Path(self.tmp.name)
        self.token = root / 'token.json'
        self.p = [patch.object(e, 'PENDING', root / 'pending.json'),
                  patch.object(e, 'PLAYLISTS', root / 'pl.json'),
                  patch.object(e, 'CHANNEL', root / 'ch.json'),
                  patch.object(e.config, 'TOKEN_FILE', self.token)]
        for x in self.p: x.start()
        (root / 'ch.json').write_text(json.dumps({'id': 'UC123'}))

    def tearDown(self):
        for x in reversed(self.p): x.stop()
        self.tmp.cleanup()

    def test_without_scope_queues_but_does_not_call_api(self):
        self.token.write_text(json.dumps({'scopes': ['https://www.googleapis.com/auth/youtube.upload']}))
        with patch('src.youtube_upload.get_service') as svc:
            e.queue('vid1', {'niche': 'wildlife', 'engagement_question': 'Would you?'})
            svc.assert_not_called()
        self.assertEqual(len(json.loads(e.PENDING.read_text())), 1)

    def test_scheduled_video_gets_playlist_now_comment_after_release(self):
        self.token.write_text(json.dumps({'scopes': [e.FORCE_SSL]}))
        yt = MagicMock()
        yt.playlists().list().execute.return_value = {'items': []}
        yt.playlists().list_next.return_value = None
        yt.playlists().insert().execute.return_value = {'id': 'PL1'}
        with patch('src.youtube_upload.get_service', return_value=yt):
            e.queue('vid2', {'niche': 'wildlife', 'engagement_question': 'Would you?',
                             'publish_at': '2999-01-01T18:00:00+05:00'})
            yt.playlistItems().insert.assert_called()
            yt.commentThreads().insert.assert_not_called()
            items = json.loads(e.PENDING.read_text())
            items[0]['publish_at'] = '2000-01-01T18:00:00+05:00'
            e.PENDING.write_text(json.dumps(items))
            e.process_pending()
        body = yt.commentThreads().insert.call_args.kwargs['body']
        text = body['snippet']['topLevelComment']['snippet']['textOriginal']
        self.assertIn('Would you?', text); self.assertIn('sub_confirmation=1', text)
        self.assertEqual(json.loads(e.PENDING.read_text()), [])


class CatchUpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); root = Path(self.tmp.name)
        (root / 'output').mkdir()
        self.p = [patch.object(s, 'STATE', root / 'state.json'), patch.object(s, 'LOCK', root / 'lock'),
                  patch.object(s.config, 'DATA_DIR', root), patch.object(s.config, 'OUTPUT_DIR', root / 'output'),
                  patch.object(s, 'local_now', return_value=datetime(2026, 11, 17, 9, tzinfo=ZoneInfo('Asia/Karachi'))),
                  patch('src.engagement.process_pending'), patch('src.channel_stats.refresh'),patch.object(s, '_probe_priority'), patch.object(s, 'PRIORITY', root / 'prio.json')]
        for x in self.p: x.start()

    def tearDown(self):
        for x in reversed(self.p): x.stop()
        self.tmp.cleanup()

    def test_old_backlog_is_skipped_not_flooded(self):
        s.save({'days': {d: [{}, {}, {}] for d in ['2026-11-10', '2026-11-14', '2026-11-15', '2026-11-16']}})
        with patch.object(s.pipeline, 'produce_one', return_value={'ok': True, 'youtube_id': 'x'}) as make:
            s.run()
        self.assertEqual({c.kwargs['schedule_day'] for c in make.call_args_list}, {'2026-11-15', '2026-11-16'})
        state = json.loads(s.STATE.read_text())
        self.assertTrue(all(x.get('skipped') for x in state['days']['2026-11-10']))


class PriorityTests(CatchUpTests):
    def test_priority_title_used_then_falls_back(self):
        s.PRIORITY.write_text(json.dumps([{'day': '2026-11-16', 'slot': 0, 'title': 'GTA', 'niche': 'gaming'}]))
        with patch.object(s.pipeline, 'produce_one', return_value={'ok': False, 'error': 'x'}) as make:
            s.run(); s.run(); s.run()
        titles = [c.kwargs['title'] for c in make.call_args_list if c.kwargs['schedule_day'] == '2026-11-16' and c.kwargs['schedule_slot'] == 0]
        self.assertEqual(titles, ['GTA', 'GTA', None])


class ResearchMatchTests(unittest.TestCase):
    def test_plural_matches_singular_page(self):
        with patch.object(r, '_wiki_search', return_value=['Honey badger', 'Badger']):
            self.assertEqual(r._best_page('Honey Badgers Fear Almost Nothing', 'Honey'), 'Honey badger')

    def test_generic_hijack_still_rejected(self):
        with patch.object(r, '_wiki_search', return_value=['Death']), \
             patch.object(r, '_wiki_extract', return_value=('Death is the end of life. ' * 20, 'u')):
            self.assertIsNone(r._verified_fallback('The Death of Ultimate Spider-Man', 'Death', 2400))

    def test_single_subject_page_accepted_by_content(self):
        body = 'Malaysia Airlines Flight 370 (MH370) disappeared in 2014. ' * 5
        with patch.object(r, '_wiki_search', return_value=['Malaysia Airlines Flight 370']), \
             patch.object(r, '_wiki_extract', return_value=(body, 'u')):
            self.assertIsNotNone(r._verified_fallback('Flight MH370', 'Flight', 2400))


if __name__ == '__main__':
    unittest.main()
