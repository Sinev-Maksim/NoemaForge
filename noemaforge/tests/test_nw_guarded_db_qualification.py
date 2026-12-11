"""Runner plan/source/path/result tests; no Windows API or OS launch on Linux."""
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
from unittest.mock import patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools','tests')]
import nw_guarded_db_qualification as q
import windows_canonical_db_guard as g


class RunnerTests(unittest.TestCase):
    def test_plan_is_explicit_and_never_grants_live(self):
        plan=q.plan();self.assertEqual(len(plan['source_pins']),11)
        self.assertEqual(sum(plan['tests'].values()),71);self.assertEqual(plan['profile_count'],2)
        self.assertEqual(plan['scratch_db_count'],3);self.assertEqual(plan['provider_calls'],0)
        self.assertFalse(plan['real_grant']);self.assertEqual(plan['release'],'BLOCKED')
        self.assertEqual(plan['previous_h64_diagnostics'],'NOT_RERUN')

    def test_default_plan_does_not_stage_or_create_temp(self):
        out=StringIO()
        with patch.object(sys,'argv',['runner']),patch.object(q.tempfile,'mkdtemp',side_effect=AssertionError),patch.object(q,'stage',side_effect=AssertionError),redirect_stdout(out):
            self.assertEqual(q.main(),0)
        self.assertEqual(json.loads(out.getvalue())['status'],'H65_PLAN_ONLY')

    def test_non_windows_refuses_execution_before_temp(self):
        out=StringIO()
        with patch.object(sys,'platform','linux'),patch.object(sys,'argv',['runner','--execute-disposable']),patch.object(q.tempfile,'mkdtemp',side_effect=AssertionError),redirect_stdout(out):
            self.assertEqual(q.main(),2)
        self.assertEqual(json.loads(out.getvalue())['error'],'H65_WINDOWS64_REQUIRED')

    def test_subset_requires_explicit_execute_and_native_only(self):
        for args in (['--native-only'],['--case','drift'],['--execute-disposable','--case','reviewer'],['--execute-disposable','--native-only','--case','drift','--case','drift']):
            with patch.object(sys,'argv',['runner',*args]),redirect_stderr(StringIO()),self.assertRaises(SystemExit) as exc:q.main()
            self.assertEqual(exc.exception.code,2)

    def test_probe_is_fixed_and_paths_match_own_case(self):
        root=PureWindowsPath(r'C:\scratch\nw-h65-abc')
        for role in q.ROLES:
            canary=root/('work-'+role)/'temp'/'canary.bin';db=root/('state-'+role)/q.DB
            script=base64.b64decode(q.encoded_probe(canary,db,role),validate=True).decode('utf-16-le')
            payload=re.search(r"FromBase64String\('([A-Za-z0-9+/=]+)'\)",script).group(1)
            self.assertEqual(json.loads(base64.b64decode(payload)),{'canary':str(canary),'files':[str(db.parent/n) for n in q.FILES]})
            self.assertIn('[IO.FileMode]::Open',script);self.assertIn('-2147024891',script)
            self.assertNotIn('WriteAllBytes',script);self.assertNotIn('FileMode]::Create',script)
            self.assertNotIn('Invoke-WebRequest',script)

    def test_probe_rejects_mismatched_paths(self):
        root=PureWindowsPath(r'C:\scratch\nw-h65-abc');canary=root/'work-implementer'/'temp'/'canary.bin';db=root/'state-implementer'/q.DB
        for args in ((canary,db,'reviewer'),(canary,root/'state-implementer'/'other.sqlite','implementer'),(canary,PureWindowsPath(r'C:\else\state-implementer')/q.DB,'implementer'),(canary.parent/'other.bin',db,'implementer')):
            with self.assertRaisesRegex(ValueError,'H65_PROBE_PATH_SCOPE'):q.encoded_probe(*args)

    def test_descriptor_facts_do_not_expose_sid(self):
        owner='S-1-5-21-1-2-3-4';other='S-1-5-21-9-9-9-9'
        d=g.Descriptor(owner,0x1014,((0,3,g.FULL,owner),(0,3,g.FULL,g.SYSTEM),(0,0,1,other)),((17,3,3,g.MEDIUM),))
        out=q.descriptor_facts(d,owner);self.assertTrue(out['owner_matches']);self.assertEqual([x[-1] for x in out['dacl']],['OWNER','SYSTEM','OTHER'])
        self.assertNotIn(owner,json.dumps(out));self.assertNotIn(other,json.dumps(out))

    def test_error_only_fixed_codes(self):
        self.assertEqual(q.error_code(ValueError('H65_WAL_REQUIRED')),'H65_WAL_REQUIRED')
        self.assertEqual(q.error_code(ValueError('CreateDirectoryW_WIN32_5')),'CreateDirectoryW_WIN32_5')
        self.assertEqual(q.error_code(ValueError('C:\\private\\path')),'ValueError')
        self.assertEqual(q.error_code(OSError('private')),'OSError')

    def test_run_cases_subset_does_not_replay_prior_case(self):
        report={'cases':[]}
        def role(n,root,role,run_id,journal,row):row.update(status='PASS',case=role)
        def drift(n,root,journal,row):row.update(status='PASS',case='drift')
        with patch.object(q,'role_case',side_effect=role) as r,patch.object(q,'drift_case',side_effect=drift) as d:
            q.run_cases(None,None,None,None,report,('reviewer','drift'))
        self.assertEqual([x['case'] for x in report['cases']],['reviewer','drift']);self.assertEqual(r.call_count,1);d.assert_called_once()

    def test_run_cases_blocked_stops(self):
        report={'cases':[]}
        with patch.object(q,'role_case',side_effect=ValueError('H65_TEST_FAILURE')),patch.object(q,'drift_case') as d:
            with self.assertRaisesRegex(ValueError,'H65_TEST_FAILURE'):q.run_cases(None,None,None,None,report,('implementer','drift'))
        self.assertEqual(len(report['cases']),1);d.assert_not_called()

    def test_stage_exact_bytes_and_pin_rejection(self):
        if not q.shutil.which('git'):self.fail('git required for staging test')
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();repo=root/'repo';repo.mkdir()
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL)
            git('init','-q');path=repo/'noemaforge'/'src'/'probe.py';path.parent.mkdir(parents=True);raw=b'x = 1\n';path.write_bytes(raw)
            git('add','.');git('-c','user.name=Fixture','-c','user.email=fixture@invalid','commit','-qm','fixture')
            commit=git('rev-parse','HEAD').decode().strip();target=root/'target';target.mkdir();before=list(sys.path)
            try:
                with patch.object(q,'COMMIT',commit),patch.object(q,'PINS',{'src/probe.py':q.blob(raw)}):
                    q.stage(repo,target,q.isolated_env(target))
                self.assertEqual((target/'noemaforge'/'src'/'probe.py').read_bytes(),raw)
                with patch.object(q,'COMMIT',commit),patch.object(q,'PINS',{'src/probe.py':'0'*40}):
                    with self.assertRaisesRegex(ValueError,'H65_SOURCE_PIN_DRIFT'):q.stage(repo,target,q.isolated_env(target))
            finally:sys.path[:]=before


if __name__=='__main__':unittest.main()
