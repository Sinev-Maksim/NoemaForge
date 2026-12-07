import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from nw_native_cli_accounting import LabAccounting, MODE, PINS


class AccountingTests(unittest.TestCase):
    def setUp(self):
        self.a = LabAccounting()
        self.tasks = {'ipc': {}}
        self.grant = dict(id='g1', task_id='ipc', mode=MODE, owner_grant_sha256='a'*64,
                          max_implementer_calls=2, max_reviewer_calls=2, max_claude_estimated_usd='6')
        self.a.apply('LAB_GRANT', self.grant, self.tasks)

    def reserve(self, role='implementer', cid='c1', cap='3', **kw):
        self.a.apply('LAB_RESERVE', dict(id=cid, grant_id='g1', role=role, exe_sha256=PINS[role],
                                       claude_estimate_cap_usd=cap) | kw, self.tasks)

    def receipt(self, role='implementer', cid='c1', h='b', outcome='COMPLETE', estimate='2.193930', tokens=None, **kw):
        self.a.apply('LAB_RECEIPT', dict(id=cid, role=role, log_sha256=h*64, outcome=outcome,
                      claude_estimated_usd=estimate, codex_tokens=tokens, actual_billed_usd=None,
                      candidate_sha256='a'*64 if outcome=='COMPLETE' else None,
                      baseline_test_sha256='b'*64 if outcome=='COMPLETE' else None,
                      review_sha256='c'*64 if role=='reviewer' and outcome=='COMPLETE' else None) | kw, self.tasks)

    def commit_round(self, index=1, **kw):
        evidence = dict(id='ipc', candidate_sha256='a'*64, review_sha256='c'*64, implementer='claude', reviewer='codex',
                        independent=True, scope_verified=True, immutable_tests_unchanged=True, sandbox_attested=False,
                        windows_native_tests_attested=False, regression_attested=False)
        self.a.apply('LAB_ROUND', dict(grant_id='g1', implementer_call_id=f'c{index}', reviewer_call_id=f'r{index}',
                                      baseline_test_sha256='b'*64, evidence=evidence|kw), self.tasks)

    def round(self, index=1, commit=True):
        self.reserve(cid=f'c{index}'); self.receipt(cid=f'c{index}', h=str(index))
        self.reserve('reviewer', f'r{index}', None)
        self.receipt('reviewer', f'r{index}', h=str(index+4), estimate=None,
                     tokens={'input_tokens':100, 'cached_input_tokens':20, 'output_tokens':10})
        if commit: self.commit_round(index)

    def test_round(self):
        self.round(); s=self.a.snapshot(); g=s['grants']['g1']
        self.assertEqual(g['claude_estimated_usd_used'], '2.193930')
        self.assertEqual(g['codex_observed_tokens']['input_tokens'],100)
        self.assertIsNone(s['actual_billed_usd']); self.assertFalse(s['dispatch_authorized'])
        self.assertFalse(s['unresolved'])

    def test_attempt_caps(self):
        self.round(1); self.round(2)
        with self.assertRaisesRegex(ValueError,'LAB_CALL_CAP'): self.reserve(cid='c3')

    def test_unknown_reservation_stops_retry(self):
        self.reserve(); self.assertTrue(self.a.unresolved())
        with self.assertRaisesRegex(ValueError,'LAB_UNKNOWN_PRIOR_CALL_NO_RETRY'): self.reserve(cid='c2')

    def test_unknown_receipt_stops_retry(self):
        self.reserve(); self.receipt(outcome='UNKNOWN',estimate=None)
        with self.assertRaisesRegex(ValueError,'LAB_UNKNOWN_PRIOR_CALL_NO_RETRY'): self.reserve(cid='c2')

    def test_codex_no_fake_usd(self):
        self.reserve(); self.receipt()
        with self.assertRaisesRegex(ValueError,'LAB_CODEX_NOT_USD'): self.reserve('reviewer','r1','0')

    def test_no_reviewer_first(self):
        with self.assertRaisesRegex(ValueError,'LAB_REVIEWER_WITHOUT_IMPLEMENTER'): self.reserve('reviewer','r1',None)

    def test_no_second_implementer_before_reviewer(self):
        self.reserve(); self.receipt()
        with self.assertRaisesRegex(ValueError,'LAB_REVIEWER_SLOT_REQUIRED'): self.reserve(cid='c2')

    def test_wrong_executable(self):
        with self.assertRaisesRegex(ValueError,'LAB_EXE_IDENTITY_DRIFT'): self.reserve(exe_sha256='0'*64)

    def test_billing_never_fabricated(self):
        self.reserve()
        with self.assertRaisesRegex(ValueError,'LAB_ACTUAL_BILLING_UNKNOWN'): self.receipt(actual_billed_usd='0')
        self.assertTrue(self.a.unresolved())

    def test_estimate_overshoot(self):
        self.reserve()
        with self.assertRaisesRegex(ValueError,'LAB_CLAUDE_ESTIMATE_OVERSHOOT'): self.receipt(estimate='3.000001')
        self.assertTrue(self.a.unresolved())

    def test_receipt_replay(self):
        self.reserve(); self.receipt()
        with self.assertRaisesRegex(ValueError,'LAB_RECEIPT_REPLAY'): self.receipt()

    def test_tokens_schema_and_bounds(self):
        self.reserve(); self.receipt(); self.reserve('reviewer','r1',None)
        for tokens in ({}, {'input_tokens':True,'cached_input_tokens':0,'output_tokens':0},
                       {'input_tokens':1,'cached_input_tokens':2,'output_tokens':0}):
            with self.assertRaises(ValueError): self.receipt('reviewer','r1','c',estimate=None,tokens=tokens)
        self.assertTrue(self.a.unresolved())

    def test_new_grant_does_not_clear_unknown(self):
        self.reserve(); self.a.apply('LAB_GRANT',self.grant|{'id':'g2','owner_grant_sha256':'f'*64},self.tasks)
        with self.assertRaisesRegex(ValueError,'LAB_UNKNOWN_PRIOR_CALL_NO_RETRY'): self.reserve(cid='c2',grant_id='g2')

    def test_new_grant_cannot_skip_pending_review(self):
        self.reserve(); self.receipt()
        self.a.apply('LAB_GRANT', self.grant|{'id':'g2','owner_grant_sha256':'f'*64}, self.tasks)
        with self.assertRaisesRegex(ValueError,'LAB_PREVIOUS_GRANT_REVIEW_PENDING'):
            self.reserve(cid='c2',grant_id='g2')

    def test_round_commit_mandatory(self):
        self.round(commit=False)
        self.assertTrue(self.a.round_commit_pending())
        with self.assertRaisesRegex(ValueError,'LAB_ROUND_COMMIT_REQUIRED'): self.reserve(cid='c2')
        self.commit_round()
        self.assertFalse(self.a.round_commit_pending())
        self.reserve(cid='c2')

    def test_round_evidence_binding_and_no_acceptance_promotion(self):
        self.round(commit=False)
        for kw in ({'candidate_sha256':'0'*64},{'review_sha256':'0'*64},{'sandbox_attested':True},{'id':'another'}):
            with self.assertRaises(ValueError): self.commit_round(**kw)
        self.assertTrue(self.a.round_commit_pending())
        self.commit_round()
        with self.assertRaisesRegex(ValueError,'LAB_ROUND_CALL_PAIR_OR_REPLAY'): self.commit_round()

    def test_reviewer_cannot_change_candidate(self):
        self.reserve(); self.receipt(); self.reserve('reviewer','r1',None)
        with self.assertRaisesRegex(ValueError,'LAB_REVIEW_SOURCE_BINDING'):
            self.receipt('reviewer','r1','c',estimate=None,tokens={'input_tokens':1,'cached_input_tokens':0,'output_tokens':1},candidate_sha256='0'*64)
        self.assertTrue(self.a.unresolved())

    def test_owner_grant_digest_cannot_be_replayed_under_new_id(self):
        with self.assertRaisesRegex(ValueError,'LAB_OWNER_GRANT_REPLAY'):
            self.a.apply('LAB_GRANT', self.grant|{'id':'g2'}, self.tasks)

    def test_snapshot_is_not_mutable_authority(self):
        self.reserve(); snapshot=self.a.snapshot(); snapshot['calls'].clear()
        self.assertTrue(self.a.unresolved())

    def test_grant_scope_and_strict_schema(self):
        for bad in ({'id':'g2','task_id':'another'}, {'id':'g2','mode':'native'}, {'id':'g2','max_implementer_calls':True}, {'id':'g2','extra':True}):
            with self.assertRaises(ValueError): self.a.apply('LAB_GRANT',self.grant|bad,self.tasks)


if __name__ == '__main__': unittest.main()
