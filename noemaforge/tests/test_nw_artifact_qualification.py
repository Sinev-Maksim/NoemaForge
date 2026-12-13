"""Local tests of the inert H6.8 runner; no native APIs or provider invocation."""
import base64
import contextlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools','tests')]
import nw_artifact_qualification as q
import nw_h64_qualification as h
from windows_canonical_db_guard import Descriptor, FULL, SYSTEM, MEDIUM
from windows_host_artifact_guard import RX

OWNER='S-1-5-21-1-2-3-4'
I='S-1-15-2-1-2-3-4-5-6-7'
R='S-1-15-2-2-2-3-4-5-6-7'
SIDS=dict(implementer=I,reviewer=R)
ROOT=r'C:\Temp\nw-h68-abcdefgh'


class RunnerTests(unittest.TestCase):
    def test_plan_no_live_and_no_prior_native_matrix(self):
        p=q.plan();self.assertEqual(len(p['source_pins']),39)
        self.assertEqual(sum(p['tests'].values()),122)
        self.assertEqual(p['tests']['test_nw_native_cli_round_driver'],10)
        self.assertEqual(p['cases'],('implementer','reviewer','drift'))
        self.assertEqual(p['provider_calls'],0);self.assertEqual(p['network_capabilities'],0)
        self.assertEqual(p['previous_h64_h65_h66_native_diagnostics'],'NOT_RERUN')
        self.assertFalse(p['real_grant']);self.assertFalse(p['actual_host_attested']);self.assertEqual(p['release'],'BLOCKED')
        self.assertTrue(all(re.fullmatch('[a-f0-9]{40}',v) for v in p['source_pins'].values()))

    def test_cli_plan_and_execution_refusal(self):
        path=Path(q.__file__).resolve()
        cp=subprocess.run([sys.executable,'-I','-B',str(path)],capture_output=True,check=True,timeout=10)
        self.assertEqual(json.loads(cp.stdout)['status'],'H68_PLAN_ONLY')
        with patch.object(sys,'argv',[str(path),'--execute-disposable']),patch.object(sys,'platform','linux'),contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(q.main(),2);self.assertEqual(json.loads(out.getvalue())['error'],'H68_WINDOWS64_REQUIRED')

    def test_subset_requires_explicit_prior_evidence_mode(self):
        for args in (['--native-only'],['--case','drift'],['--execute-disposable','--case','drift'],
                     ['--execute-disposable','--native-only','--case','drift','--case','drift']):
            with self.subTest(args=args),patch.object(sys,'argv',['runner',*args]),contextlib.redirect_stderr(io.StringIO()),self.assertRaises(SystemExit) as e:
                q.main()
            self.assertEqual(e.exception.code,2)

    def test_exact_sddl_differentiates_readable_from_private(self):
        self.assertEqual(q.directory_sddl(OWNER,(I,R)),f'O:{OWNER}D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{OWNER})(A;OICI;0x1200a9;;;{I})(A;OICI;0x1200a9;;;{R})S:(ML;OICI;NW;;;ME)')
        for readers in ((),(I,I),[I],('S-1-1-0',),(I,R,I)):
            with self.subTest(readers=readers),self.assertRaises(ValueError):q.directory_sddl(OWNER,readers)
        with self.assertRaises(ValueError):q.directory_sddl('S-1-5-18',(I,))

    def test_paths_and_fixed_probe(self):
        for role in q.ROLES:
            own,other,base,canary=q.fixture_paths(ROOT,role)
            self.assertEqual(own.parent.name,'artifact-'+role);self.assertNotEqual(own.parent,other.parent)
            self.assertEqual(base.name,'baseline.txt');self.assertEqual(canary.name,'canary.bin')
            script=base64.b64decode(q.encoded_probe(ROOT,role)).decode('utf-16-le')
            encoded=re.search(r"FromBase64String\('([A-Za-z0-9+/=]+)'\)",script).group(1)
            self.assertEqual(json.loads(base64.b64decode(encoded)),dict(own=str(own),other=str(other),baseline=str(base),canary=str(canary)))
            self.assertIn('[IO.FileMode]::Open',script);self.assertIn('UnauthorizedAccessException',script)
            self.assertIn('$i -ne 4',script);self.assertNotIn('WriteAllBytes',script);self.assertNotIn('Remove-Item',script)
        for root,role in ((r'C:\Temp\existing','implementer'),(r'\\server\share\nw-h68-abcdefgh','reviewer'),
                          (r'C:\Temp\..\nw-h68-abcdefgh','implementer'),(r'C:\Temp:ads\nw-h68-abcdefgh','reviewer'),(ROOT,'other')):
            with self.subTest(root=root,role=role),self.assertRaises(ValueError):q.fixture_paths(root,role)

    def test_sanitized_metadata_and_errors(self):
        d=Descriptor(OWNER,0x9814,((0,3,FULL,SYSTEM),(0,3,FULL,OWNER),(0,3,RX,I),(0,3,RX,R)),((17,3,1,MEDIUM),))
        result=q.descriptor_facts(d,OWNER,SIDS);self.assertEqual(result['dacl'][-2:],[[0,3,RX,'IMPLEMENTER'],[0,3,RX,'REVIEWER']])
        self.assertNotIn(OWNER,json.dumps(result));self.assertNotIn(I,json.dumps(result));self.assertNotIn(R,json.dumps(result))
        self.assertEqual(q.error_code(ValueError('ARTIFACT_DACL_DRIFT')),'ARTIFACT_DACL_DRIFT')
        self.assertEqual(q.error_code(ValueError(r'C:\private\secret')),'ValueError')
        self.assertEqual(q.error_code(OSError('private')),'OSError')

    def test_system_image_only_fixed_cmd_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);n=SimpleNamespace(system=root);file=root/'cmd.exe'
            file.write_bytes(b'MZinert');self.assertEqual(q.system_cmd(n),b'MZinert')
            file.write_bytes(b'wrong image');self.assertRaisesRegex(ValueError,'H68_SYSTEM_IMAGE_DRIFT',q.system_cmd,n)

    def test_stage_exact_git_objects_not_dirty_checkout(self):
        with tempfile.TemporaryDirectory() as td,patch.object(sys,'path',list(sys.path)):
            base=Path(td);repo=base/'repo';repo.mkdir();scratch=base/'scratch';scratch.mkdir()
            env=q.isolated_env(scratch)
            def git(*args):return subprocess.check_output(['git','-C',str(repo),*args],env=env,stderr=subprocess.DEVNULL,timeout=10)
            git('init','-q');path=repo/'noemaforge'/'src'/'fixed.py';path.parent.mkdir(parents=True)
            raw=b'X = 1\n';path.write_bytes(raw);git('add','noemaforge/src/fixed.py')
            git('-c','user.name=NW Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture')
            sha=git('rev-parse','HEAD').decode().strip();path.write_bytes(b'raise RuntimeError("dirty")\n')
            with patch.multiple(q,COMMIT=sha,PINS={'src/fixed.py':q.blob(raw)}):q.stage(repo,scratch,env)
            self.assertEqual((scratch/'noemaforge/src/fixed.py').read_bytes(),raw)
            self.assertIn(b'dirty',path.read_bytes());self.assertEqual(git('rev-parse','HEAD').decode().strip(),sha)
            with patch.multiple(q,COMMIT=sha,PINS={'src/fixed.py':'0'*40}),self.assertRaisesRegex(ValueError,'H68_SOURCE_PIN_DRIFT'):
                q.stage(repo,scratch,env)

    def test_test_count_drift_is_refused(self):
        report={}
        with patch.object(q,'TESTS',{'nonexistent_module_for_h68':2}),self.assertRaisesRegex(ValueError,'H68_TEST_COUNT_DRIFT'):q.run_tests(report)
        self.assertEqual(report['regression_suites']['nonexistent_module_for_h68'],{'expected':2,'loaded':1})


