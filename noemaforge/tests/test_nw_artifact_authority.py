"""Artifact lifetime in actual authority and scratch SQLite, mocked native APIs."""
from contextlib import contextmanager, ExitStack
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest import mock
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools','tests')]
import nw_native_cli_authority as h
import nw_production_composition as composition
import pipeline_lease_physical as f
import windows_host_artifact_guard as artifact
import test_nw_claim_authority as prior
import test_nw_native_physical_fence as base
from test_windows_host_artifact_guard import RUNTIME

PINS=artifact.RuntimeArtifactPins(*(replace(p,owner=base.OWNER) for p in
                                   (RUNTIME.implementer,RUNTIME.reviewer,RUNTIME.baseline)))

class ArtifactAuthorityTests(unittest.TestCase):
    def setUp(self):
        prior.ClaimAuthorityTests.setUp(self)
        self.ag=mock.Mock();self.ag.close.side_effect=lambda:self.order.append('artifact_close')
        self.binding.staged_exe=PINS.implementer.path
        self.binding.profiles += (SimpleNamespace(role='reviewer',sid=PINS.reviewer.readers[0],config_dir=r'C:\NW\reviewer'),)
        self.config=mock.Mock()
    head=prior.ClaimAuthorityTests.head
    assert_blocked=prior.ClaimAuthorityTests.assert_blocked
    run_phases=prior.ClaimAuthorityTests.run_phases

    def options(self):
        return prior.ClaimAuthorityTests.options(self)|{'protected_artifact_pins':PINS}

    @contextmanager
    def strict(self):
        # The existing SQLite fixture uses a real Linux temp DB with a
        # synthetic Windows pin; exercise the pure scope separately.
        with prior.ClaimAuthorityTests.strict(self), ExitStack() as stack:
            self.scope_check=stack.enter_context(mock.patch.object(composition,'protected_pins',return_value=self.config))
            self.retain=stack.enter_context(mock.patch.object(artifact,'retain_runtime_artifacts',return_value=self.ag))
            yield

    @contextmanager
    def fixture(self):
        with prior.ClaimAuthorityTests.fixture(self) as (p,ctx):
            p.exe_bytes=PINS.implementer.size;p.exe_sha256=PINS.implementer.sha256
            yield p,ctx

    def test_artifacts_held_until_normal_host_teardown(self):
        def close():self.order.append('artifact_close');self.assertEqual(self.head(),f.BOUND);self.assert_blocked()
        self.ag.close.side_effect=close
        with self.strict(),self.fixture() as (p,ctx),ctx as lease:
            self.run_phases(p,lease);self.ag.close.assert_not_called()
            self.assertEqual(self.retain.call_args.args,(PINS,))
            kw=self.retain.call_args.kwargs
            self.assertEqual((kw['exe_path'],kw['exe_sha256'],kw['exe_size']),
                             (PINS.implementer.path,PINS.implementer.sha256,PINS.implementer.size))
            self.assertEqual(kw['profiles'][1][1],PINS.reviewer.readers[0])
            self.config.check_runtime_scope.assert_called_once()
        self.assertEqual(self.order,['host_enter','claim','claim_retain','witness_close','host_exit','artifact_close','claim_close'])
        self.assertEqual(self.head(),f.CLOSED)

    def test_retain_refusal_before_reservation(self):
        with self.strict():
            self.retain.side_effect=ValueError('ARTIFACT_CONTENT_DRIFT')
            with self.assertRaisesRegex(ValueError,'ARTIFACT_CONTENT_DRIFT'):
                with self.fixture() as (_,ctx),ctx:self.fail('entered')
        self.assertIsNone(self.head());self.assertNotIn('claim',self.order)

    def test_runtime_root_scope_refusal_before_reserve(self):
        self.config.check_runtime_scope.side_effect=ValueError('LAB_PRODUCTION_RUNTIME_ROOT_OVERLAP')
        with self.strict(),self.assertRaisesRegex(ValueError,'ROOT_OVERLAP'):
            with self.fixture() as (_,ctx),ctx:self.fail('entered')
        self.assertIsNone(self.head());self.retain.assert_not_called()

    def test_preclaim_drift_retains_open(self):
        self.ag.verify.side_effect=ValueError('ARTIFACT_CONTENT_DRIFT')
        with self.strict(),self.assertRaisesRegex(ValueError,'ARTIFACT_CONTENT_DRIFT'):
            with self.fixture() as (_,ctx),ctx:self.fail('entered')
        self.assertEqual(self.head(),f.OPEN);self.assert_blocked();self.assertNotIn('claim',self.order)
        self.ag.close.assert_called_once()

    def test_before_resume_drift_retains_bound(self):
        with self.strict(),self.assertRaisesRegex(ValueError,'ARTIFACT_CONTENT_DRIFT'):
            with self.fixture() as (p,ctx),ctx as lease:
                for phase in h.PHASES[:3]:self.authority.check(lease,plan=p,phase=phase)
                self.authority.verify_suspended_process(lease,plan=p,pid=123,process_handle=10,job_handle=20,binding=self.binding)
                self.ag.verify.side_effect=ValueError('ARTIFACT_CONTENT_DRIFT')
                self.authority.check(lease,plan=p,phase='before_resume')
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked();self.ag.close.assert_called_once()

    def test_final_drift_retains_bound(self):
        with self.strict(),self.assertRaisesRegex(ValueError,'ARTIFACT_CONTENT_DRIFT'):
            with self.fixture() as (p,ctx),ctx as lease:
                self.run_phases(p,lease);self.ag.verify.side_effect=ValueError('ARTIFACT_CONTENT_DRIFT')
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked();self.ag.close.assert_called_once();self.cg.close.assert_called_once()

    def test_uncertain_close_faults_and_keeps_bound(self):
        self.ag.close.side_effect=ValueError('ARTIFACT_CLOSE_UNCERTAIN')
        with self.strict(),self.assertRaisesRegex(ValueError,'ARTIFACT_CLOSE_UNCERTAIN'):
            with self.fixture() as (p,ctx),ctx as lease:self.run_phases(p,lease)
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked();self.ag.close.assert_called_once();self.cg.close.assert_called_once()
        self.assertTrue(self.authority._native_job_faulted);self.assertIs(self.authority._artifact_cleanup_pending,self.ag)
        self.assertFalse(self.authority._lock.locked())

if __name__=='__main__':unittest.main()
