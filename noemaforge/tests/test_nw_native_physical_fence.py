"""Real durable fence DB; mocked native root/job observations and host authority dependencies."""
from contextlib import contextmanager, closing, ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import os
import sqlite3
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import pipeline_lease_atomic as a
import pipeline_lease_physical as f
import nw_native_physical_fence as b
import nw_native_cli_authority as h
import nw_windows_job_witness as w
from test_pipeline_lease_physical import LEASE_SCHEMA, EVENT_SCHEMA, SCOPE, connect

OWNER = 'S-1-5-21-1-2-3-4'
PACKAGE = 'S-1-15-2-1-2-3-4-5-6-7'
IMAGE = r'C:\NW\bin\claude.exe'
KEY_PIN = h.ProtectedOwnerKey(r'C:\NW\keys', OWNER, 'd'*64)
ROOT = w.RootObservation(123,456,OWNER,PACKAGE,IMAGE,w.INTERNET,True,True,False,True,True)
DRAIN = w.DrainObservation(123,456,0,1,1)


class BrokerFenceTests(unittest.TestCase):
    def setUp(self):
        td=TemporaryDirectory();self.addCleanup(td.cleanup)
        self.root=Path(td.name).resolve();self.db=self.root/'pipeline_registry.sqlite'
        self.c=connect(self.db);self.addCleanup(self.c.close)
        self.c.execute('PRAGMA journal_mode=WAL');self.c.execute(LEASE_SCHEMA);self.c.execute(EVENT_SCHEMA);self.c.commit()
        a.acquire(self.c,owner='broker',task_id='task',lease_id='lease-1')
        self.pin=b.PhysicalLeasePin(str(self.db),'lease-1','broker','task')

    def begin(self,**kw):
        fence=b.BrokerPhysicalFence(**{'pin':self.pin,'scope':SCOPE,**kw});self.addCleanup(fence.close);return fence

    def assert_blocked(self):
        with self.assertRaisesRegex(a.LeaseError,'physical_fence'):a.active_snapshot(self.c)

    def head(self):
        row=self.c.execute('SELECT event_type FROM events WHERE run_id=? ORDER BY id DESC LIMIT 1',(f.RUN,)).fetchone()
        return row[0] if row else None

    def test_exact_broker_bridge_lifecycle(self):
        fence=self.begin();fence.verify(bound=False);self.assert_blocked()
        fence.bind_root(ROOT);fence.verify(bound=True);fence.complete(DRAIN)
        self.assertEqual(self.head(),f.CLOSED);self.assertIsNotNone(a.active_snapshot(self.c))
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_ticket_invalid'):fence.verify(bound=True)

    def test_close_only_retains_fence_on_restart(self):
        fence=self.begin();fence.close();self.assert_blocked()
        with self.assertRaisesRegex(a.LeaseError,'lease_physical_fence_pending'):self.begin()
        self.assertEqual(self.head(),f.OPEN)

    def test_pin_scope_mismatch(self):
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_pin_scope'):
            self.begin(pin=b.PhysicalLeasePin(str(self.db),'wrong','broker','task'))
        self.assertIsNone(self.head())

    def test_missing_db_never_created(self):
        missing=self.root/'missing'/'pipeline_registry.sqlite';missing.parent.mkdir()
        with self.assertRaises(FileNotFoundError):self.begin(pin=b.PhysicalLeasePin(str(missing),'lease-1','broker','task'))
        self.assertFalse(missing.exists())

    def test_relative_path_denied(self):
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_database_path'):
            self.begin(pin=b.PhysicalLeasePin('pipeline_registry.sqlite','lease-1','broker','task'))

    def test_symlink_parent_denied(self):
        target=self.root/'linked'
        try:target.symlink_to(self.root,target_is_directory=True)
        except OSError as exc:self.skipTest('host symlink creation unavailable: '+str(exc.winerror if os.name=='nt' else exc.errno))
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_database_reparse'):
            self.begin(pin=b.PhysicalLeasePin(str(target/self.db.name),'lease-1','broker','task'))

    def test_hardlink_database_denied(self):
        link=self.root/'alias.sqlite';os.link(self.db,link)
        try:
            with self.assertRaisesRegex(a.LeaseError,'physical_fence_database_identity'):self.begin()
        finally:link.unlink()

    def test_path_identity_drift_blocks_completion(self):
        fence=self.begin();fence.bind_root(ROOT)
        # Avoid renaming an open SQLite DB (especially on Windows). The identity
        # query is the only test double in this specific drift case.
        with mock.patch.object(b,'_identity',return_value=(-1,-1)):
            with self.assertRaisesRegex(a.LeaseError,'physical_fence_database_drift'):fence.complete(DRAIN)
        self.assert_blocked();self.assertEqual(self.head(),f.BOUND)

    def test_dictionary_not_native_observation(self):
        fence=self.begin()
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_root_observation_required'):fence.bind_root({'pid':123})
        fence.bind_root(ROOT)
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_drain_observation_required'):fence.complete({'total':1})
        self.assert_blocked()


