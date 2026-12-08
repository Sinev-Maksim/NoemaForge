"""Concurrent SQLite tests on the canonical lease/event schema only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
import threading
import unittest

import pipeline_lease_atomic as a

LEASE_SCHEMA = "CREATE TABLE llm_leases (lease_id TEXT PRIMARY KEY, owner TEXT NOT NULL, task_id TEXT NOT NULL, priority INTEGER NOT NULL, state TEXT NOT NULL, acquired_at TEXT NOT NULL, expires_at TEXT NOT NULL, updated_at TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}')"
EVENT_SCHEMA = "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, ts TEXT NOT NULL, event_type TEXT NOT NULL, payload TEXT NOT NULL)"
LEGACY_INSERT = "INSERT OR REPLACE INTO llm_leases(lease_id,owner,task_id,priority,state,acquired_at,expires_at,updated_at,metadata) VALUES(?,?,?,?,?,?,?,?,?)"


class AtomicLeaseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.db = Path(tmp.name) / 'pipeline_registry.sqlite'
        self.conn = sqlite3.connect(self.db, timeout=5)
        self.addCleanup(self.conn.close)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute(LEASE_SCHEMA); self.conn.execute(EVENT_SCHEMA); self.conn.commit()

    def acquire(self, **kw):
        return a.acquire(self.conn, **{'owner': 'broker', 'task_id': 'task', **kw})

    def state(self):
        return self.conn.execute('SELECT lease_id,state FROM llm_leases ORDER BY lease_id').fetchall()

    def events(self):
        return [(kind, json.loads(payload)) for kind, payload in self.conn.execute('SELECT event_type,payload FROM events ORDER BY id')]

    def set_times(self, **kw):
        for field, value in kw.items():
            assert field in ('acquired_at','expires_at')
            self.conn.execute('UPDATE llm_leases SET '+field+'=?', (value,))
        self.conn.commit()

    def legacy_row(self, lid):
        now = datetime.now(timezone.utc)
        return (lid,'owner','task',50,'active',(now-timedelta(seconds=1)).isoformat(),(now+timedelta(seconds=60)).isoformat(),now.isoformat(),'{}')

    def test_legacy_check_then_insert_race_reproduced(self):
        # Same non-transactional check/INSERT OR REPLACE ordering as old lease_cmd.
        with closing(sqlite3.connect(self.db)) as other:
            self.assertFalse(self.conn.execute("SELECT lease_id FROM llm_leases WHERE state='active'").fetchall())
            self.assertFalse(other.execute("SELECT lease_id FROM llm_leases WHERE state='active'").fetchall())
            self.conn.execute(LEGACY_INSERT, self.legacy_row('first')); self.conn.commit()
            other.execute(LEGACY_INSERT, self.legacy_row('second')); other.commit()
        self.assertEqual(self.state(), [('first','active'),('second','active')])
        with self.assertRaisesRegex(a.LeaseError, '^lease_ambiguous$'):
            self.acquire(preempt=True)
        self.assertEqual(self.state(), [('first','active'),('second','active')])

    def test_concurrent_distinct_connections_one_winner(self):
        count = 16; barrier = threading.Barrier(count)
        def contender(i):
            with closing(sqlite3.connect(self.db,timeout=10)) as conn:
                barrier.wait(timeout=10)
                try:
                    a.acquire(conn, owner='owner-'+str(i), task_id='task', lease_id='id-'+str(i))
                    return 'acquired'
                except a.LeaseError as e:
                    return str(e)
        with ThreadPoolExecutor(max_workers=count) as pool:
            results=list(pool.map(contender, range(count)))
        self.assertEqual(results.count('acquired'),1)
        self.assertEqual(results.count('lease_busy'),count-1)
        self.assertEqual(len(self.state()),1)
        self.assertEqual([x[0] for x in self.events()],['llm_lease_acquired'])

    def test_concurrent_same_id_no_replacement(self):
        count=8; barrier=threading.Barrier(count)
        def contender(i):
            with closing(sqlite3.connect(self.db,timeout=10)) as conn:
                barrier.wait(timeout=10)
                try:
                    a.acquire(conn,owner='owner-'+str(i),task_id='task',lease_id='same')
                    return 'acquired'
                except a.LeaseError as e:
                    return str(e)
        with ThreadPoolExecutor(max_workers=count) as pool:
            results=list(pool.map(contender, range(count)))
        self.assertEqual(results.count('acquired'),1)
        self.assertEqual(results.count('lease_id_reused'),count-1)
        self.assertEqual(self.state(), [('same','active')]); self.assertEqual(len(self.events()),1)

    def test_acquire_and_release_events(self):
        result=self.acquire(lease_id='a')
        self.assertEqual(a.active_snapshot(self.conn)['lease_id'],'a')
        self.assertEqual(self.events(), [('llm_lease_acquired',result)])
        self.assertEqual(a.finish(self.conn,lease_id='a'),{'lease_id':'a','state':'released'})
        self.assertEqual(self.state(),[('a','released')]); self.assertIsNone(a.active_snapshot(self.conn))
        self.assertEqual(self.events()[-1],('llm_lease_released',{'lease_id':'a'}))

    def test_busy_without_preempt(self):
        self.acquire(lease_id='a')
        with self.assertRaisesRegex(a.LeaseError,'^lease_busy$') as e:self.acquire(lease_id='b')
        self.assertEqual(e.exception.active['lease_id'],'a'); self.assertEqual(len(self.events()),1)

    def test_explicit_preempt_is_atomic(self):
        self.acquire(lease_id='a');self.acquire(lease_id='b',preempt=True,owner='new')
        self.assertEqual(self.state(),[('a','preempted'),('b','active')])
        self.assertEqual([x[0] for x in self.events()],['llm_lease_acquired','llm_lease_preempted','llm_lease_acquired'])
        self.assertEqual(self.events()[1][1],{'lease_id':'a','by':'new'})

    def test_preempt_no_target(self):
        self.acquire(lease_id='a');self.assertEqual(a.finish(self.conn,preempt=True,reason='test'),{'lease_id':'a','state':'preempted'})
        self.assertEqual(self.events()[-1],('llm_lease_preempted',{'lease_id':'a','reason':'test'}))

    def test_preempt_no_active(self):
        self.assertEqual(a.finish(self.conn,preempt=True),{'changed':False,'reason':'no_active_lease'})
        self.assertFalse(self.events())

    def test_stale_release_cannot_change_new_lease(self):
        self.acquire(lease_id='a');self.acquire(lease_id='b',preempt=True)
        with self.assertRaisesRegex(a.LeaseError,'^lease_not_active$'):a.finish(self.conn,lease_id='a')
        self.assertEqual(self.state(),[('a','preempted'),('b','active')]);self.assertEqual(len(self.events()),3)

    def test_terminal_id_never_reused(self):
        self.acquire(lease_id='a');a.finish(self.conn,lease_id='a')
        with self.assertRaisesRegex(a.LeaseError,'^lease_id_reused$'):self.acquire(lease_id='a')
        self.assertEqual(self.state(),[('a','released')])

    def test_generated_id_unique_within_same_second(self):
        first=self.acquire()['lease_id'];a.finish(self.conn,lease_id=first)
        second=self.acquire()['lease_id'];self.assertNotEqual(first,second)

    def test_expired_snapshot_does_not_mutate(self):
        self.acquire(lease_id='a');self.set_times(acquired_at='2000-01-01T00:00:00Z',expires_at='2000-01-02T00:00:00Z')
        self.assertIsNone(a.active_snapshot(self.conn));self.assertEqual(self.state(),[('a','active')]);self.assertEqual(len(self.events()),1)

    def test_expired_retired_in_acquire_transaction(self):
        self.acquire(lease_id='a');self.set_times(acquired_at='2000-01-01T00:00:00Z',expires_at='2000-01-02T00:00:00Z')
        self.acquire(lease_id='b');self.assertEqual(self.state(),[('a','expired'),('b','active')]);self.assertEqual(self.events()[1][0],'llm_lease_expired')

    def test_expired_release_does_not_relabel(self):
        self.acquire(lease_id='a');self.set_times(acquired_at='2000-01-01T00:00:00Z',expires_at='2000-01-02T00:00:00Z')
        self.assertEqual(a.finish(self.conn,lease_id='a')['state'],'expired')

    def test_ambiguous_status_and_finish_refused(self):
        self.conn.execute(LEGACY_INSERT,self.legacy_row('a'));self.conn.execute(LEGACY_INSERT,self.legacy_row('b'));self.conn.commit()
        for fn in (lambda:a.active_snapshot(self.conn),lambda:a.finish(self.conn,lease_id='a'),lambda:a.finish(self.conn,preempt=True)):
            with self.assertRaisesRegex(a.LeaseError,'^lease_ambiguous$'):fn()
        self.assertEqual(self.state(),[('a','active'),('b','active')])

    def test_bad_timestamp_denies_even_preempt(self):
        self.acquire(lease_id='a');self.set_times(expires_at='invalid')
        with self.assertRaisesRegex(a.LeaseError,'^lease_invalid_timestamp$'):self.acquire(preempt=True)
        self.assertEqual(self.state(),[('a','active')])

    def test_naive_timestamp_denied(self):
        self.acquire(lease_id='a');self.set_times(expires_at='2099-01-01T00:00:00')
        with self.assertRaisesRegex(a.LeaseError,'^lease_invalid_timestamp$'):a.active_snapshot(self.conn)

    def test_future_acquired_denied(self):
        self.acquire(lease_id='a');self.set_times(acquired_at='2099-01-01T00:00:00Z',expires_at='2099-01-02T00:00:00Z')
        with self.assertRaisesRegex(a.LeaseError,'^lease_invalid_interval$'):self.acquire(preempt=True)

    def test_invalid_interval(self):
        self.acquire(lease_id='a');self.set_times(acquired_at='2000-01-02T00:00:00Z',expires_at='2000-01-01T00:00:00Z')
        with self.assertRaisesRegex(a.LeaseError,'^lease_invalid_interval$'):self.acquire()

    def test_invalid_metadata(self):
        self.acquire(lease_id='a');self.conn.execute("UPDATE llm_leases SET metadata='[]'");self.conn.commit()
        with self.assertRaisesRegex(a.LeaseError,'^lease_invalid_metadata$'):self.acquire(preempt=True)

    def test_event_failure_rolls_back_acquire(self):
        self.conn.execute('DROP TABLE events');self.conn.commit()
        with self.assertRaises(sqlite3.Error):self.acquire(lease_id='a')
        self.assertFalse(self.state());self.assertFalse(self.conn.in_transaction)

    def test_event_failure_rolls_back_preempt_and_insert(self):
        self.acquire(lease_id='a')
        self.conn.execute("CREATE TRIGGER reject_acquire BEFORE INSERT ON events WHEN NEW.event_type='llm_lease_acquired' BEGIN SELECT RAISE(ABORT,'test'); END");self.conn.commit()
        with self.assertRaises(sqlite3.Error):self.acquire(lease_id='b',preempt=True)
        self.assertEqual(self.state(),[('a','active')]);self.assertEqual(len(self.events()),1)

    def test_event_failure_rolls_back_release(self):
        self.acquire(lease_id='a');self.conn.execute('DROP TABLE events');self.conn.commit()
        with self.assertRaises(sqlite3.Error):a.finish(self.conn,lease_id='a')
        self.assertEqual(self.state(),[('a','active')]);self.assertFalse(self.conn.in_transaction)

    def test_existing_transaction_preserved(self):
        self.conn.execute(LEGACY_INSERT,self.legacy_row('a'))
        with self.assertRaisesRegex(a.LeaseError,'^lease_transaction_already_open$'):self.acquire()
        self.assertTrue(self.conn.in_transaction);self.conn.rollback();self.assertFalse(self.state())

    def test_lock_timeout_fails_closed(self):
        with closing(sqlite3.connect(self.db,timeout=.05)) as other:
            self.conn.execute('BEGIN IMMEDIATE')
            try:
                with self.assertRaisesRegex(a.LeaseError,'^lease_lock_unavailable$'):a.acquire(other,owner='b',task_id='t')
                self.assertFalse(other.in_transaction)
            finally:self.conn.rollback()
        self.assertFalse(self.state())

    def test_bad_ttl_and_overflow(self):
        for value in (0,-1,True,10**40):
            with self.subTest(value=value), self.assertRaisesRegex(a.LeaseError,'^lease_invalid_ttl$'):self.acquire(ttl_seconds=value)
        self.assertFalse(self.state());self.assertFalse(self.events())

    def test_bad_ids(self):
        for value in ('','../test','bad.','x'*129):
            with self.subTest(value=value), self.assertRaisesRegex(a.LeaseError,'^lease_invalid_id$'):self.acquire(lease_id=value)
        self.assertFalse(self.state())

    def test_bad_priority_and_preempt(self):
        with self.assertRaisesRegex(a.LeaseError,'^lease_invalid_priority$'):self.acquire(priority=True)
        with self.assertRaisesRegex(a.LeaseError,'^lease_invalid_request$'):self.acquire(preempt=1)

    def test_explicit_autocommit_connection(self):
        if not hasattr(sqlite3,'LEGACY_TRANSACTION_CONTROL'):self.skipTest('requires Python 3.12+ autocommit API')
        with closing(sqlite3.connect(self.db,autocommit=True)) as other:
            a.acquire(other,owner='b',task_id='t',lease_id='a')
            self.assertFalse(other.in_transaction)
        self.assertEqual(self.state(),[('a','active')]);self.assertEqual(len(self.events()),1)


if __name__ == '__main__':
    unittest.main()
