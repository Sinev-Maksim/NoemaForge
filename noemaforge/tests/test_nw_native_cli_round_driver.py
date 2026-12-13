"""Synthetic transport and supervisor fixtures, never a live provider."""
import contextlib
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from nw_native_cli_accounting import LabAccounting, MODE, PINS
from nw_native_cli_round_driver import NativeCliRoundDriver, ScopeSnapshot, TransportResult, SOURCE

BASE='b'*64
OLD='c'*64
NEW='d'*64


class LedgerFixture:
    def __init__(self, root): self.root=root
    @contextlib.contextmanager
    def lease(self): yield


class SupervisorFixture:
    def __init__(self, root, enabled=True):
        self.ledger=LedgerFixture(root)
        self.a=LabAccounting(); self.events=[]
        self.tasks={'ipc':{'ipc_bindings':[{}],'ipc_handoffs':[{}],'rounds':[],'status':'PENDING'}}
        self.policy={'provider_execution_enabled':enabled,'trusted_native_adapter_attested':enabled,'native_nf_model_calls_authorized':0}
        self.a.apply('LAB_GRANT',dict(id='g1',task_id='ipc',mode=MODE,owner_grant_sha256='e'*64,max_implementer_calls=2,max_reviewer_calls=2,max_claude_estimated_usd='6'),self.tasks)
    def state(self): return {'tasks':copy.deepcopy(self.tasks),'grants':{},'calls':{},'policy':self.policy.copy(),'lab_accounting':self.a.snapshot()}
    def _preview_lab_event_locked(self,kind,payload): copy.deepcopy(self.a).apply(kind,payload,self.tasks)
    def _append_lab_event_locked(self,kind,payload):
        self._preview_lab_event_locked(kind,payload); self.a.apply(kind,payload,self.tasks); self.events.append(kind)
        if kind=='LAB_ROUND':
            self.tasks['ipc']['rounds'].append(payload['evidence']); self.tasks['ipc']['status']='PROGRESS_EVIDENCED'
        return self.state()


class ScopeFixture:
    def __init__(self): self.source=OLD; self.other='same'; self.review_valid=True
    def snapshot(self,workspace,test): return ScopeSnapshot(self.source,test,{str(SOURCE):self.source,'other':self.other},('base',b'same'))
    def baseline(self,before,task): assert before.source_sha256==OLD
    def after_implementer(self,before,after):
        if before.inventory['other']!=after.inventory['other']: raise ValueError('FIXTURE_SCOPE_DRIFT')
    def after_reviewer(self,before,after):
        if before!=after: raise ValueError('FIXTURE_REVIEWER_MUTATION')
    def review(self,report):
        if not self.review_valid: raise ValueError('FIXTURE_REVIEW_INVALID')
        return 'FAIL','NOT_REQUIRED',['B1']


class PermitFixture:
    def check(self,**kw): pass


class TransportFixture:
    def __init__(self,s,scope): self.s=s; self.scope=scope; self.calls=[]; self.failure=None
    def call(self,*,role,call_id,prompt,cwd,stdout,stderr,timeout_sec,claude_estimate_cap_usd):
        assert self.s.a.calls[call_id]['outcome']=='UNKNOWN_RESERVED'
        self.calls.append(role)
        if role=='implementer':
            self.scope.source=NEW
            if self.failure=='scope': self.scope.other='changed'
            data=json.dumps(dict(type='result',subtype='success',is_error=False,num_turns=4,duration_api_ms=1000,total_cost_usd=1.5)).encode()
        else:
            if self.failure=='reviewer_mutation': self.scope.source='f'*64
            report='Verdict: FAIL\nCANDIDATE_SHA256: '+NEW+'\nBASELINE_TEST_SHA256: '+BASE+'\nB1: blocking\nB2: resolved\nB3: resolved\nB4: resolved\nGLOBAL_DECISION: NOT_REQUIRED'
            if self.failure=='wrong_hash': report=report.replace(NEW,'0'*64)
            events=[{'type':'turn.started'},{'type':'item.completed','item':{'type':'agent_message','text':report}},{'type':'turn.completed','usage':{'input_tokens':100,'cached_input_tokens':20,'output_tokens':10}}]
            data=b'\n'.join(json.dumps(e).encode() for e in events)+b'\n'
        stdout.write_bytes(data); stderr.write_bytes(b'non-JSON diagnostic')
        return TransportResult(role,call_id,PINS[role],hashlib.sha256(data).hexdigest(),1 if self.failure=='exit' else 0,False)


class RoundDriverTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup); root=Path(tmp.name).resolve()
        self.work=root/'workspace'; self.work.mkdir(); self.out=root/'output'; self.out.mkdir(); led=root/'ledger'; led.mkdir()
        self.s=SupervisorFixture(led); self.scope=ScopeFixture(); self.t=TransportFixture(self.s,self.scope)
        self.d=NativeCliRoundDriver(self.s,self.t,permits=PermitFixture(),scope=self.scope)
        # Only the synthetic fixture bypasses the production admission check.
        gate=patch('nw_production_composition.require_live_transport',return_value=None)
        self.gate=gate.start();self.addCleanup(gate.stop)
    def run_round(self): return self.d.one_round(task_id='ipc',grant_id='g1',workspace=self.work,base_test_sha=BASE,prompt='synthetic task',output_dir=self.out,call_ids=('i1','r1'),implementer_cap='3')
    def test_round(self):
        r=self.run_round(); self.assertEqual(self.t.calls,['implementer','reviewer']); self.assertEqual(self.s.events,['LAB_RESERVE','LAB_RECEIPT','LAB_RESERVE','LAB_RECEIPT','LAB_ROUND'])
        self.assertEqual(r['blockers'],['B1']); self.assertFalse(r['native_acceptance']); self.assertEqual(r['release'],'BLOCKED'); self.assertFalse(self.s.a.round_commit_pending())
        self.assertEqual(hashlib.sha256((self.out/'r1.review.md').read_bytes()).hexdigest(),r['review_sha256']); self.assertIsNone(r['actual_billed_usd'])
    def test_policy_gate(self):
        self.s.policy['provider_execution_enabled']=False
        with self.assertRaisesRegex(ValueError,'PROVIDER_DISPATCH_POLICY_DISABLED'): self.run_round()
        self.assertFalse(self.t.calls); self.assertFalse(self.s.events)
    def test_default_deny(self):
        self.d=NativeCliRoundDriver(self.s,self.t,scope=self.scope)
        with self.assertRaisesRegex(ValueError,'NATIVE_CLI_HOST_AND_OWNER_PERMIT_REQUIRED'): self.run_round()
        self.assertFalse(self.t.calls); self.assertFalse(self.s.events)
    def test_admission_rechecked_before_implementer_reservation(self):
        self.gate.side_effect=[None,ValueError('COMPOSITION_DRIFT')]
        with self.assertRaisesRegex(ValueError,'COMPOSITION_DRIFT'):self.run_round()
        self.assertEqual(self.s.events,[]);self.assertEqual(self.t.calls,[])
    def test_admission_rechecked_before_reviewer_reservation(self):
        self.gate.side_effect=[None,None,None,ValueError('COMPOSITION_DRIFT')]
        with self.assertRaisesRegex(ValueError,'COMPOSITION_DRIFT'):self.run_round()
        self.assertEqual(self.s.events,['LAB_RESERVE','LAB_RECEIPT']);self.assertEqual(self.t.calls,['implementer'])
        self.assertIsNone(self.s.a.grants['g1']['pending_reviewer_call_id'])
        self.assertNotIn('r1',self.s.a.calls)
    def test_failed_implementer_no_review(self):
        self.t.failure='exit'
        with self.assertRaisesRegex(ValueError,'LAB_CALL_OUTCOME_UNKNOWN_NO_RETRY'): self.run_round()
        self.assertEqual(self.t.calls,['implementer']); self.assertTrue(self.s.a.unresolved())
    def test_scope_violation_no_review(self):
        self.t.failure='scope'
        with self.assertRaisesRegex(ValueError,'FIXTURE_SCOPE_DRIFT'): self.run_round()
        self.assertEqual(self.t.calls,['implementer']); self.assertTrue(self.s.a.unresolved())
    def test_bad_review_sha_no_commit(self):
        self.t.failure='wrong_hash'
        with self.assertRaisesRegex(ValueError,'CLI_REVIEW_SHA_BINDING'): self.run_round()
        self.assertEqual(self.t.calls,['implementer','reviewer']); self.assertTrue(self.s.a.unresolved()); self.assertNotIn('LAB_ROUND',self.s.events)
    def test_reviewer_mutation_no_commit(self):
        self.t.failure='reviewer_mutation'
        with self.assertRaisesRegex(ValueError,'FIXTURE_REVIEWER_MUTATION'): self.run_round()
        self.assertTrue(self.s.a.unresolved()); self.assertNotIn('LAB_ROUND',self.s.events)
    def test_bad_verdict_no_complete_receipt(self):
        self.scope.review_valid=False
        with self.assertRaisesRegex(ValueError,'FIXTURE_REVIEW_INVALID'): self.run_round()
        self.assertTrue(self.s.a.unresolved()); self.assertNotIn('LAB_ROUND',self.s.events)

if __name__=='__main__': unittest.main()
