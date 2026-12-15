"""Disposable SQLite storage tests; no actual host grants, tools or model calls."""
from contextlib import contextmanager, closing
from copy import deepcopy
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_nec_nw_lab_adapter import LedgerFixture, ledger_digest
from test_nec_event_blocks import c, PIN, SEAL, headers, LATER
import nec_nw_store as store


@contextmanager
def test_connection(path, **kwargs):
    with closing(sqlite3.connect(path, **kwargs)) as conn:
        with conn:
            yield conn


def pin():
    domain, task = headers()
    return dict(chain=deepcopy(PIN), stream_id='nw:fixture-ledger', source_task_id='task', grant_id='grant',
                domain_header_sha256=c.digest('discovery-header', domain),
                task_header_sha256=c.digest('discovery-header', task))


def args(fixture, checkpoint, **changes):
    domain, task = headers()
    source = fixture.inputs()
    return dict(dict(pin=pin(), expected_checkpoint=checkpoint,
                     expected_source_head=source['expected_head'], rows=source['rows'],
                     supervisor_state=source['supervisor_state'], ledger_digest=ledger_digest,
                     author_ref='nf:author', sealed_at=SEAL, domain_header=domain, task_header=task), **changes)


def second_pair(f):
    f.reserve('implementer', 'impl2'); f.receipt('implementer', 'impl2')
    f.reserve('reviewer', 'rev2'); f.receipt('reviewer', 'rev2')
    f.add('LAB_ROUND', dict(grant_id='grant', implementer_call_id='impl2', reviewer_call_id='rev2', baseline_test_sha256='3'*64,
        evidence=dict(id='task', candidate_sha256='2'*64, review_sha256='4'*64, implementer='claude', reviewer='codex',
            independent=True, scope_verified=True, immutable_tests_unchanged=True, sandbox_attested=False,
            windows_native_tests_attested=False, regression_attested=False)))


