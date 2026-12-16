"""Disposable RPC fixtures; Linux peer credentials do not qualify Windows."""
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
import multiprocessing as mp
import os
from pathlib import Path
import socket
import sqlite3
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import nw_rollback_witness as w
import nw_rollback_snapshot as s
import nw_witness_endpoint as rpc
import nw_witnessed_transitions as transitions
from test_nw_rollback_snapshot import LEASE, EVENT

A = w.StateDigest('a'*64, 'b'*64, 'c'*64)
B = replace(A, database_sha256='d'*64)
PIN = w.WitnessPin('1'*64, '2'*64, A)
BROKER = rpc.PeerIdentity('test-broker', 'session-1')
SERVICE = rpc.PeerIdentity('test-witness', 'session-1')


def connect(path, *, create=False):
    uri = Path(path).resolve().as_uri() + ('?mode=rwc' if create else '?mode=rw')
    conn = sqlite3.connect(uri, uri=True, timeout=5, isolation_level=None)
    conn.execute('PRAGMA synchronous=FULL')
    return conn


def request(op, params, **extra):
    return rpc._encode(dict(version=rpc.VERSION, request_id='a'*32, witness_id=PIN.witness_id,
                            scope_sha256=PIN.scope_sha256, operation=op, params=params) | extra)


class EndpointTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.path = Path(td.name) / 'witness.sqlite'
        self.conn = connect(self.path, create=True); self.addCleanup(self.conn.close)
        w.provision(self.conn, PIN)
        self.observed = A; self.collects = 0; self.requests = 0
        self.service = rpc.WitnessService(connection=self.conn, pin=PIN, broker_peer=BROKER,
                                          collect_state=self.collect)
        self.client = self.new_client()

    def collect(self):
        self.collects += 1
        return self.observed

    def exchange(self, raw):
        self.requests += 1
        return self.service.handle(raw, authenticated_peer=BROKER)

    def new_client(self, exchange=None, peer=SERVICE):
        @contextmanager
        def channel():
            yield peer, exchange or self.exchange
        return rpc.WitnessEndpoint(pin=PIN, witness_peer=SERVICE, connect=channel)

    def code(self, code, fn, *args, **kw):
        with self.assertRaisesRegex(ValueError, '^'+code+'$'):
            fn(*args, **kw)

    def prepare(self):
        return self.client.prepare(current=A, generation=0, operation_id='op-1')

    def test_roundtrip(self):
        self.assertEqual(self.client.inspect().generation, 0)
        self.assertEqual(self.collects, 0)
        self.assertEqual(self.client.verify_current(current=A, generation=0), self.client.inspect())
        ticket = self.prepare()
        self.assertEqual(self.client.inspect().pending_operation, 'op-1')
        self.observed = B
        head = self.client.commit(ticket=ticket, after=B)
        self.assertEqual(head.generation, 1)
        self.assertEqual(head, self.client.verify_current(current=B, generation=1))
        self.assertEqual(self.collects, 4)
        # Only the ticket digest is persisted, not the live nonce.
        rows = self.conn.execute('SELECT payload FROM nw_rollback_events').fetchall()
        self.assertNotIn(ticket.nonce.hex(), repr(rows))

    def test_peer_checked_before_decode_and_collection(self):
        for peer in (None, SERVICE, {'principal': BROKER.principal, 'session': BROKER.session}):
            self.code('RPC_PEER_MISMATCH', self.service.handle, b'invalid', authenticated_peer=peer)
        self.assertEqual(self.collects, 0)
        self.assertEqual(self.client.inspect().generation, 0)

    def test_scope_and_request_fields(self):
        self.code('RPC_SCOPE_MISMATCH', self.service.handle,
                  request('inspect', {}, scope_sha256='f'*64), authenticated_peer=BROKER)
        self.code('RPC_BAD_REQUEST', self.service.handle,
                  request('inspect', {}, peer=asdict(BROKER)), authenticated_peer=BROKER)
        self.code('RPC_BAD_REQUEST', self.service.handle,
                  request('provision', {}), authenticated_peer=BROKER)
        self.assertEqual(self.collects, 0)

    def test_malformed_and_noncanonical(self):
        for raw in (b'', b'x'*(rpc.MAX_MESSAGE+1), b'{}', b'{"a":1,"a":2}', b'{"a": 1}',
                    b'{"a":1.0}', b'{"a":NaN}', b'{"a":-0}', b'{"a":1}\n', b'{"a":"\xff"}'):
            with self.subTest(length=len(raw)):
                self.code('RPC_BAD_REQUEST', self.service.handle, raw, authenticated_peer=BROKER)
        self.assertEqual(self.collects, 0)

    def test_invalid_params_and_generation(self):
        for params in ({'current': asdict(A), 'generation': True},
                       {'current': asdict(A), 'generation': -1},
                       {'current': {'database_sha256': 'x'}, 'generation': 0}):
            self.code('RPC_BAD_REQUEST', self.service.handle, request('verify_current', params),
                      authenticated_peer=BROKER)
        self.assertEqual(self.collects, 0)

    def test_no_provision(self):
        with closing(connect(self.path.parent/'empty.sqlite', create=True)) as empty:
            self.code('WITNESS_SCHEMA', rpc.WitnessService, connection=empty, pin=PIN,
                      broker_peer=BROKER, collect_state=self.collect)
            self.assertEqual(empty.execute('SELECT name FROM sqlite_master').fetchall(), [])

    def test_before_mismatch_has_no_prepare(self):
        self.observed = B
        self.code('RPC_COLLECTOR_MISMATCH', self.prepare)
        self.assertIsNone(self.client.inspect().pending_operation)
        self.code('RPC_CLIENT_FAULTED', self.prepare)
        self.code('RPC_SERVICE_FAULTED', self.new_client().prepare,
                  current=A, generation=0, operation_id='op-2')

    def test_after_mismatch_leaves_prepare_pending(self):
        ticket = self.prepare()
        self.code('RPC_COLLECTOR_MISMATCH', self.client.commit, ticket=ticket, after=B)
        self.assertEqual(self.client.inspect().pending_operation, 'op-1')
        self.assertEqual(self.client.inspect().generation, 0)

    def test_collector_failure_redacted(self):
        with patch.object(self.service, '_collect', side_effect=OSError('synthetic private path')):
            self.code('RPC_COLLECTOR_UNAVAILABLE', self.prepare)
        self.assertIsNone(self.client.inspect().pending_operation)

    def test_wrong_service_peer_faults_client(self):
        bad = self.new_client(peer=BROKER)
        self.code('RPC_PEER_MISMATCH', bad.verify_current, current=A, generation=0)
        self.code('RPC_CLIENT_FAULTED', bad.prepare, current=A, generation=0, operation_id='op-2')
        self.assertEqual(self.requests, 0)  # No data sent before peer verification.

    def test_replayed_response_rejected(self):
        captured = self.exchange(request('inspect', {}))
        client = self.new_client(lambda _: captured)
        self.code('RPC_RESPONSE_MISMATCH', client.inspect)
        self.code('RPC_CLIENT_FAULTED', client.prepare, current=A, generation=0, operation_id='op-2')

    def test_wrong_ack_fields_rejected(self):
        def exchange(raw):
            response = self.exchange(raw)
            reply = rpc._decode(response)
            reply['result']['generation'] = True
            return rpc._encode(reply)
        self.code('RPC_BAD_REQUEST', self.new_client(exchange).verify_current, current=A, generation=0)

    def test_channel_teardown_failure_after_prepare(self):
        @contextmanager
        def channel():
            yield SERVICE, self.exchange
            raise OSError('synthetic close failure')
        client = rpc.WitnessEndpoint(pin=PIN, witness_peer=SERVICE, connect=channel)
        with self.assertRaises(OSError):
            client.prepare(current=A, generation=0, operation_id='close-fail')
        self.code('RPC_CLIENT_FAULTED', client.prepare, current=A, generation=0, operation_id='another')
        self.assertEqual(self.requests, 1)
        self.assertEqual(self.client.inspect().pending_operation, 'close-fail')

    def test_channel_suppressed_error_not_success(self):
        @contextmanager
        def channel():
            def fail(_):
                raise TimeoutError('synthetic timeout')
            try:
                yield SERVICE, fail
            except TimeoutError:
                pass
        client = rpc.WitnessEndpoint(pin=PIN, witness_peer=SERVICE, connect=channel)
        self.code('RPC_CHANNEL_SUPPRESSED', client.prepare, current=A, generation=0, operation_id='suppressed')
        self.code('RPC_CLIENT_FAULTED', client.prepare, current=A, generation=0, operation_id='again')
        self.assertEqual(self.requests, 0)

    def test_prepare_ack_lost_no_retry(self):
        def lost(raw):
            self.exchange(raw)
            raise TimeoutError('synthetic lost acknowledgement')
        client = self.new_client(lost)
        with self.assertRaises(TimeoutError):
            client.prepare(current=A, generation=0, operation_id='lost')
        self.code('RPC_CLIENT_FAULTED', client.prepare, current=A, generation=0, operation_id='lost')
        self.assertEqual(self.requests, 1)
        self.assertEqual(self.client.inspect().pending_operation, 'lost')
        # Service restart does not reconstruct the lost ticket or clear pending.
        self.service = rpc.WitnessService(connection=self.conn, pin=PIN, broker_peer=BROKER,
                                          collect_state=self.collect)
        self.code('WITNESS_PENDING_RECOVERY_REQUIRED', self.new_client().prepare,
                  current=A, generation=0, operation_id='new')

    def test_commit_ack_lost_not_replayed(self):
        ticket = self.prepare(); self.observed = B
        def lost(raw):
            self.exchange(raw)
            raise TimeoutError('synthetic lost acknowledgement')
        client = self.new_client(lost)
        with self.assertRaises(TimeoutError):
            client.commit(ticket=ticket, after=B)
        self.code('RPC_CLIENT_FAULTED', client.commit, ticket=ticket, after=B)
        self.assertEqual(self.client.inspect().generation, 1)
        self.assertIsNone(self.client.inspect().pending_operation)
        self.code('WITNESS_TICKET_MISMATCH', self.new_client().commit, ticket=ticket, after=B)


