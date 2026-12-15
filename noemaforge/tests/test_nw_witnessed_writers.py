"""Scratch DB/ledger/claims; no actual host, grants or provider execution."""
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools','tests')]
import nw_continuous_supervisor as sup
import nw_native_cli_accounting as accounting
import nw_native_cli_grant as grant
import nw_rollback_witness as witness
import nw_witnessed_transitions as transitions
import nw_witnessed_writers as writers
import pipeline_lease_physical as physical
from test_nw_rollback_snapshot import LEASE,EVENT


class Endpoint:
    """Test-only separate SQLite; no independent OS identity or IPC."""
    def __init__(self,db,pin):self.db=db;self.pin=pin
    def inspect(self):return witness.inspect(self.db,self.pin)
    def verify_current(self,**kw):return witness.verify_current(self.db,self.pin,**kw)
    def prepare(self,**kw):return witness.prepare(self.db,self.pin,**kw)
    def commit(self,**kw):return witness.commit(self.db,self.pin,**kw)


TASK=dict(id='task',base_sha256='1'*64,allow_paths=['noemaforge/src'],required_gates=['gate'],immutable_tests=True)
GRANT=dict(id='grant',task_id='task',mode=accounting.MODE,owner_grant_sha256='2'*64,
           max_implementer_calls=2,max_reviewer_calls=2,max_claude_estimated_usd='10')
RESERVE=dict(id='call-1',grant_id='grant',role='implementer',exe_sha256=accounting.PINS['implementer'],claude_estimate_cap_usd='1')
SCOPE=physical.FenceScope('lease-1','broker','task','call-1','implementer','3'*64,'4'*64,'5'*64)


class WriterTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.root=Path(td.name).resolve()
        for name in ('db','ledger','claims','witness'):(self.root/name).mkdir()
        self.path=self.root/'db'/'pipeline_registry.sqlite'
        self.db=self.connect(self.path);self.db.execute(LEASE);self.db.execute(EVENT)
        self.s=sup.Supervisor(self.root/'ledger');self.raw=self.s.ledger;self.raw.path.write_bytes(b'')
        self.claims=self.root/'claims';self.lock=threading.Lock()
        self.wdb=self.connect(self.root/'witness'/'state.sqlite')
        self.pin=witness.WitnessPin('a'*64,'b'*64,self.observe().digest);witness.provision(self.wdb,self.pin)
        self.endpoint=Endpoint(self.wdb,self.pin);self.client=self.new_client()
        with self.raw.lease():self.w=writers.WitnessedWriters(supervisor=self.s,client=self.client,claim_root=self.claims)

    def connect(self,path):
        c=sqlite3.connect(path,isolation_level=None);self.addCleanup(c.close)
        c.execute('PRAGMA synchronous=FULL');c.execute('PRAGMA journal_mode=WAL');return c

    def files(self):return self.raw.path.read_bytes(),tuple((p.name,p.read_bytes()) for p in self.claims.iterdir())
    def observe(self):return transitions.observe(self.db,read_files=self.files)
    def new_client(self,**kw):return transitions.WitnessedTransitions(**dict(endpoint=self.endpoint,pin=self.pin,database=str(self.path),barrier=lambda:self.lock,read_files=self.files)|kw)
    def head(self):return self.endpoint.inspect()
    def code(self,code,fn,*a,**kw):
        with self.assertRaisesRegex(ValueError,'^'+code+'$'):return fn(*a,**kw)
    def append(self,kind,payload):
        with self.s.ledger.lease():return self.s.ledger.append(kind,payload)
    def lab(self,kind,payload):
        # Synthetic accounting only: no grant verification/issuance or transport.
        with patch.dict(sup.POLICY,provider_execution_enabled=True,trusted_native_adapter_attested=True),self.s.ledger.lease():
            return self.s._append_lab_event_locked(kind,payload)
    def opened(self,*,reservation=True):
        self.append('REGISTER',TASK)
        if reservation:self.lab('LAB_GRANT',GRANT);self.lab('LAB_RESERVE',RESERVE)
        self.client.acquire(self.db,operation_id='acquire',owner='broker',task_id='task',lease_id='lease-1')
        return self.client.reserve(self.db,operation_id='open',scope=SCOPE)
    def claim(self,ticket,**kw):
        with self.s.ledger.lease():return self.w.claim(**dict(ticket=ticket,owner_grant_sha256='2'*64,checkpoint=lambda:None,retain=lambda **_:None)|kw)

    def test_missing_lease_refused_before_prepare(self):
        old=self.head();self.code('WRITERS_SUPERVISOR_LEASE_REQUIRED',self.s.ledger.append,'REGISTER',TASK)
        self.assertEqual(self.head(),old);self.append('REGISTER',TASK)

    def test_reentrant_lease_refused(self):
        def nested():
            with self.s.ledger.lease(): pass
        with self.s.ledger.lease():
            self.code('WRITERS_LEASE_REENTRY',nested)
            self.s.ledger.append('REGISTER',TASK)
        self.assertEqual(self.head().generation,1)

    def test_uncertain_lease_teardown_faults_client(self):
        @contextmanager
        def uncertain():
            yield
            raise ValueError('LEASE_CLOSE_UNCERTAIN')
        def run():
            with self.s.ledger.lease():pass
        with patch.object(self.raw,'lease',uncertain):self.code('LEASE_CLOSE_UNCERTAIN',run)
        self.code('WRITERS_UNAVAILABLE',self.s.state)

    def test_other_thread_cannot_use_lease(self):
        errors=[]
        def work():
            try:self.s.ledger.append('REGISTER',TASK)
            except BaseException as e:errors.append(str(e))
        with self.s.ledger.lease():
            thread=threading.Thread(target=work);thread.start();thread.join()
        self.assertEqual(errors,['WRITERS_SUPERVISOR_LEASE_REQUIRED']);self.assertEqual(self.head().generation,0)

    def test_authority_cannot_mix_legacy_and_witnessed_ledger(self):
        from nw_native_cli_authority import NativeHostAuthority
        args=dict(trusted_key=b'x'*32,load_grant=lambda _:None,attestor=object(),claim_root=self.claims)
        self.code('LAB_AUTHORITY_WITNESSED_WRITERS_REQUIRED',NativeHostAuthority,self.s,**args)
        self.code('LAB_AUTHORITY_WITNESSED_WRITERS_SCOPE',NativeHostAuthority,self.s,witnessed_writers=self.w,**args)
        self.s.ledger=self.raw
        authority=NativeHostAuthority(self.s,**args)
        self.s.ledger=self.w._view
        self.code('LAB_AUTHORITY_WITNESSED_WRITERS_REQUIRED',authority._check_writers_binding)

    def test_existing_ledger_api_and_semantic_replay(self):
        self.assertEqual(self.s.state()['event_count'],0)
        self.append('REGISTER',TASK);self.append('PAUSE',dict(id='task',reason='test'));self.append('RESUME',dict(id='task'))
        self.assertEqual(self.s.state()['tasks']['task']['status'],'PENDING')
        self.assertEqual(self.head().generation,3);self.assertEqual(self.head().state_sha256,self.observe().digest.digest())

    def test_duplicate_task_denied_before_prepare(self):
        self.append('REGISTER',TASK);old=self.head();raw=self.raw.path.read_bytes()
        self.code('DUPLICATE_TASK',self.append,'REGISTER',TASK)
        self.assertEqual(self.head(),old);self.assertEqual(self.raw.path.read_bytes(),raw)

    def test_lab_policy_remains_disabled(self):
        self.append('REGISTER',TASK);old=self.head()
        self.code('PROVIDER_DISPATCH_POLICY_DISABLED',self.append,'LAB_GRANT',GRANT)
        self.assertEqual(self.head(),old)

    def test_actual_lab_preview_append_and_replay(self):
        self.append('REGISTER',TASK);self.lab('LAB_GRANT',GRANT);self.lab('LAB_RESERVE',RESERVE)
        self.assertEqual(self.s.state()['lab_accounting']['calls']['call-1']['outcome'],'UNKNOWN_RESERVED')
        self.assertEqual(self.head().generation,3)

    def test_semantically_invalid_reserve_cannot_be_blessed(self):
        self.append('REGISTER',TASK);self.lab('LAB_GRANT',GRANT);old=self.head()
        with patch.dict(sup.POLICY,provider_execution_enabled=True,trusted_native_adapter_attested=True):
            self.code('LAB_EXE_IDENTITY_DRIFT',self.append,'LAB_RESERVE',dict(RESERVE,exe_sha256='f'*64))
        self.assertEqual(self.head(),old)

    def test_prepare_ack_loss_never_appends(self):
        prepare=self.endpoint.prepare
        def lost(**kw):prepare(**kw);raise ValueError('LOST_PREPARE')
        with patch.object(self.endpoint,'prepare',side_effect=lost):self.code('LOST_PREPARE',self.append,'REGISTER',TASK)
        self.assertEqual(self.raw.path.read_bytes(),b'');self.assertIsNotNone(self.head().pending_operation)
        self.code('WRITERS_UNAVAILABLE',self.s.state)

    def test_commit_loss_leaves_actual_ledger_and_pending(self):
        with patch.object(self.endpoint,'commit',side_effect=ValueError('LOST_COMMIT')):self.code('LOST_COMMIT',self.append,'REGISTER',TASK)
        self.assertEqual(len(self.raw.read()),1);self.assertIsNotNone(self.head().pending_operation)
        self.code('WRITERS_UNAVAILABLE',self.s.state)
        self.code('WITNESS_PENDING_RECOVERY_REQUIRED',self.new_client().active_snapshot,self.db)

    def test_legacy_append_detected_not_authorized(self):
        self.raw.append('REGISTER',TASK)
        self.code('WITNESS_STATE_DRIFT',self.s.state)

    def test_scope_and_no_double_attach(self):
        self.code('WRITERS_SUPERVISOR_REQUIRED',writers.WitnessedWriters,supervisor=self.s,client=self.client,claim_root=self.claims)
        self.code('WRITERS_SCOPE_DRIFT',self.w.require_bound,claim_root=self.root/'other')
        self.s.ledger=self.raw;self.code('WRITERS_UNAVAILABLE',self.w.read)

    def test_attach_requires_actual_raw_lease(self):
        self.s.ledger=self.raw
        old=self.head()
        self.code('LEDGER_LEASE_REQUIRED',writers.WitnessedWriters,supervisor=self.s,
                  client=self.new_client(),claim_root=self.claims)
        self.assertIs(self.s.ledger,self.raw);self.assertEqual(self.head(),old)

    def test_mismatched_collector_root_refused(self):
        self.s.ledger=self.raw
        other=self.root/'other';other.mkdir();(other/'not-a-claim').write_bytes(b'x')
        with self.raw.lease():
            self.code('WRITERS_CLAIM_SCOPE',writers.WitnessedWriters,supervisor=self.s,client=self.new_client(),claim_root=other)
        self.assertIs(self.s.ledger,self.raw);self.assertEqual(self.head().generation,0)

    def test_no_missing_ledger_initialization(self):
        self.s.ledger=self.raw;self.raw.path.unlink()
        with self.raw.lease(), self.assertRaises(FileNotFoundError):
            writers.WitnessedWriters(supervisor=self.s,client=self.new_client(),claim_root=self.claims)
        self.assertFalse(self.raw.path.exists());self.assertEqual(self.head().generation,0)

    def test_claim_actual_writer_and_guard_before_commit(self):
        ticket=self.opened();order=[];commit=self.endpoint.commit
        def checked_commit(**kw):order.append('commit');return commit(**kw)
        with patch.object(self.endpoint,'commit',side_effect=checked_commit):
            p=self.claim(ticket,checkpoint=lambda:order.append('verify'),retain=lambda **_:order.append('retain'))
        self.assertEqual(order,['verify','retain','verify','commit'])
        self.assertEqual(p,self.claims/'call-1.claim.json');self.assertEqual(self.head().generation,6)
        self.assertEqual(self.head().state_sha256,self.observe().digest.digest())
        self.client.bind_root(self.db,operation_id='bind',ticket=ticket,pid=123,creation_ticks=456)
        self.client.complete(self.db,operation_id='close',ticket=ticket,pid=123,creation_ticks=456,exit_code=0,total=2,terminated=2)
        self.assertEqual(self.head().generation,8)

    def test_claim_without_reservation_denied_before_prepare(self):
        ticket=self.opened(reservation=False);old=self.head()
        self.code('WRITERS_CLAIM_RESERVATION',self.claim,ticket)
        self.assertEqual(self.head(),old);self.assertEqual(list(self.claims.iterdir()),[])

    def test_wrong_grant_denied_before_prepare(self):
        ticket=self.opened();old=self.head();self.code('WRITERS_CLAIM_GRANT',self.claim,ticket,owner_grant_sha256='6'*64)
        self.assertEqual(self.head(),old);self.assertFalse(list(self.claims.iterdir()))

    def test_wrong_ticket_denied_before_prepare(self):
        ticket=self.opened();old=self.head();self.code('WRITERS_CLAIM_OPEN_REQUIRED',self.claim,replace(ticket,nonce=b'x'*32))
        self.assertEqual(self.head(),old);self.assertFalse(list(self.claims.iterdir()))

    def test_bound_cannot_create_claim(self):
        ticket=self.opened();self.client.bind_root(self.db,operation_id='bind',ticket=ticket,pid=123,creation_ticks=456);old=self.head()
        self.code('WRITERS_CLAIM_OPEN_REQUIRED',self.claim,ticket);self.assertEqual(self.head(),old)

    def test_retain_failure_after_write_keeps_pending_and_open(self):
        ticket=self.opened()
        def fail(**_):raise ValueError('RETAIN_FAILED')
        self.code('RETAIN_FAILED',self.claim,ticket,retain=fail)
        self.assertTrue((self.claims/'call-1.claim.json').is_file());self.assertIsNotNone(self.head().pending_operation)
        self.code('WITNESS_PENDING_RECOVERY_REQUIRED',self.new_client().verify_fence,self.db,ticket=ticket,bound=False)

    def test_postcheck_failure_keeps_pending(self):
        ticket=self.opened();n=0
        def check():
            nonlocal n;n+=1
            if n==2:raise ValueError('GUARD_DRIFT')
        self.code('GUARD_DRIFT',self.claim,ticket,checkpoint=check);self.assertIsNotNone(self.head().pending_operation)

    def test_claim_commit_loss_never_replay(self):
        ticket=self.opened()
        with patch.object(self.endpoint,'commit',side_effect=ValueError('LOST_COMMIT')):self.code('LOST_COMMIT',self.claim,ticket)
        self.assertTrue((self.claims/'call-1.claim.json').exists());self.assertIsNotNone(self.head().pending_operation)
        self.code('WRITERS_UNAVAILABLE',self.claim,ticket)

    def test_claim_replay_before_prepare(self):
        ticket=self.opened();self.claim(ticket);old=self.head();self.code('LAB_LAUNCH_ALREADY_CLAIMED',self.claim,ticket);self.assertEqual(self.head(),old)

    def test_rolled_back_claim_detected(self):
        ticket=self.opened();p=self.claim(ticket);p.unlink();self.code('WITNESS_STATE_DRIFT',self.s.state)

    def test_new_claim_with_mixed_ledger_mutation_denied(self):
        ticket=self.opened();real=grant.claim_launch
        def mixed(*a,**kw):
            result=real(*a,**kw);self.raw.append('PAUSE',dict(id='task',reason='mixed'));return result
        with patch.object(grant,'claim_launch',side_effect=mixed):self.code('TRANSITION_LEDGER_DRIFT',self.claim,ticket)
        self.assertIsNotNone(self.head().pending_operation)


if __name__=='__main__':unittest.main()
