"""Actual authority and scratch SQLite, mocked Win32, attestor and claim writer."""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from unittest import TestCase, mock
import sys

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools','tests')]
import nw_native_cli_authority as h
import nw_native_physical_fence as b
import pipeline_lease_physical as f
import windows_canonical_db_guard as g
import windows_claim_guard as c
from test_nw_guarded_physical_fence import FakeGuard
import test_nw_native_physical_fence as base

CLAIMS=c.ClaimPin(r'C:\NW\claims',base.OWNER,123,10)
DB=g.DbPin(r'C:\NW\state',base.OWNER,123,4)


class ClaimAuthorityTests(TestCase):
    def setUp(self):
        base.AuthorityFenceTests.setUp(self)
        self.db_guard=FakeGuard(self.db)
        self.cg=mock.Mock();self.cg.close.side_effect=lambda:self.order.append('claim_close')
        self.cg.retain_claim.side_effect=lambda **kw:self.order.append('claim_retain')
        self.binding.ledger_root=r'C:\NW\ledger';self.binding.scratch_dir=r'C:\NW\scratch'
        self.binding.profiles[0].config_dir=r'C:\NW\role'
    head=base.AuthorityFenceTests.head
    assert_blocked=base.AuthorityFenceTests.assert_blocked
    fixture=base.AuthorityFenceTests.fixture
    run_phases=base.AuthorityFenceTests.run_phases

    def options(self):
        return dict(protected_key=base.KEY_PIN,load_grant=lambda _: {},attestor=self.attestor,
                    claim_root=CLAIMS.directory,native_job_witness=True,physical_lease=self.pin,
                    protected_db_pin=DB,protected_claim_pin=CLAIMS)

    @contextmanager
    def strict(self):
        with ExitStack() as stack:
            stack.enter_context(mock.patch.object(b,'_guard_matches',return_value=True))
            stack.enter_context(mock.patch.object(g,'retain_db_guard',return_value=self.db_guard))
            stack.enter_context(mock.patch.object(c,'retain_claim_guard',return_value=self.cg))
            self.authority=h.NativeHostAuthority(self.supervisor,**self.options())
            self.authority._verify_grant=mock.Mock(return_value={'owner_grant_sha256':'d'*64})
            # Original diagnostic fixture uses non-Windows workspace/out strings;
            # the real Windows root overlap function is separately tested.
            stack.enter_context(mock.patch.object(c,'disjoint_claim_root',return_value=True))
            yield

    def test_strict_scope(self):
        from dataclasses import replace
        with mock.patch.object(b,'_guard_matches',return_value=True):
            for opts in ({'protected_db_pin':None},{'protected_claim_pin':replace(CLAIMS,owner='S-1-5-21-9-8-7-6')},
                         {'claim_root':r'C:\NW\other'},{'protected_claim_pin':replace(CLAIMS,directory=DB.directory),'claim_root':DB.directory}):
                with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_PROTECTED_CLAIM_SCOPE'):
                    h.NativeHostAuthority(self.supervisor,**{**self.options(),**opts})

    def test_overlap_policy(self):
        self.assertTrue(c.disjoint_claim_root(CLAIMS,DB.directory,r'C:\NW\keys'))
        for p in (CLAIMS.directory,r'C:\NW',r'C:\NW\claims\child',r'c:\nw\CLAIMS'):
            self.assertFalse(c.disjoint_claim_root(CLAIMS,p))
        with self.assertRaises(ValueError):c.disjoint_claim_root(CLAIMS,'relative')

    def test_complete_after_claim_guard_close(self):
        def close():self.order.append('claim_close');self.assertEqual(self.head(),f.BOUND);self.assert_blocked()
        self.cg.close.side_effect=close
        with self.strict(),self.fixture() as (p,ctx),ctx as lease:
            self.run_phases(p,lease)
            self.cg.close.assert_not_called();self.assertFalse(self.db_guard.closed)
        self.assertEqual(self.order,['host_enter','claim','claim_retain','witness_close','host_exit','claim_close'])
        self.assertEqual(self.head(),f.CLOSED);self.cg.retain_claim.assert_called_once_with(call_id='call-1',launch_sha256='c'*64,owner_grant_sha256='d'*64,host_epoch='a'*64)
        self.assertTrue(self.db_guard.closed)

    def test_root_refusal_before_reservation(self):
        with self.strict(),mock.patch.object(c,'retain_claim_guard',side_effect=ValueError('CLAIM_GUARD_ROOT_PIN_DRIFT')):
            with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_ROOT_PIN_DRIFT'):
                with self.fixture() as (p,ctx),ctx:self.fail('entered')
        self.assertIsNone(self.head());self.assertNotIn('claim',self.order)

    def test_claim_readback_error_keeps_open(self):
        self.cg.retain_claim.side_effect=ValueError('CLAIM_GUARD_CONTENT_DRIFT')
        with self.strict(),self.assertRaisesRegex(ValueError,'CLAIM_GUARD_CONTENT_DRIFT'):
            with self.fixture() as (p,ctx),ctx:self.fail('entered')
        self.assertEqual(self.head(),f.OPEN);self.assert_blocked();self.cg.close.assert_called_once()

    def test_scope_overlap_refuses_before_reservation(self):
        with self.strict(),mock.patch.object(c,'disjoint_claim_root',return_value=False):
            with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_CLAIM_SCOPE_OVERLAP'):
                with self.fixture() as (p,ctx),ctx:self.fail('entered')
        self.assertIsNone(self.head());self.assertNotIn('claim',self.order)

    def test_claim_drift_before_resume_keeps_bound(self):
        with self.strict(),self.assertRaisesRegex(ValueError,'CLAIM_GUARD_CONTENT_DRIFT'):
            with self.fixture() as (p,ctx),ctx as lease:
                for phase in h.PHASES[:3]:self.authority.check(lease,plan=p,phase=phase)
                self.authority.verify_suspended_process(lease,plan=p,pid=123,process_handle=10,job_handle=20,binding=self.binding)
                self.cg.verify.side_effect=ValueError('CLAIM_GUARD_CONTENT_DRIFT')
                self.authority.check(lease,plan=p,phase='before_resume')
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked();self.cg.close.assert_called_once()

    def test_claim_drift_after_host_exit_keeps_bound(self):
        with self.strict(),self.assertRaisesRegex(ValueError,'CLAIM_GUARD_CONTENT_DRIFT'):
            with self.fixture() as (p,ctx),ctx as lease:
                self.run_phases(p,lease);self.cg.verify.side_effect=ValueError('CLAIM_GUARD_CONTENT_DRIFT')
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked();self.cg.close.assert_called_once()

    def test_uncertain_claim_close_faults_and_keeps_bound(self):
        self.cg.close.side_effect=ValueError('claim close uncertain')
        with self.strict(),self.assertRaisesRegex(ValueError,'claim close uncertain'):
            with self.fixture() as (p,ctx),ctx as lease:self.run_phases(p,lease)
        self.assertEqual(self.head(),f.BOUND);self.assert_blocked();self.cg.close.assert_called_once()
        self.assertTrue(self.authority._native_job_faulted);self.assertIs(self.authority._claim_cleanup_pending,self.cg)
        self.assertFalse(self.authority._lock.locked())
