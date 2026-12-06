"""Pure read-only, no execution of code stored in Night Watch ZIP."""
from pathlib import Path
import hashlib
import importlib.util
import io
import os
import json
import tempfile
import unittest
import zipfile
from unittest import mock

HERE=Path(__file__).parent
SPEC=importlib.util.spec_from_file_location('nw_sealed_runner_inventory', HERE.parent / 'tools' / 'nw_sealed_runner_inventory.py')
nw=importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(nw)
ZIP=Path(os.environ.get('NW_FROZEN_ARCHIVE', str(HERE/'NightWatch-Agent-Self-Heal.zip')))

class FrozenArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not ZIP.is_file(): raise unittest.SkipTest('Frozen Library artifact not provided')
        cls.raw=ZIP.read_bytes()

    def test_exact_frozen_zip(self):
        got=nw.inspect_bytes(self.raw)
        self.assertEqual(got['status'],'SEALED_BYTES_VERIFIED_READ_ONLY')
        self.assertEqual(got['inner_members_verified'],34)
        self.assertEqual(got['native_product_stagnation_limit'],2)
        self.assertEqual(got['package_version'],'v3.8.5')
        self.assertFalse(got['safe_to_dispatch_on_windows_ipc_work_item'])
        self.assertEqual(got['model_calls_executed'],0)
        self.assertEqual(got['release'],'BLOCKED')

    def test_readonly_path(self):
        self.assertEqual(nw.inspect(ZIP)['outer_sha256'],nw.OUTER_SHA256)

    def test_outer_mutation_fails(self):
        raw=bytearray(self.raw);raw[-50] ^= 1
        with self.assertRaisesRegex(nw.VerificationError,'OUTER_SHA_MISMATCH'):nw.inspect_bytes(bytes(raw))

    def test_empty_invalid(self):
        with self.assertRaisesRegex(nw.VerificationError,'OUTER_SHA_MISMATCH'):nw.inspect_bytes(b'')

    def test_oversized_refused(self):
        with self.assertRaisesRegex(nw.VerificationError,'OUTER_SIZE_LIMIT'):nw.inspect_bytes(b'x'*(nw.MAX_OUTER+1))

    def test_archive_missing(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaisesRegex(nw.VerificationError,'SOURCE_NOT_PLAIN_FILE'):nw.inspect(Path(d)/'foo')

    def test_symlink_refused(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'source.zip';src.write_bytes(self.raw)
            link=Path(d)/'link.zip'
            try:link.symlink_to(src)
            except OSError:self.skipTest('symlinks unsupported')
            with self.assertRaisesRegex(nw.VerificationError,'SOURCE_NOT_PLAIN_FILE'):nw.inspect(link)

    def test_untrusted_size_and_unsafe_filename(self):
        for path in ('../bad','/absolute','x\\y','a//b','./x'):
            with self.subTest(path=path):
                b=io.BytesIO()
                with zipfile.ZipFile(b,'w') as z:z.writestr(path,b'secret')
                with zipfile.ZipFile(io.BytesIO(b.getvalue())) as z:
                    with self.assertRaises(nw.VerificationError):nw.secure_members(z,nw.MAX_OUTER)

    def test_duplicate_member_rejected(self):
        b=io.BytesIO()
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            with zipfile.ZipFile(b,'w') as z:
                z.writestr('abc',b'one');z.writestr('abc',b'two')
        with zipfile.ZipFile(io.BytesIO(b.getvalue())) as z:
            with self.assertRaisesRegex(nw.VerificationError,'DUPLICATE_MEMBER'):nw.secure_members(z,nw.MAX_OUTER)

    def test_member_size_limit(self):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:z.writestr('a',b'123')
        with zipfile.ZipFile(io.BytesIO(b.getvalue())) as z:
            with self.assertRaisesRegex(nw.VerificationError,'MEMBER_SIZE_LIMIT'):nw.secure_members(z,2)

    def test_bad_json_reject_nonfinite(self):
        for b in (b'{"x": NaN}',b'{"x": Infinity}',b'null',b'[]',b'not-json'):
            with self.subTest(b=b):
                with self.assertRaises(nw.VerificationError):nw.load_json(b)

    def test_mutated_closure_detected_even_if_outer_hash_patched(self):
        # Valid direct inner checksum must reject mutation even in a synthetic repackaging.
        z=zipfile.ZipFile(io.BytesIO(self.raw));nested=z.read(nw.INNER_PATH)
        with zipfile.ZipFile(io.BytesIO(nested)) as inner:
            members={m.filename:inner.read(m.filename) for m in inner.infolist()}
        members['SELF_HEAL_POLICY.json']=members['SELF_HEAL_POLICY.json'][:-1]+bytes([members['SELF_HEAL_POLICY.json'][-1]^1])
        buf=io.BytesIO()
        with zipfile.ZipFile(buf,'w',compression=zipfile.ZIP_DEFLATED) as out:
            for k,v in members.items():out.writestr(k,v)
        altered=buf.getvalue()
        with zipfile.ZipFile(io.BytesIO(self.raw)) as outer:
            outer_members={m.filename:outer.read(m.filename) for m in outer.infolist()}
        outer_members[nw.INNER_PATH]=altered
        outer_members[nw.PREFIX+'INSTALLER_MANIFEST.json']=outer_members[nw.PREFIX+'INSTALLER_MANIFEST.json'].replace(nw.INNER_SHA256.encode(),hashlib.sha256(altered).hexdigest().encode())
        outerbuf=io.BytesIO()
        with zipfile.ZipFile(outerbuf,'w',compression=zipfile.ZIP_DEFLATED) as out:
            for k,v in outer_members.items():out.writestr(k,v)
        repacked=outerbuf.getvalue()
        # Hash anchors faked in a synthetic test only; closure still rejects patched bytes.
        with mock.patch.object(nw,'OUTER_SHA256',hashlib.sha256(repacked).hexdigest()),mock.patch.object(nw,'INNER_SHA256',hashlib.sha256(altered).hexdigest()):
            with self.assertRaisesRegex(nw.VerificationError,'CLOSURE_SHA_MISMATCH'):
                nw.inspect_bytes(repacked)

if __name__=='__main__':unittest.main(verbosity=2)
