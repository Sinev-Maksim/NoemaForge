import hashlib
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import nw_windows_provider_inventory as p


class InventoryTests(unittest.TestCase):
    def test_synthetic_pe(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'codex.exe'
            raw = bytearray(80); raw[:2] = b'MZ'
            struct.pack_into('<I', raw, 60, 64)
            raw[64:68] = b'PE\0\0'; struct.pack_into('<H', raw, 68, 0x8664)
            f.write_bytes(raw)
            r = p.inspect_file(f)
            self.assertEqual(r['classification'], 'PE_EXE_CANDIDATE')
            self.assertEqual(r['sha256'], hashlib.sha256(raw).hexdigest())
            self.assertEqual(r['pe_machine'], '0x8664')

    def test_wrapper(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'claude.cmd'; f.write_bytes(b'echo synthetic')
            self.assertEqual(p.inspect_file(f)['classification'], 'WRAPPER_OR_NON_PE')

    def test_missing_and_size(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / 'claude.exe'
            self.assertIsNone(p.inspect_file(f))
            f.write_bytes(b'1234')
            with patch.object(p, 'MAX_BYTES', 3):
                self.assertEqual(p.inspect_file(f)['classification'], 'SIZE_OUTSIDE_DRIVER_LIMIT')

    def test_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / 'real'; target.write_bytes(b'x')
            f = Path(d) / 'codex.exe'; f.symlink_to(target)
            self.assertEqual(p.inspect_file(f)['classification'], 'REPARSE_PATH_UNSUPPORTED')

    def test_npm_vendor_layouts(self):
        root = Path('npm')
        paths = list(p.npm_codex_candidates(root))
        self.assertEqual(len(paths), 12)
        self.assertEqual(len(set(paths)), 12)
        self.assertIn(root / 'node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe', paths)
        self.assertIn(root / 'node_modules/@openai/codex-win32-arm64/vendor/aarch64-pc-windows-msvc/codex/codex.exe', paths)
        self.assertIn(root / 'node_modules/@openai/codex/vendor/x86_64-pc-windows-msvc/codex/codex.exe', paths)

    def test_observed_executable_size_limit(self):
        self.assertEqual(p.MAX_BYTES, 512 * 1024 * 1024)
        self.assertGreaterEqual(p.MAX_BYTES, 346496160)

    def test_path_admission(self):
        for raw in ('', 'relative', 'C:relative', r'\\server\share', r'\\?\C:\path'):
            self.assertIsNone(p.local_fixed_dir(raw, lambda _: 3))
        self.assertIsNone(p.local_fixed_dir(r'C:\bin', lambda _: 4))
        self.assertIsNotNone(p.local_fixed_dir(r'C:\bin', lambda _: 3))


if __name__ == '__main__':
    unittest.main()