# Linux test-only transport: kernel credentials for the connected peer, not
# identity fields in the RPC. The actual processes share a disposable UID;
# this is NOT proof of separate ACL/principal protection or a Windows endpoint.
def _peer(sock):
    pid, uid, gid = struct.unpack('3i', sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
    return rpc.PeerIdentity(f'uid:{uid}:gid:{gid}', f'pid:{pid}')


def _own_peer(pid):
    return rpc.PeerIdentity(f'uid:{os.getuid()}:gid:{os.getgid()}', f'pid:{pid}')


def _receive_exact(sock, count):
    data = bytearray()
    while len(data) < count:
        part = sock.recv(count-len(data))
        if not part:
            raise EOFError('peer closed')
        data.extend(part)
    return bytes(data)


def _receive(sock):
    size = int.from_bytes(_receive_exact(sock, 4), 'big')
    if not 0 < size <= rpc.MAX_MESSAGE:
        raise ValueError('bad frame length')
    return _receive_exact(sock, size)


def _send(sock, raw):
    sock.sendall(len(raw).to_bytes(4, 'big') + raw)


def _read_files(root):
    return (root/'events.jsonl').read_bytes(), tuple((p.name, p.read_bytes()) for p in (root/'claims').iterdir())


def _collect(root):
    # Existing actual SQLite state read on service side; no client-supplied
    # digest, path or state report. Scratch file collection is not retained.
    with closing(sqlite3.connect((root/'pipeline_registry.sqlite').as_uri()+'?mode=ro', uri=True,
                                isolation_level=None, timeout=5)) as conn:
        conn.execute('BEGIN')
        try:
            ledger, claims = _read_files(root)
            return s.collect(conn, ledger_bytes=ledger, claims=claims)
        finally:
            conn.execute('ROLLBACK')


def _serve(root, pin, broker_peer, ready, limit, drop_operation):
    root = Path(root)
    with closing(connect(root/'witness.sqlite')) as conn, socket.socket(socket.AF_UNIX) as server:
        service = rpc.WitnessService(connection=conn, pin=pin, broker_peer=broker_peer,
                                     collect_state=lambda: _collect(root))
        server.settimeout(10)
        server.bind(str(root/'w.sock')); server.listen(1)
        ready.send_bytes(b'ready'); ready.close()
        for _ in range(limit):
            channel, _ = server.accept()
            with channel:
                channel.settimeout(5)
                raw = _receive(channel)
                reply = service.handle(raw, authenticated_peer=_peer(channel))
                if drop_operation is not None and rpc._decode(raw)['operation'] == drop_operation:
                    continue
                _send(channel, reply)


@unittest.skipUnless(hasattr(socket, 'SO_PEERCRED') and hasattr(os, 'getuid'), 'Linux peer-credential fixture only')
class ProcessTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup); self.root = Path(td.name).resolve()
        self.db = connect(self.root/'pipeline_registry.sqlite', create=True); self.addCleanup(self.db.close)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute(LEASE); self.db.execute(EVENT)
        (self.root/'events.jsonl').write_bytes(b''); (self.root/'claims').mkdir()
        self.pin = w.WitnessPin('1'*64, '2'*64, _collect(self.root))
        with closing(connect(self.root/'witness.sqlite', create=True)) as conn:
            w.provision(conn, self.pin)
        self.process = None

    def start(self, count, drop=None):
        context = mp.get_context('spawn')
        rx, tx = context.Pipe(duplex=False)
        process = context.Process(target=_serve, args=(self.root, self.pin, _own_peer(os.getpid()), tx, count, drop))
        self.process = process
        process.start(); tx.close()
        self.addCleanup(self.stop)
        with rx:
            self.assertTrue(rx.poll(10)); self.assertEqual(rx.recv_bytes(), b'ready')
        return rpc.WitnessEndpoint(pin=self.pin, witness_peer=_own_peer(process.pid), connect=self.channel)

    def stop(self):
        if self.process is not None:
            if self.process.is_alive():
                self.process.terminate()
            self.process.join(5); self.process.close(); self.process = None

    def complete(self):
        self.process.join(10); self.assertEqual(self.process.exitcode, 0)

    @contextmanager
    def channel(self):
        with socket.socket(socket.AF_UNIX) as channel:
            channel.settimeout(5); channel.connect(str(self.root/'w.sock'))
            def exchange(raw):
                _send(channel, raw)
                return _receive(channel)
            yield _peer(channel), exchange

    def test_actual_transitions_through_process(self):
        # Each actual mutation uses inspect, verify, prepare, commit, readback.
        client = self.start(11)
        lock = threading.Lock()
        driver = transitions.WitnessedTransitions(endpoint=client, pin=self.pin,
            database=str(self.root/'pipeline_registry.sqlite'), barrier=lambda: lock,
            read_files=lambda: _read_files(self.root))
        driver.acquire(self.db, operation_id='lease-acquire', owner='broker', task_id='task', lease_id='lease-1')
        driver.finish(self.db, operation_id='lease-release', lease_id='lease-1')
        head = client.inspect()
        self.assertEqual(head.generation, 2)
        self.assertEqual(head.state_sha256, _collect(self.root).digest())
        self.assertEqual(self.db.execute('SELECT state FROM llm_leases').fetchall(), [('released',)])
        self.complete()

    def test_process_collector_detects_fabricated_post_state(self):
        client = self.start(3)
        ticket = client.prepare(current=self.pin.genesis, generation=0, operation_id='prepare')
        fabricated = replace(self.pin.genesis, database_sha256='f'*64)
        with self.assertRaisesRegex(ValueError, '^RPC_COLLECTOR_MISMATCH$'):
            client.commit(ticket=ticket, after=fabricated)
        self.assertEqual(client.inspect().pending_operation, 'prepare')
        self.complete()

    def test_process_prepare_ack_loss(self):
        client = self.start(2, drop='prepare')
        with self.assertRaises(EOFError):
            client.prepare(current=self.pin.genesis, generation=0, operation_id='lost')
        self.assertEqual(client.inspect().pending_operation, 'lost')
        self.complete()
        with closing(connect(self.root/'witness.sqlite')) as conn:
            self.assertEqual(w.inspect(conn, self.pin).pending_operation, 'lost')


if __name__ == '__main__':
    unittest.main()
