"""Local runner policy and real disposable SQLite tests; no native claim."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

for folder in ('src','tools','tests'):
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/folder))
import nw_h64_qualification as q


class RunnerTests(unittest.TestCase):
    def test_disposable_lifecycle(self):
        a,f,b,w,t=q.fixture_modules()
        with tempfile.TemporaryDirectory() as d:
            db=q.new_db(Path(d)/'db');ticket=q.reserve(db)
            try:
                ticket.verify(bound=False);self.assertIsNone(q.check_pending(db,(f.OPEN,)))
                root=w.RootObservation(123,456,'owner','sid','image',(),True,True,False,True,True)
                ticket.bind_root(root);self.assertEqual(q.check_pending(db,(f.OPEN,f.BOUND)),{'pid':123,'creation_ticks':456})
                drain=w.DrainObservation(123,456,0,1,1);ticket.complete(drain);q.check_closed(db,drain)
            finally:ticket.close()

    def test_loss_keeps_fence(self):
        a,f,b,w,t=q.fixture_modules()
        with tempfile.TemporaryDirectory() as d:
            db=q.new_db(Path(d)/'db');ticket=q.reserve(db);ticket.close()
            self.assertIsNone(q.check_pending(db,(f.OPEN,)))

    def test_unexpected_audit_rejected(self):
        a,f,b,w,t=q.fixture_modules()
        with tempfile.TemporaryDirectory() as d:
            db=q.new_db(Path(d)/'db');ticket=q.reserve(db)
            try:
                with self.assertRaisesRegex(ValueError,'H64_AUDIT_DRIFT'):q.check_pending(db,(f.OPEN,f.BOUND))
            finally:ticket.close()

    def test_normal_exit_evidence_is_exact_and_json_safe(self):
        a,f,b,w,t=q.fixture_modules()
        drain=w.DrainObservation(123,456,0,1,1)
        job=w.JobObservation(w.JOB_FLAGS,1,q.MEMORY,1,0,0,())
        evidence=q.normal_exit_evidence(drain,job)
        self.assertEqual(evidence,{'root_exit':0,'root_exit_hex':'0x00000000','total':1,
            'derived_drained':1,'raw_total':1,'raw_active':0,'raw_limit_terminated':0,'raw_pid_count':0})
        q.require_normal_exit(evidence);self.assertEqual(json.loads(json.dumps(evidence)),evidence)

    def test_normal_exit_predicates_still_fail_closed(self):
        a,f,b,w,t=q.fixture_modules()
        job=w.JobObservation(w.JOB_FLAGS,1,q.MEMORY,1,0,0,())
        for drain,raw in ((w.DrainObservation(123,456,0xC0000142,1,1),job),
                          (w.DrainObservation(123,456,0,2,2),job),
                          (w.DrainObservation(123,456,0,1,0),job),
                          (w.DrainObservation(123,456,0,1,1),w.JobObservation(w.JOB_FLAGS,1,q.MEMORY,1,0,1,()))):
            with self.subTest(drain=drain,raw=raw):
                evidence=q.normal_exit_evidence(drain,raw)
                with self.assertRaises(q.NormalExitEvidenceError) as error:q.require_normal_exit(evidence)
                self.assertEqual(error.exception.evidence,evidence)

    def test_failed_clean_after_confirmed_cleanup_does_not_skip_crash(self):
        clean={'case':'native_clean','status':'BLOCKED','error':'H64_NORMAL_EXIT_EVIDENCE'}
        crash={'case':'native_crash_before_resume','status':'PASS'};report={'cases':[]}
        with mock.patch.object(q,'clean_case',return_value=clean),mock.patch.object(q,'crash_case',return_value=crash) as run:
            self.assertFalse(q.run_native_cases(None,None,None,None,report));run.assert_called_once()
        self.assertEqual(report,{'cases':[clean,crash],'error':'H64_NORMAL_EXIT_EVIDENCE'})

    def test_uncertain_cleanup_prevents_crash(self):
        with mock.patch.object(q,'clean_case',side_effect=ValueError('H64_PROFILE_RETIRE_FAILED')),mock.patch.object(q,'crash_case') as run:
            with self.assertRaisesRegex(ValueError,'H64_PROFILE_RETIRE_FAILED'):
                q.run_native_cases(None,None,None,None,{'cases':[]})
            run.assert_not_called()

    def test_both_successful_cases(self):
        report={'cases':[]}
        with mock.patch.object(q,'clean_case',return_value={'status':'PASS'}),mock.patch.object(q,'crash_case',return_value={'status':'PASS'}):
            self.assertTrue(q.run_native_cases(None,None,None,None,report))
        self.assertEqual(len(report['cases']),2)

    def _clean_contract(self, *, failed, retire_error=False, total=1):
        a,f,b,w,t=q.fixture_modules()
        obs=w.RootObservation(123,456,'owner','sid','image',(),True,True,False,True,True)
        drain=w.DrainObservation(123,456,1 if failed else 0,total,total)
        evidence=q.normal_exit_evidence(drain,w.JobObservation(w.JOB_FLAGS,1,q.MEMORY,total,0,0,()))
        job=mock.Mock();job.create.return_value=obs;job.witness.observe_before_resume.return_value=obs
        job.witness.observe_drained.side_effect=ValueError('JOB_WITNESS_ROOT_EXIT_UNPROVEN')
        def observed_drain(_journal):
            q.require_normal_exit(evidence)
            return drain,evidence
        job.wait_drain.side_effect=observed_drain
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);db=root/'clean-db'/'pipeline_registry.sqlite'
            with mock.patch.object(q,'profile',return_value=('test-profile','test-sid')),mock.patch.object(q,'prepare_scratch'),mock.patch.object(q,'InertJob',return_value=job),mock.patch.object(q,'retire',side_effect=ValueError('H64_PROFILE_RETIRE_FAILED') if retire_error else None):
                if retire_error:
                    with self.assertRaisesRegex(ValueError,'H64_PROFILE_RETIRE_FAILED'):
                        q.clean_case(None,root,'test',root/'cleanup.jsonl')
                else:
                    result=q.clean_case(None,root,'test',root/'cleanup.jsonl')
                    self.assertEqual(result['status'],'BLOCKED' if failed else 'PASS')
                    self.assertEqual(result['root_exit'],drain.exit_code)
                    self.assertTrue(result['profile_retired'])
                job.close.assert_called_once_with()
                if failed or retire_error:
                    self.assertEqual(q.check_pending(db,(f.OPEN,f.BOUND)),{'pid':123,'creation_ticks':456})
                else:
                    with q.closing(t.connect(db)) as c:
                        self.assertEqual(a.active_snapshot(c)['owner'],'next')

    def test_clean_error_keeps_real_fence_pending(self):
        self._clean_contract(failed=True)

    def test_clean_success_releases_real_fence(self):
        self._clean_contract(failed=False)

    def test_clean_lifetime_two_releases_real_fence(self):
        self._clean_contract(failed=False,total=2)

    def test_clean_lifetime_two_with_exit_failure_keeps_fence(self):
        self._clean_contract(failed=True,total=2)

    def test_lifetime_totals_are_not_concurrency_limits(self):
        a,f,b,w,t=q.fixture_modules()
        for total in (1,2,3,0xffffffff):
            with self.subTest(total=total):
                evidence=q.normal_exit_evidence(w.DrainObservation(123,456,0,total,total),
                    w.JobObservation(w.JOB_FLAGS,1,q.MEMORY,total,0,0,()))
                q.require_normal_exit(evidence)

    def test_additional_raw_and_derived_guards(self):
        good={'root_exit':0,'total':2,'derived_drained':2,'raw_total':2,
              'raw_active':0,'raw_limit_terminated':0,'raw_pid_count':0}
        for patch in ({'raw_total':1},{'raw_active':1},{'raw_pid_count':1},
                      {'raw_limit_terminated':1},{'total':0,'derived_drained':0,'raw_total':0},
                      {'total':0x100000000,'derived_drained':0x100000000,'raw_total':0x100000000},
                      {'root_exit':False},{'raw_active':False},{'derived_drained':1}):
            with self.subTest(patch=patch),self.assertRaises(q.NormalExitEvidenceError):
                q.require_normal_exit({**good,**patch})

    def test_clean_only_never_repeats_crash(self):
        for status in ('PASS','BLOCKED'):
            with self.subTest(status=status):
                clean={'status':status,'error':'H64_NORMAL_EXIT_EVIDENCE'};report={'cases':[]}
                with mock.patch.object(q,'clean_case',return_value=clean),mock.patch.object(q,'crash_case') as crash:
                    self.assertEqual(q.run_native_cases(None,None,None,None,report,clean_only=True),status=='PASS')
                    crash.assert_not_called();self.assertEqual(report['cases'],[clean])

    def test_clean_only_requires_native_only(self):
        output=io.StringIO()
        with mock.patch.object(sys,'argv',['runner','--execute-disposable','--clean-only']),mock.patch.object(q.tempfile,'mkdtemp') as temp,redirect_stderr(output):
            with self.assertRaises(SystemExit) as exc:q.main()
            self.assertEqual(exc.exception.code,2);temp.assert_not_called()
        self.assertIn('--clean-only requires --native-only',output.getvalue())

    def test_failed_profile_retirement_keeps_real_fence_pending(self):
        self._clean_contract(failed=False,retire_error=True)

    def test_default_plan_no_mutation(self):
        output=io.StringIO()
        with mock.patch.object(sys,'argv',['runner']),mock.patch.object(q.tempfile,'mkdtemp') as temp,mock.patch.object(q.subprocess,'run') as run,redirect_stdout(output):
            self.assertEqual(q.main(),0);temp.assert_not_called();run.assert_not_called()
        report=json.loads(output.getvalue());self.assertEqual(report['status'],'H64_PLAN_ONLY');self.assertEqual(len(report['source_pins']),8)
        self.assertEqual(report['provider_calls'],0);self.assertEqual(report['release'],'BLOCKED')

    def test_non_windows_refuses_before_mutation(self):
        output=io.StringIO()
        with mock.patch.object(sys,'argv',['runner','--execute-disposable']),mock.patch.object(sys,'platform','linux'),mock.patch.object(q.tempfile,'mkdtemp') as temp,redirect_stdout(output):
            self.assertEqual(q.main(),2);temp.assert_not_called()
        self.assertEqual(json.loads(output.getvalue())['error'],'H64_WINDOWS64_REQUIRED')

    def test_stage_exact_bytes(self):
        raw=b'x=1\n';pins={'tools/example.py':q.blob(raw)}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);original=sys.path[:]
            try:
                with mock.patch.object(q,'PINS',pins),mock.patch.object(q.shutil,'which',return_value='git'),mock.patch.object(q.subprocess,'run',side_effect=[subprocess.CompletedProcess([],0,b'commit\n'),subprocess.CompletedProcess([],0,raw)]) as run:
                    q.stage(root,root,{'GIT_NO_LAZY_FETCH':'1'});self.assertEqual(run.call_count,2)
                self.assertEqual((root/'noemaforge/tools/example.py').read_bytes(),raw)
            finally:sys.path[:]=original

    def test_stage_drift_refused_before_import(self):
        raw=b'x=1\n';pins={'tools/example.py':q.blob(raw)}
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);original=sys.path[:]
            with mock.patch.object(q,'PINS',pins),mock.patch.object(q.shutil,'which',return_value='git'),mock.patch.object(q.subprocess,'run',side_effect=[subprocess.CompletedProcess([],0,b'commit\n'),subprocess.CompletedProcess([],0,b'x=2\n')]):
                with self.assertRaisesRegex(ValueError,'H64_SOURCE_PIN_DRIFT'):q.stage(root,root,{})
            self.assertEqual(sys.path,original);self.assertFalse((root/'noemaforge').exists())


if __name__=='__main__':unittest.main()
