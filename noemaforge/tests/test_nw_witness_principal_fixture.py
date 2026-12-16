"""Opt-in disposable Linux UID separation test; not Windows host qualification.

The root test harness owns only its TemporaryDirectory. Child processes drop
privilege to existing numeric sandbox UIDs, never create accounts or services.
Do not enable on a production host. No provider or real user files are used.
"""
from contextlib import closing, contextmanager
import multiprocessing as mp
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import nw_rollback_witness as w
import nw_witness_endpoint as rpc
import nw_witnessed_transitions as transitions
from test_nw_rollback_snapshot import LEASE, EVENT, event, claim
from test_nw_witness_endpoint import _collect, _read_files, _peer, _receive, _send, connect

BROKER_UID = 65534
WITNESS_UID = 65533


def _identity(uid, pid):
    return rpc.PeerIdentity(f'uid:{uid}:gid:{uid}', f'pid:{pid}')


def _drop(uid):
    os.setgroups([]); os.setgid(uid); os.setuid(uid)
    if os.getuid() != uid or os.geteuid() != uid or os.getgid() != uid or os.getgroups():
        raise RuntimeError('fixture privilege drop failed')
    os.umask(0o027)


def _must_deny_open(path, flags):
    try:
        descriptor = os.open(path, flags)
    except PermissionError:
        return
    else:
        os.close(descriptor)
        raise AssertionError('unexpected cross-principal file access')