def crash_child(path, cut):
    f = LedgerFixture(); f.complete_pair()
    if cut == 'before':
        orig = store._insert
        def stop(*values):
            orig(*values)
            os._exit(71)
        store._insert = stop
    elif cut == 'after':
        orig = store._commit
        def stop(conn):
            orig(conn)
            os._exit(72)
        store._commit = stop
    else:
        raise AssertionError(cut)
    store.append_from_rows(path, **args(f, store.initial_checkpoint(pin())))
    raise AssertionError('crash not reached')


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name).resolve() / 'nec.sqlite'
        self.pin = pin()
        self.zero = store.initialize(self.path, pin=self.pin)
        self.f = LedgerFixture(); self.f.complete_pair()

    def append(self, checkpoint=None, **changes):
        return store.append_from_rows(self.path, **args(self.f, self.zero if checkpoint is None else checkpoint, **changes))

    def read(self, checkpoint):
        return store.read_verified(self.path, pin=self.pin, expected_checkpoint=checkpoint)

    def test_explicit_provision_and_no_create_on_open(self):
        with self.assertRaises(FileExistsError):
            store.initialize(self.path, pin=self.pin)
        absent = self.path.with_name('absent.sqlite')
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_PATH'):
            store.read_verified(absent, pin=self.pin, expected_checkpoint=self.zero)
        self.assertFalse(absent.exists())
        self.assertEqual(self.read(self.zero)['blocks'], ())

    def test_roundtrip_cursor_and_exact_capture(self):
        first = self.append()
        cp = first['checkpoint']
        self.assertEqual(cp['source_seq'], len(self.f.rows))
        self.assertEqual(cp['source_head_sha256'], self.f.rows[-1]['hash'])
        self.assertEqual(self.read(cp)['blocks'], (first['block'],))
        with test_connection(self.path) as conn:
            raw, = conn.execute('SELECT capture FROM nec_frames').fetchone()
        capture = c.parse_canonical(raw)
        self.assertIn(store.capture_commitment(capture), first['block']['payload']['context_delta']['artifact_sha256'])
        self.assertEqual(capture['accounting'], first['block']['payload']['accounting'])
        self.assertFalse(capture['billing_authoritative'])
        self.assertEqual(self.f.rows[-1]['hash'], cp['source_head_sha256'])

    def test_two_blocks_restart_and_stale_checkpoint(self):
        first = self.append()
        second_pair(self.f)
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CHECKPOINT_DRIFT'):
            self.append()
        second = self.append(first['checkpoint'], sealed_at=LATER)
        blocks = self.read(second['checkpoint'])['blocks']
        self.assertEqual(len(blocks), 2)
        self.assertEqual(second['block']['previous_sha256'], first['block']['block_sha256'])
        self.assertEqual(second['block']['payload']['accounting']['attempts'], 2)
        self.assertEqual(second['checkpoint']['source_seq'], len(self.f.rows))
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CHECKPOINT_DRIFT'):
            self.read(first['checkpoint'])

    def test_pending_reservation_and_pending_round_preserve_cursor(self):
        f = LedgerFixture(); f.reserve('implementer', 'impl')
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_PENDING_NO_SEAL'):
            store.append_from_rows(self.path, **args(f, self.zero))
        f.receipt('implementer', 'impl'); f.reserve('reviewer', 'rev'); f.receipt('reviewer', 'rev')
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_PENDING_NO_SEAL'):
            store.append_from_rows(self.path, **args(f, self.zero))
        self.assertEqual(self.read(self.zero)['blocks'], ())

    def test_unknown_receipt_diagnostic_not_success(self):
        f = LedgerFixture(); f.reserve('implementer', 'impl'); f.receipt('implementer', 'impl', 'UNKNOWN')
        result = store.append_from_rows(self.path, **args(f, self.zero))
        self.assertEqual(result['block']['payload']['accounting']['unknown_start_attempts'], 1)
        self.assertEqual(result['block']['payload']['accounting']['phase_counts']['succeeded'], 0)
        self.read(result['checkpoint'])

    def test_tampered_capture_cursor_or_support_rejected(self):
        result = self.append()
        with test_connection(self.path) as conn:
            raw, = conn.execute('SELECT capture FROM nec_frames').fetchone()
            view = c.parse_canonical(raw)
            view['ledger_head_sha256'] = '8'*64
            conn.execute('UPDATE nec_frames SET capture=?', (c.canonical_bytes(view),))
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CAPTURE_COMMITMENT'):
            self.read(result['checkpoint'])
        with test_connection(self.path) as conn:
            view = c.parse_canonical(raw); view['supporting_source_records'][-1]['sha256'] = '9'*64
            conn.execute('UPDATE nec_frames SET capture=?', (c.canonical_bytes(view),))
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CAPTURE_COMMITMENT'):
            store.inspect_untrusted(self.path, pin=self.pin)

    def test_tampered_block_with_recomputed_hash_rejected(self):
        result = self.append()
        with test_connection(self.path) as conn:
            block = deepcopy(result['block']); block['payload']['accounting']['attempts'] = 999
            block['evidence_root_sha256'] = c.digest('block', {'kind':'NECBlockPayload','payload':block['payload']})
            del block['block_sha256']; block['block_sha256'] = c.digest('block', block)
            conn.execute('UPDATE nec_frames SET block=?', (c.canonical_bytes(block),))
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_MISMATCH'):
            store.inspect_untrusted(self.path, pin=self.pin)

    def test_restore_old_database_detected_by_checkpoint(self):
        backup = self.path.with_name('old.sqlite'); shutil.copy2(self.path, backup)
        result = self.append(); shutil.copy2(backup, self.path)
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CHECKPOINT_DRIFT'):
            self.read(result['checkpoint'])
        self.assertEqual(store.inspect_untrusted(self.path, pin=self.pin)['status'], 'UNANCHORED_DIAGNOSTIC_ONLY')

    def test_wrong_header_pin_source_head_and_store_pin(self):
        domain, task = headers(); task['task_title'] = 'Different title'
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_HEADER_DRIFT'):
            self.append(task_header=task)
        with self.assertRaisesRegex(ValueError, 'NEC_NW_HEAD_DRIFT'):
            self.append(expected_source_head='8'*64)
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_PIN_DRIFT'):
            store.read_verified(self.path, pin=dict(self.pin, grant_id='other'), expected_checkpoint=self.zero)
        self.read(self.zero)

    def test_schema_drift_and_capacity(self):
        with patch.object(store, 'MAX_RETAINED_BYTES', 1):
            with self.assertRaisesRegex(ValueError, 'NEC_STORE_CAPACITY'):
                self.append()
        self.read(self.zero)
        with test_connection(self.path) as conn:
            conn.execute('CREATE TABLE unexpected(x INTEGER)')
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_SCHEMA'):
            self.read(self.zero)

    def test_insert_failure_rolls_back(self):
        orig = store._insert
        def fail(*values):
            orig(*values)
            raise RuntimeError('injected after insert')
        with patch.object(store, '_insert', fail):
            with self.assertRaisesRegex(RuntimeError, 'injected'):
                self.append()
        self.read(self.zero)

    def test_commit_ack_loss_no_retry(self):
        orig = store._commit
        def fail(conn):
            orig(conn)
            raise OSError('simulated lost ack')
        with patch.object(store, '_commit', fail):
            with self.assertRaisesRegex(store.CommitUncertain, 'NEC_STORE_COMMIT_UNCERTAIN_NO_RETRY'):
                self.append()
        view = store.inspect_untrusted(self.path, pin=self.pin)
        self.assertEqual(view['checkpoint']['sequence'], 1)
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CHECKPOINT_DRIFT'):
            self.append()

    def test_readback_failure_no_retry(self):
        with patch.object(store, 'read_verified', side_effect=OSError('lost readback')):
            with self.assertRaisesRegex(store.CommitUncertain, 'NEC_STORE_READBACK_UNCERTAIN_NO_RETRY'):
                self.append()
        view = store.inspect_untrusted(self.path, pin=self.pin)
        self.assertEqual(view['checkpoint']['sequence'], 1)
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CHECKPOINT_DRIFT'):
            self.append()

    def test_actual_process_death_before_and_after_commit(self):
        for cut, code in [('before',71), ('after',72)]:
            with self.subTest(cut=cut):
                child = subprocess.run([sys.executable, '-B', str(Path(__file__).resolve()), '--crash', str(self.path), cut],
                                       env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'), capture_output=True, timeout=15)
                self.assertEqual(child.returncode, code, child.stderr.decode(errors='replace'))
                view = store.inspect_untrusted(self.path, pin=self.pin)
                self.assertEqual(view['checkpoint']['sequence'], 0 if cut=='before' else 1)
                self.assertEqual(view['checkpoint']['source_seq'], 0 if cut=='before' else len(self.f.rows))
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CHECKPOINT_DRIFT'):
            self.read(self.zero)

    def test_concurrent_writer_lock_and_stale_attempt(self):
        with test_connection(self.path, isolation_level=None) as conn:
            conn.execute('BEGIN IMMEDIATE')
            with self.assertRaises(sqlite3.OperationalError):
                self.append()
            conn.execute('ROLLBACK')
        result = self.append()
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CHECKPOINT_DRIFT'):
            self.append()
        self.read(result['checkpoint'])


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--crash':
        crash_child(Path(sys.argv[2]), sys.argv[3])
    else:
        unittest.main()
