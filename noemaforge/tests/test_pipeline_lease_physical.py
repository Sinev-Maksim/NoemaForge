"""Real temporary canonical SQLite state; no provider, grant, or OS launch."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import multiprocessing
import os
import sqlite3
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import pipeline_lease_atomic as a
import pipeline_lease_physical as f

LEASE_SCHEMA = "CREATE TABLE llm_leases (lease_id TEXT PRIMARY KEY, owner TEXT NOT NULL, task_id TEXT NOT NULL, priority INTEGER NOT NULL, state TEXT NOT NULL, acquired_at TEXT NOT NULL, expires_at TEXT NOT NULL, updated_at TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}')"
EVENT_SCHEMA = "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, ts TEXT NOT NULL, event_type TEXT NOT NULL, payload TEXT NOT NULL)"
SCOPE = f.FenceScope('lease-1','broker','task','call-1','implementer','a'*64,'b'*64,'c'*64)


def connect(path):
    c=sqlite3.connect(path,timeout=10)
    c.execute('PRAGMA synchronous=FULL')
    return c


def crash_reserver(path, bound):
    # Deliberate abrupt exit, only inside a disposable test DB. No OS workers.
    c=connect(path); t=f.reserve(c,scope=SCOPE)
    if bound:f.bind_root(c,ticket=t,pid=123,creation_ticks=456)
    os._exit(37)


def contender(path, i, barrier, queue):
    with closing(connect(path)) as c:
        barrier.wait(timeout=10)
        try:
            f.reserve(c,scope=replace(SCOPE,call_id='call-'+str(i+100)))
            queue.put('reserved')
        except a.LeaseError as e:queue.put(str(e))


class PhysicalFenceTests(unittest.TestCase):
    def setUp(self):
        td=TemporaryDirectory();self.addCleanup(td.cleanup)
        self.db=Path(td.name).resolve()/'pipeline_registry.sqlite'
        self.c=connect(self.db);self.addCleanup(self.c.close)
        self.c.execute('PRAGMA journal_mode=WAL')
        self.c.execute(LEASE_SCHEMA);self.c.execute(EVENT_SCHEMA)
        self.c.execute('CREATE INDEX idx_pipeline_events_run_id ON events(run_id,id)');self.c.commit()
        a.acquire(self.c,owner='broker',task_id='task',lease_id='lease-1',reason='original')

    def reserve(self,**kw):return f.reserve(self.c,scope=replace(SCOPE,**kw))
    def bind(self,t):f.bind_root(self.c,ticket=t,pid=123,creation_ticks=456)
    def complete(self,t,**kw):
        f.complete(self.c,**{'ticket':t,'pid':123,'creation_ticks':456,'exit_code':0,'total':3,'terminated':3,**kw})
    def events(self):return self.c.execute('SELECT event_type FROM events WHERE run_id=? ORDER BY id',(f.RUN,)).fetchall()
    def metadata(self):return json.loads(self.c.execute("SELECT metadata FROM llm_leases WHERE lease_id='lease-1'").fetchone()[0])
    def sql(self,s,args=()):self.c.execute(s,args);self.c.commit()
    def blocked(self,c=None):
        c=c or self.c
        for fn in (lambda:a.acquire(c,owner='next',task_id='next',preempt=True),lambda:a.finish(c,lease_id='lease-1'),lambda:a.finish(c,preempt=True),lambda:a.active_snapshot(c)):
            with self.assertRaisesRegex(a.LeaseError,'physical_fence'):fn()
        self.assertFalse(c.in_transaction)

    def test_normal_canonical_flow_without_fence(self):
        self.assertEqual(a.active_snapshot(self.c)['lease_id'],'lease-1')
        self.assertEqual(a.finish(self.c,lease_id='lease-1')['state'],'released')
        self.assertEqual(a.acquire(self.c,owner='next',task_id='task')['owner'],'next')

    def test_reserve_bind_verify_drain_preserves_metadata(self):
        t=self.reserve();f.verify(self.c,ticket=t,bound=False);self.blocked()
        self.bind(t);f.verify(self.c,ticket=t,bound=True);self.blocked()
        self.complete(t)
        self.assertEqual(self.events(),[(f.OPEN,),(f.BOUND,),(f.CLOSED,)])
        self.assertEqual(self.metadata(),{'reason':'original','mode':'switchable','max_active_llms':1})
        self.assertEqual(a.finish(self.c,lease_id='lease-1')['state'],'released')
        self.assertEqual(a.acquire(self.c,owner='next',task_id='next')['owner'],'next')

    def test_no_secret_persisted(self):
        t=self.reserve()
        records=self.c.execute('SELECT payload FROM events WHERE run_id=?',(f.RUN,)).fetchall()
        self.assertNotIn(t.nonce.hex(),json.dumps(records));self.assertNotIn(t.nonce.hex(),json.dumps(self.metadata()))
        self.assertNotIn(t.nonce.hex(),repr(t))

    def test_expiry_does_not_clear_and_drain_can_complete(self):
        t=self.reserve();self.bind(t)
        self.sql("UPDATE llm_leases SET acquired_at='2000-01-01T00:00:00Z',expires_at='2000-01-02T00:00:00Z'")
        self.blocked()
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_lease_scope'):f.verify(self.c,ticket=t,bound=True)
        self.complete(t);self.assertIsNone(a.active_snapshot(self.c))
        self.assertEqual(a.acquire(self.c,owner='next',task_id='next')['owner'],'next')

    def test_stale_ticket_refused(self):
        t=self.reserve();self.bind(t)
        fake=f.FenceTicket(t.scope,b'x'*32)
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_ticket_mismatch'):self.complete(fake)
        self.blocked()

    def test_call_never_reused_after_clean_drain(self):
        t=self.reserve();self.bind(t);self.complete(t)
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_call_reused'):self.reserve()
        t2=self.reserve(call_id='call-2');self.assertNotEqual(t,t2)

    def test_wrong_lease_owner_task(self):
        for kw in ({'lease_id':'wrong'},{'owner':'wrong'},{'task_id':'wrong'}):
            with self.subTest(kw=kw),self.assertRaisesRegex(a.LeaseError,'physical_fence_lease_scope'):self.reserve(**kw)
        self.assertFalse(self.events())

    def test_invalid_scope_rejected(self):
        for kw in ({'role':'auto'},{'host_epoch':'x'},{'call_id':'../x'},{'task_id':True}):
            with self.subTest(kw=kw),self.assertRaisesRegex(a.LeaseError,'physical_fence_scope_invalid'):self.reserve(**kw)

    def test_drain_before_binding_refused(self):
        t=self.reserve()
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_root_mismatch'):self.complete(t)
        self.blocked()

    def test_root_cannot_be_rebound(self):
        t=self.reserve();self.bind(t)
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_root_already_bound'):self.bind(t)
        self.blocked()

    def test_wrong_pid_or_ticks_denied(self):
        t=self.reserve();self.bind(t)
        for kw in ({'pid':124},{'creation_ticks':457}):
            with self.assertRaisesRegex(a.LeaseError,'physical_fence_root_mismatch'):self.complete(t,**kw)
        self.blocked()

    def test_bad_drain_values_refused(self):
        t=self.reserve();self.bind(t)
        for kw in ({'total':4},{'total':0,'terminated':0},{'exit_code':True},{'exit_code':-1}):
            with self.subTest(kw=kw),self.assertRaisesRegex(a.LeaseError,'physical_fence_drain_invalid'):self.complete(t,**kw)
        self.blocked()

    def test_marker_removed_does_not_clear(self):
        self.reserve();self.sql("UPDATE llm_leases SET metadata='{}'")
        self.blocked()

    def test_audit_removed_does_not_clear(self):
        self.reserve();self.sql('DELETE FROM events WHERE run_id=?',(f.RUN,))
        self.blocked()

    def test_bound_audit_removed_does_not_clear(self):
        t=self.reserve();self.bind(t);self.sql('DELETE FROM events WHERE event_type=?',(f.BOUND,))
        self.blocked()

    def test_old_writer_preempt_does_not_clear(self):
        self.reserve();self.sql("UPDATE llm_leases SET state='preempted'")
        self.blocked()

    def test_legacy_replacement_does_not_clear(self):
        self.reserve();self.sql("DELETE FROM llm_leases WHERE lease_id='lease-1'")
        self.blocked()

    def test_open_audit_failure_rolls_back_both(self):
        self.sql("CREATE TRIGGER reject_fence BEFORE INSERT ON events WHEN NEW.event_type='llm_physical_fence_open' BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.Error):self.reserve()
        self.assertNotIn(f.KEY,self.metadata());self.assertFalse(self.events());self.assertIsNotNone(a.active_snapshot(self.c))

    def test_bind_audit_failure_rolls_back(self):
        t=self.reserve();self.sql("CREATE TRIGGER reject_fence BEFORE INSERT ON events WHEN NEW.event_type='llm_physical_fence_bound' BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.Error):self.bind(t)
        self.assertIsNone(self.metadata()[f.KEY]['root']);self.assertEqual(self.events(),[(f.OPEN,)])
        self.blocked()

    def test_close_audit_failure_preserves_fence(self):
        t=self.reserve();self.bind(t)
        self.sql("CREATE TRIGGER reject_fence BEFORE INSERT ON events WHEN NEW.event_type='llm_physical_fence_drained' BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.Error):self.complete(t)
        self.assertIn(f.KEY,self.metadata());self.assertEqual(self.events(),[(f.OPEN,),(f.BOUND,)]);self.blocked()

    def test_phase_mismatch_refused(self):
        t=self.reserve()
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_phase_drift'):f.verify(self.c,ticket=t,bound=True)
        self.bind(t)
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_phase_drift'):f.verify(self.c,ticket=t,bound=False)

    def test_non_durable_sqlite_refused(self):
        self.c.execute('PRAGMA synchronous=NORMAL')
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_durability_required'):self.reserve()
        self.assertFalse(self.events());self.assertNotIn(f.KEY,self.metadata())

    def test_read_only_snapshot_preserves_caller_transaction(self):
        self.c.execute('BEGIN')
        try:self.assertIsNotNone(a.active_snapshot(self.c));self.assertTrue(self.c.in_transaction)
        finally:self.c.rollback()

    def test_status_returns_blocked_not_free(self):
        self.reserve()
        result=a.command(self.c,SimpleNamespace(lease_action='status',limit=20),safe_id=lambda x:x,runtime_snapshot=lambda:{})
        self.assertEqual(result,{'ok':False,'error':'lease_physical_fence_pending'})

    def test_cross_thread_race_reserve_vs_preempt(self):
        barrier=threading.Barrier(2)
        def op(i):
            with closing(connect(self.db)) as c:
                barrier.wait(timeout=10)
                try:
                    if i==0:f.reserve(c,scope=SCOPE);return 'reserved'
                    a.acquire(c,owner='next',task_id='next',lease_id='next',preempt=True);return 'preempted'
                except a.LeaseError as e:return str(e)
        with ThreadPoolExecutor(2) as pool:r=list(pool.map(op,range(2)))
        self.assertIn(r,[['reserved','lease_physical_fence_pending'],['physical_fence_lease_scope','preempted']])

    def test_multiprocess_one_reservation(self):
        ctx=multiprocessing.get_context('spawn');count=8;b=ctx.Barrier(count);q=ctx.Queue();children=[]
        try:
            for i in range(count):
                p=ctx.Process(target=contender,args=(str(self.db),i,b,q));p.start();children.append(p)
            result=[q.get(timeout=15) for _ in range(count)]
            for p in children:p.join(10);self.assertEqual(p.exitcode,0)
            self.assertEqual(result.count('reserved'),1);self.assertEqual(result.count('lease_physical_fence_pending'),7)
            self.blocked()
        finally:
            for p in children:
                if p.is_alive():p.terminate();p.join(5)
                if not p.is_alive():p.close()
            q.close();q.join_thread()

    def _crash(self,bound):
        p=multiprocessing.get_context('spawn').Process(target=crash_reserver,args=(str(self.db),bound));p.start()
        try:p.join(15);self.assertEqual(p.exitcode,37)
        finally:
            if p.is_alive():p.terminate();p.join(5)
            if not p.is_alive():p.close()
        # New connection after actual broker process loss. No auto-recovery.
        with closing(connect(self.db)) as c:self.blocked(c)
        self.assertEqual(self.events(),[(f.OPEN,),(f.BOUND,)] if bound else [(f.OPEN,)])

    def test_crash_after_reserve(self):self._crash(False)
    def test_crash_after_bind(self):self._crash(True)


if __name__=='__main__':unittest.main()
