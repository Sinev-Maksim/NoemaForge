"""Synthetic signed grants and temporary claims, no owner grant issuance."""
import hashlib
import hmac
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw_native_cli_accounting import MODE, PINS
from nw_native_cli_grant import canonical, verify_owner_grant, claim_launch
from nw_native_cli_launch import VERSIONS


class GrantTests(unittest.TestCase):
    def setUp(self):
        self.key=b'synthetic-test-key-not-a-real-secret!'
        self.p=dict(id='g1',task_id='ipc',mode=MODE,approved_ledger_head='a'*64,owner_host_epoch='b'*64,
                    scope_sha256='c'*64,egress_policy_sha256='d'*64,acl_policy_sha256='e'*64,
                    models={'implementer':'sonnet','reviewer':'gpt-6.2-astra'},exe_sha256=PINS.copy(),versions=VERSIONS.copy(),
                    max_implementer_calls=1,max_reviewer_calls=1,max_claude_estimated_usd='3',max_turns=15,
                    not_before=100,expires=200,actual_billing_unknown=True,accepted_native_subscription_mode=True)
        self.args=dict(trusted_key=self.key,expected_task_id='ipc',expected_head='a'*64,expected_host_epoch='b'*64,
                       expected_scope_sha256='c'*64,now=150)
    def sign(self,p):return {'payload':p,'hmac_sha256':hmac.new(self.key,canonical(p),hashlib.sha256).hexdigest()}
    def test_exact_signed_grant(self):
        e=self.sign(self.p); result=verify_owner_grant(e,**self.args)
        self.assertEqual(result['owner_grant_sha256'],hashlib.sha256(canonical(e)).hexdigest())
        self.assertEqual(result['max_reviewer_calls'],1);self.assertEqual(result['max_claude_estimated_usd'],'3')
    def test_tampering(self):
        e=self.sign(self.p); e['payload']=self.p|{'max_implementer_calls':2}
        with self.assertRaisesRegex(ValueError,'LAB_OWNER_SIGNATURE_INVALID'):verify_owner_grant(e,**self.args)
    def test_wrong_trust_anchor(self):
        with self.assertRaisesRegex(ValueError,'LAB_OWNER_SIGNATURE_INVALID'):verify_owner_grant(self.sign(self.p),**(self.args|{'trusted_key':b'x'*32}))
    def test_scope_and_expiry(self):
        for kw in ({'expected_head':'0'*64},{'expected_task_id':'other'},{'expected_host_epoch':'0'*64},{'expected_scope_sha256':'0'*64},{'now':200},{'now':99}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):verify_owner_grant(self.sign(self.p),**(self.args|kw))
    def test_accounting_and_limits(self):
        for kw in ({'actual_billing_unknown':False},{'accepted_native_subscription_mode':False},{'max_reviewer_calls':0},
                   {'max_implementer_calls':2},{'max_turns':0},{'max_claude_estimated_usd':'0'}, {'expires':100000},
                   {'exe_sha256':{'implementer':'0'*64,'reviewer':PINS['reviewer']}}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):verify_owner_grant(self.sign(self.p|kw),**self.args)
    def test_permanent_claim_no_replay(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve(); args=dict(call_id='call1',launch_sha256='a'*64,owner_grant_sha256='b'*64,host_epoch='c'*64)
            p=claim_launch(root,**args); before=p.read_bytes()
            with self.assertRaisesRegex(ValueError,'LAB_LAUNCH_ALREADY_CLAIMED'):claim_launch(root,**args)
            self.assertEqual(p.read_bytes(),before)
    def test_claim_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve(); (root/'target').mkdir(); (root/'link').symlink_to(root/'target',target_is_directory=True)
            with self.assertRaises(ValueError):claim_launch(root/'link',call_id='c1',launch_sha256='a'*64,owner_grant_sha256='b'*64,host_epoch='c'*64)

if __name__=='__main__':unittest.main()
