"""Night Watch V15-V21 regressions: offline only, no provider calls."""
from pathlib import Path
import hashlib, os, sys, tempfile, unittest
from unittest.mock import patch
from types import SimpleNamespace
TOOLS=Path(__file__).resolve().parents[1]/'tools'
sys.path.insert(0,str(TOOLS))
import nw_ipc_provider_driver as p
import nw_continuous_supervisor as sup

class V15TerminalLoop(unittest.TestCase):
    def test_terminal_task_never_invokes_worker_even_after_restart(self):
        with tempfile.TemporaryDirectory() as td:
            s=sup.Supervisor(Path(td)); s.register({'id':'ipc','base_sha256':'1'*64,
                  'allow_paths':['noemaforge/src/source.py'],'required_gates':['B1'],'immutable_tests':True})
            with s.ledger.lease():
                s.ledger.append('ROUND', {'id':'ipc','round':1,'blockers':['B1'],
                     'passed_gates':[],'candidate_sha256':'2'*64,'review_sha256':'3'*64,
                     'verdict':'FAIL','implementer':'claude','reviewer':'codex',
                     'independent':True,'global_decision':'REQUIRED','scope_verified':True,
                     'immutable_tests_unchanged':True})
            self.assertEqual(s.state()['tasks']['ipc']['status'],'BLOCKED_GLOBAL_DECISION')
            called=[]
            with patch.dict(sup.POLICY,{'provider_execution_enabled':True,'trusted_native_adapter_attested':True}):
                with patch.object(sup.time,'sleep',side_effect=AssertionError('should stop')):
                    s.serve(poll_seconds=1,trusted_round_hook=lambda _:called.append('paid'))
            self.assertEqual(called,[])

class V16ReviewStrictness(unittest.TestCase):
    def test_never_silently_drop_malformed_disposition(self):
        base='Verdict: FAIL\nB1: blocking\nB2: resolved\nB3: resolved\nB4: resolved\nGLOBAL_DECISION: NOT_REQUIRED\n'
        self.assertEqual(p.parse_review(base)[2],['B1'])
        with self.assertRaisesRegex(ValueError,'REVIEW_MISSING_BLOCKERS'):
            p.parse_review(base.replace('B2: resolved','B2: res0lved'))
        with self.assertRaisesRegex(ValueError,'REVIEW_CONTRADICTORY_DISPOSITION_TEXT'):
            p.parse_review(base.replace('B2: resolved','B2: resolved; B2: blocking'))

class V17NestedGit(unittest.TestCase):
    def test_hidden_nested_git_never_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); (root/'.git').mkdir(); (root/'child'/'.git').mkdir(parents=True)
            (root/'child'/'.git'/'hidden.txt').write_text('mutation')
            with self.assertRaisesRegex(ValueError,'NESTED_GIT_DIRECTORY_FORBIDDEN'):
                p.exact_inventory(root)

class V18SourceAncestor(unittest.TestCase):
    def test_symlink_parent_cannot_escape_source_scope(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); outside=root/'outside';outside.mkdir();(outside/'source.py').write_text('x=1\n')
            work=root/'work';work.mkdir();(work/'tests').mkdir();(work/'tests'/'t.py').write_text('pass\n')
            try:(work/'src').symlink_to(outside,target_is_directory=True)
            except OSError:self.skipTest('host disallows symlinks')
            baseline=hashlib.sha256(b'pass\n').hexdigest()
            with self.assertRaisesRegex(ValueError,'WORKTREE_PATH_COMPONENT_UNSAFE'):
                p.statically_validate(work,baseline,Path('src/source.py'),Path('tests/t.py'))

class V19SourceSingleRead(unittest.TestCase):
    def test_ast_and_fingerprint_use_one_identical_source_read(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'src').mkdir();(root/'tests').mkdir()
            source=root/'src'/'s.py';test=root/'tests'/'t.py'
            source.write_bytes(b'v=1\n');test.write_bytes(b'pass\n')
            orig=Path.read_bytes; observed=[]
            def spy(self):
                observed.append(self)
                return orig(self)
            with patch.object(Path,'read_bytes',spy):
                self.assertEqual(p.statically_validate(root,hashlib.sha256(b'pass\n').hexdigest(),
                                 Path('src/s.py'),Path('tests/t.py')),hashlib.sha256(b'v=1\n').hexdigest())
            self.assertEqual(observed.count(source),1)

class V20BoundedGit(unittest.TestCase):
    def test_untrusted_git_output_is_bounded_before_memory_read(self):
        with tempfile.TemporaryDirectory() as td:
            def fake_run(argv,**kw):
                kw['stdout'].write(b'x'*500_001)
                return SimpleNamespace(returncode=0)
            with patch.object(p.subprocess,'run',side_effect=fake_run):
                with self.assertRaisesRegex(ValueError,'GIT_PROVENANCE_FAIL'):
                    p.exact_git_identity(Path(td))

class V21ExecutableHash(unittest.TestCase):
    def test_pinned_executable_hash_does_not_read_whole_binary(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);exe=root/'fake.exe';exe.write_bytes(b'fake-executable')
            pin=hashlib.sha256(b'fake-executable').hexdigest()
            backend=p.PinnedSubprocessBackend(argv_by_role={
                'implementer':(str(exe),'--fake'), 'reviewer':(str(exe),'--fake')},
                pinned_exe_sha256={'implementer':pin,'reviewer':pin})
            def fake_run(argv,**kw):
                kw['stdout'].write(b'fake-output')
                return SimpleNamespace(returncode=0)
            with patch.object(Path,'read_bytes',side_effect=AssertionError('unbounded read')):
                with patch.object(p.subprocess,'run',side_effect=fake_run):
                    receipt=backend.call(role='implementer',prompt='test',cwd=root,
                                         output=root/'out.log',timeout_sec=60)
            self.assertEqual(receipt.output_sha256,hashlib.sha256(b'fake-output').hexdigest())
            self.assertIsNone(receipt.estimated_usd)

