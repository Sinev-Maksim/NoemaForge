"""Local mandatory Integrity Core gate: exact writers, no native or model calls."""
from pathlib import Path
from dataclasses import replace
import sys
import threading
import unittest
from unittest.mock import Mock, patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / p) for p in ('src', 'tools', 'tests')]
import nw_production_composition as composition
import nw_native_cli_authority as authority
from nw_native_physical_fence import PhysicalLeasePin
import test_nw_witnessed_writers as fixture


class ProductionIntegrityCoreTests(unittest.TestCase):
    def setUp(self):
        # Reuse actual temporary Ledger, writer, Witness and canonical DB
        # fixture. Only the static Windows lexical pins are substituted in
        # this Linux test; the local Integrity Core is not mocked.
        fixture.WriterTests.setUp(self)
        self.authority = object.__new__(authority.NativeHostAuthority)
        self.authority.s = self.s
        self.authority._lock = threading.Lock()
        self.authority._native_job_faulted = False
        self.authority._active = None
        self.authority._witnessed_writers = self.w
        self.authority._physical_lease = PhysicalLeasePin(str(self.path), 'lease-1', 'broker', 'task')
        self.authority.claim_root = self.claims
        self.authority.load_grant = Mock(side_effect=AssertionError('grant load forbidden'))
        self.authority.attestor = Mock()
        pins = patch.object(composition, 'protected_pins', return_value=Mock())
        pins.start()
        self.addCleanup(pins.stop)

    connect = fixture.WriterTests.connect
    files = fixture.WriterTests.files
    observe = fixture.WriterTests.observe
    new_client = fixture.WriterTests.new_client
    head = fixture.WriterTests.head

    def denied(self, code, *, leased=True):
        if leased:
            with self.s.ledger.lease(), self.assertRaisesRegex(ValueError, '^' + code + '$'):
                composition.require_live_authority(self.authority, supervisor=self.s)
        else:
            with self.assertRaisesRegex(ValueError, '^' + code + '$'):
                composition.require_live_authority(self.authority, supervisor=self.s)
        self.authority.load_grant.assert_not_called()
        self.assertFalse(self.authority.attestor.mock_calls)

    def test_clean_core_still_denies_actual_host(self):
        before = self.head()
        with patch.object(self.w, 'read', wraps=self.w.read) as read:
            self.denied('LAB_ACTUAL_HOST_ATTESTOR_UNAVAILABLE')
            read.assert_called_once_with()
        self.assertEqual(self.head(), before)
        self.assertEqual(self.raw.path.read_bytes(), b'')

    def test_direct_clean_core_refuses_before_host_callbacks(self):
        before = self.head()
        with patch.dict(fixture.sup.POLICY, provider_execution_enabled=True,
                        trusted_native_adapter_attested=True), self.s.ledger.lease(), \
                self.assertRaisesRegex(ValueError, '^LAB_ACTUAL_HOST_ATTESTOR_UNAVAILABLE$'):
            with self.authority.acquire(plan=None, reservation={}, grant={}, workspace=None, output_dir=None):
                self.fail('unexpected authority lease')
        self.assertEqual(self.head(), before)
        self.assertEqual(self.raw.path.read_bytes(), b'')
        self.assertFalse(self.authority._lock.locked())
        self.authority.load_grant.assert_not_called()
        self.assertFalse(self.authority.attestor.mock_calls)

    def test_direct_pending_core_refuses_without_mutation(self):
        self.endpoint.prepare(current=self.observe().digest, generation=self.head().generation,
                              operation_id='pending-direct-admission')
        before = self.head()
        with patch.dict(fixture.sup.POLICY, provider_execution_enabled=True,
                        trusted_native_adapter_attested=True), self.s.ledger.lease(), \
                self.assertRaisesRegex(ValueError, '^WITNESS_PENDING_RECOVERY_REQUIRED$'):
            with self.authority.acquire(plan=None, reservation={}, grant={}, workspace=None, output_dir=None):
                self.fail('unexpected authority lease')
        self.assertEqual(self.head(), before)
        self.assertTrue(self.client._faulted)
        self.assertFalse(self.authority._lock.locked())
        self.authority.load_grant.assert_not_called()
        self.assertFalse(self.authority.attestor.mock_calls)

    def test_missing_and_fake_core(self):
        for value in (None, object(), Mock(spec=type(self.w))):
            with self.subTest(value=type(value)), patch.object(self.authority, '_witnessed_writers', value):
                self.denied('LAB_PRODUCTION_INTEGRITY_CORE_REQUIRED', leased=False)

    def test_fake_client_rejected_before_observation(self):
        with patch.object(self.w, '_client', Mock()):
            self.denied('LAB_PRODUCTION_INTEGRITY_CLIENT_REQUIRED', leased=False)

    def test_current_lease_required(self):
        self.denied('WRITERS_SUPERVISOR_LEASE_REQUIRED', leased=False)
        # Owning only the raw lease is not owning the witnessed facade lease.
        with self.raw.lease():
            self.denied('WRITERS_SUPERVISOR_LEASE_REQUIRED', leased=False)

    def test_wrong_database_and_claim_root(self):
        with patch.object(self.authority, '_physical_lease', replace(self.authority._physical_lease, database=str(self.root/'other.sqlite'))):
            self.denied('WRITERS_SCOPE_DRIFT')
        with patch.object(self.authority, 'claim_root', self.root/'other-claims'):
            self.denied('WRITERS_SCOPE_DRIFT')

    def test_wrong_supervisor(self):
        with patch.object(self.authority, 's', object()):
            self.denied('WRITERS_SCOPE_DRIFT')

    def test_detached_writer_and_faulted_client(self):
        with patch.object(self.s, 'ledger', self.raw):
            self.denied('WRITERS_UNAVAILABLE', leased=False)
        with patch.object(self.client, '_faulted', True):
            self.denied('WRITERS_UNAVAILABLE', leased=False)

    def test_pending_witness_never_reaches_host_gate(self):
        self.endpoint.prepare(current=self.observe().digest, generation=self.head().generation,
                              operation_id='pending-admission')
        pending = self.head()
        with self.s.ledger.lease(), self.assertRaisesRegex(ValueError, '^WITNESS_PENDING_RECOVERY_REQUIRED$'):
            composition.require_live_authority(self.authority, supervisor=self.s)
        self.assertEqual(self.head(), pending)
        self.assertTrue(self.client._faulted)
        self.authority.load_grant.assert_not_called()
        self.assertFalse(self.authority.attestor.mock_calls)

    def test_legacy_ledger_change_detected(self):
        with self.raw.lease():
            self.raw.append('REGISTER', fixture.TASK)
        before = self.head()
        with self.s.ledger.lease(), self.assertRaisesRegex(ValueError, '^WITNESS_STATE_DRIFT$'):
            composition.require_live_authority(self.authority, supervisor=self.s)
        self.assertTrue(self.client._faulted)
        self.assertEqual(self.head(), before)
        self.authority.load_grant.assert_not_called()
        self.assertFalse(self.authority.attestor.mock_calls)


if __name__ == '__main__':
    unittest.main()
