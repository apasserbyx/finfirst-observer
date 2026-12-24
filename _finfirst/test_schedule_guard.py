import unittest
from datetime import datetime
from schedule_guard import decide, PRIMARY, BACKUP

class ScanSlots(unittest.TestCase):
    def pick(self, now, when=None, status='ok', n=1, event='schedule', cron=PRIMARY):
        scan = {} if when is None else {'attempted_at': when,'status':status,'succeeded':n}
        take, slot, reason = decide(datetime.fromisoformat(now), event, cron, {'scan':scan})
        self.assertTrue(reason)
        return take, slot

    def test_beijing_boundaries(self):
        for now, expected in [('2026-12-23T06:59:59+08:00','2026-12-22T18'),('2026-12-23T07:00:00+08:00','2026-12-23T07'),('2026-12-23T11:59:59+08:00','2026-12-23T07'),('2026-12-23T12:00:00+08:00','2026-12-23T12'),('2026-12-23T17:59:59+08:00','2026-12-23T12'),('2026-12-23T18:00:00+08:00','2026-12-23T18'),('2026-12-24T00:02:00+08:00','2026-12-23T18')]:
            for cron in (PRIMARY,BACKUP):
                with self.subTest(now=now, cron=cron):
                    self.assertEqual(self.pick(now,cron=cron),(True,expected+':00:00+08:00'))

    def test_both_events_skip_after_good_commit(self):
        for cron in (PRIMARY,BACKUP):
            for status in ('ok','partial'):
                self.assertFalse(self.pick('2026-12-23T10:37:00+00:00','2026-12-23T18:00:00+08:00',status,1,cron=cron)[0])

    def test_failures_are_retryable(self):
        for stamp,status,n in [(None,'ok',1),('invalid','ok',1),('2026-12-23T17:59:59+08:00','ok',1),('2026-12-23T18:38:00+08:00','ok',1),('2026-12-23T18:03:00','ok',1),('2026-12-23T18:03:00+08:00','failed',1),('2026-12-23T18:02:00+08:00','partial',0)]:
            with self.subTest(stamp=stamp,status=status,n=n):
                self.assertTrue(self.pick('2026-12-23T18:37:00+08:00',stamp,status,n,cron=BACKUP)[0])

    def test_development_or_manual_runs_remain_explicit(self):
        for event in ('push','workflow_dispatch'):
            self.assertTrue(self.pick('2026-12-23T18:37:00+08:00','2026-12-23T18:12:00+08:00',event=event,cron='')[0])

class ExternalWatchdog(unittest.TestCase):
    def setUp(self):
        from schedule_guard import decide_clock
        self.guard=decide_clock
        self.now=datetime.fromisoformat('2026-12-24T10:00:00+08:00')
        self.request={'schema_version':1,'slot_beijing':'2026-12-24T07:00:00+08:00',
                      'requested_at':'2026-12-24T09:30:00+08:00','source':'dot_watchdog'}
    def test_missing_current_runs_once(self):
        self.assertTrue(self.guard(self.now,{},self.request)[0])
        self.assertFalse(self.guard(self.now,{'scan':{'attempted_at':'2026-12-24T09:15:00+08:00','status':'ok','succeeded':1}},self.request)[0])
    def test_old_future_invalid_or_disabled_requests_skip(self):
        for variant in [{'slot_beijing':'2026-12-23T18:00:00+08:00'},{'requested_at':'2026-12-24T10:01:00+08:00'},{'requested_at':'2026-12-24T06:45:00+08:00'},{'requested_at':'invalid'},{'source':'disabled'}]:
            self.assertFalse(self.guard(self.now,{},dict(self.request,**variant))[0])
    def test_delayed_across_slot_skips_and_failed_slot_runs(self):
        self.assertFalse(self.guard(datetime.fromisoformat('2026-12-24T12:01:00+08:00'),{},self.request)[0])
        self.assertTrue(self.guard(self.now,{'scan':{'attempted_at':'2026-12-24T09:45:00+08:00','status':'failed','succeeded':0}},self.request)[0])
