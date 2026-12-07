"""Pure fixture boundary tests; no Win32 or real model invocation."""
import base64
from dataclasses import replace
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import nw_windows_cli_engine as engine
import nw_windows_engine_qualification as q
from nw_native_cli_launch import RoleProfile


class QualificationTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory(prefix='nw-engine-qual-'); self.addCleanup(td.cleanup)
        self.root=Path(td.name).resolve(); self.system=self.root/'system'
        self.exe=self.system/'WindowsPowerShell'/'v1.0'/'powershell.exe'
        self.exe.parent.mkdir(parents=True); self.exe.write_bytes(b'fake fixture executable for pure tests')
        self.impl=RoleProfile('implementer','NoemaForge.NW.Claude.'+'a'*32,'S-1-15-2-1-2-3-4-5-6-7',str(self.root/'claude-config'))
        self.rev=RoleProfile('reviewer','NoemaForge.NW.Codex.'+'b'*32,'S-1-15-2-2-2-3-4-5-6-7',str(self.root/'codex-config'))
        self.binding=engine.PreparedWindowsBinding((self.impl,self.rev),str(self.exe),self.impl.config_dir,str(self.root/'ledger'),*(['0'*64]*5))
        self.plan=q.fixture_plan('implementer',self.system)
        self.out=self.root/'output'/'implementer.stdout'; self.err=self.root/'output'/'implementer.stderr'

    def validate(self,**changes):
        args=dict(case='implementer',plan=self.plan,binding=self.binding,profile=self.impl,cwd=self.root,stdout=self.out,stderr=self.err)
        with patch.object(q,'system_directory',return_value=self.system):
            q.validate_fixture(**(args|changes))

    def test_exact_fixture_plan(self):
        self.validate()
        for case in q.CASES:
            argv=q.fixture_argv(case)
            self.assertEqual(argv[:4],('-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand'))
            script=base64.b64decode(argv[-1]).decode('utf-16-le')
            self.assertIn('NW_ENGINE_INPUT_V1',script)
        self.assertEqual(len({q.fixture_argv(c) for c in q.CASES}),4)

    def test_cannot_substitute_command_prompt_or_timeout(self):
        for changes in ({'argv':('-Command','whoami')},{'stdin':b'arbitrary'},{'timeout_sec':99},{'role':'reviewer'}, {'exe_sha256':'0'*64}):
            with self.subTest(changes=changes),self.assertRaisesRegex(ValueError,'LAB_FIXTURE_FIXED_COMMAND_REQUIRED'):
                self.validate(plan=replace(self.plan,**changes))

    def test_cannot_substitute_binary_or_output_or_profile(self):
        for changes in ({'binding':replace(self.binding,staged_exe=str(self.root/'other.exe'))},
                        {'stdout':self.root/'different.txt'}, {'profile':self.rev},
                        {'binding':replace(self.binding,scratch_dir=str(self.root/'outside'))}):
            with self.subTest(changes=changes),self.assertRaises(ValueError): self.validate(**changes)

    def test_unknown_fixture_case_rejected(self):
        with self.assertRaisesRegex(ValueError,'LAB_FIXTURE_SCHEMA'): self.validate(case='live')

    def test_live_kernel_and_fake_authority_stay_blocked(self):
        with self.assertRaisesRegex(ValueError,'LAB_WINDOWS_ENGINE_LIVE_DISABLED'):
            engine._run_contained(None,None,None,None,None,None,None,None)
        with self.assertRaisesRegex(ValueError,'LAB_FIXTURE_AUTHORITY_FORBIDDEN'):
            engine._run_contained(None,object(),None,None,None,None,None,None,fixture_case='implementer')

if __name__=='__main__': unittest.main()
