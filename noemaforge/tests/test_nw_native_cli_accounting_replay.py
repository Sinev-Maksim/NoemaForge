"""Temporary-ledger integration tests; no dispatch or real owner authorization."""
import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from nw_native_cli_accounting import MODE, PINS
from nw_continuous_supervisor import Supervisor


class LabReplayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = Supervisor(self.root)
        self.s.register({'id': 'ipc', 'base_sha256': 'a'*64,
                         'allow_paths': ['noemaforge/src/windows_toolproxy_ipc.py'],
                         'required_gates': ['B1', 'B2', 'B3', 'B4'], 'immutable_tests': True})
        self.grant = {'id': 'g1', 'task_id': 'ipc', 'mode': MODE, 'owner_grant_sha256': 'f'*64,
                      'max_implementer_calls': 2, 'max_reviewer_calls': 2, 'max_claude_estimated_usd': '6'}

    def append(self, kind, payload):
        # Internal synthetic fixture, not a live grant issuer.
        with self.s.ledger.lease():
            self.s.ledger.append(kind, payload)

    def test_existing_ledger_stays_unchanged(self):
        before = self.s.state()
        self.assertEqual(before['event_count'], 1)
        self.assertFalse(before['lab_accounting']['grants'])
        self.assertEqual(self.s.tick()['status'], 'PAUSED_RESOURCE')
        after = self.s.state()
        self.assertEqual(after['head_hash'], before['head_hash'])
        self.assertFalse(after['policy']['provider_execution_enabled'])

    def test_reservation_survives_restart_and_stops_tick(self):
        self.append('LAB_GRANT', self.grant)
        self.append('LAB_RESERVE', {'id': 'c1', 'grant_id': 'g1', 'role': 'implementer',
                                    'exe_sha256': PINS['implementer'], 'claude_estimate_cap_usd': '3'})
        restarted = Supervisor(self.root)
        state = restarted.state()
        self.assertTrue(state['lab_accounting']['unresolved'])
        self.assertEqual(state['event_count'], 3)
        self.assertEqual(restarted.tick()['status'], 'STOPPED_INTEGRITY')
        self.assertFalse(state['policy']['provider_execution_enabled'])
        self.assertEqual(restarted.state()['event_count'], 3)

    def test_lab_grant_does_not_authorize_legacy_grant(self):
        self.append('LAB_GRANT', self.grant)
        with self.assertRaisesRegex(ValueError, 'ACCOUNTING_MODE_MIX_FORBIDDEN'):
            self.s.grant({'id': 'legacy', 'work_item_id': 'ipc', 'max_implementer_calls': 1,
                          'max_reviewer_calls': 1, 'max_estimated_usd': '6'}, owner_confirm=True)
        self.assertEqual(self.s.state()['event_count'], 2)

    def test_lab_grant_does_not_authorize_worker_or_round(self):
        self.append('LAB_GRANT', self.grant)
        with self.assertRaisesRegex(ValueError, 'TRUSTED_IPC_ROUND_HOOK_NOT_ENABLED'):
            self.s.serve(poll_seconds=1, max_ticks=1, trusted_round_hook=lambda _: self.fail('unexpected worker'))
        self.append('ROUND', {'id': 'ipc'})
        with self.assertRaisesRegex(ValueError, 'LAB_ROUND_ADAPTER_NOT_ATTESTED'):
            self.s.state()


if __name__ == '__main__':
    unittest.main()
