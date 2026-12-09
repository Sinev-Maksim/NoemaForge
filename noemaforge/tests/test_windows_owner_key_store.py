"""Pure policy and loader sequencing tests; native Win32/DPAPI not mocked as evidence."""
from contextlib import contextmanager
import hashlib
from pathlib import Path, PureWindowsPath
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import windows_owner_key_store as ks

OWNER = 'S-1-5-21-1-2-3-1001'
ROOT = r'C:\Users\fixture\NF-KeyStore'
CIPHER = b'synthetic opaque ciphertext, not an actual DPAPI blob'
PIN = hashlib.sha256(CIPHER).hexdigest()
KEY = bytes(range(1, 33))
DESC = dict(observed_owner=OWNER, control=0x1014,
            dacl=((0, 0x1F01FF, 'S-1-5-18'), (0, 0x1F01FF, OWNER)),
            label=((0x11, 3, 'S-1-16-8192'),))


class PolicyTests(unittest.TestCase):
    def test_exact_owner_system_policy(self):
        ks.verify_key_descriptor(OWNER, **DESC)
        ks.verify_key_descriptor(OWNER, **{**DESC, 'dacl': DESC['dacl'][::-1]})

    def test_missing_protected_dacl(self):
        for control in (0x14, 0x1010, 0x1004, 0):
            with self.subTest(control=control), self.assertRaisesRegex(ValueError, 'H6_STORE_DESCRIPTOR_CONTROL'):
                ks.verify_key_descriptor(OWNER, **{**DESC, 'control': control})

    def test_wrong_owner(self):
        with self.assertRaisesRegex(ValueError, 'H6_STORE_OWNER_DRIFT'):
            ks.verify_key_descriptor(OWNER, **{**DESC, 'observed_owner': 'S-1-5-18'})

    def test_no_package_or_world_access(self):
        for sid in ('S-1-15-2-1', 'S-1-15-2-1-2-3-4-5-6-7', 'S-1-1-0', 'S-1-5-32-544'):
            with self.subTest(sid=sid), self.assertRaisesRegex(ValueError, 'H6_STORE_DACL_DRIFT'):
                ks.verify_key_descriptor(OWNER, **{**DESC, 'dacl': DESC['dacl'] + ((0, 1, sid),)})

    def test_missing_or_changed_ace(self):
        for acl in ((), DESC['dacl'][:1], ((0, 1, OWNER), DESC['dacl'][0]), DESC['dacl'] + DESC['dacl']):
            with self.subTest(acl=acl), self.assertRaisesRegex(ValueError, 'H6_STORE_DACL_DRIFT'):
                ks.verify_key_descriptor(OWNER, **{**DESC, 'dacl': acl})

    def test_mic_requires_read_and_write_up_denial(self):
        for label in ((), ((0x11, 1, 'S-1-16-8192'),), ((0x11, 3, 'S-1-16-4096'),), DESC['label'] * 2):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, 'H6_STORE_MIC_DRIFT'):
                ks.verify_key_descriptor(OWNER, **{**DESC, 'label': label})

    def test_key_format_domain_separator(self):
        self.assertEqual(ks._decode_key(ks.KEY_MAGIC + KEY), KEY)
        for value in (KEY, b'x' + ks.KEY_MAGIC + KEY, ks.KEY_MAGIC + KEY[:-1], ks.KEY_MAGIC + KEY + b'x', ks.KEY_MAGIC + bytes(32)):
            with self.subTest(value_length=len(value)), self.assertRaises(ValueError):
                ks._decode_key(value)

    def test_valid_path(self):
        self.assertEqual(ks._root(ROOT), PureWindowsPath(ROOT))

    def test_path_rejects_noncanonical_windows_names(self):
        for p in (r'\\server\share\keys', r'\\?\C:\keys', r'C:keys', 'C:\\', r'C:\keys\..\x', r'C:\keys\.\x',
                  r'C:\keys\NUL.txt', r'C:\keys\x:stream', r'C:\keys\x.', r'C:\keys\x ', r'C:\keys\\x',
                  r'C:/keys', 'C:\\keys\\a\n', 'C:\\' + 'x'*250, r'C:\keys\COM¹.txt', r'C:\keys\CONIN$', r'C:\keys\CONOUT$'):
            with self.subTest(path=p), self.assertRaisesRegex(ValueError, 'H6_STORE_PATH'):
                ks._root(p)

    @unittest.skipIf(sys.platform == 'win32', 'requires non-Windows host')
    def test_non_windows_refuses_before_native_access(self):
        with mock.patch.object(ks, '_NativeOwnerStore') as native:
            with self.assertRaisesRegex(ValueError, 'H6_STORE_WINDOWS64_REQUIRED'):
                ks.load_owner_key(root=ROOT, expected_owner_sid=OWNER, expected_blob_sha256=PIN)
            native.assert_not_called()


