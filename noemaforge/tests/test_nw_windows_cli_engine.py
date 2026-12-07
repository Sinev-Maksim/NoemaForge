"""Pure validation of prepared Windows engine, no Win32 or provider calls."""
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw_native_cli_launch import RoleProfile, build_plan
from nw_windows_cli_engine import PreparedWindowsBinding, WindowsContainedEngine, validate_binding


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.profiles=(RoleProfile('implementer','NoemaForge.NW.Claude.'+'a'*32,'S-1-15-2-1-2-3-4-5-6-7',r'C:\NW\claude-auth'),
                       RoleProfile('reviewer','NoemaForge.NW.Codex.'+'b'*32,'S-1-15-2-2-2-3-4-5-6-7',r'C:\NW\codex-auth'))
        self.plan=build_plan(role='implementer',call_id='c1',model='sonnet',prompt='synthetic',timeout_sec=60,claude_estimate_cap_usd='3')
        self.lease=SimpleNamespace(profile_sid=self.profiles[0].sid)
        self.binding=PreparedWindowsBinding(self.profiles,r'C:\NW\bin\claude.exe',r'C:\NW\scratch',r'C:\NW\ledger',*(['a'*64]*5))
        self.paths=dict(cwd=r'C:\NW\work',output_dir=r'C:\NW\out',owner_home=r'C:\Users\Owner')
    def test_valid_prepared_binding(self):
        self.assertEqual(validate_binding(self.binding,self.plan,self.lease,**self.paths),self.profiles[0])
    def test_live_disabled(self):
        with self.assertRaisesRegex(ValueError,'LAB_WINDOWS_ENGINE_LIVE_DISABLED'):
            WindowsContainedEngine().execute(plan=self.plan,lease=self.lease,authority=None,cwd=None,stdout=None,stderr=None)
    def test_role_sid_drift(self):
        with self.assertRaisesRegex(ValueError,'LAB_ENGINE_PROFILE_SCOPE'):
            validate_binding(self.binding,self.plan,SimpleNamespace(profile_sid=self.profiles[1].sid),**self.paths)
    def test_unsafe_binding(self):
        for kw in ({'staged_exe':r'C:\NW\work\claude.exe'},{'staged_exe':r'C:\NW\bin\codex.exe'},
                   {'scratch_dir':r'C:\NW\ledger\scratch'},{'scratch_dir':r'C:\NW\codex-auth'},
                   {'staged_exe':r'C:\Users\Owner\.claude\claude.exe'},{'egress_policy_sha256':'invalid'}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):
                validate_binding(replace(self.binding,**kw),self.plan,self.lease,**self.paths)

if __name__=='__main__':unittest.main()
