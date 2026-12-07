import hashlib
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

here=Path(__file__).resolve().parent
path=here.parent/'NW-Windows-Pinned-CLI-Version-Probe.py'
if not path.is_file():
    path=here.parent/'tools'/'nw_windows_pinned_cli_version_probe.py'
spec=importlib.util.spec_from_file_location('nw_probe',path)
p=importlib.util.module_from_spec(spec); spec.loader.exec_module(p)


class VersionProbeTests(unittest.TestCase):
    def test_exact_pins(self):
        self.assertEqual(p.PROVIDERS['claude'][1],346496160)
        self.assertEqual(p.PROVIDERS['codex'][1],333479728)
        self.assertTrue(all(v[1]<=p.MAX_EXE and len(v[2])==64 for v in p.PROVIDERS.values()))
    def test_claude_version(self):
        self.assertEqual(p.parse_version(b'2.1.42 (Claude Code)\r\n','claude'),'2.1.42')
    def test_codex_version(self):
        self.assertEqual(p.parse_version(b'codex-cli 0.174.0\n','codex'),'0.174.0')
    def test_ambiguous_or_unrecognized(self):
        for raw in (b'junk',b'codex-cli 1.2.3\ncodex-cli 1.2.4',b''):
            with self.assertRaises(p.ProbeError):p.parse_version(raw,'codex')
    def test_output_bound(self):
        with patch.object(p,'MAX_OUTPUT',8),self.assertRaises(p.ProbeError):
            p.parse_version(b'codex-cli 1.2.3','codex')
    def test_stage_exact_hash(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'source.exe'; dest=Path(d)/'target.exe'; raw=b'test source'
            source.write_bytes(raw); digest=hashlib.sha256(raw).hexdigest()
            p.stage_binary(source,dest,len(raw),digest)
            self.assertEqual(dest.read_bytes(),raw)
    def test_wrong_hash(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'source.exe'; dest=Path(d)/'target.exe'; source.write_bytes(b'wrong')
            with self.assertRaisesRegex(p.ProbeError,'PINNED_SOURCE_SHA256_DRIFT'):
                p.stage_binary(source,dest,5,'0'*64)
    def test_size_mismatch(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'source.exe'; source.write_bytes(b'wrong')
            with self.assertRaisesRegex(p.ProbeError,'PINNED_EXE_SIZE_DRIFT'):
                p.fingerprint(source,6)
    def test_stage_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            source=Path(d)/'source.exe'; link=Path(d)/'link.exe'; source.write_bytes(b'raw')
            link.symlink_to(source)
            with self.assertRaisesRegex(p.ProbeError,'REPARSE_PATH_BLOCKED'):
                p.fingerprint(link,3)

if __name__=='__main__':unittest.main()