class FakeNative:
    def __init__(self):
        self.calls = []
        self.held = set()
        self.fail_at = None
        self.fail_after = 1
        self.counter = {}
        self.cipher = CIPHER
        self.plain = ks.KEY_MAGIC + KEY
        self.file_snapshot = (1, 2, 3, 0x20, 1, len(CIPHER), 4, 5)

    def mark(self, stage, handle=None):
        self.calls.append((stage, handle))
        self.counter[stage] = self.counter.get(stage, 0) + 1
        if self.fail_at == stage and self.counter[stage] == self.fail_after:
            raise ValueError('FIXTURE_' + stage)

    def verify_broker(self, owner):
        self.mark('broker', owner)

    def verify_drive(self, root):
        self.mark('drive', str(root))

    @contextmanager
    def open(self, path, *, directory):
        handle = str(path)
        self.mark('open_dir' if directory else 'open_file', handle)
        self.held.add(handle)
        try:
            yield handle
        finally:
            self.held.remove(handle)
            self.calls.append(('close', handle))

    def verify_policy(self, handle, owner):
        if handle not in self.held:
            raise AssertionError('policy on closed handle')
        self.mark('policy', handle)

    def verify_path(self, handle, path):
        if handle not in self.held:
            raise AssertionError('path on closed handle')
        self.mark('path', handle)

    def snapshot(self, handle, *, directory):
        if handle not in self.held:
            raise AssertionError('snapshot on closed handle')
        self.mark('snapshot_dir' if directory else 'snapshot_file', handle)
        return self.file_snapshot if not directory else (1, 2, 3, 0x10, 1, 0, 4, 5)

    def read(self, handle, size):
        if handle not in self.held:
            raise AssertionError('read on closed handle')
        self.mark('read', handle)
        return self.cipher

    def unprotect(self, ciphertext):
        if len(self.held) != 5:
            raise AssertionError('directory chain or file handle released')
        self.mark('unprotect')
        return self.plain


