"""Protected-source authority checks; no real grant, key provisioning or launch."""
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

NF = Path(__file__).resolve().parents[1]
for directory in (NF / 'src', NF / 'tools'):
    sys.path.insert(0, str(directory))
import nw_native_cli_authority as a
import windows_owner_key_store as store

PIN = a.ProtectedOwnerKey(r'C:\NW\owner-key', 'S-1-5-21-1-2-3-1000', 'a' * 64)
KEY = bytes(range(32))


class KeySourceTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.kw = dict(load_grant=lambda _: {}, attestor=object(), claim_root=td.name)
        self.s = SimpleNamespace(state=lambda: {'policy': {'provider_execution_enabled': False}})
        self.facts = SimpleNamespace(host_epoch='b' * 64, scope_sha256='c' * 64)

    def authority(self, **kw):
        return a.NativeHostAuthority(self.s, **self.kw, **kw)

    def verify(self, authority):
        return authority._verify_grant(object(), {}, self.facts, {})

    def test_exact_pinned_loader_arguments_and_no_cached_key(self):
        instance = self.authority(protected_key=PIN)
        with patch.object(store, 'load_owner_key', return_value=KEY) as load, patch.object(a, 'verify_recorded_grant', return_value={'ok': True}) as verify:
            self.assertEqual(self.verify(instance), {'ok': True})
            self.assertEqual(self.verify(instance), {'ok': True})
            self.assertEqual(load.call_count, 2)
            load.assert_called_with(root=PIN.root, expected_owner_sid=PIN.owner_sid, expected_blob_sha256=PIN.ciphertext_sha256)
            self.assertEqual(verify.call_args.kwargs['trusted_key'], KEY)
            self.assertIsNone(instance.key)

    def test_missing_and_mixed_modes_rejected(self):
        for kw in ({}, {'trusted_key': KEY, 'protected_key': PIN}, {'trusted_key': b'short'}, {'protected_key': {}}):
            with self.subTest(kw=list(kw)), self.assertRaisesRegex(ValueError, 'LAB_AUTHORITY_DEPENDENCIES_REQUIRED'):
                self.authority(**kw)

    def test_pin_validation(self):
        for root, sid, digest in (('', PIN.owner_sid, PIN.ciphertext_sha256), (PIN.root, 'S-1-5-18', PIN.ciphertext_sha256), (PIN.root, PIN.owner_sid, 'A' * 64)):
            with self.assertRaisesRegex(ValueError, 'LAB_AUTHORITY_PROTECTED_KEY_PIN_REQUIRED'):
                a.ProtectedOwnerKey(root, sid, digest)

    def test_loader_error_no_fallback_even_if_raw_attribute_set(self):
        instance = self.authority(protected_key=PIN); instance.key = KEY
        with patch.object(store, 'load_owner_key', side_effect=ValueError('H6_STORE_CIPHERTEXT_PIN_MISMATCH')), patch.object(a, 'verify_recorded_grant') as verify:
            with self.assertRaisesRegex(ValueError, 'H6_STORE_CIPHERTEXT_PIN_MISMATCH'):
                self.verify(instance)
            verify.assert_not_called()

    def test_invalid_key_never_reaches_verifier(self):
        instance = self.authority(protected_key=PIN)
        for value in (None, b'', b'\0' * 32, b'x' * 31, b'x' * 33, bytearray(KEY)):
            with self.subTest(value=type(value)), patch.object(store, 'load_owner_key', return_value=value), patch.object(a, 'verify_recorded_grant') as verify:
                with self.assertRaisesRegex(ValueError, 'LAB_AUTHORITY_PROTECTED_KEY_INVALID'):
                    self.verify(instance)
                verify.assert_not_called()

    def test_legacy_explicit_key_does_not_read_store(self):
        instance = self.authority(trusted_key=KEY)
        with patch.object(store, 'load_owner_key') as load, patch.object(a, 'verify_recorded_grant', return_value={}) as verify:
            self.verify(instance); load.assert_not_called(); self.assertEqual(verify.call_args.kwargs['trusted_key'], KEY)

    def test_disabled_policy_never_reads_key_or_claims(self):
        instance = self.authority(protected_key=PIN)
        with patch.object(store, 'load_owner_key') as load, patch.object(a, 'claim_launch') as claim:
            with self.assertRaisesRegex(ValueError, 'PROVIDER_DISPATCH_POLICY_DISABLED'):
                with instance.acquire(plan=None, reservation={}, grant={}, workspace='', output_dir=''):
                    self.fail('disabled')
            load.assert_not_called(); claim.assert_not_called()

    def test_after_attestor_reverification_before_phase_advance(self):
        instance = self.authority(protected_key=PIN); plan = object(); lease = object()
        instance._active = dict(lease=lease, plan=plan, reservation={}, facts=self.facts, envelope={}, index=0, suspended_verified=False)
        instance.attestor = SimpleNamespace(verify_current=lambda *args, **kw: None)
        with patch.object(store, 'load_owner_key', side_effect=[KEY, ValueError('H6_STORE_FILE_DRIFT')]), patch.object(a, 'verify_recorded_grant', return_value={}):
            with self.assertRaisesRegex(ValueError, 'H6_STORE_FILE_DRIFT'):
                instance.check(lease, plan=plan, phase='before_launch')
        self.assertEqual(instance._active['index'], 0)


