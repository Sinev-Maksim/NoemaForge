"""Run actual HMAC/framing/server loop and canonical state on disposable data.

The local duplex connection replaces the native listener, and Win32 kernel
observations are mocked. These are not AppContainer qualification tests.
"""
from dataclasses import replace
from multiprocessing import Pipe
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import sqlite3
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import caps
import pipeline_lease_atomic as lease
import windows_toolproxy_ipc as ipc
import windows_toolproxy_preflight as preflight
import windows_toolproxy_role_boundary as rb
import windows_toolproxy_session as session
from windows_toolproxy_canonical_server import CanonicalRoleDenyServer


LEASE_SCHEMA = "CREATE TABLE llm_leases (lease_id TEXT PRIMARY KEY, owner TEXT NOT NULL, task_id TEXT NOT NULL, priority INTEGER NOT NULL, state TEXT NOT NULL, acquired_at TEXT NOT NULL, expires_at TEXT NOT NULL, updated_at TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}')"
EVENT_SCHEMA = "CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, ts TEXT NOT NULL, event_type TEXT NOT NULL, payload TEXT NOT NULL)"
SID = 'S-1-15-2-1-2-3-4-5-6-7'
DIGEST = 'a' * 64
FIXED = {'action': 'fs.read', 'meta': {'stream_id': 'present'}}
DENY = 'WINDOWS_TOOLPROXY_FAIL_CLOSED'
REJECT = 'SESSION_REJECTED_NO_DISPATCH'


class LocalListener:
    def __init__(self, server, connections):
        self.server = server
        self.connections = list(connections)
        self.closed = False

    def accept(self, cancelled=None):
        if self.connections:
            return self.connections.pop(0)
        self.server._stop.set()
        raise OSError('fixture exhausted')

    def close(self):
        self.closed = True
        for conn in self.connections:
            conn.close()
        self.connections.clear()


class CanonicalServerTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.contracts = self.root / 'contracts'
        (self.contracts / 'epochs' / 'epoch-1').mkdir(parents=True)
        self.marker = self.contracts / 'epochs' / 'current_epoch.txt'
        self.marker.write_text('epoch-1', encoding='utf-8')
        self.tokens = self.root / 'tokens'
        self.scope = preflight.BoundScope('implementer', 'run-1', 'project-1',
            'task-1', 'stream-1', 'epoch-1', 'lease-1', 'broker-1', 'fs.read')
        with mock.patch.dict(os.environ, {'NOEMAFORGE_CONTRACTS_ROOT': str(self.contracts)}):
            self.token = caps.issue_token(str(self.tokens),
                {'role': 'implementer', 'run_id': 'run-1', 'project_id': 'project-1'},
                [{'action': 'fs.read'}], ttl_sec=600)
        self.token_record = self.tokens / (self.token.split('.')[0] + '.json')
        self.db = self.root / 'pipeline_registry.sqlite'
        self.sql = sqlite3.connect(self.db, timeout=5)
        self.addCleanup(self.sql.close)
        self.sql.execute('PRAGMA journal_mode=WAL')
        self.sql.execute(LEASE_SCHEMA); self.sql.execute(EVENT_SCHEMA); self.sql.commit()
        lease.acquire(self.sql, owner='broker-1', task_id='task-1', lease_id='lease-1')
        self.native = mock.Mock()
        self.native.process_identity.return_value = (123, 456)
        self.native.peer_identity.return_value = (123, 789)
        self.native.create_pipe.return_value = (101, DIGEST)
        self.native.readback.return_value = DIGEST

    def server(self, **kw):
        with mock.patch.object(rb, '_NativeRolePipe', return_value=self.native):
            boundary = rb.RolePipeBoundary(role='implementer', role_sid=SID,
                                          process_handle=21, job_handle=22)
        srv = CanonicalRoleDenyServer(**{'boundary': boundary, 'scope': self.scope,
            'token': self.token, 'tokens_dir': self.tokens, 'contracts_root': self.contracts,
            'lease_db': self.db, 'handshake_timeout': 1.0, 'io_timeout': 3.0, **kw})
        boundary.create_instance(srv.address, first=True, buffer_bytes=8192)
        return srv

    def exchange(self, srv, frames, *, wrong_key=False):
        # Real local message connections, real server thread and mutual HMAC.
        pairs = [Pipe(duplex=True) for _ in frames]
        listener = LocalListener(srv, [a for a, _ in pairs])
        srv._listener = listener
        srv._thread = threading.Thread(target=srv._serve, daemon=True)
        srv._thread.start()
        responses = []
        try:
            for (_, client), frame in zip(pairs, frames):
                if wrong_key:
                    with self.assertRaises((ipc.HandshakeFailed, ipc.IpcTimeout)):
                        ipc.client_handshake(client, b'\x00' * ipc.AUTHKEY_BYTES, 2.0)
                else:
                    ipc.client_handshake(client, srv.authkey, 2.0)
                    client.send_bytes(frame)
                    responses.append(ipc.decode_frame(ipc.recv_bounded(client, 65546, 5.0)))
                client.close()
            srv._thread.join(6.0)
            self.assertFalse(srv.running)
            self.assertTrue(listener.closed)
            self.assertTrue(srv.stop(join_timeout=1.0)['clean'])
        finally:
            for a, b in pairs:
                a.close(); b.close()
            srv.stop(join_timeout=2.0)
        return responses

    def codes(self, srv):
        return [r['code'] for r in srv.audit_snapshot()]

    def claim_count(self):
        return self.sql.execute('SELECT count(*) FROM events WHERE event_type=?',
                                (session.EVENT,)).fetchone()[0]

    def assert_deny(self, response):
        self.assertFalse(response['ok']); self.assertFalse(response['authorized'])
        self.assertEqual(response['code'], DENY)
        self.assertEqual(response['authorization_state'], 'BLOCKED')
        self.assertNotIn(self.token, json.dumps(response))

    def test_actual_handshake_claim_still_denied(self):
        srv = self.server()
        response, = self.exchange(srv, [ipc.encode_frame(FIXED)])
        self.assert_deny(response); self.assertEqual(self.claim_count(), 1)
        self.assertEqual(self.codes(srv), [session.MATCH, DENY])
        self.assertEqual(srv.stats()['denied'], 1)
        self.assertEqual({r['trace_id'] for r in srv.audit_snapshot()}, {response['trace_id']})
        self.assertGreaterEqual(self.native.readback.call_count, 4)
        self.assertNotIn(self.token, json.dumps(srv.audit_snapshot()))

    def test_two_connections_same_server_replay(self):
        srv = self.server(); frame = ipc.encode_frame(FIXED)
        responses = self.exchange(srv, [frame, frame])
        for response in responses: self.assert_deny(response)
        self.assertEqual(self.claim_count(), 1)
        self.assertEqual(self.codes(srv), [session.MATCH, DENY, REJECT, DENY])
        self.assertEqual(srv.stats()['connections'], 2)

    def test_new_server_same_lease_replay(self):
        for expected in (session.MATCH, REJECT):
            srv = self.server()
            self.assert_deny(self.exchange(srv, [ipc.encode_frame(FIXED)])[0])
            self.assertEqual(self.codes(srv), [expected, DENY])
        self.assertEqual(self.claim_count(), 1)

    def test_bad_hmac_never_calls_claim(self):
        srv = self.server()
        self.exchange(srv, [ipc.encode_frame(FIXED)], wrong_key=True)
        self.assertEqual(self.claim_count(), 0)
        self.assertEqual(srv.stats()['handshake_failures'], 1)
        self.assertNotIn(session.MATCH, self.codes(srv))

    def test_malformed_frame_no_observation(self):
        srv = self.server(); response, = self.exchange(srv, [b'bad'])
        self.assertEqual(response['error_class'], 'error')
        self.assertEqual(self.claim_count(), 0)
        self.assertNotIn(session.MATCH, self.codes(srv))

    def test_missing_stream_no_observation(self):
        srv = self.server(); response, = self.exchange(srv, [ipc.encode_frame({'action': 'fs.read'})])
        self.assertEqual(response['code'], 'missing_stream_id')
        self.assertEqual(self.claim_count(), 0)
        self.assertEqual(self.codes(srv), ['missing_stream_id'])

    def test_exec_never_claims(self):
        srv = self.server(); response, = self.exchange(srv, [ipc.encode_frame({'action': 'exec.run', 'meta': {'stream_id': 'present'}})])
        self.assert_deny(response); self.assertEqual(self.claim_count(), 0)
        self.assertEqual(self.codes(srv), [REJECT, DENY])

    def test_unredacted_request_does_not_claim(self):
        srv = self.server(); response, = self.exchange(srv, [ipc.encode_frame({**FIXED, 'token': self.token})])
        self.assert_deny(response); self.assertEqual(self.claim_count(), 0)
        self.assertNotIn(self.token, json.dumps(srv.audit_snapshot()))

    def test_wrong_action_no_claim(self):
        srv = self.server(); response, = self.exchange(srv, [ipc.encode_frame({'action': 'roadmap.list', 'meta': {'stream_id': 'present'}})])
        self.assert_deny(response); self.assertEqual(self.claim_count(), 0)
        self.assertEqual(self.codes(srv), [REJECT, DENY])

    def test_revoked_token_no_claim(self):
        srv = self.server(); self.token_record.unlink()
        self.assert_deny(self.exchange(srv, [ipc.encode_frame(FIXED)])[0])
        self.assertEqual(self.claim_count(), 0); self.assertEqual(self.codes(srv), [REJECT, DENY])

    def test_epoch_changed_no_claim(self):
        srv = self.server(); self.marker.write_text('epoch-2', encoding='utf-8')
        self.assert_deny(self.exchange(srv, [ipc.encode_frame(FIXED)])[0])
        self.assertEqual(self.claim_count(), 0); self.assertEqual(self.codes(srv), [REJECT, DENY])

    def test_lease_released_no_claim(self):
        srv = self.server(); lease.finish(self.sql, lease_id='lease-1')
        self.assert_deny(self.exchange(srv, [ipc.encode_frame(FIXED)])[0])
        self.assertEqual(self.claim_count(), 0); self.assertEqual(self.codes(srv), [REJECT, DENY])

    def test_peer_acl_drift_no_claim(self):
        srv = self.server(); self.native.readback.return_value = 'b' * 64
        self.assert_deny(self.exchange(srv, [ipc.encode_frame(FIXED)])[0])
        self.assertEqual(self.claim_count(), 0); self.assertEqual(self.codes(srv), [REJECT, DENY])

    def test_audit_failure_rolls_back_claim(self):
        srv = self.server()
        self.sql.execute("CREATE TRIGGER reject_claim BEFORE INSERT ON events WHEN NEW.event_type='llm_lease_diagnostic_claimed' BEGIN SELECT RAISE(ABORT,'test'); END")
        self.sql.commit()
        self.assert_deny(self.exchange(srv, [ipc.encode_frame(FIXED)])[0])
        self.assertEqual(self.claim_count(), 0)
        meta = json.loads(self.sql.execute('SELECT metadata FROM llm_leases').fetchone()[0])
        self.assertNotIn(session.CLAIM_KEY, meta)
        self.assertEqual(self.codes(srv), [REJECT, DENY])

    def test_observer_exception_cannot_replace_deny(self):
        srv = self.server()
        with mock.patch.object(srv, '_observe_authenticated_deny', side_effect=ValueError(self.token)):
            self.assert_deny(self.exchange(srv, [ipc.encode_frame(FIXED)])[0])
        self.assertEqual(self.claim_count(), 0)
        self.assertEqual(self.codes(srv), ['SESSION_OBSERVATION_FAILED', DENY])
        self.assertNotIn(self.token, json.dumps(srv.audit_snapshot()))

    def test_legacy_server_remains_deny_only(self):
        srv = ipc.WindowsToolProxyIpcServer(handshake_timeout=1.0, io_timeout=3.0)
        self.assert_deny(self.exchange(srv, [ipc.encode_frame(FIXED)])[0])
        self.assertEqual(self.claim_count(), 0); self.assertEqual(self.codes(srv), [DENY])

    def test_wrong_role_binding_rejected(self):
        with self.assertRaisesRegex(ValueError, 'CANONICAL_SERVER_BINDING_REQUIRED'):
            self.server(scope=replace(self.scope, role='reviewer'))

    def test_exec_scope_rejected(self):
        with self.assertRaisesRegex(ValueError, 'CANONICAL_SERVER_BINDING_REQUIRED'):
            self.server(scope=replace(self.scope, action='exec.run'))

    def test_server_address_drift_no_claim(self):
        srv = self.server(); srv._boundary._address = ipc.new_pipe_address()
        self.assert_deny(self.exchange(srv, [ipc.encode_frame(FIXED)])[0])
        self.assertEqual(self.claim_count(), 0)
        self.assertEqual(self.codes(srv), ['SESSION_CONNECTION_NOT_CURRENT', DENY])


if __name__ == '__main__':
    unittest.main()
