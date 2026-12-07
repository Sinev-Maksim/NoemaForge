import hashlib
import json
import unittest
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from nw_native_cli_accounting import LabAccounting, MODE, PINS
from nw_native_cli_receipts import prepare_receipt


def raw(obj):
    return json.dumps(obj, separators=(',', ':')).encode()


def claude(**kw):
    return raw(dict(type='result', subtype='success', is_error=False, num_turns=11,
                    duration_api_ms=1000, total_cost_usd=2.1939292) | kw)


CAND = 'a'*64
TEST = 'b'*64
REVIEW = 'Verdict: FAIL\nCANDIDATE_SHA256: '+CAND+'\nBASELINE_TEST_SHA256: '+TEST+'\nB1: blocking\nB2: resolved\nB3: resolved\nB4: resolved\nGLOBAL_DECISION: NOT_REQUIRED'


def codex(review=REVIEW, usage=None, more=()):
    if usage is None:
        usage = {'input_tokens':100, 'cached_input_tokens':20, 'output_tokens':10}
    events = [{'type':'thread.started','thread_id':'synthetic'}, {'type':'turn.started'},
              {'type':'item.completed','item':{'type':'agent_message','text':review}},
              {'type':'turn.completed','usage':usage}]
    return b'\n'.join(raw(e) for e in events+list(more))+b'\n'


class ReceiptsTests(unittest.TestCase):
    def setUp(self):
        self.a = LabAccounting(); self.tasks = {'ipc': {}}
        self.a.apply('LAB_GRANT', dict(id='g1',task_id='ipc',mode=MODE,owner_grant_sha256='f'*64,
            max_implementer_calls=2,max_reviewer_calls=2,max_claude_estimated_usd='6'),self.tasks)
        self.reserve('implementer','c1','3')

    def reserve(self, role, cid, cap):
        self.a.apply('LAB_RESERVE',dict(id=cid,grant_id='g1',role=role,exe_sha256=PINS[role],claude_estimate_cap_usd=cap),self.tasks)

    def receipt(self, data, cid='c1', **kw):
        r=self.a.snapshot()['calls'][cid]; role=r['role']
        args=dict(reservation=r,observed_exe_sha256=PINS[role],observed_stdout_sha256=hashlib.sha256(data).hexdigest(),exit_code=0,timed_out=False,stdout=data)
        args.update(candidate_sha256=CAND,test_sha256=TEST)
        return prepare_receipt(**(args|kw))

    def reviewer(self):
        r=self.receipt(claude()); self.a.apply('LAB_RECEIPT',r.accounting_payload,self.tasks)
        self.reserve('reviewer','r1',None)

    def test_end_to_end_accounting(self):
        self.reviewer(); r=self.receipt(codex(),'r1')
        self.assertEqual(r.review_utf8,REVIEW.encode()); self.assertEqual(r.review_sha256,hashlib.sha256(REVIEW.encode()).hexdigest())
        self.a.apply('LAB_RECEIPT',r.accounting_payload,self.tasks)
        s=self.a.snapshot(); self.assertFalse(s['unresolved']); self.assertIsNone(s['actual_billed_usd']); self.assertTrue(s['round_commit_pending'])
        self.assertEqual(s['grants']['g1']['claude_estimated_usd_used'],'2.193930')
        self.assertEqual(s['grants']['g1']['codex_observed_tokens']['output_tokens'],10)

    def test_bad_process_result_leaves_reservation(self):
        for kw in ({'exit_code':1},{'exit_code':False},{'timed_out':True},{'observed_exe_sha256':'0'*64},{'observed_stdout_sha256':'0'*64}):
            with self.assertRaises(ValueError): self.receipt(claude(),**kw)
        self.assertTrue(self.a.unresolved())

    def test_claude_unknown_and_overshoot(self):
        for data in (claude(is_error=True),claude(total_cost_usd=None),claude(total_cost_usd=3.1),claude()+b'\n'+raw({'type':'system'})):
            with self.assertRaises(ValueError): self.receipt(data)
        self.assertTrue(self.a.unresolved())

    def test_duplicate_keys(self):
        data=claude().replace(b'"is_error":false',b'"is_error":true,"is_error":false')
        with self.assertRaisesRegex(ValueError,'CLI_DUPLICATE_JSON_KEY'): self.receipt(data)

    def test_codex_incomplete_usage(self):
        self.reviewer()
        for usage in ({},{'input_tokens':1,'cached_input_tokens':2,'output_tokens':1},{'input_tokens':True,'cached_input_tokens':0,'output_tokens':1}):
            with self.assertRaises(ValueError): self.receipt(codex(usage=usage),'r1')
        self.assertTrue(self.a.unresolved())

    def test_review_wrong_binding(self):
        self.reviewer()
        for review in (REVIEW.replace(CAND,'c'*64),REVIEW.replace(TEST,'d'*64),REVIEW+'\nCANDIDATE_SHA256: '+CAND):
            with self.assertRaises(ValueError): self.receipt(codex(review=review),'r1')

    def test_codex_terminal_event(self):
        self.reviewer()
        for event in ({'type':'turn.failed'},{'type':'error'},{'type':'turn.completed','usage':{}}):
            with self.assertRaises(ValueError): self.receipt(codex(more=(event,)),'r1')

    def test_receipt_not_authorization(self):
        result=self.receipt(claude()); self.assertIsNone(result.accounting_payload['actual_billed_usd'])
        self.assertTrue(self.a.unresolved()); self.assertIsNone(result.review_utf8)

if __name__=='__main__': unittest.main()