class ProtectedFlowTests(unittest.TestCase):
    """Use the unchanged canonical authority test's real verifier and claims."""
    def setUp(self):
        from test_nw_native_cli_authority import AuthorityTests
        AuthorityTests.setUp(self)
        # The existing synthetic grant signature and key remain fixture-only.
        self.a = a.NativeHostAuthority(self.s, protected_key=PIN, load_grant=lambda _: self.envelope,
                                       attestor=self.attestor, claim_root=self.claims)
        self.fixture = AuthorityTests

    def lease(self):
        return self.fixture.lease(self)

    def before_resume(self, lease):
        return self.fixture.before_resume(self, lease)

    def test_full_order_real_verifier_claim_and_reload(self):
        # Existing fixture key is >32 bytes; use a fixed exactly-32-byte key
        # and re-sign the synthetic envelope in the same canonical format.
        self.rekey()
        with patch.object(store, 'load_owner_key', return_value=KEY) as load:
            with self.lease() as l:
                b = self.before_resume(l)
                self.a.verify_suspended_process(l, plan=self.plan, pid=1, process_handle=2, job_handle=3, binding=b)
                self.a.check(l, plan=self.plan, phase='before_resume')
                self.a.check(l, plan=self.plan, phase='after_exit')
            self.assertEqual(load.call_count, 12)
            self.assertTrue((self.claims / 'c1.claim.json').is_file())
            self.assertIsNone(self.a.key)
            with self.assertRaisesRegex(ValueError, 'LAB_LAUNCH_ALREADY_CLAIMED'):
                with self.lease(): self.fail('replayed')

    def rekey(self):
        import hashlib, hmac
        from nw_native_cli_grant import canonical, verify_owner_grant
        self.envelope['hmac_sha256'] = hmac.new(KEY, canonical(self.p), hashlib.sha256).hexdigest()
        self.g = verify_owner_grant(self.envelope, trusted_key=KEY, expected_task_id='ipc', expected_head='a'*64,
                                    expected_host_epoch='b'*64, expected_scope_sha256='c'*64)
        self.state['lab_accounting']['grants']['g1'] = self.g

    def test_store_drift_before_claim_no_claim(self):
        self.rekey()
        with patch.object(store, 'load_owner_key', side_effect=[KEY, ValueError('H6_STORE_FILE_DRIFT')]):
            with self.assertRaisesRegex(ValueError, 'H6_STORE_FILE_DRIFT'):
                with self.lease(): self.fail('claim')
        self.assertFalse(list(self.claims.iterdir()))

    def test_bad_key_before_claim_real_hmac_refusal(self):
        self.rekey()
        with patch.object(store, 'load_owner_key', return_value=b'x'*32):
            with self.assertRaisesRegex(ValueError, 'LAB_OWNER_SIGNATURE_INVALID'):
                with self.lease(): self.fail('claim')
        self.assertFalse(list(self.claims.iterdir()))

    def test_store_drift_before_resume_retains_claim(self):
        self.rekey()
        with patch.object(store, 'load_owner_key', return_value=KEY) as load:
            with self.assertRaisesRegex(ValueError, 'H6_STORE_FILE_DRIFT'):
                with self.lease() as l:
                    b = self.before_resume(l)
                    self.a.verify_suspended_process(l, plan=self.plan, pid=1, process_handle=2, job_handle=3, binding=b)
                    load.side_effect = [KEY, ValueError('H6_STORE_FILE_DRIFT')]
                    self.a.check(l, plan=self.plan, phase='before_resume')
            self.assertTrue((self.claims/'c1.claim.json').is_file())
            self.assertIsNone(self.a._active)


if __name__ == '__main__': unittest.main()
