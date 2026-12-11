"""Real scratch SQLite and fake native metadata guard. No live authority."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools')]
import pipeline_lease_atomic as a
import pipeline_lease_physical as f
import nw_native_physical_fence as b
import nw_windows_job_witness as w
import windows_canonical_db_guard as g
from test_pipeline_lease_physical import LEASE_SCHEMA, EVENT_SCHEMA, SCOPE, connect

OWNER='S-1-5-21-1-2-3-4'
PIN=g.DbPin(r'C:\protected',OWNER,123,4)
ROOT=w.RootObservation(123,456,OWNER,'S-1-15-2-1-2-3-4-5-6-7',r'C:\NF\inert.exe',(),True,True,False,True,True)
DRAIN=w.DrainObservation(123,456,0,2,2)


class FakeGuard:
    def __init__(self, path):
        self.path=path;self.calls=0;self.fail_at=None;self.closed=False;self.on_close=None

    def verify_active(self):
        self.calls+=1
        if self.closed or self.calls==self.fail_at:raise ValueError('DB_GUARD_TEST_DRIFT')
        # Prove the real SQLite session has materialized both sidecars.
        if not all(Path(str(self.path)+suffix).is_file() for suffix in ('-wal','-shm')):
            raise ValueError('DB_GUARD_TEST_WAL_MISSING')

    def close(self):
        if self.on_close:self.on_close()
        self.closed=True


class GuardedFenceTests(unittest.TestCase):
    def setUp(self):
        td=TemporaryDirectory();self.addCleanup(td.cleanup)
        self.db=Path(td.name).resolve()/g.DB
        with closing(connect(self.db)) as c:
            c.execute('PRAGMA journal_mode=WAL');c.execute(LEASE_SCHEMA);c.execute(EVENT_SCHEMA);c.commit()
            a.acquire(c,owner='broker',task_id='task',lease_id='lease-1')
        self.pin=b.PhysicalLeasePin(str(self.db),'lease-1','broker','task')
        self.guard=FakeGuard(self.db)
        self.match=patch.object(b,'_guard_matches',return_value=True);self.match.start();self.addCleanup(self.match.stop)
        self.retain=patch.object(g,'retain_db_guard',return_value=self.guard);self.factory=self.retain.start();self.addCleanup(self.retain.stop)

    def begin(self):
        x=b.BrokerPhysicalFence(pin=self.pin,scope=SCOPE,guard_pin=PIN);self.addCleanup(x.close);return x

    def audit(self):
        with closing(connect(self.db)) as c:
            return [r[0] for r in c.execute('SELECT event_type FROM events WHERE run_id=? ORDER BY id',(f.RUN,))]

    def pending(self):
        with closing(connect(self.db)) as c:
            with self.assertRaisesRegex(a.LeaseError,'lease_physical_fence_pending'):a.active_snapshot(c)

    def test_strict_lifecycle(self):
        x=self.begin();self.factory.assert_called_once_with(PIN);self.assertEqual(self.guard.calls,4)
        x.verify(bound=False);x.bind_root(ROOT);x.verify(bound=True);self.pending()
        x.complete(DRAIN);self.assertEqual(self.audit(),[f.OPEN,f.BOUND,f.CLOSED]);self.assertFalse(self.guard.closed)
        with closing(connect(self.db)) as c:
            self.assertEqual(a.finish(c,lease_id='lease-1')['state'],'released')
            self.assertEqual(a.acquire(c,owner='next',task_id='next')['owner'],'next')
        self.guard.on_close=lambda:self.assertIsNone(x._conn)
        x.close();self.assertTrue(self.guard.closed)

    def test_guard_open_failure_never_connects(self):
        self.factory.side_effect=ValueError('DB_GUARD_TEST_DRIFT')
        with patch.object(b.sqlite3,'connect') as sql:
            with self.assertRaisesRegex(ValueError,'DB_GUARD_TEST_DRIFT'):self.begin()
            sql.assert_not_called()
        self.assertEqual(self.audit(),[])

    def test_mismatch_refused_without_open(self):
        with patch.object(b,'_guard_matches',return_value=False):
            with self.assertRaisesRegex(a.LeaseError,'guard_path_mismatch'):self.begin()
        self.factory.assert_not_called();self.assertEqual(self.audit(),[])

    def test_non_wal_refused_without_mutation(self):
        with closing(connect(self.db)) as c:c.execute('PRAGMA journal_mode=DELETE')
        with self.assertRaisesRegex(a.LeaseError,'guard_wal_required'):self.begin()
        self.assertEqual(self.audit(),[]);self.assertTrue(self.guard.closed)

    def test_reserve_precommit_failure_rolls_back(self):
        self.guard.fail_at=3
        with self.assertRaisesRegex(ValueError,'DB_GUARD_TEST_DRIFT'):self.begin()
        self.assertEqual(self.audit(),[]);self.assertTrue(self.guard.closed)
        with closing(connect(self.db)) as c:self.assertIsNotNone(a.active_snapshot(c))

    def test_reserve_postcommit_failure_retains_pending(self):
        self.guard.fail_at=4
        with self.assertRaisesRegex(ValueError,'DB_GUARD_TEST_DRIFT'):self.begin()
        self.assertEqual(self.audit(),[f.OPEN]);self.pending();self.assertTrue(self.guard.closed)

    def test_bind_precommit_failure_rolls_back(self):
        x=self.begin();self.guard.fail_at=self.guard.calls+3
        with self.assertRaisesRegex(ValueError,'DB_GUARD_TEST_DRIFT'):x.bind_root(ROOT)
        self.assertEqual(self.audit(),[f.OPEN]);self.pending()
        self.guard.fail_at=None
        with self.assertRaisesRegex(a.LeaseError,'database_drift'):x.bind_root(ROOT)

    def test_verify_failure_faults_instance(self):
        x=self.begin();x.bind_root(ROOT);self.guard.fail_at=self.guard.calls+2
        with self.assertRaisesRegex(ValueError,'DB_GUARD_TEST_DRIFT'):x.verify(bound=True)
        with self.assertRaisesRegex(a.LeaseError,'database_drift'):x.complete(DRAIN)
        self.pending();self.assertEqual(self.audit(),[f.OPEN,f.BOUND])

    def test_complete_precommit_failure_rolls_back_marker_and_event(self):
        x=self.begin();x.bind_root(ROOT);self.guard.fail_at=self.guard.calls+3
        with self.assertRaisesRegex(ValueError,'DB_GUARD_TEST_DRIFT'):x.complete(DRAIN)
        self.assertEqual(self.audit(),[f.OPEN,f.BOUND]);self.pending()
        with self.assertRaisesRegex(a.LeaseError,'database_drift'):x.complete(DRAIN)
        x.close();self.assertTrue(self.guard.closed);self.pending()

    def test_no_postcommit_check_on_strict_complete(self):
        x=self.begin();x.bind_root(ROOT);self.guard.fail_at=self.guard.calls+4
        x.complete(DRAIN);self.assertEqual(self.audit(),[f.OPEN,f.BOUND,f.CLOSED])
        self.assertEqual(self.guard.calls,self.guard.fail_at-1)

    def test_close_only_keeps_reservation(self):
        x=self.begin();x.bind_root(ROOT);x.close();self.assertTrue(self.guard.closed);self.pending()

    def test_connect_failure_releases_guard(self):
        with patch.object(b.sqlite3,'connect',side_effect=sqlite3.OperationalError('unavailable')):
            with self.assertRaises(sqlite3.OperationalError):self.begin()
        self.assertTrue(self.guard.closed);self.assertEqual(self.audit(),[])

    def test_close_failure_retains_guard_until_connection_closed(self):
        x=self.begin();real=x._conn
        class FailedClose:
            def close(self):raise sqlite3.OperationalError('close failed')
        x._conn=FailedClose()
        try:
            with self.assertRaises(sqlite3.OperationalError):x.close()
            self.assertFalse(self.guard.closed);self.assertTrue(x._faulted);self.pending()
        finally:x._conn=real;x.close()
        self.assertTrue(self.guard.closed)


if __name__=='__main__':unittest.main()