class LoaderTests(unittest.TestCase):
    def setUp(self):
        self.native = FakeNative()
        self.addCleanup(self.assertFalse, self.native.held)
        self.platform = mock.patch.object(ks.sys, 'platform', 'win32'); self.platform.start(); self.addCleanup(self.platform.stop)
        self.factory = mock.patch.object(ks, '_NativeOwnerStore', return_value=self.native)
        self.construct = self.factory.start(); self.addCleanup(self.factory.stop)

    def load(self, **kw):
        return ks.load_owner_key(**{'root': ROOT, 'expected_owner_sid': OWNER, 'expected_blob_sha256': PIN, **kw})

    def test_success_only_after_reverification_and_cleanup(self):
        self.assertEqual(self.load(), KEY)
        stages = [x[0] for x in self.native.calls]
        self.assertEqual(stages.count('broker'), 2)
        self.assertEqual(stages.count('policy'), 4)
        self.assertEqual(stages.count('close'), 5)
        self.assertLess(stages.index('policy'), stages.index('read'))
        self.assertLess(stages.index('read'), stages.index('unprotect'))
        self.assertLess(stages.index('unprotect'), stages.index('path'))
        self.assertEqual(self.native.calls[-1], ('close', 'C:\\'))

    def test_pin_validation_before_native(self):
        for pin in ('', 'a'*63, 'A'*64, 'x'*64, None):
            with self.subTest(pin=pin), self.assertRaisesRegex(ValueError, 'H6_STORE_PIN_REQUIRED'):
                self.load(expected_blob_sha256=pin)
        self.construct.assert_not_called()

    def test_wrong_owner_format_before_native(self):
        with self.assertRaises(ValueError):
            self.load(expected_owner_sid='S-1-5-18')
        self.construct.assert_not_called()

    def test_owner_token_failure_no_open(self):
        self.native.fail_at = 'broker'
        with self.assertRaisesRegex(ValueError, 'FIXTURE_broker'):
            self.load()
        self.assertFalse(any(s.startswith('open') for s, _ in self.native.calls))

    def test_drive_failure_no_open(self):
        self.native.fail_at = 'drive'
        with self.assertRaisesRegex(ValueError, 'FIXTURE_drive'):
            self.load()
        self.assertFalse(any(s.startswith('open') for s, _ in self.native.calls))

    def test_missing_root_or_file_closes_owned_handles(self):
        for stage, count in (('open_dir', 3), ('open_file', 1)):
            self.native = FakeNative(); self.construct.return_value = self.native
            self.native.fail_at, self.native.fail_after = stage, count
            with self.subTest(stage=stage), self.assertRaises(ValueError):
                self.load()
            self.assertFalse(self.native.held)

    def test_directory_acl_denied_before_file_open(self):
        self.native.fail_at = 'policy'
        with self.assertRaises(ValueError): self.load()
        self.assertNotIn('open_file', [s for s, _ in self.native.calls])

    def test_file_acl_denied_before_read(self):
        self.native.fail_at = 'policy'; self.native.fail_after = 2
        with self.assertRaises(ValueError): self.load()
        self.assertNotIn('read', [s for s, _ in self.native.calls])

    def test_ciphertext_pin_mismatch_no_dpapi(self):
        self.native.cipher = b'x' * len(CIPHER)
        with self.assertRaisesRegex(ValueError, 'H6_STORE_CIPHERTEXT_PIN_MISMATCH'): self.load()
        self.assertNotIn('unprotect', [s for s, _ in self.native.calls])

    def test_read_size_mismatch_no_dpapi(self):
        self.native.cipher = CIPHER[:-1]
        with self.assertRaisesRegex(ValueError, 'H6_STORE_CIPHERTEXT_PIN_MISMATCH'): self.load()
        self.assertNotIn('unprotect', [s for s, _ in self.native.calls])

    def test_dpapi_failure_no_key_returned(self):
        self.native.fail_at = 'unprotect'
        with self.assertRaisesRegex(ValueError, 'FIXTURE_unprotect'): self.load()

    def test_decrypted_format_failure(self):
        self.native.plain = KEY
        with self.assertRaisesRegex(ValueError, 'H6_STORE_KEY_FORMAT'): self.load()

    def test_post_decrypt_acl_drift_denies(self):
        self.native.fail_at = 'policy'; self.native.fail_after = 3
        with self.assertRaisesRegex(ValueError, 'FIXTURE_policy'): self.load()

    def test_post_decrypt_broker_drift_denies(self):
        self.native.fail_at = 'broker'; self.native.fail_after = 2
        with self.assertRaisesRegex(ValueError, 'FIXTURE_broker'): self.load()

    def test_post_decrypt_path_drift_denies(self):
        self.native.fail_at = 'path'
        with self.assertRaisesRegex(ValueError, 'FIXTURE_path'): self.load()

    def test_post_decrypt_file_identity_drift_denies(self):
        original = self.native.snapshot
        def snapshot(handle, *, directory):
            result = original(handle, directory=directory)
            return result if directory or self.native.counter['snapshot_file'] == 1 else (9, *result[1:])
        self.native.snapshot = snapshot
        with self.assertRaisesRegex(ValueError, 'H6_STORE_FILE_DRIFT'): self.load()

    def test_no_fallback_to_default_key(self):
        self.native.fail_at = 'open_file'
        with mock.patch.dict('os.environ', {'NF_OWNER_KEY': 'fixture-not-a-key'}):
            with self.assertRaises(ValueError): self.load()
        self.assertNotIn('unprotect', [s for s, _ in self.native.calls])


if __name__ == '__main__':
    unittest.main()
