"""Qualification package checks; no native Win32 execution on Linux."""
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO
from pathlib import Path, PureWindowsPath
import base64
import json
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools','tests')]
import nw_claim_qualification as q


class RunnerTests(unittest.TestCase):
    def test_plan_and_pins(self):
        p=q.plan();self.assertEqual(len(p['source_pins']),26);self.assertEqual(sum(p['tests'].values()),29)
        self.assertEqual(p['previous_h64_h65_diagnostics'],'NOT_RERUN');self.assertEqual(p['provider_calls'],0)
        self.assertFalse(p['real_grant']);self.assertEqual(p['release'],'BLOCKED')
    def test_plan_never_stages(self):
        out=StringIO()
        with patch.object(sys,'argv',['runner']),patch.object(q.tempfile,'mkdtemp',side_effect=AssertionError),patch.object(q,'stage',side_effect=AssertionError),redirect_stdout(out):self.assertEqual(q.main(),0)
        self.assertEqual(json.loads(out.getvalue())['status'],'H66_PLAN_ONLY')
    def test_non_windows_refuses_before_scratch(self):
        out=StringIO()
        with patch.object(sys,'platform','linux'),patch.object(sys,'argv',['runner','--execute-disposable']),patch.object(q.tempfile,'mkdtemp',side_effect=AssertionError),redirect_stdout(out):self.assertEqual(q.main(),2)
        self.assertEqual(json.loads(out.getvalue())['error'],'H66_WINDOWS64_REQUIRED')
    def test_subset_gate(self):
        for args in (['--native-only'],['--case','guard'],['--execute-disposable','--case','guard'],['--execute-disposable','--native-only','--case','guard','--case','guard']):
            with patch.object(sys,'argv',['runner',*args]),redirect_stderr(StringIO()),self.assertRaises(SystemExit) as exc:q.main()
            self.assertEqual(exc.exception.code,2)
    def test_probe_is_fixed_and_read_only(self):
        root=PureWindowsPath(r'C:\scratch\nw-h66-abcd')
        for role in q.ROLES:
            canary=root/('work-'+role)/'temp'/'canary.bin';claim=root/('claims-'+role)/('call-'+role+'.claim.json')
            script=base64.b64decode(q.encoded_probe(canary,claim,role),validate=True).decode('utf-16-le')
            payload=re.search(r"FromBase64String\('([A-Za-z0-9+/=]+)'\)",script).group(1)
            self.assertEqual(json.loads(base64.b64decode(payload)),{'canary':str(canary),'claim':str(claim)})
            for x in ('[IO.FileMode]::Open','-2147024891','[IO.FileAccess]::Write'):self.assertIn(x,script)
            for x in ('WriteAllBytes','FileMode]::Create','Remove-Item','Invoke-WebRequest'):self.assertNotIn(x,script)
    def test_probe_rejects_mismatched_paths(self):
        root=PureWindowsPath(r'C:\scratch\nw-h66-abcd');canary=root/'work-implementer'/'temp'/'canary.bin';claim=root/'claims-implementer'/'call-implementer.claim.json'
        for args in ((canary,claim,'reviewer'),(canary,claim.parent/'other.claim.json','implementer'),(canary,PureWindowsPath(r'C:\else\claims-implementer')/claim.name,'implementer'),(canary.parent/'other.bin',claim,'implementer')):
            with self.assertRaisesRegex(ValueError,'H66_PROBE_PATH_SCOPE'):q.encoded_probe(*args)
    def test_owner_probe_requires_sharing_violation(self):
        n=Mock();path=PureWindowsPath(r'C:\scratch\claims-guard\call-guard.claim.json');n.CreateFileW.return_value=None
        # ctypes last-error functions exist only on native Windows.
        with patch.object(q.C,'set_last_error',create=True),patch.object(q.C,'get_last_error',return_value=32,create=True):
            self.assertEqual(q.owner_open_probe(n,path,2,denied=True),32);n.CreateFileW.assert_called_once_with(str(path),2,7,None,3,0x00200000,None)
            n.check.assert_not_called()
        with patch.object(q.C,'set_last_error',create=True),patch.object(q.C,'get_last_error',return_value=5,create=True),self.assertRaisesRegex(ValueError,'H66_OWNER_OPEN_5'):
            q.owner_open_probe(n,path,0x10000,denied=True)
    def test_owner_probe_closes_even_unexpected_success(self):
        n=Mock();n.CreateFileW.return_value=12
        with patch.object(q.C,'set_last_error',create=True),patch.object(q.C,'get_last_error',return_value=0,create=True):
            with self.assertRaisesRegex(ValueError,'H66_SHARE_GUARD_BYPASSED'):q.owner_open_probe(n,'fixture',2,denied=True)
            n.check.assert_called_once_with(n.CloseHandle,12);n.check.reset_mock()
            self.assertEqual(q.owner_open_probe(n,'fixture',0x10000,denied=False),0);n.check.assert_called_once_with(n.CloseHandle,12)
            with self.assertRaisesRegex(ValueError,'H66_ACCESS_PROBE_SCOPE'):q.owner_open_probe(n,'fixture',0x40000000,denied=False)
    def test_sanitized_errors(self):
        for code in ('H66_SHARE_GUARD_BYPASSED','CLAIM_GUARD_CONTENT_DRIFT','DB_GUARD_DACL_DRIFT','CreateDirectoryW_WIN32_5'):
            self.assertEqual(q.error_code(ValueError(code)),code)
        self.assertEqual(q.error_code(ValueError(r'C:\private\path')),'ValueError')
    def test_subset_and_failure_stop(self):
        report={'cases':[]}
        def role(n,root,role,run_id,journal,row):row.update(status='PASS',case=role)
        def guard(n,root,journal,row):row.update(status='PASS',case='guard')
        with patch.object(q,'role_case',side_effect=role) as r,patch.object(q,'guard_case',side_effect=guard) as g:
            q.run_cases(None,None,None,None,report,('reviewer','guard'))
            self.assertEqual([x['case'] for x in report['cases']],['reviewer','guard']);self.assertEqual(r.call_count,1);g.assert_called_once()
        with patch.object(q,'role_case',side_effect=ValueError('H66_TEST_FAILURE')),patch.object(q,'guard_case') as g:
            with self.assertRaisesRegex(ValueError,'H66_TEST_FAILURE'):q.run_cases(None,None,None,None,{'cases':[]},('implementer','guard'))
            g.assert_not_called()
    def test_stage_exact_bytes_and_pin_rejection(self):
        if not q.shutil.which('git'):self.fail('git required')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();repo=root/'repo';repo.mkdir()
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL)
            git('init','-q');path=repo/'noemaforge'/'src'/'probe.py';path.parent.mkdir(parents=True);raw=b'x = 1\n';path.write_bytes(raw)
            git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@invalid','commit','-qm','fixture')
            commit=git('rev-parse','HEAD').decode().strip();target=root/'target';target.mkdir();before=list(sys.path)
            try:
                with patch.object(q,'COMMIT',commit),patch.object(q,'PINS',{'src/probe.py':q.blob(raw)}):q.stage(repo,target,q.isolated_env(target))
                self.assertEqual((target/'noemaforge'/'src'/'probe.py').read_bytes(),raw)
                with patch.object(q,'COMMIT',commit),patch.object(q,'PINS',{'src/probe.py':'0'*40}),self.assertRaisesRegex(ValueError,'H66_SOURCE_PIN_DRIFT'):q.stage(repo,target,q.isolated_env(target))
            finally:sys.path[:]=before

if __name__=='__main__':unittest.main()
