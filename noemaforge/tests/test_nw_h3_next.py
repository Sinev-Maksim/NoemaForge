"""Pure H3/H4 contract tests; no actual Win32 or provider calls."""
from copy import deepcopy
from pathlib import Path, PureWindowsPath
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw_native_cli_launch import RoleProfile, build_isolated_environment
from nw_wfp_plan import build_wfp_plan, validate_wfp_plan
from nw_windows_native_auth_preflight import TURN_CAP_COMMANDS, classify_turn_cap_case, turn_cap_verdict

SID={'implementer':'S-1-15-2-1-2-3-4-5-6-7','reviewer':'S-1-15-2-2-2-3-4-5-6-7'}


class H3NextTests(unittest.TestCase):
    def plan(self, **kw):
        return build_wfp_plan(plan_id='a'*32,role_sids=SID,**kw)

    def test_deny_all_persistent_exact_scope(self):
        p=self.plan()
        self.assertEqual(len(p['filters']),8)
        self.assertEqual(len({f['key'] for f in p['filters']}),8)
        for f in p['filters']:
            self.assertEqual(f['action'],'FWP_ACTION_BLOCK')
            self.assertEqual(f['flags'],['FWPM_FILTER_FLAG_PERSISTENT'])
            self.assertEqual(f['conditions'][0]['value'],SID[f['role']])
            self.assertEqual(len(f['conditions']),1)
        self.assertEqual(validate_wfp_plan(p),p['manifest_sha256'])
        self.assertFalse(p['apply_authorized']); self.assertFalse(p['effective_os_policy_attested'])

    def test_tuple_plan_has_no_allow_override(self):
        p=self.plan(proxy_ip='1.1.1.1',proxy_port=443) # fixture only, never contacted
        self.assertEqual(len(p['filters']),12)
        for role in SID:
            fs=[f for f in p['filters'] if f['role']==role and f['layer']=='FWPM_LAYER_ALE_AUTH_CONNECT_V4']
            self.assertEqual(len(fs),3)
            self.assertEqual({f['conditions'][-1]['field'] for f in fs},{'FWPM_CONDITION_IP_REMOTE_ADDRESS','FWPM_CONDITION_IP_REMOTE_PORT','FWPM_CONDITION_IP_PROTOCOL'})
            self.assertTrue(all(f['action']=='FWP_ACTION_BLOCK' for f in p['filters']))
        self.assertFalse(p['provider_hostname_attested'])

    def test_mutated_manifest_or_wildcard_rollback_rejected(self):
        p=self.plan()
        for key in ('apply_authorized','effective_os_policy_attested','live_dispatch_authorized'):
            with self.assertRaisesRegex(ValueError,'WFP_PLAN_DRIFT'):
                validate_wfp_plan(p|{key:True})
        bad=deepcopy(p);bad['filters'][0]['conditions'].clear()
        with self.assertRaisesRegex(ValueError,'WFP_PLAN_DRIFT'):validate_wfp_plan(bad)
        bad=deepcopy(p);bad['rollback']['filter_keys']=['*']
        with self.assertRaisesRegex(ValueError,'WFP_PLAN_DRIFT'):validate_wfp_plan(bad)

    def test_no_private_or_ipv6_proxy(self):
        for ip in ('127.0.0.1','10.0.0.1','2606:4700:4700::1111'):
            with self.assertRaises(ValueError):self.plan(proxy_ip=ip,proxy_port=443)

    def test_fresh_home_contract(self):
        for role in SID:
            p=RoleProfile(role,'fixture',SID[role],str(PureWindowsPath(r'C:\NW\auth') / role))
            env=build_isolated_environment(role,p,system_dir=r'C:\Windows\System32',scratch_dir=r'C:\NW\scratch')
            for k in ('HOME','USERPROFILE','LOCALAPPDATA','APPDATA'):
                self.assertIn(PureWindowsPath(p.config_dir),PureWindowsPath(env[k]).parents)
            self.assertEqual(env['CLAUDE_CONFIG_DIR' if role=='implementer' else 'CODEX_HOME'],p.config_dir)
            self.assertNotIn('HTTP_PROXY',env);self.assertNotIn('OPENAI_API_KEY',env)
            with self.assertRaisesRegex(ValueError,'LAB_ISOLATED_ENV_PATH_OVERLAP'):
                build_isolated_environment(role,p,system_dir=r'C:\Windows\System32',scratch_dir=p.config_dir)

    def test_help_parser_control(self):
        self.assertTrue(all(v[-1]=='--help' for v in TURN_CAP_COMMANDS.values()))
        yes=classify_turn_cap_case(b'Usage: claude [options]','turn-cap-help',0)
        no=classify_turn_cap_case(b"error: unknown option '--noemaforge-nw-invalid-option-6e9c2a'",'unknown-control',1)
        self.assertEqual(turn_cap_verdict({'turn-cap-help':yes,'unknown-control':no}),'CLAUDE_TURN_CAP_FLAG_PARSE_OBSERVED')
        self.assertEqual(turn_cap_verdict({'turn-cap-help':yes,'unknown-control':yes}),'CLAUDE_TURN_CAP_HELP_INCONCLUSIVE')
        reject=classify_turn_cap_case(b"error: unknown option '--max-turns'",'turn-cap-help',1)
        self.assertEqual(turn_cap_verdict({'turn-cap-help':reject,'unknown-control':no}),'CLAUDE_TURN_CAP_FLAG_REJECTED')

if __name__=='__main__':unittest.main()
