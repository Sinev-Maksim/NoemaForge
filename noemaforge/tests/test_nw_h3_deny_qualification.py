"""Pure lifecycle tests; no Windows operations or model calls."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw_h3_deny_qualification import make_plan, validate_plan, verify_snapshot, execute_lifecycle

SID = {'implementer':'S-1-15-2-1-2-3-4-5-6-7','reviewer':'S-1-15-2-2-2-3-4-5-6-7'}

class FakeHost:
    def __init__(self):
        self.profiles=set();self.rules={};self.events=[];self.fail_after_add=None;self.fail_retire=False;self.active_drift=False;self.corrupt=False
    def read(self,store,rules):
        rows=[deepcopy(self.rules[r['name']]) for r in rules if r['name'] in self.rules]
        if self.active_drift and store=='ActiveStore' and rows: rows[0]['package']='Any'
        return rows
    def create_profile(self,p):
        self.profiles.add(p['moniker']);self.events.append(('create_profile',p['moniker']));return p['sid']
    def retire_profile(self,p):
        if self.fail_retire:raise ValueError('FIXTURE_RETIRE_FAILED')
        self.profiles.remove(p['moniker']);self.events.append(('retire_profile',p['moniker']))
    def add(self,r):
        self.rules[r['name']]=deepcopy(r);self.events.append(('add',r['name']))
        if self.corrupt:self.rules[r['name']]['package']='Any'
        if len(self.rules)==self.fail_after_add:raise ValueError('FIXTURE_ADD_AMBIGUOUS')
    def remove(self,r):
        if self.profiles:raise AssertionError('removed before retirement')
        if self.rules[r['name']]!=r:raise AssertionError('unowned rule')
        del self.rules[r['name']];self.events.append(('remove',r['name']))

class DenyLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.plan=make_plan('a'*32,SID);self.host=FakeHost();self.journal=[]
    def run_lifecycle(self,approval=None):
        return execute_lifecycle(self.host,self.plan,approval=approval if approval is not None else 'APPLY '+self.plan['sha256'],record=self.journal.append)
    def test_exact_four_rules(self):
        validate_plan(self.plan)
        self.assertEqual(len(self.plan['rules']),4)
        self.assertEqual(len({r['name'] for r in self.plan['rules']}),4)
        for r in self.plan['rules']:
            self.assertIn(r['package'],SID.values());self.assertEqual(r['action'],'Block');self.assertEqual(r['profile'],'Any')
        self.assertFalse(self.plan['live_dispatch_authorized'])
    def test_consent_before_any_side_effect(self):
        with self.assertRaisesRegex(ValueError,'H3_EXPLICIT_APPROVAL_REQUIRED'):self.run_lifecycle('yes')
        self.assertFalse(self.host.events);self.assertFalse(self.journal)
    def test_no_scope_mutation(self):
        self.plan['rules'][0]['package']='Any'
        with self.assertRaisesRegex(ValueError,'H3_PLAN_DRIFT'):self.run_lifecycle()
        self.assertFalse(self.host.events)
    def test_happy_path_and_order(self):
        report=self.run_lifecycle();self.assertEqual(report['status'],'H3_PACKAGE_DENY_RULE_LIFECYCLE_PASS')
        self.assertFalse(self.host.profiles);self.assertFalse(self.host.rules)
        self.assertEqual(len(report['removed_rules']),4);self.assertEqual(report['retired_profiles'],2)
        self.assertEqual(set(report['store_sha256']),{'PersistentStore','ActiveStore'})
        self.assertFalse(report['effective_egress_attested']);self.assertFalse(report['network_isolation_tested'])
        self.assertEqual(report['provider_calls'],0)
        self.assertEqual(self.journal[0]['event'],'approved_plan');self.assertEqual(self.journal[-1]['event'],'report')
    def test_partial_write_rollback(self):
        self.host.fail_after_add=2;r=self.run_lifecycle()
        self.assertEqual(r['status'],'H3_PACKAGE_DENY_RULE_LIFECYCLE_BLOCKED');self.assertEqual(r['primary_error'],'FIXTURE_ADD_AMBIGUOUS')
        self.assertEqual(len(r['removed_rules']),2);self.assertFalse(self.host.rules);self.assertFalse(self.host.profiles)
    def test_active_readback_drift_fails_and_removes_only_owned(self):
        self.host.active_drift=True;r=self.run_lifecycle()
        self.assertEqual(r['status'],'H3_PACKAGE_DENY_RULE_LIFECYCLE_BLOCKED');self.assertFalse(self.host.rules)
    def test_failed_retirement_preserves_denies(self):
        self.host.fail_retire=True;r=self.run_lifecycle()
        self.assertEqual(r['status'],'H3_PACKAGE_DENY_RULE_LIFECYCLE_BLOCKED');self.assertEqual(len(self.host.rules),4)
        self.assertIn('H3_DENY_RULES_RETAINED_PROFILE_RETIRE_UNVERIFIED',r['cleanup_errors']);self.assertFalse(r['removed_rules'])
    def test_corrupted_rule_never_removed(self):
        self.host.corrupt=True;r=self.run_lifecycle()
        self.assertEqual(r['status'],'H3_PACKAGE_DENY_RULE_LIFECYCLE_BLOCKED');self.assertEqual(len(self.host.rules),4)
        self.assertFalse(r['removed_rules'])
    def test_collision_prevents_profile_creation(self):
        rule=self.plan['rules'][0];self.host.rules[rule['name']]=deepcopy(rule)
        with self.assertRaisesRegex(ValueError,'H3_RULE_SCOPE_OR_READBACK_DRIFT'):self.run_lifecycle()
        self.assertFalse(self.host.events);self.assertEqual(len(self.host.rules),1)
    def test_duplicate_rows_rejected(self):
        row=self.plan['rules'][0]
        with self.assertRaisesRegex(ValueError,'H3_DUPLICATE_RULE'):verify_snapshot([row,row],[row])

if __name__=='__main__':unittest.main()
