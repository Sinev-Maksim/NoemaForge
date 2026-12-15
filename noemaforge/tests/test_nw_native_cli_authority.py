"""Synthetic OS attestor and owner approval tests; no real grant, key or process."""
import contextlib
from unittest.mock import patch
from dataclasses import replace
import hashlib
import hmac
from pathlib import Path
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw_native_cli_accounting import MODE, PINS
from nw_native_cli_launch import RoleProfile, VERSIONS, build_plan
from nw_native_cli_grant import canonical, verify_owner_grant
from nw_native_cli_authority import NativeHostAuthority, HostFacts, PHASES
from nw_windows_cli_engine import PreparedWindowsBinding


class AuthorityTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.claims=Path(td.name).resolve()
        self.key=b'synthetic-test-key-not-a-real-secret!';now=int(time.time())
        self.plan=build_plan(role='implementer',call_id='c1',model='sonnet',prompt='synthetic',timeout_sec=60,claude_estimate_cap_usd='3')
        self.p=dict(id='g1',task_id='ipc',mode=MODE,approved_ledger_head='a'*64,owner_host_epoch='b'*64,
                    scope_sha256='c'*64,egress_policy_sha256='d'*64,acl_policy_sha256='e'*64,
                    models={'implementer':'sonnet','reviewer':'gpt-6.2-astra'},exe_sha256=PINS.copy(),versions=VERSIONS.copy(),
                    max_implementer_calls=1,max_reviewer_calls=1,max_claude_estimated_usd='3',max_turns=15,
                    not_before=now-10,expires=now+600,actual_billing_unknown=True,accepted_native_subscription_mode=True)
        self.envelope={'payload':self.p,'hmac_sha256':hmac.new(self.key,canonical(self.p),hashlib.sha256).hexdigest()}
        self.g=verify_owner_grant(self.envelope,trusted_key=self.key,expected_task_id='ipc',expected_head='a'*64,
                                  expected_host_epoch='b'*64,expected_scope_sha256='c'*64)
        self.res={'id':'c1','grant_id':'g1','role':'implementer','exe_sha256':PINS['implementer'],
                  'claude_estimate_cap_usd':'3','outcome':'UNKNOWN_RESERVED','actual_billed_usd':None}
        self.state={'policy':{'provider_execution_enabled':True,'trusted_native_adapter_attested':True,'native_nf_model_calls_authorized':0},
                    'lab_accounting':{'calls':{'c1':self.res},'grants':{'g1':self.g}}}
        self.s=SimpleNamespace(state=lambda:self.state,ledger=SimpleNamespace(read=lambda:[{'kind':'LAB_GRANT','prev':'a'*64,'payload':self.g}]))
        profiles=(RoleProfile('implementer','NoemaForge.NW.Claude.'+'a'*32,'S-1-15-2-1-2-3-4-5-6-7',r'C:\NW\claude-auth'),
                  RoleProfile('reviewer','NoemaForge.NW.Codex.'+'b'*32,'S-1-15-2-2-2-3-4-5-6-7',r'C:\NW\codex-auth'))
        binding=PreparedWindowsBinding(profiles,r'C:\NW\bin\claude.exe',r'C:\NW\scratch',r'C:\NW\ledger','e'*64,'d'*64,'f'*64,'1'*64,'2'*64)
        self.facts=HostFacts('b'*64,'c'*64,r'C:\Users\Owner',binding);self.events=[];outer=self
        class Attestor:
            @contextlib.contextmanager
            def acquire(self,**kw):
                outer.events.append('acquire');yield outer.facts
            def verify_current(self,facts,*,plan,phase):outer.events.append(phase)
            def verify_suspended_process(self,facts,**kw):outer.events.append('actual_process_fixture')
        self.attestor=Attestor();self.a=NativeHostAuthority(self.s,trusted_key=self.key,load_grant=lambda _:self.envelope,attestor=self.attestor,claim_root=self.claims)
        self.work=r'C:\NW\work';self.out=r'C:\NW\out'
    @contextlib.contextmanager
    def lease(self,plan=None):
        # Lower-layer fixture only; the real production admission is covered
        # by independent negative tests, never bypassed by a runtime flag.
        with patch('nw_production_composition.require_live_authority'):
            with self.a.acquire(plan=plan or self.plan,reservation=self.res,grant=self.g,workspace=self.work,output_dir=self.out) as lease:
                yield lease
    def before_resume(self,l):
        for phase in PHASES[:2]:self.a.check(l,plan=self.plan,phase=phase)
        b=self.a.windows_binding(l,plan=self.plan,cwd=self.work,output_dir=self.out)
        self.a.check(l,plan=self.plan,phase='before_create');return b
    def test_complete_order_and_claim_replay(self):
        with self.lease() as l:
            b=self.before_resume(l);self.a.verify_suspended_process(l,plan=self.plan,pid=1,process_handle=2,job_handle=3,binding=b)
            self.a.check(l,plan=self.plan,phase='before_resume');self.a.check(l,plan=self.plan,phase='after_exit')
        self.assertEqual(self.events,['acquire','before_claim','before_launch','before_prepare','before_create','actual_process_fixture','before_resume','after_exit'])
        with self.assertRaisesRegex(ValueError,'LAB_LAUNCH_ALREADY_CLAIMED'):
            with self.lease():self.fail('claim replay')
    def test_no_resume_without_process_proof(self):
        with self.assertRaisesRegex(ValueError,'LAB_ACTUAL_SUSPENDED_PROCESS_PROOF_REQUIRED'):
            with self.lease() as l:self.before_resume(l);self.a.check(l,plan=self.plan,phase='before_resume')
        self.assertTrue((self.claims/'c1.claim.json').is_file())
    def test_phase_skip_blocked(self):
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_PHASE_ORDER'):
            with self.lease() as l:self.a.check(l,plan=self.plan,phase='after_exit')
    def test_custom_argv_blocked_before_claim(self):
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_CUSTOM_ARGV_BLOCKED'):
            with self.lease(replace(self.plan,argv=self.plan.argv+('--dangerously-skip-permissions',))):self.fail('custom argv')
        self.assertFalse(list(self.claims.iterdir()))
    def test_egress_drift_no_claim(self):
        self.facts=replace(self.facts,binding=replace(self.facts.binding,egress_policy_sha256='0'*64))
        with self.assertRaisesRegex(ValueError,'LAB_AUTHORITY_POLICY_DRIFT'):
            with self.lease():self.fail('egress drift')
        self.assertFalse(list(self.claims.iterdir()))
    def test_policy_disabled_no_claim(self):
        self.state['policy']['provider_execution_enabled']=False
        with self.assertRaisesRegex(ValueError,'PROVIDER_DISPATCH_POLICY_DISABLED'):
            with self.lease():self.fail('disabled')
        self.assertFalse(list(self.claims.iterdir()))

if __name__=='__main__':unittest.main()
