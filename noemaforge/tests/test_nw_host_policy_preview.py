"""Pure policy proposal and unsigned grant tests, not real firewall or grants."""
from copy import deepcopy
import hashlib
import hmac
import ipaddress
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw_host_policy_preview import policy_preview,tuple_decision,unsigned_grant_preview
from nw_native_cli_grant import canonical,verify_owner_grant

SIDS={'implementer':'S-1-15-2-1-2-3-4-5-6-7','reviewer':'S-1-15-2-2-2-3-4-5-6-7'}

class PreviewTests(unittest.TestCase):
    def test_default_deny(self):
        p=policy_preview(SIDS);self.assertEqual(p['mode'],'DENY_ALL');self.assertFalse(p['apply_authorized'])
        for ip in ('1.1.1.1','::1','2606:4700:4700::1111'):
            self.assertEqual(tuple_decision(p,role='implementer',remote_ip=ip,remote_port=443,protocol='tcp'),'PROPOSED_DENY')
    def test_exact_tuple_complement(self):
        # Public IP is a TEST CONSTANT; no connection or proposed real endpoint.
        for ip in ('1.1.1.1','2606:4700:4700::1111'):
            p=policy_preview(SIDS,proxy_ip=ip,proxy_port=8443);a=ipaddress.ip_address(ip)
            self.assertFalse(any(a in ipaddress.ip_network(n) for n in p['blocked_remote_cidrs'][str(a.version)]))
            self.assertEqual(sum(ipaddress.ip_network(n).num_addresses for n in p['blocked_remote_cidrs'][str(a.version)]),2**a.max_prefixlen-1)
            self.assertEqual(tuple_decision(p,role='reviewer',remote_ip=ip,remote_port=8443,protocol='tcp'),'PROPOSED_PROXY_TUPLE_MATCH')
            for port,proto in ((443,'tcp'),(8443,'udp'),(8443,'icmp')):
                self.assertEqual(tuple_decision(p,role='reviewer',remote_ip=ip,remote_port=port,protocol=proto),'PROPOSED_DENY')
            self.assertFalse(p['effective_os_policy_attested']);self.assertFalse(p['provider_hostname_attested'])
    def test_reject_unsafe_endpoint_or_role(self):
        for ip in ('127.0.0.1','::1','10.0.0.1','fe80::1%12','example.com','224.0.0.1'):
            with self.assertRaises(ValueError):policy_preview(SIDS,proxy_ip=ip,proxy_port=443)
        with self.assertRaises(ValueError):policy_preview({'implementer':SIDS['implementer'],'reviewer':SIDS['implementer']})
    def fixture(self):
        scope=dict(task_id='ipc',git_head_sha1='a'*40,candidate_sha256='b'*64,baseline_test_sha256='c'*64,role_sid=SIDS,auth_sha256={'implementer':'d'*64,'reviewer':'e'*64},acl_sha256='f'*64,egress_sha256='0'*64,toolproxy_epoch_sha256='1'*64)
        state={'head_hash':'2'*64,'tasks':{'ipc':{'status':'PAUSED_RESOURCE','ipc_bindings':[{}],'ipc_handoffs':[{'git_head_sha1':'a'*40,'test_sha256':'c'*64}],'immutable_tests':True,'rounds':[],'base_sha256':'b'*64}},'grants':{},'calls':{},'lab_accounting':{'grants':{},'unresolved':False,'round_commit_pending':False}}
        return dict(state=state,grant_id='g1',scope=scope,host_epoch='3'*64,models={'implementer':'synthetic-claude','reviewer':'synthetic-codex'},implementer_calls=1,reviewer_calls=1,estimate_cap_usd='3',max_turns=15,not_before=100,expires=200)
    def test_preview_compatible_with_existing_verifier(self):
        kw=self.fixture();original=deepcopy(kw);r=unsigned_grant_preview(**kw)
        self.assertEqual(kw,original);self.assertFalse(r['dispatch_authorized']);self.assertNotIn('hmac_sha256',r)
        # Synthetic key solely for unit test of compatibility. No grant issued.
        key=b'x'*32;p=r['payload'];env={'payload':p,'hmac_sha256':hmac.new(key,canonical(p),hashlib.sha256).hexdigest()}
        parsed=verify_owner_grant(env,trusted_key=key,expected_task_id='ipc',expected_head='2'*64,expected_host_epoch='3'*64,expected_scope_sha256=p['scope_sha256'],now=150)
        self.assertEqual(parsed['max_implementer_calls'],1)
    def test_preview_rejects_source_or_test_drift(self):
        for name,value in (('candidate_sha256','0'*64),('baseline_test_sha256','0'*64),('git_head_sha1','0'*40)):
            kw=self.fixture();kw['scope'][name]=value
            with self.assertRaisesRegex(ValueError,'HOST_GRANT_BASELINE_DRIFT'):unsigned_grant_preview(**kw)
    def test_preview_rejects_pending_and_ineligible(self):
        kw=self.fixture();kw['state']['lab_accounting']['unresolved']=True
        with self.assertRaisesRegex(ValueError,'HOST_GRANT_PRIOR_CALL'):unsigned_grant_preview(**kw)
        kw=self.fixture();kw['state']['tasks']['ipc']['status']='STOPPED_RECURSION'
        with self.assertRaisesRegex(ValueError,'HOST_GRANT_TASK_NOT_READY'):unsigned_grant_preview(**kw)
    def test_explicit_limits_required(self):
        for change in ({'implementer_calls':2},{'max_turns':0},{'estimate_cap_usd':'0'},{'expires':100000}):
            with self.assertRaises(ValueError):unsigned_grant_preview(**(self.fixture()|change))

if __name__=='__main__':unittest.main()
