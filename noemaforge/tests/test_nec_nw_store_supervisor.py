"""Exact Supervisor/Ledger + real receipt parser + durable NEC diagnostic path.

All grants/receipts are synthetic fixture records in a disposable local ledger.
No policy change, no CLI or model dispatch, no actual host credentials or grants.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_nec_nw_store import pin
from test_nec_event_blocks import c, headers, CONTEXT
import nec_nw_store as store
from nec_nw_lab_adapter import capture_supervisor
import nw_continuous_supervisor as nw
from nw_native_cli_accounting import MODE, PINS
from nw_native_cli_receipts import prepare_receipt


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical_jsonl(items):
    return b''.join(json.dumps(item, sort_keys=True, separators=(',', ':')).encode('ascii') + b'\n' for item in items)


def seal_time():
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')


class SourceFixture:
    def __init__(self, path):
        self.supervisor = nw.Supervisor(path)
        self.supervisor.register(dict(id='task', base_sha256='1'*64, allow_paths=['noemaforge/src/fixture.py'],
                                      required_gates=['B1','B2'], immutable_tests=True))
        with self.supervisor.ledger.lease():
            self.append_locked('LAB_GRANT', dict(id='grant', task_id='task', mode=MODE, owner_grant_sha256='1'*64,
                               max_implementer_calls=4, max_reviewer_calls=4, max_claude_estimated_usd='10'))

    def append_locked(self, kind, payload):
        # Seed only an isolated diagnostic ledger. Do not call provider-enabled
        # _append_lab_event_locked, and never flip its disabled policy.
        self.supervisor._preview_lab_event_locked(kind, payload)
        self.supervisor.ledger.append(kind, payload)

    def reserve_locked(self, role, cid):
        reserve = dict(id=cid, grant_id='grant', role=role, exe_sha256=PINS[role],
                       claude_estimate_cap_usd='1' if role == 'implementer' else None)
        self.append_locked('LAB_RESERVE', reserve)
        return self.supervisor.state()['lab_accounting']['calls'][cid]

    def complete_pair(self, index, *, finish_round=True):
        a, b = f'impl{index}', f'rev{index}'
        candidate, baseline = sha(a.encode()), '3'*64
        review = f'CANDIDATE_SHA256: {candidate}\nBASELINE_TEST_SHA256: {baseline}\nSynthetic review {index}'
        with self.supervisor.ledger.lease():
            reserve = self.reserve_locked('implementer', a)
            raw = ('{"type":"result","subtype":"success","is_error":false,"num_turns":1,'
                   f'"duration_api_ms":{30 + index},"total_cost_usd":0.123456}}').encode('ascii')
            result = prepare_receipt(reservation=reserve, observed_exe_sha256=PINS['implementer'],
                observed_stdout_sha256=sha(raw), exit_code=0, timed_out=False, stdout=raw,
                candidate_sha256=candidate, test_sha256=baseline)
            self.append_locked('LAB_RECEIPT', result.accounting_payload)
            reserve = self.reserve_locked('reviewer', b)
            raw = canonical_jsonl([{'type':'turn.started'}, {'type':'item.completed','item':{'type':'agent_message','text':review}},
                                   {'type':'turn.completed','usage':{'input_tokens':42,'cached_input_tokens':3,'output_tokens':9}}])
            result = prepare_receipt(reservation=reserve, observed_exe_sha256=PINS['reviewer'],
                observed_stdout_sha256=sha(raw), exit_code=0, timed_out=False, stdout=raw,
                candidate_sha256=candidate, test_sha256=baseline)
            self.append_locked('LAB_RECEIPT', result.accounting_payload)
            evidence = dict(id='task', round=index, candidate_sha256=candidate, review_sha256=result.review_sha256,
                blockers=['B1','B2'] if index == 1 else ['B2'], passed_gates=[] if index == 1 else ['B1'], verdict='FAIL',
                implementer='claude', reviewer='codex', independent=True, global_decision='NOT_REQUIRED', scope_verified=True,
                immutable_tests_unchanged=True, sandbox_attested=False, windows_native_tests_attested=False, regression_attested=False)
            payload = dict(grant_id='grant', implementer_call_id=a, reviewer_call_id=b, baseline_test_sha256=baseline, evidence=evidence)
            if finish_round:
                self.append_locked('LAB_ROUND', payload)
        return payload

    def head(self):
        return self.supervisor.state()['head_hash']


class SupervisorStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name).resolve()
        self.source = SourceFixture(root / 'ledger')
        (root / 'nec').mkdir()
        self.path = root / 'nec' / 'evidence.sqlite'
        self.pin = pin()
        self.zero = store.initialize(self.path, pin=self.pin)

    def inputs(self, cp, **changes):
        domain, task = headers()
        return dict(dict(supervisor=self.source.supervisor, pin=self.pin, expected_checkpoint=cp,
                         expected_source_head=self.source.head(), author_ref='nf:author', sealed_at=seal_time(),
                         domain_header=domain, task_header=task), **changes)

    def append(self, cp=None, **changes):
        return store.append_from_supervisor(self.path, **self.inputs(self.zero if cp is None else cp, **changes))

    def read(self, cp=None):
        return store.read_verified(self.path, pin=self.pin, expected_checkpoint=self.zero if cp is None else cp)

    def test_exact_supervisor_two_rounds_and_reopen(self):
        self.source.complete_pair(1)
        ledger = self.source.supervisor.ledger.path
        before = ledger.read_bytes()
        captured = capture_supervisor(self.source.supervisor, expected_head=self.source.head(), stream_id=self.pin['stream_id'],
                                     source_task_id='task', grant_id='grant', context=CONTEXT)
        first = self.append(); cp = first['checkpoint']
        self.assertEqual(ledger.read_bytes(), before)
        self.assertEqual(first['block']['payload']['accounting'], captured['accounting'])
        self.assertEqual(captured['accounting']['metrics']['estimated_cost_microusd']['estimated']['value'], 123456)
        self.assertEqual(captured['accounting']['metrics']['input_tokens']['observed']['value'], 42)
        self.assertEqual(self.source.supervisor.state()['tasks']['task']['status'], 'RUNNING')
        self.source.complete_pair(2)
        self.assertEqual(self.source.supervisor.state()['tasks']['task']['status'], 'PROGRESS_EVIDENCED')
        before = ledger.read_bytes()
        second = self.append(cp); cp2 = second['checkpoint']
        self.assertEqual(ledger.read_bytes(), before)
        self.assertEqual(cp2['source_seq'], len(self.source.supervisor.ledger.read()))
        self.assertEqual(second['block']['previous_sha256'], first['block']['block_sha256'])
        self.assertEqual(len(self.read(cp2)['blocks']), 2)
        frame = store.read_frame_verified(self.path, pin=self.pin, expected_checkpoint=cp2, sequence=1)
        self.assertEqual(frame['capture'], captured)
        self.assertEqual(frame['domain_header'], headers()[0])
        frame['capture']['events'].clear()
        self.assertEqual(len(store.read_frame_verified(self.path, pin=self.pin, expected_checkpoint=cp2,
                                                      sequence=1)['capture']['events']), 4)
        self.assertFalse(nw.POLICY['provider_execution_enabled'])
        self.assertFalse(nw.POLICY['trusted_native_adapter_attested'])

    def test_actual_round_pending_then_commit(self):
        payload = self.source.complete_pair(1, finish_round=False)
        self.assertTrue(self.source.supervisor.state()['lab_accounting']['round_commit_pending'])
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_PENDING_NO_SEAL'):
            self.append()
        self.read()
        with self.source.supervisor.ledger.lease():
            self.source.append_locked('LAB_ROUND', payload)
        result = self.append()
        frame = store.read_frame_verified(self.path, pin=self.pin, expected_checkpoint=result['checkpoint'], sequence=1)
        self.assertEqual(len(frame['capture']['supporting_source_records']), 2)

    def test_actual_open_reservation_and_policy_denial(self):
        with self.source.supervisor.ledger.lease():
            with self.assertRaisesRegex(ValueError, 'PROVIDER_DISPATCH_POLICY_DISABLED'):
                self.source.supervisor._append_lab_event_locked('LAB_RESERVE', {})
            self.source.reserve_locked('implementer','impl1')
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_PENDING_NO_SEAL'):
            self.append()
        self.read()

    def test_actual_invalid_round_valid_hash_refused(self):
        payload = self.source.complete_pair(1, finish_round=False)
        payload['evidence']['passed_gates'] = ['B1']  # contradictory with blocker
        with self.source.supervisor.ledger.lease():
            self.source.supervisor.ledger.append('LAB_ROUND', payload)  # deliberate bad fixture
        self.source.supervisor.ledger.read()  # hash chain alone accepts
        original = self.source.supervisor.ledger.path.read_bytes()
        domain, task = headers()
        with self.assertRaisesRegex(ValueError, 'CONTRADICTORY_GATES'):
            store.append_from_supervisor(self.path, supervisor=self.source.supervisor, pin=self.pin,
                expected_checkpoint=self.zero, expected_source_head=self.source.supervisor.ledger.read()[-1]['hash'],
                author_ref='nf:author', sealed_at=seal_time(), domain_header=domain, task_header=task)
        self.assertEqual(self.source.supervisor.ledger.path.read_bytes(), original)
        self.read()

    def test_actual_lease_contention_and_head_drift(self):
        self.source.complete_pair(1)
        inputs = self.inputs(self.zero)
        with self.source.supervisor.ledger.lease():
            with self.assertRaisesRegex(RuntimeError, 'ANOTHER_SUPERVISOR_ACTIVE_OR_LOCK_UNAVAILABLE'):
                store.append_from_supervisor(self.path, **inputs)
        with self.assertRaisesRegex(ValueError, 'NEC_NW_HEAD_DRIFT'):
            self.append(expected_source_head='8'*64)
        self.read()

    def test_torn_ledger_not_repaired(self):
        self.source.complete_pair(1)
        inputs = self.inputs(self.zero)
        ledger = self.source.supervisor.ledger.path
        with ledger.open('ab') as stream:
            stream.write(b'{')
        before = ledger.read_bytes()
        with self.assertRaisesRegex(ValueError, 'TORN_LEDGER_LAST_LINE'):
            store.append_from_supervisor(self.path, **inputs)
        self.assertEqual(ledger.read_bytes(), before)
        self.read()

    def test_source_store_overlap(self):
        self.source.complete_pair(1)
        overlap = self.source.supervisor.ledger.root / 'overlap.sqlite'
        store.initialize(overlap, pin=self.pin)
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_LEDGER_ROOT_OVERLAP'):
            store.append_from_supervisor(overlap, **self.inputs(self.zero))
        self.assertEqual(store.read_verified(overlap, pin=self.pin, expected_checkpoint=self.zero)['blocks'], ())

    def test_lease_exit_uncertain_after_commit(self):
        self.source.complete_pair(1)
        ledger = self.source.supervisor.ledger
        original = ledger.lease
        @contextmanager
        def fail_exit():
            with original():
                yield
            raise OSError('simulated lease acknowledgment loss')
        with patch.object(ledger, 'lease', fail_exit):
            with self.assertRaisesRegex(store.CommitUncertain, 'NEC_STORE_SOURCE_LEASE_EXIT_UNCERTAIN_NO_RETRY'):
                self.append()
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CHECKPOINT_DRIFT'):
            self.append()
        self.assertEqual(store.inspect_untrusted(self.path, pin=self.pin)['checkpoint']['sequence'], 1)

    def test_frame_stale_checkpoint_or_invalid_sequence(self):
        self.source.complete_pair(1)
        result = self.append()
        with self.assertRaisesRegex(ValueError, 'NEC_STORE_CHECKPOINT_DRIFT'):
            store.read_frame_verified(self.path, pin=self.pin, expected_checkpoint=self.zero, sequence=1)
        for seq in (0, 2, True):
            with self.subTest(seq=seq), self.assertRaisesRegex(ValueError, 'NEC_STORE_SEQUENCE'):
                store.read_frame_verified(self.path, pin=self.pin, expected_checkpoint=result['checkpoint'], sequence=seq)


if __name__ == '__main__':
    unittest.main()
