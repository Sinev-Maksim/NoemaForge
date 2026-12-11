"""Local runner policy and real disposable SQLite tests; no native claim."""
from contextlib import redirect_stdout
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
