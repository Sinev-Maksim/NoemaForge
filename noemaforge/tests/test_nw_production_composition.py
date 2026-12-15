"""Production admission must refuse before callbacks, reservations, or Win32.

Only synthetic pins and policy mutation in tests; no grant, native execution,
credentials, or real host state. The concrete attestor is intentionally absent.
"""
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools','tests')]
import nw_production_composition as c
import nw_native_cli_authority as a
import nw_native_cli_transport as t
import nw_windows_cli_engine as e
import nw_native_cli_round_driver as r
import nw_native_physical_fence as f
from windows_canonical_db_guard import DbPin, DB
from windows_claim_guard import ClaimPin
from test_windows_host_artifact_guard import RUNTIME, SCOPE, TEST as BASELINE

OWNER=RUNTIME.owner
POLICY={'provider_execution_enabled':True,'trusted_native_adapter_attested':True,'native_nf_model_calls_authorized':0}


class CompositionTests(unittest.TestCase):
    def setUp(self):
        self.key=a.ProtectedOwnerKey(r'C:\NW\keys',OWNER,'1'*64)
        self.db=DbPin(r'C:\NW\state',OWNER,123,4)
        self.claim=ClaimPin(r'C:\NW\claims',OWNER,123,5)
        self.physical=f.PhysicalLeasePin(self.db.directory+'\\'+DB,'lease-1','broker','task')
        self.supervisor=Mock();self.supervisor.state.return_value={'policy':POLICY.copy()}
        self.attestor=Mock();self.loader=Mock(side_effect=AssertionError('grant load forbidden'))
        self.authority=self.make_authority();self.engine=e.WindowsContainedEngine()
        self.transport=t.NativeTransport(self.supervisor,models={'implementer':'sonnet','reviewer':'codex'},authority=self.authority,engine=self.engine)

    def make_authority(self, **kw):
        opts=dict(protected_key=self.key,physical_lease=self.physical,protected_db_pin=self.db,
                  protected_claim_pin=self.claim,protected_artifact_pins=RUNTIME,claim_root=self.claim.directory,
                  native_job_witness=True,load_grant=self.loader,attestor=self.attestor)
        opts.update(kw)
        # Platform-independent comparison for this synthetic Windows config.
        with patch.object(f,'_guard_matches',side_effect=lambda pin,path: PureWindowsPath(pin.directory)/DB==PureWindowsPath(path)):
            return a.NativeHostAuthority(self.supervisor,**opts)

    def test_complete_config_is_not_attestation(self):
        self.assertEqual(c.protected_pins(self.authority,supervisor=self.supervisor),c.ProductionPins(self.key,self.physical,self.db,self.claim,RUNTIME))
        with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_INTEGRITY_CORE_REQUIRED'):
            c.require_live_composition(self.authority,self.engine,supervisor=self.supervisor)
        self.assertFalse(self.attestor.mock_calls);self.loader.assert_not_called()

    def test_direct_authority_acquire_cannot_bypass_composition(self):
        # Even with a synthetic enabled policy and complete static pins, the
        # direct entry point must refuse before grant/attestor or plan parsing.
        for auth, code in (
                (self.authority, 'LAB_PRODUCTION_INTEGRITY_CORE_REQUIRED'),
                (a.NativeHostAuthority(self.supervisor, trusted_key=b'x'*32,
                     load_grant=self.loader, attestor=self.attestor,
                     claim_root=self.claim.directory),
                 'LAB_PRODUCTION_PROTECTED_AUTHORITY_REQUIRED')):
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, '^'+code+'$'):
                with auth.acquire(plan=None, reservation={}, grant={}, workspace=None, output_dir=None):
                    self.fail('unexpected authority lease')
            self.assertFalse(auth._lock.locked())
            self.assertIsNone(auth._active)
        self.loader.assert_not_called()
        self.assertFalse(self.attestor.mock_calls)

    def test_direct_disabled_policy_remains_first_gate(self):
        with patch.object(self.supervisor, 'state', return_value={'policy': dict(POLICY, provider_execution_enabled=False)}), \
                patch.object(c, 'require_live_authority') as gate, \
                self.assertRaisesRegex(ValueError, '^PROVIDER_DISPATCH_POLICY_DISABLED$'):
            with self.authority.acquire(plan=None, reservation={}, grant={}, workspace=None, output_dir=None):
                self.fail('unexpected authority lease')
        gate.assert_not_called()
        self.loader.assert_not_called()
        self.assertFalse(self.attestor.mock_calls)
        self.assertFalse(self.authority._lock.locked())

    def test_every_mandatory_pin(self):
        for field in ('_protected_key','_physical_lease','_protected_db_pin','_protected_claim_pin','_protected_artifact_pins'):
            with self.subTest(field=field),patch.object(self.authority,field,None),self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_PROTECTED_PINS_REQUIRED'):
                c.require_live_authority(self.authority)

    def test_raw_and_disabled_witness_never_production(self):
        for changes in ({'key':b'x'*32},{'_native_job_witness':False},{'_native_job_witness':1}):
            with self.subTest(changes=changes),patch.multiple(self.authority,**changes),self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_PROTECTED_AUTHORITY_REQUIRED'):
                c.require_live_authority(self.authority)

    def test_fault_and_unclosed_handles(self):
        for changes in ({'_native_job_faulted':True},{'_job_cleanup_pending':object()},{'_db_cleanup_pending':object()},{'_claim_cleanup_pending':object()},{'_artifact_cleanup_pending':object()}):
            with self.subTest(changes=changes),patch.multiple(self.authority,**changes),self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_AUTHORITY_FAULTED'):
                c.require_live_authority(self.authority)

    def test_authority_transport_and_engine_are_exact_classes(self):
        class OtherEngine(e.WindowsContainedEngine):pass
        class OtherTransport(t.NativeTransport):pass
        class OtherAuthority(a.NativeHostAuthority):pass
        for engine in (object(),OtherEngine(),Mock(spec=e.WindowsContainedEngine)):
            with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_ENGINE_REQUIRED'):
                c.require_live_composition(self.authority,engine,supervisor=self.supervisor)
        for authority in (object(),object.__new__(OtherAuthority),Mock(spec=a.NativeHostAuthority)):
            with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_AUTHORITY_REQUIRED'):c.require_live_authority(authority)
        for transport in (object(),object.__new__(OtherTransport),Mock(spec=t.NativeTransport)):
            with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_TRANSPORT_REQUIRED'):c.require_live_transport(transport,supervisor=self.supervisor)

    def test_supervisor_identity(self):
        with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_SUPERVISOR_DRIFT'):c.protected_pins(self.authority,supervisor=Mock())
        with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_SUPERVISOR_DRIFT'):c.require_live_transport(self.transport,supervisor=Mock())

    def test_pin_owner_and_db_scope(self):
        for kwargs,code in (({'claims':replace(self.claim,owner='S-1-5-21-9-8-7-6')},'OWNER_SCOPE'),
                            ({'physical_lease':replace(self.physical,database=r'C:\NW\other\pipeline_registry.sqlite')},'DB_SCOPE'),
                            ({'physical_lease':replace(self.physical,database=r'C:\NW\state\..\state\pipeline_registry.sqlite')},'DB_SCOPE')):
            with self.subTest(kwargs=kwargs),self.assertRaisesRegex(ValueError,code):
                c.ProductionPins(**dict(owner_key=self.key,physical_lease=self.physical,database=self.db,claims=self.claim,artifacts=RUNTIME)|kwargs)

    def test_protected_root_overlap(self):
        for root in (self.db.directory,r'c:\nw\STATE\keys',r'C:\NW'):
            with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_PROTECTED_ROOT_OVERLAP'):
                c.ProductionPins(replace(self.key,root=root),self.physical,self.db,self.claim,RUNTIME)

    def test_claim_root_must_match(self):
        with patch.object(self.authority,'claim_root',Path(r'C:\NW\other')),self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_CLAIM_SCOPE'):
            c.protected_pins(self.authority)

    def test_runtime_scope_disjoint_from_all_protected_roots(self):
        pins=c.protected_pins(self.authority)
        args=dict(workspace=r'C:\NW\work',output_dir=r'C:\NW\out',ledger_root=r'C:\NW\ledger',scratch_dir=r'C:\NW\temp',
                  executable_root=r'C:\NW\bin',profile_roots=(r'C:\NW\claude',r'C:\NW\codex'),owner_home=r'C:\Users\Owner')
        pins.check_runtime_scope(**args)
        for field in ('workspace','output_dir','ledger_root','scratch_dir','executable_root'):
            for root in pins.roots():
                with self.subTest(field=field,root=root),self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_RUNTIME_ROOT_OVERLAP'):
                    pins.check_runtime_scope(**{**args,field:str(root/'child')})
        with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_RUNTIME_ROOT_OVERLAP'):
            pins.check_runtime_scope(**{**args,'profile_roots':(r'C:\NW\keys',r'C:\NW\codex')})
        with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_RUNTIME_ROOT_OVERLAP'):
            c.ProductionPins(replace(self.key,root=r'C:\Users\Owner\.claude\keys'),self.physical,self.db,self.claim,RUNTIME).check_runtime_scope(**args)

    def test_transport_refuses_before_reservation_or_host(self):
        args=dict(role='implementer',call_id='c1',prompt='inert',cwd=None,stdout=None,stderr=None,timeout_sec=60,claude_estimate_cap_usd='3')
        with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_INTEGRITY_CORE_REQUIRED'):self.transport.call(**args)
        with patch.object(self.transport,'engine',Mock()),self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_ENGINE_REQUIRED'):self.transport.call(**args)
        self.loader.assert_not_called();self.assertFalse(self.attestor.mock_calls)

    def test_engine_all_live_entrypoints_refuse_even_with_flags_enabled(self):
        policy_module=SimpleNamespace(POLICY=POLICY.copy())
        with patch.object(e,'WINDOWS_ENGINE_LIVE_ENABLED',True),patch.dict(sys.modules,{'nw_continuous_supervisor':policy_module}):
            for method in (lambda: self.engine.execute(plan=None,lease=None,authority=self.authority,cwd=None,stdout=None,stderr=None),
                           lambda: e._run_prepared(None,None,self.authority,None,None,None,None,None),
                           lambda: e._run_contained(None,None,self.authority,None,None,None,None,None)):
                with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_INTEGRITY_CORE_REQUIRED'):method()
        self.assertFalse(self.attestor.mock_calls);self.loader.assert_not_called()

    def test_engine_default_disabled_and_fixture_separate(self):
        with self.assertRaisesRegex(ValueError,'LAB_WINDOWS_ENGINE_LIVE_DISABLED'):
            self.engine.execute(plan=None,lease=None,authority=None,cwd=None,stdout=None,stderr=None)
        with self.assertRaisesRegex(ValueError,'LAB_FIXTURE_AUTHORITY_FORBIDDEN'):
            e._run_contained(None,None,self.authority,None,None,None,None,None,fixture_case=object())
        # Verify fixture validation remains its own gate; never reach native APIs.
        validate=Mock(side_effect=ValueError('FIXTURE_SENTINEL'))
        with patch.dict(sys.modules,{'nw_windows_engine_qualification':SimpleNamespace(validate_fixture=validate)}),self.assertRaisesRegex(ValueError,'FIXTURE_SENTINEL'):
            e._run_contained(None,None,None,None,None,None,None,None,fixture_case=object())
        validate.assert_called_once()

    def test_round_denial_before_preview_reserve_and_callback(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve();work=root/'work';work.mkdir();out=root/'out';out.mkdir();ledger=root/'ledger';ledger.mkdir()
            self.supervisor.ledger.root=ledger;self.supervisor.ledger.lease.return_value=nullcontext()
            permit=Mock();scope=Mock();driver=r.NativeCliRoundDriver(self.supervisor,self.transport,permits=permit,scope=scope)
            with self.assertRaisesRegex(ValueError,'ARTIFACT_BASELINE_SCOPE|DB_GUARD_PATH'):
                driver.one_round(task_id='task',grant_id='g',workspace=work,base_test_sha='a'*64,prompt='inert',output_dir=out,call_ids=('i1','r1'),implementer_cap='3')
            self.supervisor._preview_lab_event_locked.assert_not_called();self.supervisor._append_lab_event_locked.assert_not_called()
            self.assertFalse(permit.mock_calls);self.assertFalse(scope.mock_calls);self.assertEqual(list(out.iterdir()),[])
            with patch.object(driver,'transport',Mock()),self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_TRANSPORT_REQUIRED'):
                driver._call(role='implementer',cid='i1',prompt='inert',workspace=work,output_dir=out,timeout_sec=60,cap='3')


    def test_round_baseline_pin_checked_before_attestor(self):
        for workspace, digest in ((SCOPE['workspace'],'d'*64),(r'C:\NW\other',BASELINE.sha256)):
            with self.assertRaisesRegex(ValueError,'ARTIFACT_BASELINE_SCOPE'):
                c.require_live_transport(self.transport,supervisor=self.supervisor,baseline_sha256=digest,workspace=workspace)
        with self.assertRaisesRegex(ValueError,'LAB_PRODUCTION_INTEGRITY_CORE_REQUIRED'):
            c.require_live_transport(self.transport,supervisor=self.supervisor,baseline_sha256=BASELINE.sha256,workspace=SCOPE['workspace'])
        self.assertFalse(self.attestor.mock_calls);self.loader.assert_not_called()


if __name__=='__main__':unittest.main()
