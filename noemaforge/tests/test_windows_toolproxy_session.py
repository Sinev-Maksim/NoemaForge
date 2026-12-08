"""Exercise exact H55 boundary/preflight and real disposable SQLite state.

Native Win32 observations and canonical caps/epoch API calls are test doubles.
These tests do not attest Windows, actual HMAC, owner approval or dispatch.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sqlite3
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import pipeline_lease_atomic as lease
import windows_toolproxy_ipc as ipc
import windows_toolproxy_preflight as preflight
import windows_toolproxy_role_boundary as rb
import windows_toolproxy_session as session

LEASE_SCHEMA = "CREATE TABLE llm_leases (lease_id TEXT PRIMARY KEY, owner TEXT NOT NULL, task_id TEXT NOT NULL, priority INTEGER NOT NULL, state TEXT NOT NULL, acquired_at TEXT NOT NULL, expires_at TEXT NOT NULL, updated_at TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}')"
EVENT_SCHEMA = "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, ts TEXT NOT NULL, event_type TEXT NOT NULL, payload TEXT NOT NULL)"
SID = 'S-1-15-2-1-2-3-4-5-6-7'
DIGEST = 'a' * 64
TOKEN = '12345678-1234-4234-8234-123456789abc.' + 'x'*32


class SessionTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / 'pipeline_registry.sqlite'
        self.tokens = self.root / 'tokens'; self.tokens.mkdir()
        self.contracts = self.root / 'contracts'
        (self.contracts/'epochs'/'epoch-1').mkdir(parents=True)
        self.marker = self.contracts/'epochs'/'current_epoch.txt'
        self.marker.write_text('epoch-1')
        self.record = {'token_id': TOKEN.split('.')[0], 'epoch_id': 'epoch-1',
                       'issued_to': {'role':'implementer','run_id':'run-1','project_id':'project-1'},
                       'expires_at': (datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat(),
                       'caps': [{'action':'fs.read'}, {'action':'roadmap.list'}]}
        (self.tokens/(self.record['token_id']+'.json')).write_text(json.dumps(self.record))
        self.scope = preflight.BoundScope('implementer','run-1','project-1','task-1',
                                          'stream-1','epoch-1','lease-1','broker-1','fs.read')
        self.conn = sqlite3.connect(self.db, timeout=5); self.addCleanup(self.conn.close)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute(LEASE_SCHEMA); self.conn.execute(EVENT_SCHEMA); self.conn.commit()
        lease.acquire(self.conn, owner='broker-1', task_id='task-1', lease_id='lease-1')
        self.native = mock.Mock()
        self.native.process_identity.return_value = (123,456)
        self.native.peer_identity.return_value = (123,789)
        self.native.create_pipe.return_value = (101,DIGEST)
        self.native.readback.return_value = DIGEST
        self.boundary = self.make_boundary()
        self.pipe = mock.Mock(); self.pipe.fileno.return_value = 101
        self.frame = ipc.encode_frame({'action':'fs.read','meta':{'stream_id':'present'}})
        self.verify = mock.patch.object(preflight,'verify_token',side_effect=self.verify_fixture)
        self.verify_mock = self.verify.start(); self.addCleanup(self.verify.stop)
        for name, effect in [('current_epoch_id',lambda root: self.marker.read_text().strip()),
                             ('current_epoch_dir',lambda root: str(self.contracts/'epochs'/self.marker.read_text().strip()))]:
            patch = mock.patch.object(preflight,name,side_effect=effect)
            patch.start(); self.addCleanup(patch.stop)

    def verify_fixture(self, directory, token):
        return (True,self.record,'ok') if (directory,token)==(str(self.tokens),TOKEN) else (False,None,'fixture_reject')

    def make_boundary(self):
        with mock.patch.object(rb,'_NativeRolePipe',return_value=self.native):
            b = rb.RolePipeBoundary(role='implementer',role_sid=SID,process_handle=21,job_handle=22)
        b.create_instance(ipc.new_pipe_address(),first=True,buffer_bytes=8192)
        return b

    def new(self, **kw):
        return session.BoundDenySession(**{'boundary':self.boundary,'connection':self.pipe,
            'scope':self.scope,'token':TOKEN,'tokens_dir':self.tokens,'contracts_root':self.contracts,
            'lease_db':self.db,**kw})

    def run_claim(self, **kw):
        return self.new(**kw).consume_after_handshake(self.frame)

    def meta(self):
        return json.loads(self.conn.execute("SELECT metadata FROM llm_leases WHERE lease_id='lease-1'").fetchone()[0])

    def events(self):
        return [json.loads(p) for (p,) in self.conn.execute('SELECT payload FROM events WHERE event_type=?',(session.EVENT,))]

    def no_claim(self):
        self.assertNotIn(session.CLAIM_KEY,self.meta()); self.assertFalse(self.events())

    def test_exact_session_records_no_dispatch(self):
        self.assertEqual(self.run_claim(),session.MATCH)
        claim=self.meta()[session.CLAIM_KEY]
        self.assertEqual(set(claim),{'scope_peer_sha256','role','action'})
        self.assertRegex(claim['scope_peer_sha256'],r'^[0-9a-f]{64}$')
        self.assertEqual(self.events(),[{'lease_id':'lease-1',**claim}])
        self.assertEqual(claim['role'],'implementer');self.assertEqual(claim['action'],'fs.read')
        self.assertNotIn(TOKEN,str(self.events()));self.assertNotIn(SID,str(self.events()))
        self.assertEqual(self.native.readback.call_count,4)
        self.assertFalse(ipc.handle_request_frame(self.frame)['ok'])

    def test_same_object_replay(self):
        obj=self.new();self.assertEqual(obj.consume_after_handshake(self.frame),session.MATCH)
        self.assertEqual(obj.consume_after_handshake(self.frame),'SESSION_ALREADY_CONSUMED');self.assertEqual(len(self.events()),1)

    def test_fresh_session_reconnect_replay(self):
        self.assertEqual(self.run_claim(),session.MATCH)
        new_pipe=mock.Mock();new_pipe.fileno.return_value=102
        self.assertEqual(self.run_claim(connection=new_pipe,boundary=self.make_boundary()),'SESSION_LEASE_REPLAY')
        self.assertEqual(len(self.events()),1)

    def test_durable_claim_after_connection_reopen(self):
        self.assertEqual(self.run_claim(),session.MATCH)
        with closing(sqlite3.connect(self.db)) as other:
            record=json.loads(other.execute("SELECT metadata FROM llm_leases WHERE lease_id='lease-1'").fetchone()[0])
            self.assertIn(session.CLAIM_KEY,record)
        self.assertEqual(self.run_claim(),'SESSION_LEASE_REPLAY')

    def test_metadata_loss_audit_still_denies(self):
        self.assertEqual(self.run_claim(),session.MATCH)
        self.conn.execute("UPDATE llm_leases SET metadata='{}'");self.conn.commit()
        self.assertEqual(self.run_claim(),'SESSION_LEASE_REPLAY')

    def test_audit_loss_metadata_still_denies(self):
        self.assertEqual(self.run_claim(),session.MATCH)
        self.conn.execute('DELETE FROM events WHERE event_type=?',(session.EVENT,));self.conn.commit()
        self.assertEqual(self.run_claim(),'SESSION_LEASE_REPLAY')

    def test_corrupt_matching_audit_fails_closed(self):
        self.conn.execute('INSERT INTO events(run_id,ts,event_type,payload) VALUES(?,?,?,?)',('_runtime','now',session.EVENT,'bad json'));self.conn.commit()
        self.assertEqual(self.run_claim(),'SESSION_STATE_UNAVAILABLE')
        self.assertNotIn(session.CLAIM_KEY,self.meta())

    def test_same_session_concurrent(self):
        obj=self.new();barrier=threading.Barrier(8)
        def attempt(_):
            barrier.wait(timeout=5);return obj.consume_after_handshake(self.frame)
        with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(attempt,range(8)))
        self.assertEqual(results.count(session.MATCH),1);self.assertEqual(results.count('SESSION_ALREADY_CONSUMED'),7)
        self.assertEqual(len(self.events()),1)

    def test_distinct_sessions_concurrent(self):
        objects=[self.new() for _ in range(8)];barrier=threading.Barrier(8)
        def attempt(obj):
            barrier.wait(timeout=5);return obj.consume_after_handshake(self.frame)
        with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(attempt,objects))
        self.assertEqual(results.count(session.MATCH),1);self.assertEqual(results.count('SESSION_LEASE_REPLAY'),7)
        self.assertEqual(len(self.events()),1)

    def test_replay_different_allowed_action(self):
        self.assertEqual(self.run_claim(),session.MATCH)
        obj=self.new(scope=replace(self.scope,action='roadmap.list'))
        frame=ipc.encode_frame({'action':'roadmap.list','meta':{'stream_id':'present'}})
        self.assertEqual(obj.consume_after_handshake(frame),'SESSION_LEASE_REPLAY')

    def test_exec_never_claimed(self):
        obj=self.new(scope=replace(self.scope,action='exec.run'))
        frame=ipc.encode_frame({'action':'exec.run','meta':{'stream_id':'present'}})
        self.assertEqual(obj.consume_after_handshake(frame),'SESSION_WIRE_SCOPE_REJECTED');self.no_claim()

    def test_wrong_action_or_unredacted_meta_rejected(self):
        for req in [{'action':'roadmap.list','meta':{'stream_id':'present'}},
                    {'action':'fs.read','meta':{'stream_id':'stream-1'}},
                    {'action':'fs.read','meta':{'stream_id':'present','role':'implementer'}},
                    {'action':'fs.read','meta':{'stream_id':'present'},'token':TOKEN},
                    {'action':'fs.read','meta':{'stream_id':'present'},'args':{}},
                    {'action':'fs.read'}]:
            with self.subTest(req=req):
                self.assertEqual(self.new().consume_after_handshake(ipc.encode_frame(req)),'SESSION_WIRE_SCOPE_REJECTED')
        self.no_claim()

    def test_bad_frame_consumes_local_attempt(self):
        obj=self.new();self.assertEqual(obj.consume_after_handshake(b'bad'),'SESSION_FRAME_REJECTED')
        self.assertEqual(obj.consume_after_handshake(self.frame),'SESSION_ALREADY_CONSUMED');self.no_claim()

    def test_oversize_and_nonbytes(self):
        for frame in (b'x'*4097,bytearray(self.frame),None):
            self.assertEqual(self.new().consume_after_handshake(frame),'SESSION_FRAME_REJECTED')
        self.no_claim()

    def test_wrong_role_refused(self):
        with self.assertRaisesRegex(ValueError,'SESSION_ROLE_MISMATCH'):self.new(scope=replace(self.scope,role='reviewer'))
        self.no_claim()

    def test_fake_boundary_refused(self):
        with self.assertRaisesRegex(ValueError,'SESSION_TRUSTED_BINDING_REQUIRED'):self.new(boundary=mock.Mock())
        self.no_claim()

    def test_handle_drift(self):
        obj=self.new();self.pipe.fileno.return_value=102
        self.assertEqual(obj.consume_after_handshake(self.frame),'SESSION_PEER_DRIFT');self.no_claim()

    def test_pid_reuse_rejected_by_exact_boundary(self):
        self.native.process_identity.return_value=(123,457)
        self.assertEqual(self.run_claim(),'SESSION_STATE_UNAVAILABLE');self.no_claim()

    def test_acl_drift_rejected_by_exact_boundary(self):
        self.native.readback.return_value='b'*64
        self.assertEqual(self.run_claim(),'SESSION_STATE_UNAVAILABLE');self.no_claim()

    def test_postcommit_peer_drift_burns_claim(self):
        self.native.readback.side_effect=[DIGEST,DIGEST,DIGEST,'b'*64]
        self.assertEqual(self.run_claim(),'SESSION_STATE_UNAVAILABLE')
        self.assertIn(session.CLAIM_KEY,self.meta());self.assertEqual(len(self.events()),1)
        self.native.readback.side_effect=None;self.native.readback.return_value=DIGEST
        self.assertEqual(self.run_claim(),'SESSION_LEASE_REPLAY')

    def test_precommit_peer_drift_rolls_back(self):
        self.native.readback.side_effect=[DIGEST,DIGEST,'b'*64]
        self.assertEqual(self.run_claim(),'SESSION_STATE_UNAVAILABLE');self.no_claim()

    def test_epoch_drift(self):
        self.marker.write_text('epoch-2')
        self.assertEqual(self.run_claim(),'SESSION_CANONICAL_STATE_REJECTED');self.no_claim()

    def test_bad_token_or_revoked_token(self):
        self.assertEqual(self.run_claim(token=TOKEN[:-1]+'y'),'SESSION_CANONICAL_STATE_REJECTED');self.no_claim()
        self.verify_mock.side_effect=None;self.verify_mock.return_value=(False,None,'revoked')
        self.assertEqual(self.run_claim(),'SESSION_CANONICAL_STATE_REJECTED');self.no_claim()

    def test_wrong_lease_owner(self):
        self.assertEqual(self.run_claim(scope=replace(self.scope,lease_owner='other')),'SESSION_CANONICAL_STATE_REJECTED');self.no_claim()

    def test_replaced_lease(self):
        lease.finish(self.conn,lease_id='lease-1');lease.acquire(self.conn,owner='broker-1',task_id='task-1',lease_id='lease-2')
        self.assertEqual(self.run_claim(),'SESSION_CANONICAL_STATE_REJECTED');self.no_claim()

    def test_expired_lease(self):
        self.conn.execute("UPDATE llm_leases SET acquired_at='2000-01-01T00:00:00Z',expires_at='2000-01-02T00:00:00Z'");self.conn.commit()
        self.assertEqual(self.run_claim(),'SESSION_CANONICAL_STATE_REJECTED');self.no_claim()

    def test_ambiguous_lease(self):
        self.conn.execute("INSERT INTO llm_leases SELECT 'lease-2',owner,task_id,priority,state,acquired_at,expires_at,updated_at,metadata FROM llm_leases");self.conn.commit()
        self.assertEqual(self.run_claim(),'SESSION_CANONICAL_STATE_REJECTED');self.no_claim()

    def test_audit_failure_rolls_back_metadata(self):
        self.conn.execute("CREATE TRIGGER reject_claim BEFORE INSERT ON events WHEN NEW.event_type='llm_lease_diagnostic_claimed' BEGIN SELECT RAISE(ABORT,'test'); END");self.conn.commit()
        self.assertEqual(self.run_claim(),'SESSION_STATE_UNAVAILABLE');self.no_claim()

    def test_missing_db_not_created(self):
        missing=self.root/'missing.sqlite'
        self.assertEqual(self.run_claim(lease_db=missing),'SESSION_STATE_UNAVAILABLE');self.assertFalse(missing.exists());self.no_claim()

    def test_expired_session(self):
        obj=self.new();obj._deadline=time.monotonic()-1
        self.assertEqual(obj.consume_after_handshake(self.frame),'SESSION_EXPIRED');self.no_claim()

    def test_invalid_ttl(self):
        for ttl in (0,-1,True,31,float('nan'),float('inf'),10**1000):
            with self.subTest(ttl=ttl), self.assertRaisesRegex(ValueError,'SESSION_TTL_INVALID'):self.new(ttl_seconds=ttl)
        self.no_claim()

    def test_lock_unavailable(self):
        with closing(sqlite3.connect(self.db)) as other:
            other.execute('BEGIN IMMEDIATE')
            try:self.assertEqual(self.run_claim(),'SESSION_STATE_UNAVAILABLE')
            finally:other.rollback()
        self.no_claim()


if __name__ == '__main__':unittest.main()