class AuthorityFenceTests(unittest.TestCase):
    def setUp(self):
        td=TemporaryDirectory();self.addCleanup(td.cleanup)
        self.root=Path(td.name).resolve();self.db=self.root/'pipeline_registry.sqlite'
        self.c=connect(self.db);self.addCleanup(self.c.close)
        self.c.execute('PRAGMA journal_mode=WAL');self.c.execute(LEASE_SCHEMA);self.c.execute(EVENT_SCHEMA);self.c.commit()
        a.acquire(self.c,owner='broker',task_id='task',lease_id='lease-1')
        self.pin=b.PhysicalLeasePin(str(self.db),'lease-1','broker','task')
        self.supervisor=mock.Mock();self.attestor=mock.Mock()
        self.supervisor.state.return_value={'policy':{'provider_execution_enabled':True,
            'trusted_native_adapter_attested':True,'native_nf_model_calls_authorized':0}}
        self.authority=h.NativeHostAuthority(self.supervisor,protected_key=KEY_PIN,
            load_grant=lambda _: {},attestor=self.attestor,claim_root=self.root,
            native_job_witness=True,physical_lease=self.pin)
        self.authority._verify_grant=mock.Mock(return_value={'owner_grant_sha256':'d'*64})
        self.binding=SimpleNamespace(profiles=(SimpleNamespace(role='implementer',sid=PACKAGE),),
              staged_exe=IMAGE,acl_policy_sha256='e'*64,egress_policy_sha256='f'*64)
        self.witness=mock.Mock(spec=w._Witness);self.witness.observe_before_resume.return_value=ROOT
        self.witness.observe_drained.return_value=DRAIN
        self.lease=object();self.order=[]

    def head(self):
        r=self.c.execute('SELECT event_type FROM events WHERE run_id=? ORDER BY id DESC LIMIT 1',(f.RUN,)).fetchone()
        return r[0] if r else None

    def assert_blocked(self):
        with self.assertRaisesRegex(a.LeaseError,'physical_fence'):a.active_snapshot(self.c)

    @contextmanager
    def fixture(self,*,task='task',claim_fail=False,teardown_fail=False,suppress=False):
        class Plan:
            role='implementer';call_id='call-1';model='sonnet';stdin=b'synthetic';timeout_sec=60
            argv=('--max-turns','1')
            def digest(self):return 'c'*64
        p=Plan();facts=h.HostFacts('a'*64,'b'*64,r'C:\Users\Owner',self.binding)
        self.authority.load_grant=lambda _: {'payload':{'task_id':task,'acl_policy_sha256':'e'*64,'egress_policy_sha256':'f'*64}}
        @contextmanager
        def host(**kw):
            self.order.append('host_enter')
            try:
                yield facts
            except Exception:
                if not suppress:raise
            finally:
                self.order.append('host_exit')
                if self.head() is not None:self.assert_blocked()
                if teardown_fail:raise ValueError('host teardown uncertain')
        self.attestor.acquire.side_effect=host
        def claim(*x,**kw):
            self.assertEqual(self.head(),f.OPEN);self.assert_blocked();self.order.append('claim')
            if claim_fail:raise ValueError('claim failed')
        def close():self.order.append('witness_close');self.assertEqual(self.head(),f.BOUND)
        self.witness.close.side_effect=close
        with ExitStack() as stack:
            # Test-only lower-layer fixture; admission is tested separately.
            stack.enter_context(mock.patch('nw_production_composition.require_live_authority'))
            stack.enter_context(mock.patch.object(h,'LaunchPlan',Plan))
            stack.enter_context(mock.patch.object(h,'build_plan',return_value=p))
            stack.enter_context(mock.patch.object(h,'PreparedWindowsBinding',SimpleNamespace))
            stack.enter_context(mock.patch.object(h,'validate_binding'))
            stack.enter_context(mock.patch.object(h,'HostLaunchLease',return_value=self.lease))
            stack.enter_context(mock.patch.object(h,'claim_launch',side_effect=claim))
            stack.enter_context(mock.patch.object(w,'retain_root_job',return_value=self.witness))
            yield p,self.authority.acquire(plan=p,reservation={'id':'call-1','grant_id':'g1',
                'claude_estimate_cap_usd':'1'},grant={'owner_grant_sha256':'d'*64},workspace='work',output_dir='out')

    def run_phases(self,p,lease,*,after=True):
        for phase in h.PHASES[:3]:self.authority.check(lease,plan=p,phase=phase)
        self.authority.verify_suspended_process(lease,plan=p,pid=123,process_handle=10,job_handle=20,binding=self.binding)
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked()
        self.authority.check(lease,plan=p,phase='before_resume')
        if after:self.authority.check(lease,plan=p,phase='after_exit')

    def test_strict_pin_requires_native_witness(self):
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_PHYSICAL_FENCE_REQUIRES_NATIVE_WITNESS'):
            h.NativeHostAuthority(self.supervisor,protected_key=KEY_PIN,load_grant=lambda _: {},attestor=self.attestor,
                claim_root=self.root,physical_lease=self.pin)

    def test_reserve_before_claim_complete_after_host_exit(self):
        with self.fixture() as (p,ctx),ctx as lease:self.run_phases(p,lease)
        self.assertEqual(self.order,['host_enter','claim','witness_close','host_exit'])
        self.assertEqual(self.head(),f.CLOSED);self.assertIsNotNone(a.active_snapshot(self.c))
        self.assertFalse(self.authority._lock.locked())

    def test_protected_db_pin_requires_matching_owner_and_path(self):
        from windows_canonical_db_guard import DbPin
        from dataclasses import replace
        pin=DbPin(r'C:\NW\state',OWNER,123,4)
        opts=dict(protected_key=KEY_PIN,load_grant=lambda _: {},attestor=self.attestor,claim_root=self.root,
                  native_job_witness=True,physical_lease=self.pin)
        for bad in (replace(pin,owner='S-1-5-21-9-8-7-6'),pin,object()):
            with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_PROTECTED_DB_SCOPE'):
                h.NativeHostAuthority(self.supervisor,**opts,protected_db_pin=bad)
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_PROTECTED_DB_SCOPE'):
            h.NativeHostAuthority(self.supervisor,**{**opts,'physical_lease':None},protected_db_pin=pin)

    def test_guard_lifetime_and_precommit_failure_through_authority(self):
        from windows_canonical_db_guard import DbPin
        import windows_canonical_db_guard as g
        from test_nw_guarded_physical_fence import FakeGuard
        pin=DbPin(r'C:\NW\state',OWNER,123,4);guard=FakeGuard(self.db)
        with mock.patch.object(b,'_guard_matches',return_value=True),mock.patch.object(g,'retain_db_guard',return_value=guard) as retain:
            self.authority=h.NativeHostAuthority(self.supervisor,protected_key=KEY_PIN,
                load_grant=lambda _: {},attestor=self.attestor,claim_root=self.root,
                native_job_witness=True,physical_lease=self.pin,protected_db_pin=pin)
            self.authority._verify_grant=mock.Mock(return_value={'owner_grant_sha256':'d'*64})
            with self.assertRaisesRegex(ValueError,'DB_GUARD_TEST_DRIFT'):
                with self.fixture() as (p,ctx),ctx as lease:
                    self.run_phases(p,lease)
                    self.assertFalse(guard.closed);guard.fail_at=guard.calls+3
            retain.assert_called_once_with(pin)
        self.assertEqual(self.order,['host_enter','claim','witness_close','host_exit'])
        self.assertTrue(guard.closed);self.assertEqual(self.head(),f.BOUND);self.assert_blocked()

    def test_guard_rejection_prevents_permanent_claim(self):
        from windows_canonical_db_guard import DbPin
        import windows_canonical_db_guard as g
        pin=DbPin(r'C:\NW\state',OWNER,123,4)
        with mock.patch.object(b,'_guard_matches',return_value=True),mock.patch.object(g,'retain_db_guard',side_effect=ValueError('DB_GUARD_TEST_DRIFT')):
            self.authority=h.NativeHostAuthority(self.supervisor,protected_key=KEY_PIN,
                load_grant=lambda _: {},attestor=self.attestor,claim_root=self.root,
                native_job_witness=True,physical_lease=self.pin,protected_db_pin=pin)
            self.authority._verify_grant=mock.Mock(return_value={'owner_grant_sha256':'d'*64})
            with self.assertRaisesRegex(ValueError,'DB_GUARD_TEST_DRIFT'):
                with self.fixture() as (p,ctx),ctx:self.fail('entered')
        self.assertIsNone(self.head());self.assertNotIn('claim',self.order)

    def test_fence_close_failure_poisoned_authority_retains_reference(self):
        # Job/host teardown already succeeded: a committed CLOSED is not rolled back.
        original=b.BrokerPhysicalFence.close
        with mock.patch.object(b.BrokerPhysicalFence,'close',side_effect=ValueError('DB close uncertain')):
            with self.assertRaisesRegex(ValueError,'DB close uncertain'):
                with self.fixture() as (p,ctx),ctx as lease:self.run_phases(p,lease)
        try:
            self.assertTrue(self.authority._native_job_faulted)
            self.assertIsInstance(self.authority._db_cleanup_pending,b.BrokerPhysicalFence)
            self.assertEqual(self.head(),f.CLOSED)
            with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_NATIVE_JOB_FAULTED'):
                with self.fixture() as (p,ctx),ctx:self.fail('entered')
        finally:original(self.authority._db_cleanup_pending)

    def test_signed_task_mismatch_creates_no_fence(self):
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_PHYSICAL_TASK_SCOPE'):
            with self.fixture(task='other') as (p,ctx),ctx:self.fail('entered')
        self.assertIsNone(self.head());self.assertNotIn('claim',self.order)

    def test_claim_failure_retains_fence(self):
        with self.assertRaisesRegex(ValueError,'claim failed'):
            with self.fixture(claim_fail=True) as (p,ctx),ctx:self.fail('entered')
        self.assertEqual(self.head(),f.OPEN);self.assert_blocked()

    def test_teardown_failure_retains_bound_fence(self):
        with self.assertRaisesRegex(ValueError,'host teardown uncertain'):
            with self.fixture(teardown_fail=True) as (p,ctx),ctx as lease:self.run_phases(p,lease)
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked()

    def test_suppressed_exception_cannot_complete(self):
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_PHYSICAL_COMPLETION_UNPROVEN'):
            with self.fixture(suppress=True) as (p,ctx),ctx as lease:
                self.run_phases(p,lease,after=False)
                raise ValueError('execution incomplete')
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked()

    def test_failed_grant_after_drain_keeps_fence(self):
        with self.assertRaisesRegex(ValueError,'grant expired'):
            with self.fixture() as (p,ctx),ctx as lease:
                self.run_phases(p,lease,after=False)
                self.authority._verify_grant.side_effect=ValueError('grant expired')
                self.authority.check(lease,plan=p,phase='after_exit')
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked()

    def test_lease_expiry_blocks_before_resume(self):
        with self.assertRaisesRegex(a.LeaseError,'physical_fence_lease_scope'):
            with self.fixture() as (p,ctx),ctx as lease:
                for phase in h.PHASES[:3]:self.authority.check(lease,plan=p,phase=phase)
                self.authority.verify_suspended_process(lease,plan=p,pid=123,process_handle=10,job_handle=20,binding=self.binding)
                self.c.execute("UPDATE llm_leases SET acquired_at='2000-01-01T00:00:00Z',expires_at='2000-01-02T00:00:00Z'");self.c.commit()
                self.authority.check(lease,plan=p,phase='before_resume')
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked()

    def test_close_failure_retains_fence(self):
        with self.assertRaisesRegex(ValueError,'close failed'):
            with self.fixture() as (p,ctx),ctx as lease:
                self.run_phases(p,lease)
                self.witness.close.side_effect=ValueError('close failed')
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked();self.assertTrue(self.authority._native_job_faulted)


if __name__=='__main__':unittest.main()
