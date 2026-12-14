"""Actual LabAccounting replay with synthetic ledger rows; no host or provider."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from jsonschema import Draft202012Validator

from test_nec_event_blocks import b, c, e, evidence, PIN, CONTEXT, SEAL
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw_native_cli_accounting import LabAccounting, MODE, PINS
from nec_nw_lab_adapter import capture_verified_rows


def ledger_digest(obj):
    # Exact canonical/digest algorithm of pinned Supervisor; fixture only.
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=True,separators=(',',':'),allow_nan=False).encode('ascii')).hexdigest()


class LedgerFixture:
    def __init__(self):
        self.rows=[];self.lab=LabAccounting();self.tasks={'task':{'id':'task'}}
        self.add('REGISTER',{'id':'task'})
        self.add('LAB_GRANT',dict(id='grant',task_id='task',mode=MODE,owner_grant_sha256='1'*64,
                                  max_implementer_calls=4,max_reviewer_calls=4,max_claude_estimated_usd='10'))
    def add(self,kind,payload):
        if kind.startswith('LAB_'): self.lab.apply(kind,payload,self.tasks)
        row=dict(seq=len(self.rows)+1,prev=self.rows[-1]['hash'] if self.rows else '0'*64,
                 time='2026-12-14T12:00:00+00:00',kind=kind,payload=deepcopy(payload))
        row['hash']=ledger_digest(row);self.rows.append(row)
    def reserve(self,role,cid):
        self.add('LAB_RESERVE',dict(id=cid,grant_id='grant',role=role,exe_sha256=PINS[role],
                                   claude_estimate_cap_usd='1' if role=='implementer' else None))
    def receipt(self,role,cid,outcome='COMPLETE'):
        complete=outcome=='COMPLETE'
        self.add('LAB_RECEIPT',dict(id=cid,role=role,log_sha256=hashlib.sha256(cid.encode()).hexdigest(),outcome=outcome,
              actual_billed_usd=None,claude_estimated_usd='0.123456' if complete and role=='implementer' else None,
              codex_tokens=dict(input_tokens=42,cached_input_tokens=3,output_tokens=9) if complete and role=='reviewer' else None,
              candidate_sha256='2'*64 if complete else None,baseline_test_sha256='3'*64 if complete else None,
              review_sha256='4'*64 if complete and role=='reviewer' else None))
    def complete_pair(self):
        self.reserve('implementer','impl');self.receipt('implementer','impl')
        self.reserve('reviewer','rev');self.receipt('reviewer','rev')
        self.add('LAB_ROUND',dict(grant_id='grant',implementer_call_id='impl',reviewer_call_id='rev',baseline_test_sha256='3'*64,
                evidence=dict(id='task',candidate_sha256='2'*64,review_sha256='4'*64,implementer='claude',reviewer='codex',
                    independent=True,scope_verified=True,immutable_tests_unchanged=True,sandbox_attested=False,
                    windows_native_tests_attested=False,regression_attested=False)))
    def inputs(self,**changes):
        return dict(dict(rows=self.rows,supervisor_state={'lab_accounting':self.lab.snapshot(),'tasks':self.tasks},
                         ledger_digest=ledger_digest,expected_head=self.rows[-1]['hash'],stream_id='nw:fixture-ledger',
                         source_task_id='task',grant_id='grant',context=deepcopy(CONTEXT)),**changes)


class NWAdapterTests(unittest.TestCase):
    def test_exact_accounting_and_block_from_real_replay(self):
        f=LedgerFixture();f.complete_pair();view=capture_verified_rows(**f.inputs());out=view['accounting']
        self.assertEqual(view['status'],'CLOSED_WINDOW_CAPTURED')
        self.assertEqual((out['attempts'],out['logical_actions'],out['phase_counts']['reserved'],out['phase_counts']['receipt_complete']),(2,2,2,2))
        self.assertEqual(out['phase_counts']['started'],0);self.assertEqual(out['confirmed_execution_attempts'],2)
        self.assertEqual(out['phase_counts']['succeeded'],0)
        self.assertEqual(out['metrics']['estimated_cost_microusd']['estimated']['value'],123456)
        self.assertEqual(out['metrics']['input_tokens']['observed']['value'],42)
        self.assertEqual(out['metrics']['cached_input_tokens']['observed']['value'],3)
        self.assertIsNone(out['metrics']['billed_cost_microusd']['observed']['value'])
        self.assertEqual(out['metrics']['billed_cost_microusd']['unknown_attempts'],2)
        self.assertEqual(out['coverage']['status'],'incomplete');self.assertEqual(out['coverage']['missing_records'],0)
        self.assertEqual(len(view['supporting_source_records']),2)
        self.assertFalse(view['dispatch_authorized']);self.assertFalse(view['release_authorized'])
        self.assertTrue(all(x['model']['model_id'] is None for x in view['events']))
        data=evidence(view['events'],inventory=view['inventory']);chain=b.EvidenceChain(PIN)
        block=chain.preview(**data);chain.append(block,**data)
        self.assertEqual(block['payload']['accounting'],out)
        self.assertEqual(block['payload']['integrity']['status'],'diagnostic_unlinked')
        root=Path(__file__).resolve().parents[1]/'contracts'
        for name,objs in [('nec_action_event',view['events']),('nec_evidence_block',[block])]:
            schema=json.loads((root/(name+'.schema.json')).read_text());Draft202012Validator.check_schema(schema)
            for obj in objs: Draft202012Validator(schema).validate(obj)

    def test_pending_reservation_is_not_invented_terminal(self):
        f=LedgerFixture();f.reserve('implementer','impl');v=capture_verified_rows(**f.inputs())
        self.assertEqual(v['status'],'PENDING_RESERVATION_NO_SEAL');self.assertEqual(v['pending_reservations'],1)
        self.assertEqual([x['phase'] for x in v['events']],['reserved']);self.assertIsNone(v['accounting'])
        with self.assertRaisesRegex(ValueError,'NEC_OPEN_ATTEMPT'): b.EvidenceChain(PIN).preview(**evidence(v['events'],inventory=v['inventory']))

    def test_unknown_receipt_stays_unresolved(self):
        f=LedgerFixture();f.reserve('implementer','impl');f.receipt('implementer','impl','UNKNOWN')
        v=capture_verified_rows(**f.inputs());self.assertTrue(v['unresolved']);self.assertEqual(v['accounting']['unknown_start_attempts'],1)
        self.assertEqual(v['accounting']['confirmed_execution_attempts'],0);self.assertFalse(v['dispatch_authorized'])

    def test_ledger_head_tamper_and_replay_drift(self):
        f=LedgerFixture();f.complete_pair()
        with self.assertRaisesRegex(ValueError,'NEC_NW_HEAD_DRIFT'): capture_verified_rows(**f.inputs(expected_head='0'*64))
        rows=deepcopy(f.rows);rows[2]['payload']['id']='tampered'
        with self.assertRaisesRegex(ValueError,'NEC_NW_LEDGER_CHAIN'): capture_verified_rows(**f.inputs(rows=rows))
        state=f.inputs()['supervisor_state'];state['lab_accounting']['calls']['impl']['outcome']='UNKNOWN'
        with self.assertRaisesRegex(ValueError,'NEC_NW_REPLAY_DRIFT'): capture_verified_rows(**f.inputs(supervisor_state=state))

    def test_cursor_pin_and_split_attempt(self):
        f=LedgerFixture();f.complete_pair()
        with self.assertRaisesRegex(ValueError,'NEC_NW_CURSOR_DRIFT'): capture_verified_rows(**f.inputs(after_seq=4))
        with self.assertRaisesRegex(ValueError,'NEC_NW_SPLIT_ATTEMPT_WINDOW'): capture_verified_rows(**f.inputs(after_seq=3,after_sha256=f.rows[2]['hash']))
        v=capture_verified_rows(**f.inputs(after_seq=4,after_sha256=f.rows[3]['hash']))
        self.assertEqual(v['accounting']['attempts'],1);self.assertEqual(v['accounting']['metrics']['input_tokens']['observed']['value'],42)

    def test_scope_and_empty_window(self):
        f=LedgerFixture();f.complete_pair()
        with self.assertRaisesRegex(ValueError,'NEC_NW_SCOPE'): capture_verified_rows(**f.inputs(context=dict(CONTEXT,visibility='shared')))
        with self.assertRaisesRegex(ValueError,'NEC_NW_GRANT_SCOPE'): capture_verified_rows(**f.inputs(grant_id='other'))
        with self.assertRaisesRegex(ValueError,'NEC_NW_EMPTY_WINDOW'): capture_verified_rows(**f.inputs(after_seq=6,after_sha256=f.rows[5]['hash']))

    def test_explicit_lifecycle_cannot_claim_receipt_completion(self):
        f=LedgerFixture();f.complete_pair();view=capture_verified_rows(**f.inputs())
        bad=deepcopy(view['events'][1]);bad.pop('capture_profile')
        with self.assertRaisesRegex(ValueError,'NEC_CAPTURE_PROFILE'): e.validate_event(bad)
        bad=deepcopy(view['events'][1]);bad['phase']='succeeded'
        with self.assertRaisesRegex(ValueError,'NEC_CAPTURE_PROFILE'): e.validate_event(bad)

if __name__=='__main__': unittest.main()
