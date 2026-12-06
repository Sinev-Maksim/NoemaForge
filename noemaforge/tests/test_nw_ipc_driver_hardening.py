"""Versioned provider driver hardening regressions: offline only."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
TOOLS=Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0,str(TOOLS))
import nw_ipc_provider_driver as p

GOOD='Verdict: FAIL\n## Blocking Issues\nB1: blocking\nB2: resolved\nB3: resolved\nB4: resolved\nGLOBAL_DECISION: NOT_REQUIRED\n'

class ReviewHardening(unittest.TestCase):
    def test_decision_is_last_nonempty_line(self):
        self.assertEqual(p.parse_review(GOOD),('FAIL','NOT_REQUIRED',['B1']))
        with self.assertRaisesRegex(ValueError,'REVIEW_GLOBAL_DECISION_NOT_FINAL'):
            p.parse_review(GOOD+'Untrusted epilogue\n')
    def test_markdown_bold_resolved(self):
        s=GOOD.replace('B1: blocking','- **B1: blocking.**').replace('B2: resolved','- **B2: resolved.**')
        self.assertEqual(p.parse_review(s)[2],['B1'])
    def test_duplicate_global_marker(self):
        with self.assertRaisesRegex(ValueError,'REVIEW_GLOBAL_DECISION_INVALID'):
            p.parse_review(GOOD+'GLOBAL_DECISION: NOT_REQUIRED\n')
class InventoryHardening(unittest.TestCase):
    def test_inventory_hash_streaming(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/'normal.bin').write_bytes(b'a'*100_000)
            with patch.object(Path, 'read_bytes', side_effect=AssertionError('unbounded read_bytes')):
                observed=p.exact_inventory(root)
            import hashlib
            self.assertEqual(observed['normal.bin'],hashlib.sha256(b'a'*100_000).hexdigest())

    def test_sparse_oversize_file_rejected_without_allocation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with (root/'oversized.bin').open('wb') as f:f.truncate(500_000_001)
            with self.assertRaisesRegex(ValueError,'WORKTREE_RESOURCE_CAP'):
                p.exact_inventory(root)

    def test_symlink_directory_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            (root/'real').mkdir()
            try:(root/'aliased').symlink_to(root/'real',target_is_directory=True)
            except OSError:self.skipTest('host disallows symlinks')
            with self.assertRaisesRegex(ValueError,'WORKTREE_DIRECTORY_LINK'):
                p.exact_inventory(root)
class SubprocessSpecificationHardening(unittest.TestCase):
    def test_role_hash_mapping_must_match_exactly(self):
        with self.assertRaisesRegex(ValueError,'CLI_ROLE_SET'):
            p.PinnedSubprocessBackend(argv_by_role={
                'implementer':('/never/real','x'), 'reviewer':('/never/real','x')},
                pinned_exe_sha256={'implementer':'0'*64})

    def test_no_newline_nul_or_empty_argv(self):
        for bad in ('', 'bad\x00flag', 'bad\nflag', 'bad\rflag'):
            with self.subTest(bad=repr(bad)):
                with self.assertRaisesRegex(ValueError,'CLI_ARGV_NOT_FIXED'):
                    p.PinnedSubprocessBackend(argv_by_role={
                        'implementer':('/never/real',bad),
                        'reviewer':('/never/real','ok')},
                        pinned_exe_sha256={'implementer':'0'*64,'reviewer':'0'*64})

    def test_symlink_output_parent_not_usable(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td)
            (base/'real').mkdir()
            try:(base/'link').symlink_to(base/'real',target_is_directory=True)
            except OSError:self.skipTest('host disallows symlinks')
            exe=base/'program';exe.write_bytes(b'fake-exe')
            import hashlib
            pin=hashlib.sha256(exe.read_bytes()).hexdigest()
            backend=p.PinnedSubprocessBackend(argv_by_role={
                'implementer':(str(exe),'--version'), 'reviewer':(str(exe),'--version')},
                pinned_exe_sha256={'implementer':pin,'reviewer':pin})
            with self.assertRaisesRegex(ValueError,'CLI_LOG_PATH_NOT_FRESH'):
                backend.call(role='implementer', prompt='fake', cwd=base,
                             output=base/'link'/'unused.log',timeout_sec=60)

if __name__=='__main__':unittest.main()
