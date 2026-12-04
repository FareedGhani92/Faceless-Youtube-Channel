import json
import tempfile
import unittest
from datetime import datetime,date
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
from src import scheduled_batch as s

class ScheduleTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
  self.output=self.root/'output';self.output.mkdir()
  self.patches=[patch.object(s,'STATE',self.root/'state.json'),patch.object(s,'LOCK',self.root/'lock'),patch.object(s.config,'DATA_DIR',self.root),patch.object(s.config,'OUTPUT_DIR',self.output),patch("src.channel_stats.refresh"),patch.object(s,"_probe_priority"),patch.object(s,"PRIORITY",self.root/"prio.json"),patch.object(s,'local_now',return_value=datetime(2026,10,20,19,tzinfo=ZoneInfo('Asia/Karachi')))]
  for p in self.patches:p.start()
 def tearDown(self):
  for p in reversed(self.patches):p.stop()
  self.tmp.cleanup()
 def test_partial_failure_retries_only_missing(self):
  with patch.object(s.pipeline,'produce_one',side_effect=[{'ok':True,'youtube_id':'a'},{'ok':False,'error':'offline'},{'ok':True,'youtube_id':'c'}]) as make:
   s.run();self.assertEqual(make.call_count,3)
  with patch.object(s.pipeline,'produce_one',return_value={'ok':True,'youtube_id':'b'}) as make:
   s.run();self.assertEqual(make.call_count,1);self.assertEqual(make.call_args.kwargs['schedule_slot'],1)
  with patch.object(s.pipeline,'produce_one') as make:
   s.run();make.assert_not_called()
 def test_evening_is_immediate(self):
  with patch.object(s.pipeline,'produce_one',return_value={'ok':True,'youtube_id':'x'}) as make:
   s.run();self.assertTrue(all(c.kwargs['publish_at'] is None for c in make.call_args_list))
 def test_prepare_schedules_same_6pm_for_every_slot(self):
  with patch.object(s,'local_now',return_value=datetime(2026,10,20,17,5,tzinfo=ZoneInfo('Asia/Karachi'))),patch.object(s.pipeline,'produce_one',return_value={'ok':True,'youtube_id':'x'}) as make:
   s.run();self.assertEqual({c.kwargs['publish_at'] for c in make.call_args_list},{'2026-10-20T18:00:00+05:00'})
 def test_next_morning_recovers_partial_previous_day(self):
  s.save({'days':{'2026-10-19':[{'done':True,'youtube_id':'a'},{}, {'done':True,'youtube_id':'c'}]}})
  with patch.object(s,'local_now',return_value=datetime(2026,10,20,9,tzinfo=ZoneInfo('Asia/Karachi'))),patch.object(s.pipeline,'produce_one',return_value={'ok':True,'youtube_id':'b'}) as make:
   s.run();self.assertEqual(make.call_count,1);self.assertIsNone(make.call_args.kwargs['publish_at'])
 def test_legacy_marker_does_not_hide_partial_batch(self):
  (self.root/'last_batch.txt').write_text('20261020')
  (self.output/'old.json').write_text(json.dumps({'created':'20261020-180000','youtube_id':'old'}))
  with patch.object(s.pipeline,'produce_one',return_value={'ok':True,'youtube_id':'new'}) as make:
   s.run();self.assertEqual(make.call_count,2)
 def test_crash_recovery_reads_accepted_slot_from_sidecar(self):
  s.save({'days':{'2026-10-20':[{}, {}, {}]}})
  (self.output/'accepted.json').write_text(json.dumps({'schedule_day':'2026-10-20','schedule_slot':1,'youtube_id':'accepted'}))
  with patch.object(s.pipeline,'produce_one',return_value={'ok':True,'youtube_id':'new'}) as make:
   s.run();self.assertEqual([c.kwargs['schedule_slot'] for c in make.call_args_list],[0,2])
 def test_time_boundary(self):
  self.assertEqual(s.target_date(datetime(2026,10,20,9)),date(2026,10,19))
  self.assertEqual(s.target_date(datetime(2026,10,20,17)),date(2026,10,20))