class JobTests(unittest.TestCase):
    def fixture(self):
        job=Mock();job.witness.observe_before_resume.return_value='root';job.wait_drain.return_value=(None,{'root_exit':0})
        g=Mock();jobs=[];row={};return job,g,jobs,row

    def test_guards_checked_before_resume_and_after_drain(self):
        job,g,jobs,row=self.fixture();order=[]
        g.verify.side_effect=lambda:order.append('guard')
        job.wait_drain.side_effect=lambda *_:(order.append('drain'),{'root_exit':0})
        job.close.side_effect=lambda:order.append('close')
        with patch.object(h,'InertJob',return_value=job),patch.object(q,'launch',return_value='root'):
            q.run_job(None,Path('root'),'implementer',I,None,jobs,loader=True,guards=(g,),row=row)
        self.assertEqual(order,['guard','drain','guard','close']);self.assertEqual(jobs,[]);self.assertEqual(row['loader_exit']['root_exit'],0)

    def test_drift_before_resume_aborts_exact_job(self):
        job,g,jobs,row=self.fixture();g.verify.side_effect=ValueError('ARTIFACT_CONTENT_DRIFT')
        with patch.object(h,'InertJob',return_value=job),patch.object(q,'launch',return_value='root'),self.assertRaisesRegex(ValueError,'ARTIFACT_CONTENT_DRIFT'):
            q.run_job(None,Path('root'),'implementer',I,None,jobs,loader=True,guards=(g,),row=row)
        job.wait_drain.assert_not_called();job.close.assert_called_once_with(abort=True);self.assertEqual(jobs,[])

    def test_uncertain_normal_close_is_not_retried(self):
        job,g,jobs,row=self.fixture();job.close.side_effect=ValueError('H64_CLOSE_UNCERTAIN')
        with patch.object(h,'InertJob',return_value=job),patch.object(q,'launch',return_value='root'),self.assertRaisesRegex(ValueError,'H64_CLOSE_UNCERTAIN'):
            q.run_job(None,Path('root'),'implementer',I,None,jobs,loader=True,row=row)
        job.close.assert_called_once_with();self.assertEqual(jobs,[job]);self.assertEqual(row['cleanup_error'],'H64_CLOSE_UNCERTAIN')

    def test_failed_abort_preserves_outstanding_job(self):
        job,g,jobs,row=self.fixture();job.close.side_effect=ValueError('H64_ABORT_UNCERTAIN')
        with patch.object(h,'InertJob',return_value=job),patch.object(q,'launch',side_effect=ValueError('H68_LAUNCH_FAILED')),self.assertRaisesRegex(ValueError,'H64_ABORT_UNCERTAIN'):
            q.run_job(None,Path('root'),'reviewer',R,None,jobs,loader=False,row=row)
        job.close.assert_called_once_with(abort=True);self.assertEqual(jobs,[job]);self.assertEqual(row['cleanup_error'],'H64_ABORT_UNCERTAIN')

    def test_nonzero_exit_evidence_preserved(self):
        job,g,jobs,row=self.fixture();job.wait_drain.side_effect=h.NormalExitEvidenceError({'root_exit':81})
        with patch.object(h,'InertJob',return_value=job),patch.object(q,'launch',return_value='root'),self.assertRaises(h.NormalExitEvidenceError):
            q.run_job(None,Path('root'),'reviewer',R,None,jobs,loader=False,row=row)
        self.assertEqual(row['acl_probe_exit']['root_exit'],81);self.assertEqual(jobs,[])

    def test_role_probe_before_share_guard_and_loader_under_guard(self):
        import windows_host_artifact_guard as a
        import nw_claim_qualification as prior
        import windows_claim_guard as c
        events=[];p=SimpleNamespace(path='own');b=SimpleNamespace(path='baseline')
        class Guard:
            def __enter__(self):events.append('retain');return self
            def __exit__(self,*_):events.append('close')
            def verify(self):events.append('verify')
        def run(*args,loader,guards=(),row):
            events.append('loader' if loader else 'acl');self.assertEqual(len(guards),2 if loader else 0)
        row={}
        with patch.object(a,'retain_artifact_guard',side_effect=lambda _:Guard()),patch.object(c,'_NativeClaim'),patch.object(prior,'owner_open_probe',side_effect=lambda *a,denied:32 if denied else 0),patch.object(q,'run_job',side_effect=run):
            q.role_case(None,Path('root'),'implementer',SIDS,{'implementer':p,'baseline':b},None,[],row)
        self.assertEqual(events,['acl','retain','retain','loader','verify','verify','close','close'])
        self.assertEqual(row['share_errors'],[32]*4);self.assertEqual(row['owner_open_after_close'],[0]*4);self.assertEqual(row['status'],'PASS')

    def test_restrictive_drift_uses_actual_artifact_policy_and_sticky_refusal(self):
        from dataclasses import replace
        import windows_host_artifact_guard as a
        import windows_canonical_db_guard as g
        from test_windows_host_artifact_guard import FakeNative, PIN, DIR, FILE, ART
        pin=replace(PIN,readers=(I,))
        native=FakeNative()
        # Align the synthetic fixture owner/reader pins with its original owner.
        owner=pin.owner;sd=replace(DIR,dacl=tuple(x for x in DIR.dacl if x[3]!=R))
        fd=replace(FILE,dacl=tuple(x for x in FILE.dacl if x[3]!=R))
        native.desc[ART.parent]=sd;native.desc[ART]=fd
        n=SimpleNamespace(owner=owner)
        def acl(*args):
            native.desc[ART.parent]=replace(sd,control=0x9c14,dacl=tuple(x for x in sd.dacl if x[3]!=SYSTEM))
        n.acl=acl
        with tempfile.TemporaryDirectory() as td:
            file=Path(td)/'baseline.txt';file.write_bytes(q.BASELINE);row={}
            with patch.object(q,'provision',return_value=(file,pin)),patch.object(a,'retain_artifact_guard',side_effect=lambda p:a._ArtifactGuard(p,native)),patch.object(g,'_Native',return_value=native),patch.object(g,'directory_path',side_effect=lambda _:ART.parent),patch.object(h,'record'):
                q.drift_case(n,Path(td),SIDS,None,row)
            self.assertEqual(row['guard_error'],'ARTIFACT_DACL_DRIFT');self.assertEqual(row['sticky_error'],'ARTIFACT_GUARD_UNAVAILABLE')
            self.assertTrue(row['content_unchanged']);self.assertEqual(row['status'],'PASS');self.assertFalse(native.opened)

    def test_drift_subset_retires_only_owned_profiles(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);n=Mock();names=[];report={'cases':[]}
            def create(name,owned):owned.append(name);names.append(name);return I if 'implementer' in name else R
            n.create_profile.side_effect=create
            def scratch(n,p,sid):(p/'temp').mkdir(parents=True)
            with patch.object(h,'record'),patch.object(h,'prepare_scratch',side_effect=scratch),patch.object(h,'retire') as retire,patch.object(q,'system_cmd') as image,patch.object(q,'role_case') as role,patch.object(q,'drift_case',side_effect=lambda n,r,s,j,row:row.update(status='PASS')):
                q.run_cases(n,root,'a'*32,None,report,('drift',))
            image.assert_not_called();role.assert_not_called();self.assertEqual([x.args[1] for x in retire.call_args_list],names)
            self.assertEqual(report['profiles_retired_count'],2);self.assertTrue(report['profiles_retired'])

    def test_uncertain_job_prevents_profile_retirement(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);n=Mock();report={'cases':[]}
            def create(name,owned):owned.append(name);return I if 'implementer' in name else R
            n.create_profile.side_effect=create
            def scratch(n,p,sid):(p/'temp').mkdir(parents=True)
            def case(n,root,role,sids,pins,journal,jobs,row):jobs.append(object());raise ValueError('H68_CLOSE_UNCERTAIN')
            with patch.object(h,'record'),patch.object(h,'prepare_scratch',side_effect=scratch),patch.object(h,'retire') as retire,patch.object(q,'system_cmd',return_value=b'MZfixture'),patch.object(q,'provision',return_value=(None,None)),patch.object(q,'role_case',side_effect=case),self.assertRaisesRegex(ValueError,'H68_JOB_CLEANUP_UNVERIFIED'):
                q.run_cases(n,root,'b'*32,None,report,('implementer',))
            retire.assert_not_called();self.assertFalse(report['profiles_retired']);self.assertEqual(report['cases'][0]['failure'],'H68_CLOSE_UNCERTAIN')


if __name__=='__main__':unittest.main()
