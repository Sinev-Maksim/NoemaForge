"""Authority wiring tests with synthetic attestor/ledger and mocked Win32 witness."""
from pathlib import Path
from contextlib import contextmanager, ExitStack
import sys
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nw_native_cli_authority as a
import nw_windows_job_witness as w

OWNER = 'S-1-5-21-1-2-3-4'
PACKAGE = 'S-1-15-2-1-2-3-4-5-6-7'
IMAGE = r'C:\NW\bin\claude.exe'
KEY_PIN = a.ProtectedOwnerKey(r'C:\NW\keys', OWNER, 'a'*64)


class AuthorityJobTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.claim_root = Path(td.name)
        self.supervisor = mock.Mock()
        self.attestor = mock.Mock()
        self.authority = a.NativeHostAuthority(self.supervisor, protected_key=KEY_PIN,
            load_grant=lambda _: {}, attestor=self.attestor, claim_root=self.claim_root,
            native_job_witness=True)
        self.plan = SimpleNamespace(role='implementer')
        self.lease = object()
        self.binding = SimpleNamespace(profiles=(SimpleNamespace(role='implementer',sid=PACKAGE),),
                                       staged_exe=IMAGE)
        self.facts = SimpleNamespace(binding=self.binding)
        self.active = dict(lease=self.lease, plan=self.plan, reservation={}, facts=self.facts,
                           envelope={}, index=3, suspended_verified=False,
                           job_witness=None, job_drain=None)
        self.authority._active = self.active
        self.authority._verify_grant = mock.Mock(return_value={})
        self.witness = mock.Mock(spec=w._Witness)
        self.witness.observe_drained.return_value = w.DrainObservation(123,456,0,1,1)

    def suspended(self):
        with mock.patch.object(w,'retain_root_job',return_value=self.witness) as retain:
            self.authority.verify_suspended_process(self.lease,plan=self.plan,pid=123,
                process_handle=10,job_handle=20,binding=self.binding)
            retain.assert_called_once_with(expected=w.ExpectedRoot(123,OWNER,PACKAGE,IMAGE,w.INTERNET),
                                           process_handle=10,job_handle=20)

    def test_strict_witness_requires_protected_key(self):
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_NATIVE_JOB_REQUIRES_PROTECTED_KEY'):
            a.NativeHostAuthority(self.supervisor,trusted_key=b'x'*32,load_grant=lambda _: {},
                attestor=self.attestor,claim_root=self.claim_root,native_job_witness=True)

    def test_flag_is_not_truthy(self):
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_NATIVE_JOB_REQUIRES_PROTECTED_KEY'):
            a.NativeHostAuthority(self.supervisor,protected_key=KEY_PIN,load_grant=lambda _: {},
                attestor=self.attestor,claim_root=self.claim_root,native_job_witness=1)

    def test_existing_explicit_fixture_mode_unchanged(self):
        old = a.NativeHostAuthority(self.supervisor,protected_key=KEY_PIN,load_grant=lambda _: {},
                                    attestor=self.attestor,claim_root=self.claim_root)
        old._active = self.active
        with mock.patch.object(w,'retain_root_job') as retain:
            old.verify_suspended_process(self.lease,plan=self.plan,pid=123,process_handle=10,
                                         job_handle=20,binding=self.binding)
            retain.assert_not_called()
        self.assertTrue(self.active['suspended_verified'])
        self.assertIsNone(self.active['job_witness'])

    def test_witness_retained_on_actual_handles(self):
        self.suspended()
        self.assertIs(self.active['job_witness'],self.witness)
        self.assertTrue(self.active['suspended_verified'])
        self.attestor.verify_suspended_process.assert_called_once_with(self.facts,plan=self.plan,
                                  pid=123,process_handle=10,job_handle=20)

    def test_failed_attestor_still_retains_witness_for_cleanup(self):
        self.attestor.verify_suspended_process.side_effect=ValueError('attestor refused')
        with mock.patch.object(w,'retain_root_job',return_value=self.witness):
            with self.assertRaisesRegex(ValueError,'attestor refused'):
                self.authority.verify_suspended_process(self.lease,plan=self.plan,pid=123,
                    process_handle=10,job_handle=20,binding=self.binding)
        self.assertIs(self.active['job_witness'],self.witness)
        self.assertFalse(self.active['suspended_verified'])
        self.authority._finish_native_job(self.active)
        self.witness.observe_drained.assert_called_once_with(); self.witness.close.assert_called_once_with()

    def test_failed_witness_never_satisfies_suspended_proof(self):
        with mock.patch.object(w,'retain_root_job',side_effect=ValueError('witness refused')):
            with self.assertRaisesRegex(ValueError,'witness refused'):
                self.authority.verify_suspended_process(self.lease,plan=self.plan,pid=123,
                    process_handle=10,job_handle=20,binding=self.binding)
        self.attestor.verify_suspended_process.assert_not_called()
        self.assertFalse(self.active['suspended_verified'])
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_NATIVE_JOB_CREATION_UNCERTAIN'):
            self.authority._finish_native_job(self.active)
        self.assertTrue(self.authority._native_job_faulted)

    def test_resume_reobserves_after_key_and_attestor(self):
        self.suspended(); order=[]
        self.authority._verify_grant.side_effect=lambda *x:order.append('grant')
        self.attestor.verify_current.side_effect=lambda *x,**kw:order.append('attestor')
        self.witness.observe_before_resume.side_effect=lambda:order.append('witness')
        self.authority.check(self.lease,plan=self.plan,phase='before_resume')
        self.assertEqual(order,['grant','attestor','grant','witness'])
        self.assertEqual(self.active['index'],4)

    def test_resume_requires_witness_even_if_suspended_flag_set(self):
        self.active['suspended_verified']=True
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_NATIVE_JOB_WITNESS_REQUIRED'):
            self.authority.check(self.lease,plan=self.plan,phase='before_resume')
        self.authority._verify_grant.assert_not_called()

    def test_resume_drift_does_not_advance(self):
        self.suspended(); self.witness.observe_before_resume.side_effect=ValueError('changed')
        with self.assertRaisesRegex(ValueError,'changed'):
            self.authority.check(self.lease,plan=self.plan,phase='before_resume')
        self.assertEqual(self.active['index'],3)

    def test_after_exit_observes_drain_before_grant(self):
        self.suspended();self.active['index']=4;order=[]
        result=w.DrainObservation(123,456,0,1,1)
        def drain():order.append('drain');return result
        self.witness.observe_drained.side_effect=drain
        self.authority._verify_grant.side_effect=lambda *x:order.append('grant')
        self.attestor.verify_current.side_effect=lambda *x,**kw:order.append('attestor')
        self.authority.check(self.lease,plan=self.plan,phase='after_exit')
        self.assertEqual(order,['drain','grant','attestor','grant'])
        self.assertEqual(self.active['index'],5);self.assertEqual(self.active['job_drain'],result)
        self.authority._finish_native_job(self.active)
        self.witness.observe_drained.assert_called_once_with();self.witness.close.assert_called_once_with()

    def test_grant_failure_after_drain_is_not_success(self):
        self.suspended();self.active['index']=4
        self.authority._verify_grant.side_effect=ValueError('expired')
        with self.assertRaisesRegex(ValueError,'expired'):
            self.authority.check(self.lease,plan=self.plan,phase='after_exit')
        self.assertEqual(self.active['index'],4)
        self.assertIsNotNone(self.active['job_drain'])
        self.authority._finish_native_job(self.active)
        self.witness.observe_drained.assert_called_once_with()

    def test_unproven_drain_faults_instance_and_closes_handles(self):
        self.suspended(); self.witness.observe_drained.side_effect=ValueError('not drained')
        with self.assertRaisesRegex(ValueError,'not drained'):
            self.authority._finish_native_job(self.active)
        self.assertTrue(self.authority._native_job_faulted)
        self.witness.close.assert_called_once_with()
        self.authority._active=None
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_NATIVE_JOB_FAULTED'):
            with self.authority.acquire(plan=None,reservation={},grant={},workspace=None,output_dir=None):
                self.fail('faulted authority acquired')
        self.supervisor.state.assert_not_called()
        self.assertFalse(self.authority._lock.locked())

    def test_precreate_failure_does_not_assert_unknown_process(self):
        self.active['index']=2
        self.authority._finish_native_job(self.active)
        self.assertFalse(self.authority._native_job_faulted)

    def test_close_failure_faults_and_keeps_reference(self):
        self.suspended();self.witness.close.side_effect=ValueError('close failed')
        with self.assertRaisesRegex(ValueError,'close failed'):
            self.authority._finish_native_job(self.active)
        self.assertTrue(self.authority._native_job_faulted)
        self.assertIs(self.authority._job_cleanup_pending,self.witness)

    def test_after_exit_cannot_complete_without_drain(self):
        self.suspended();self.active['index']=4
        self.witness.observe_drained.side_effect=ValueError('still alive')
        with self.assertRaisesRegex(ValueError,'still alive'):
            self.authority.check(self.lease,plan=self.plan,phase='after_exit')
        self.assertEqual(self.active['index'],4)
        self.authority._verify_grant.assert_not_called()


    @contextmanager
    def acquire_fixture(self, order):
        """Exercise actual acquire/finally ordering without a real grant or launch."""
        class Plan:
            role='implementer';call_id='c1';model='sonnet';stdin=b'synthetic';timeout_sec=60
            argv=('--max-turns','1')
            def digest(self):return 'd'*64
        plan=Plan();binding=self.binding
        binding.acl_policy_sha256='e'*64;binding.egress_policy_sha256='f'*64
        facts=a.HostFacts('b'*64,'c'*64,r'C:\Users\Owner',binding)
        signed={'owner_grant_sha256':'a'*64}
        self.authority._active=None
        self.authority.load_grant=lambda _: {'payload':{'acl_policy_sha256':'e'*64,'egress_policy_sha256':'f'*64}}
        self.authority._verify_grant.return_value=signed
        self.supervisor.state.return_value={'policy':{'provider_execution_enabled':True,
            'trusted_native_adapter_attested':True,'native_nf_model_calls_authorized':0}}
        @contextmanager
        def host(**kw):
            order.append('host_enter')
            try:yield facts
            finally:order.append('host_exit')
        self.attestor.acquire.side_effect=host
        self.witness.close.side_effect=lambda:order.append('witness_close')
        with ExitStack() as stack:
            # Test-only lower-layer fixture; admission is tested separately.
            stack.enter_context(mock.patch('nw_production_composition.require_live_authority'))
            stack.enter_context(mock.patch.object(a,'LaunchPlan',Plan))
            stack.enter_context(mock.patch.object(a,'build_plan',return_value=plan))
            stack.enter_context(mock.patch.object(a,'PreparedWindowsBinding',SimpleNamespace))
            stack.enter_context(mock.patch.object(a,'validate_binding'))
            stack.enter_context(mock.patch.object(a,'HostLaunchLease',return_value=self.lease))
            stack.enter_context(mock.patch.object(a,'claim_launch',side_effect=lambda *x,**kw:order.append('claim')))
            stack.enter_context(mock.patch.object(w,'retain_root_job',return_value=self.witness))
            yield plan,self.authority.acquire(plan=plan,reservation={'id':'c1','grant_id':'g1',
                'claude_estimate_cap_usd':'1'},grant=signed,workspace='work',output_dir='out')

    def test_acquire_closes_observer_before_host_scope_exit(self):
        order=[]
        with self.acquire_fixture(order) as (plan,ctx), ctx as lease:
            for phase in a.PHASES[:3]:self.authority.check(lease,plan=plan,phase=phase)
            self.authority.verify_suspended_process(lease,plan=plan,pid=123,
                process_handle=10,job_handle=20,binding=self.binding)
            for phase in a.PHASES[3:]:self.authority.check(lease,plan=plan,phase=phase)
        self.assertEqual(order,['host_enter','claim','witness_close','host_exit'])
        self.assertFalse(self.authority._lock.locked());self.assertIsNone(self.authority._active)
        self.assertFalse(self.authority._native_job_faulted)

    def test_creation_uncertainty_faults_before_host_scope_exit(self):
        order=[]
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_NATIVE_JOB_CREATION_UNCERTAIN'):
            with self.acquire_fixture(order) as (plan,ctx), ctx as lease:
                for phase in a.PHASES[:3]:self.authority.check(lease,plan=plan,phase=phase)
                raise RuntimeError('creation outcome unknown')
        self.assertEqual(order,['host_enter','claim','host_exit'])
        self.assertTrue(self.authority._native_job_faulted)
        self.assertFalse(self.authority._lock.locked());self.assertIsNone(self.authority._active)


if __name__ == '__main__':unittest.main()
