"""Real scratch SQLite and actual transition APIs; no OS-independent principal."""
from contextlib import contextmanager, closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools')]
import nw_rollback_snapshot as s
import nw_rollback_witness as w
import nw_witnessed_transitions as t
import pipeline_lease_atomic as a
import pipeline_lease_physical as f
import nw_native_physical_fence as bridge
import windows_canonical_db_guard as g
import nw_windows_job_witness as job
from test_nw_rollback_snapshot import LEASE,EVENT,event,claim

SCOPE=f.FenceScope('lease-1','broker','task','call-1','implementer','a'*64,'b'*64,'c'*64)
OWNER='S-1-5-21-1-2-3-4'
ROOT=job.RootObservation(123,456,OWNER,'S-1-15-2-1-2-3-4-5-6-7',r'C:\NF\inert.exe',(),True,True,False,True,True)
DRAIN=job.DrainObservation(123,456,0,2,2)


class LocalEndpoint:
    """Test-only endpoint; separate database, NOT a separate OS principal."""
    def __init__(self,db,pin):self.db=db;self.pin=pin
    def inspect(self):return w.inspect(self.db,self.pin)
    def verify_current(self,**kw):return w.verify_current(self.db,self.pin,**kw)
    def prepare(self,**kw):return w.prepare(self.db,self.pin,**kw)
    def commit(self,**kw):return w.commit(self.db,self.pin,**kw)


class TransitionTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.root=Path(td.name).resolve()
        self.path=self.root/'pipeline_registry.sqlite'
        self.db=self.connect(self.path);self.db.execute(LEASE);self.db.execute(EVENT)
        self.ledger=self.root/'events.jsonl';self.ledger.write_bytes(b'')
        self.claims=self.root/'claims';self.claims.mkdir()
        self.lock=threading.Lock()
        self.wdb=self.connect(self.root/'witness.sqlite')
        self.pin=w.WitnessPin('1'*64,'2'*64,self.observe().digest);w.provision(self.wdb,self.pin)
        self.ep=LocalEndpoint(self.wdb,self.pin);self.client=self.new_client()

    def connect(self,path):
        c=sqlite3.connect(path,isolation_level=None);self.addCleanup(c.close)
        c.execute('PRAGMA synchronous=FULL');c.execute('PRAGMA journal_mode=WAL');return c

    def read_files(self):return self.ledger.read_bytes(),tuple((p.name,p.read_bytes()) for p in self.claims.iterdir())
    def observe(self):return t.observe(self.db,read_files=self.read_files)
    def new_client(self,**kw):return t.WitnessedTransitions(**{'endpoint':self.ep,'pin':self.pin,'database':str(self.path),'barrier':lambda:self.lock,'read_files':self.read_files,**kw})
    def head(self):return self.ep.inspect()
    def code(self,code,fn,*args,**kw):
        with self.assertRaisesRegex(ValueError,'^'+code+'$'):return fn(*args,**kw)
    def acquire(self):return self.client.acquire(self.db,operation_id='acquire',owner='broker',task_id='task',lease_id='lease-1')
    def opened(self):
        self.acquire();return self.client.reserve(self.db,operation_id='open',scope=SCOPE)
    def bound(self):
        ticket=self.opened();self.client.bind_root(self.db,operation_id='bind',ticket=ticket,pid=123,creation_ticks=456);return ticket
    def complete(self,ticket):return self.client.complete(self.db,operation_id='closed',ticket=ticket,pid=123,creation_ticks=456,exit_code=0,total=2,terminated=2)

    def test_exact_lifecycle(self):
        ticket=self.bound();self.client.verify_fence(self.db,ticket=ticket,bound=True);self.complete(ticket)
        self.client.finish(self.db,operation_id='finish',lease_id='lease-1');self.client.acquire(self.db,operation_id='next',owner='next',task_id='next')
        self.assertEqual(self.client.active_snapshot(self.db)['owner'],'next');self.assertEqual(self.head().generation,6)
        self.assertEqual(self.head().state_sha256,self.observe().digest.digest())

    def test_preempt_exact_delta(self):
        self.acquire();self.client.acquire(self.db,operation_id='preempt',owner='next',task_id='next',lease_id='next',preempt=True)
        self.assertEqual(self.db.execute("SELECT state FROM llm_leases WHERE lease_id='lease-1'").fetchone()[0],'preempted')
        self.client.finish(self.db,operation_id='stop',lease_id='next',preempt=True,reason='test');self.assertEqual(self.head().generation,3)

    def test_busy_and_duplicate_do_not_create_prepare(self):
        self.acquire();before=self.head()
        self.code('lease_busy',self.client.acquire,self.db,operation_id='busy',owner='next',task_id='next')
        self.code('lease_id_reused',self.client.acquire,self.db,operation_id='duplicate',owner='next',task_id='next',lease_id='lease-1',preempt=True)
        self.assertEqual(self.head(),before);self.client.finish(self.db,operation_id='finish',lease_id='lease-1')
        self.assertEqual(self.head().generation,2)

    def test_pending_physical_fence_normal_denial_does_not_poison(self):
        ticket=self.opened();before=self.head()
        self.code('lease_physical_fence_pending',self.client.active_snapshot,self.db)
        self.code('lease_physical_fence_pending',self.client.acquire,self.db,operation_id='blocked',owner='next',task_id='next',preempt=True)
        self.code('lease_physical_fence_pending',self.client.finish,self.db,operation_id='blocked2',lease_id='lease-1')
        self.assertEqual(self.head(),before)
        self.client.bind_root(self.db,operation_id='bind',ticket=ticket,pid=123,creation_ticks=456)
        self.complete(ticket);self.assertEqual(self.head().generation,4)

    def test_wrong_root_before_prepare(self):
        ticket=self.bound();before=self.head()
        self.code('physical_fence_root_mismatch',self.client.complete,self.db,operation_id='wrong',ticket=ticket,pid=124,creation_ticks=456,exit_code=0,total=2,terminated=2)
        self.assertEqual(self.head(),before);self.complete(ticket)

    def test_prepare_ack_lost_no_write(self):
        real=self.ep.prepare
        def lost(**kw):real(**kw);raise ValueError('LOST_PREPARE')
        with patch.object(self.ep,'prepare',side_effect=lost):self.code('LOST_PREPARE',self.acquire)
        self.assertEqual(self.db.execute('SELECT count(*) FROM llm_leases').fetchone()[0],0)
        self.assertEqual(self.head().pending_operation,'acquire');self.code('TRANSITION_UNAVAILABLE',self.acquire)
        self.code('WITNESS_PENDING_RECOVERY_REQUIRED',self.new_client().active_snapshot,self.db)

    def test_closed_before_commit_refuses_every_witnessed_entry(self):
        ticket=self.bound()
        with patch.object(self.ep,'commit',side_effect=ValueError('LOST_COMMIT')):self.code('LOST_COMMIT',self.complete,ticket)
        self.assertEqual(self.db.execute('SELECT event_type FROM events WHERE run_id=? ORDER BY id DESC LIMIT 1',(f.RUN,)).fetchone()[0],f.CLOSED)
        self.assertIsNotNone(a.active_snapshot(self.db)) # deliberately unchanged legacy path
        self.assertEqual(self.head().pending_operation,'closed')
        for action in (lambda c:c.active_snapshot(self.db),lambda c:c.acquire(self.db,operation_id='next',owner='next',task_id='next',preempt=True),lambda c:c.finish(self.db,operation_id='finish',lease_id='lease-1'),lambda c:c.verify_fence(self.db,ticket=ticket,bound=True)):
            self.code('WITNESS_PENDING_RECOVERY_REQUIRED',action,self.new_client())

    def test_commit_ack_lost_poisoned_no_replay(self):
        real=self.ep.commit
        def lost(**kw):real(**kw);raise ValueError('LOST_ACK')
        with patch.object(self.ep,'commit',side_effect=lost):self.code('LOST_ACK',self.acquire)
        self.assertEqual(self.head().generation,1);self.code('TRANSITION_UNAVAILABLE',self.acquire)
        self.assertEqual(self.new_client().active_snapshot(self.db)['lease_id'],'lease-1')
        # A new client can observe the current state, not reuse an operation ID.
        self.code('WITNESS_OPERATION_REPLAY',self.new_client().finish,self.db,operation_id='acquire',lease_id='lease-1')

    def test_wrong_ticket_scope_no_action(self):
        real=self.ep.prepare
        def wrong(**kw):return replace(real(**kw),scope_sha256='3'*64)
        with patch.object(self.ep,'prepare',side_effect=wrong):self.code('TRANSITION_WITNESS_TICKET',self.acquire)
        self.assertEqual(self.db.execute('SELECT count(*) FROM llm_leases').fetchone()[0],0)
        self.assertEqual(self.head().pending_operation,'acquire')

    def test_exact_history_append_not_novel_rewrite(self):
        self.acquire();real=a.finish
        def rewrite(conn,**kw):
            r=real(conn,**kw);conn.execute("UPDATE events SET payload='{}' WHERE id=1");return r
        with patch.object(a,'finish',side_effect=rewrite):self.code('TRANSITION_AUDIT_HISTORY',self.client.finish,self.db,operation_id='finish',lease_id='lease-1')
        self.assertEqual(self.head().pending_operation,'finish')

    def test_other_lease_mutation_denied(self):
        self.acquire();real=a.acquire
        def rewrite(conn,**kw):
            r=real(conn,**kw);conn.execute("UPDATE llm_leases SET priority=99 WHERE lease_id='lease-1'");return r
        with patch.object(a,'acquire',side_effect=rewrite):self.code('TRANSITION_LEASE_DELTA',self.client.acquire,self.db,operation_id='next',owner='next',task_id='next',lease_id='next',preempt=True)
        self.assertEqual(self.head().pending_operation,'next')

    def test_mixed_ledger_mutation_denied(self):
        real=a.acquire
        def mixed(conn,**kw):
            r=real(conn,**kw);self.ledger.write_bytes(event(1,'0'*64)[1]);return r
        with patch.object(a,'acquire',side_effect=mixed):self.code('TRANSITION_LEDGER_DRIFT',self.acquire)
        self.assertEqual(self.head().pending_operation,'acquire')

    def test_mixed_claim_mutation_denied(self):
        real=a.acquire
        def mixed(conn,**kw):
            r=real(conn,**kw);name,raw=claim('first');(self.claims/name).write_bytes(raw);return r
        with patch.object(a,'acquire',side_effect=mixed):self.code('TRANSITION_CLAIMS_DRIFT',self.acquire)
        self.assertEqual(self.head().pending_operation,'acquire')

    def test_old_state_restore_denied_before_prepare(self):
        old=self.connect(self.root/'old.sqlite');self.db.backup(old);self.acquire();old.backup(self.db)
        self.code('WITNESS_STATE_DRIFT',self.client.active_snapshot,self.db)
        self.assertEqual(self.head().generation,1);self.assertIsNone(self.head().pending_operation)

    def test_alternate_db_same_contents_refused(self):
        other=self.connect(self.root/'other.sqlite');self.db.backup(other)
        self.code('TRANSITION_DATABASE_PIN',self.client.active_snapshot,other)
        self.assertIsNone(self.head().pending_operation)

    def test_barrier_suppression_refused(self):
        @contextmanager
        def suppress():
            try:yield
            except ValueError:pass
        client=self.new_client(barrier=suppress)
        with patch.object(self.ep,'verify_current',side_effect=ValueError('FAULT')):
            self.code('TRANSITION_BARRIER_SUPPRESSED',client.verify_current,self.db)
        self.assertIsNone(self.head().pending_operation)

    def test_barrier_release_failure_poisoned(self):
        @contextmanager
        def broken():
            yield
            raise ValueError('LOCK_RELEASE_FAILED')
        client=self.new_client(barrier=broken)
        self.code('LOCK_RELEASE_FAILED',client.acquire,self.db,operation_id='acquire',owner='broker',task_id='task')
        self.assertEqual(self.head().generation,1);self.code('TRANSITION_UNAVAILABLE',client.verify_current,self.db)

    def test_ledger_append_exact_and_no_rewrite(self):
        before=self.observe();row,line=event(1,'0'*64);self.ledger.write_bytes(line);after=self.observe()
        t.validate_ledger_append(before,after,kind='REGISTER',payload={})
        self.code('TRANSITION_LEDGER_EVENT',t.validate_ledger_append,before,after,kind='LAB_RESERVE',payload={})
        self.ledger.write_bytes(event(1,'0'*64,'LAB_RESERVE')[1]);replaced=self.observe()
        self.code('TRANSITION_LEDGER_HISTORY',t.validate_ledger_append,after,replaced,kind='LAB_RESERVE',payload={})

    def test_claim_add_exact_and_no_delete(self):
        name,raw=claim('first');before=self.observe();(self.claims/name).write_bytes(raw);after=self.observe()
        t.validate_claim_add(before,after,name=name,record=raw)
        self.code('TRANSITION_CLAIM_REPLAY',t.validate_claim_add,after,after,name=name,record=raw)
        (self.claims/name).unlink();name2,raw2=claim('second');(self.claims/name2).write_bytes(raw2)
        self.code('TRANSITION_CLAIM_DELTA',t.validate_claim_add,after,self.observe(),name=name2,record=raw2)

    def test_bridge_witnessed_lifecycle(self):
        self.acquire();x=self.bridge();x.verify(bound=False);x.bind_root(ROOT);x.verify(bound=True);x.complete(DRAIN)
        self.assertEqual(self.head().generation,4);self.assertIsNone(self.head().pending_operation)
        self.assertEqual(self.client.active_snapshot(self.db)['lease_id'],'lease-1')

    def bridge(self):
        class Guard:
            def verify_active(self):pass
            def close(self):pass
        with patch.object(bridge,'_guard_matches',return_value=True),patch.object(g,'retain_db_guard',return_value=Guard()):
            x=bridge.BrokerPhysicalFence(pin=bridge.PhysicalLeasePin(str(self.path),'lease-1','broker','task'),scope=SCOPE,guard_pin=g.DbPin(r'C:\protected',OWNER,123,4),transition_client=self.client)
        self.addCleanup(x.close);return x

    def test_bridge_unknown_close_retains_pending_witness(self):
        self.acquire();x=self.bridge();x.bind_root(ROOT)
        with patch.object(self.ep,'commit',side_effect=ValueError('LOST_COMMIT')):self.code('LOST_COMMIT',x.complete,DRAIN)
        self.assertTrue(x._faulted);self.assertEqual(self.db.execute('SELECT event_type FROM events WHERE run_id=? ORDER BY id DESC LIMIT 1',(f.RUN,)).fetchone()[0],f.CLOSED)
        self.assertIsNotNone(self.head().pending_operation);self.code('WITNESS_PENDING_RECOVERY_REQUIRED',self.new_client().active_snapshot,self.db)

    def test_metadata_drift_after_closed_refuses_witness_commit(self):
        ticket=self.bound();calls=0
        def checkpoint():
            nonlocal calls
            calls+=1
            if calls==3:raise ValueError('POST_SQL_GUARD_DRIFT')
        self.code('POST_SQL_GUARD_DRIFT',self.client.complete,self.db,operation_id='closed',ticket=ticket,pid=123,creation_ticks=456,exit_code=0,total=2,terminated=2,checkpoint=checkpoint)
        self.assertEqual(self.db.execute('SELECT event_type FROM events WHERE run_id=? ORDER BY id DESC LIMIT 1',(f.RUN,)).fetchone()[0],f.CLOSED)
        self.assertEqual(self.head().pending_operation,'closed')
        self.code('WITNESS_PENDING_RECOVERY_REQUIRED',self.new_client().active_snapshot,self.db)

    def test_commit_readback_mismatch_is_not_success(self):
        real=self.ep.verify_current
        def readback(**kw):
            h=real(**kw)
            if kw['generation']>0:return replace(h,chain_sha256='0'*64)
            return h
        with patch.object(self.ep,'verify_current',side_effect=readback):self.code('TRANSITION_WITNESS_COMMIT_READBACK',self.acquire)
        self.assertEqual(self.head().generation,1);self.code('TRANSITION_UNAVAILABLE',self.client.verify_current,self.db)

    def command(self,action,**kw):
        args=SimpleNamespace(**{'lease_action':action,'owner':'broker','task_id':'task','priority':50,'ttl_seconds':600,'lease_id':'lease-1','reason':'','preempt':False,'limit':10,**kw})
        return a.command(self.db,args,safe_id=lambda x:x,runtime_snapshot=lambda:{},transition_client=self.client)

    def test_canonical_command_witnessed_route(self):
        self.assertTrue(self.command('acquire')['ok']);self.assertEqual(self.head().generation,1)
        self.assertEqual(self.command('status')['active']['lease_id'],'lease-1')
        self.assertTrue(self.command('release')['ok']);self.assertEqual(self.head().generation,2)
        self.assertTrue(self.command('acquire',lease_id='next')['ok']);self.assertTrue(self.command('preempt',lease_id='next')['ok'])
        self.assertEqual(self.head().generation,4)

    def test_canonical_command_pending_never_uses_legacy(self):
        ticket=self.bound()
        with patch.object(self.ep,'commit',side_effect=ValueError('LOST_COMMIT')):self.code('LOST_COMMIT',self.complete,ticket)
        self.client=self.new_client();self.assertEqual(self.command('status'),{'ok':False,'error':'lease_witness_pending'})
        for action in ('acquire','release','preempt'):
            self.client=self.new_client()
            self.assertEqual(self.command(action,lease_id='next',preempt=True),{'ok':False,'error':'lease_witness_pending'})
        self.assertEqual(self.db.execute('SELECT count(*) FROM llm_leases').fetchone()[0],1)

    def test_canonical_command_untrusted_client_rejected(self):
        self.client=object()
        self.assertEqual(self.command('acquire'),{'ok':False,'error':'lease_witness_client_required'})
        self.assertEqual(self.db.execute('SELECT count(*) FROM llm_leases').fetchone()[0],0)

    def test_bridge_requires_guard_and_exact_client(self):
        pin=bridge.PhysicalLeasePin(str(self.path),'lease-1','broker','task')
        self.code('physical_fence_witness_guard_required',bridge.BrokerPhysicalFence,pin=pin,scope=SCOPE,transition_client=self.client)
        self.code('physical_fence_witness_guard_required',bridge.BrokerPhysicalFence,pin=pin,scope=SCOPE,guard_pin=object(),transition_client=object())

if __name__=='__main__':unittest.main()
