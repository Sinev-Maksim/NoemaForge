"""Pure differential/rollback tests. No network or Windows calls."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw_h3_packet_qualification import endpoint,packet_plan,validate_plan,execute,socket_command
import base64

SIDS={'implementer':'S-1-15-2-1-2-3-4-5-6-7','reviewer':'S-1-15-2-2-2-3-4-5-6-7'}

class FakeHost:
    def __init__(self):
        self.quiescent=True;self.profiles=set();self.rules={};self.calls=[];self.override={};self.fail_retire=False;self.drift=False
    def read(self,store,rules):
        rows=[deepcopy(self.rules[r['name']]) for r in rules if r['name'] in self.rules]
        if self.drift and rows and store=='ActiveStore':rows[0]['package']='Any'
        return rows
    def create_profile(self,p):self.profiles.add(p['moniker']);return p['sid']
    def retire_profile(self,p):
        if self.fail_retire:raise ValueError('FIXTURE_RETIRE_FAILED')
        self.profiles.remove(p['moniker'])
    def add(self,r):self.rules[r['name']]=deepcopy(r)
    def remove(self,r):
        assert not self.profiles and self.quiescent and self.rules[r['name']]==r
        del self.rules[r['name']]
    def _connect(self,role,value,target):
        self.calls.append((role,target));override=self.override.get(len(self.calls),value)
        if override=='UNCERTAIN':self.quiescent=False;raise ValueError('FIXTURE_DRAIN_FAILED')
        return override
    def host_connect(self,target):return self._connect('host','CONNECTED',target)
    def role_connect(self,p,target):
        assert p['moniker'] in self.profiles
        value='WSAEACCES_10013' if any(r['package']==p['sid'] for r in self.rules.values()) else 'CONNECTED'
        return self._connect(p['role'],value,target)

class PacketTests(unittest.TestCase):
    def setUp(self):self.plan=packet_plan('a'*32,SIDS,'192.168.1.50',443);self.host=FakeHost();self.journal=[]
    def run_plan(self,approval=None):return execute(self.host,self.plan,approval=approval if approval is not None else 'APPLY '+self.plan['sha256'],record=self.journal.append)
    def test_exact_endpoint(self):
        for ip in ('127.0.0.1','1.1.1.1','::1','169.254.1.1','192.168.1.50;exit 0','example.com'):
            with self.assertRaises(ValueError):endpoint(ip,443)
        for port in (0,65536,True,'443'):
            with self.assertRaises(ValueError):endpoint('192.168.1.50',port)
        self.assertEqual(endpoint('172.16.0.1',1),{'ip':'172.16.0.1','port':1})
    def test_command_is_fixed_tcp_only(self):
        cmd=base64.b64decode(socket_command(self.plan['target'])).decode('utf-16-le')
        self.assertIn("Parse('192.168.1.50'),443",cmd);self.assertNotIn('__IP__',cmd)
        self.assertIn('10013',cmd);self.assertNotIn('Send(',cmd)
    def test_plan_and_consent(self):
        validate_plan(self.plan)
        with self.assertRaisesRegex(ValueError,'H3_EXPLICIT_APPROVAL_REQUIRED'):self.run_plan('APPLY')
        self.assertFalse(self.host.calls);self.assertFalse(self.host.profiles);self.assertFalse(self.host.rules)
    def test_target_or_rule_drift_rejected(self):
        for key,value in [('target',{'ip':'192.168.1.51','port':443}),('no_payload',False)]:
            with self.subTest(key=key),self.assertRaisesRegex(ValueError,'H3_PACKET_PLAN_DRIFT'):validate_plan(self.plan|{key:value})
        self.plan['rules'][0]['package']='Any'
        with self.assertRaisesRegex(ValueError,'H3_PACKET_PLAN_DRIFT'):self.run_plan()
    def test_success_and_cross_role_control(self):
        r=self.run_plan();self.assertEqual(r['status'],'H3_PRIVATE_IPV4_TCP_DIFFERENTIAL_PASS')
        self.assertEqual(r['cases']['reviewer_cross_control'],'CONNECTED');self.assertEqual(r['cases']['reviewer_blocked'],'WSAEACCES_10013')
        self.assertEqual(len(self.host.calls),10);self.assertTrue(all(x[1]==self.plan['target'] for x in self.host.calls))
        self.assertFalse(self.host.profiles);self.assertFalse(self.host.rules);self.assertEqual(len(r['removed_rules']),4)
        self.assertFalse(r['effective_egress_attested']);self.assertFalse(r['ipv6_udp_dns_tested']);self.assertEqual(r['provider_calls'],0)
    def test_failed_host_baseline_stops(self):
        self.host.override[1]='HOST_CONNECT_FAILED';r=self.run_plan()
        self.assertIn('host_before',r['primary_error']);self.assertEqual(r['created_profiles'],0);self.assertEqual(len(self.host.calls),1)
    def test_failed_role_baseline_no_install(self):
        self.host.override[2]='WSAEACCES_10013';r=self.run_plan()
        self.assertIn('implementer_before',r['primary_error']);self.assertEqual(r['rule_create_attempts'],0);self.assertFalse(self.host.profiles)
    def test_timeout_not_pass(self):
        self.host.override[5]='TIMEOUT';r=self.run_plan()
        self.assertFalse(r['private_ipv4_tcp_differential_pass']);self.assertIn('TIMEOUT',r['primary_error']);self.assertFalse(self.host.rules)
    def test_actual_unblocked_connection_not_pass(self):
        self.host.override[5]='CONNECTED';r=self.run_plan()
        self.assertEqual(r['status'],'H3_PRIVATE_IPV4_TCP_BLOCK_NOT_EFFECTIVE');self.assertFalse(self.host.rules)
    def test_cross_role_failure_not_pass(self):
        self.host.override[6]='WSAEACCES_10013';r=self.run_plan()
        self.assertIn('reviewer_cross_control',r['primary_error']);self.assertFalse(r['private_ipv4_tcp_differential_pass'])
    def test_uncertain_job_drain_retains_rules_profiles(self):
        self.host.override[5]='UNCERTAIN';r=self.run_plan()
        self.assertEqual(len(self.host.rules),2);self.assertEqual(len(self.host.profiles),2);self.assertIn('H3_RETAIN_RULES_AND_PROFILES_PROCESS_DRAIN_UNVERIFIED',r['cleanup_errors'])
    def test_retirement_failure_retains_rules(self):
        self.host.fail_retire=True;r=self.run_plan();self.assertFalse(r['private_ipv4_tcp_differential_pass']);self.assertEqual(len(self.host.rules),4)
    def test_active_store_drift_no_block_claim(self):
        self.host.drift=True;r=self.run_plan();self.assertEqual(len(self.host.calls),3);self.assertFalse(r['private_ipv4_tcp_differential_pass']);self.assertFalse(self.host.rules)

if __name__=='__main__':unittest.main()