def _broker(root, pin, control):
    _drop(BROKER_UID)
    root = Path(root); data = root/'broker'; witness_store = root/'witness'/'store'
    with control, closing(connect(data/'pipeline_registry.sqlite')) as db:
        # The existing broker WAL connection owns the live sidecars.
        if db.execute('PRAGMA journal_mode').fetchone() != ('wal',):
            raise AssertionError('WAL required')
        db.execute('SELECT count(*) FROM llm_leases').fetchone()
        for suffix in ('-wal', '-shm'):
            if not (data/('pipeline_registry.sqlite'+suffix)).is_file():
                raise AssertionError('existing WAL pair required')
        control.send_bytes(b'broker-ready')
        witness_pid = int(control.recv_bytes())
        # No read or write access to the independently owned witness store.
        _must_deny_open(witness_store/'witness.sqlite', os.O_RDONLY)
        _must_deny_open(witness_store/'witness.sqlite', os.O_WRONLY)
        _must_deny_open(witness_store/'new', os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        @contextmanager
        def channel():
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(5); sock.connect(str(root/'witness'/'w.sock'))
                peer = _peer(sock)
                def exchange(raw):
                    _send(sock, raw); return _receive(sock)
                yield peer, exchange
        endpoint = rpc.WitnessEndpoint(pin=pin, witness_peer=_identity(WITNESS_UID, witness_pid), connect=channel)
        lock = threading.Lock()
        client = transitions.WitnessedTransitions(endpoint=endpoint, pin=pin,
            database=str(data/'pipeline_registry.sqlite'), barrier=lambda: lock,
            read_files=lambda: _read_files(data))
        client.acquire(db, operation_id='lease-acquire', owner='broker', task_id='task', lease_id='lease-1')
        client.finish(db, operation_id='lease-release', lease_id='lease-1')
        head = endpoint.inspect()
        if head.generation != 2 or head.pending_operation is not None or head.state_sha256 != _collect(data).digest():
            raise AssertionError('unexpected witness head')
        if db.execute('SELECT state FROM llm_leases').fetchall() != [('released',)]:
            raise AssertionError('unexpected broker state')
        control.send_bytes(b'broker-pass')


def _witness(root, pin, broker_pid, ready):
    _drop(WITNESS_UID)
    root = Path(root); data = root/'broker'; own = root/'witness'; store = own/'store'
    with ready, closing(connect(store/'witness.sqlite', create=True)) as db, socket.socket(socket.AF_UNIX) as server:
        # Only the disposable witness UID creates this fixture journal.
        w.provision(db, pin)
        # Reader must not write broker data, ledger, claims, or sidecars.
        for path in (data/'pipeline_registry.sqlite', data/'pipeline_registry.sqlite-wal',
                     data/'pipeline_registry.sqlite-shm', data/'events.jsonl',
                     data/'claims'/'first.claim.json'):
            _must_deny_open(path, os.O_WRONLY)
        _must_deny_open(data/'claims'/'new.claim.json', os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        # This is real read-only SQLite WAL collection under the distinct UID.
        if _collect(data) != pin.genesis:
            raise AssertionError('independent reader genesis mismatch')
        service = rpc.WitnessService(connection=db, pin=pin, broker_peer=_identity(BROKER_UID, broker_pid),
                                     collect_state=lambda: _collect(data))
        server.settimeout(10); server.bind(str(own/'w.sock')); os.chmod(own/'w.sock', 0o660); server.listen(1)
        ready.send_bytes(b'witness-ready')
        # One process with the broker UID but a different PID can reach the
        # socket. Its real kernel session identity must be refused without
        # affecting the admitted broker's subsequent operations.
        channel, _ = server.accept()
        with channel:
            channel.settimeout(5)
            try:
                service.handle(_receive(channel), authenticated_peer=_peer(channel))
            except ValueError as exc:
                if str(exc) != 'RPC_PEER_MISMATCH':
                    raise
            else:
                raise AssertionError('unexpected wrong-session admission')
        for _ in range(11):
            channel, _ = server.accept()
            with channel:
                channel.settimeout(5)
                # Kernel identity check precedes decoding. No peer identity
                # supplied by the RPC payload or the broker's state digest.
                reply = service.handle(_receive(channel), authenticated_peer=_peer(channel))
                _send(channel, reply)
        head = w.inspect(db, pin)
        if head.generation != 2 or head.pending_operation is not None:
            raise AssertionError('unexpected durable head')
        ready.send_bytes(b'witness-pass')


def _wrong_peer(root, uid, allowed_to_connect, control):
    _drop(uid)
    with control, socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(5)
        try:
            channel.connect(str(Path(root)/'witness'/'w.sock'))
        except PermissionError:
            if allowed_to_connect:
                raise
            control.send_bytes(b'access-denied'); return
        if not allowed_to_connect:
            raise AssertionError('unexpected foreign UID socket access')
        # A malformed message is sufficient: the server must check the actual
        # peer first, and return no response to the wrong session.
        _send(channel, b'{}')
        try:
            _receive(channel)
        except EOFError:
            control.send_bytes(b'peer-denied'); return
        raise AssertionError('unexpected wrong-session reply')


@unittest.skipUnless(sys.platform == 'linux' and hasattr(socket, 'SO_PEERCRED')
                     and hasattr(os, 'geteuid') and os.geteuid() == 0
                     and os.environ.get('NF_TEST_DISPOSABLE_UID_FIXTURE') == '1',
                     'explicit disposable Linux root harness only')
class PrincipalFixtureTests(unittest.TestCase):
    def test_distinct_uid_rpc_and_read_only_broker_observation(self):
        with tempfile.TemporaryDirectory(prefix='nf-nec-uid-') as name:
            root = Path(name).resolve(); root.chmod(0o711)
            data = root/'broker'; own = root/'witness'; store = own/'store'; claims = data/'claims'
            for path, uid, gid, mode in ((data, BROKER_UID, WITNESS_UID, 0o2750),
                                        (own, WITNESS_UID, BROKER_UID, 0o2710),
                                        (store, WITNESS_UID, WITNESS_UID, 0o700),
                                        (claims, BROKER_UID, WITNESS_UID, 0o2750)):
                path.mkdir(); os.chown(path, uid, gid); path.chmod(mode)
            ledger = data/'events.jsonl'; ledger.write_bytes(event(1, '0'*64)[1])
            filename, raw = claim('first')
            claim_path = claims/filename; claim_path.write_bytes(raw)
            path = data/'pipeline_registry.sqlite'
            with closing(connect(path, create=True)) as db:
                db.execute('PRAGMA journal_mode=WAL'); db.execute(LEASE); db.execute(EVENT)
                # The root test harness pins a separately collected synthetic genesis.
                pin = w.WitnessPin('1'*64, '2'*64, _collect(data))
            for file in (ledger, path, claim_path):
                os.chown(file, BROKER_UID, WITNESS_UID); file.chmod(0o640)
            context = mp.get_context('spawn')
            broker_rx, broker_tx = context.Pipe()
            witness_rx, witness_tx = context.Pipe(duplex=False)
            children = []
            try:
                broker = context.Process(target=_broker, args=(root, pin, broker_tx)); broker.start(); children.append(broker)
                broker_tx.close()
                self.assertTrue(broker_rx.poll(10)); self.assertEqual(broker_rx.recv_bytes(), b'broker-ready')
                witness = context.Process(target=_witness, args=(root, pin, broker.pid, witness_tx)); witness.start(); children.append(witness)
                witness_tx.close()
                self.assertTrue(witness_rx.poll(10)); self.assertEqual(witness_rx.recv_bytes(), b'witness-ready')
                for uid, connect_allowed, expected in ((65532, False, b'access-denied'),
                                                        (BROKER_UID, True, b'peer-denied')):
                    rogue_rx, rogue_tx = context.Pipe(duplex=False)
                    try:
                        rogue = context.Process(target=_wrong_peer, args=(root, uid, connect_allowed, rogue_tx))
                        rogue.start(); children.append(rogue); rogue_tx.close()
                        self.assertTrue(rogue_rx.poll(10)); self.assertEqual(rogue_rx.recv_bytes(), expected)
                    finally:
                        rogue_rx.close(); rogue_tx.close()
                broker_rx.send_bytes(str(witness.pid).encode('ascii'))
                self.assertTrue(broker_rx.poll(10)); self.assertEqual(broker_rx.recv_bytes(), b'broker-pass')
                self.assertTrue(witness_rx.poll(10)); self.assertEqual(witness_rx.recv_bytes(), b'witness-pass')
                for process in children:
                    process.join(10); self.assertEqual(process.exitcode, 0)
            finally:
                broker_rx.close(); witness_rx.close(); broker_tx.close(); witness_tx.close()
                for process in children:
                    if process.is_alive():
                        process.terminate(); process.join(5)
                    if not process.is_alive():
                        process.close()


if __name__ == '__main__':
    unittest.main()
