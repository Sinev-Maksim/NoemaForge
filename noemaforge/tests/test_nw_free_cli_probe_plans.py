import unittest
from dataclasses import replace
from nw_free_cli_probe_plans import build_plan, plan_sha256, PROMPT, OPENCODE_MODELS


class PlanTests(unittest.TestCase):
    def make(self, **kw):
        return build_plan(**{'provider':'opencode','model':'opencode/deepseek-v4.1-flash-free',
            'executable_sha256':'a'*64,'version':'2.0.0','effective_config_sha256':'b'*64,
            'account_evidence_sha256':'c'*64,**kw})

    def test_exact_opencode_standalone(self):
        p=self.make(); self.assertEqual(p.argv,('run','--standalone','--model',p.requested_model,'--agent','nw-probe','--format','json',PROMPT))
        self.assertIn('standalone_private_server_only',p.required_checks)
        self.assertNotIn('--auto',p.argv);self.assertNotIn('--continue',p.argv)

    def test_second_free_model_same_route(self):
        p=self.make(model='opencode/hy4-flash-free');self.assertEqual(p.account_route,self.make().account_route)
        self.assertEqual(len(OPENCODE_MODELS),2)

    def test_paid_and_auto_model_rejected(self):
        for model in ('opencode/deepseek-v4.1-flash','opencode/deepseek-v4-pro','auto','openrouter/free','opencode/hy4-flash-free --auto'):
            with self.subTest(model=model),self.assertRaisesRegex(ValueError,'FREE_CLI_OPENCODE_MODEL'):self.make(model=model)

    def test_vibe_explicit_model_and_agent(self):
        p=self.make(provider='mistral-vibe',model='account-catalogue-model-1')
        self.assertEqual(p.argv,('--agent','nw-probe','--model','account-catalogue-model-1','--prompt',PROMPT,'--max-turns','1','--output','json'))
        self.assertIn('pay_as_you_go_disabled',p.required_checks)
        self.assertIn('strict_no_tools_agent_and_effective_policy',p.required_checks)
        self.assertIn('verify_internal_model_call_bound',p.required_checks)

    def test_vibe_no_auto_or_provider_injection(self):
        for model in ('auto','DEFAULT','latest','free','other/model','--auto','foo bar',''):
            with self.subTest(model=model),self.assertRaisesRegex(ValueError,'FREE_CLI_VIBE_MODEL'):self.make(provider='mistral-vibe',model=model)

    def test_unknown_provider(self):
        with self.assertRaisesRegex(ValueError,'FREE_CLI_PROVIDER'):self.make(provider='deepseek')

    def test_missing_pins(self):
        for name in ('executable_sha256','effective_config_sha256','account_evidence_sha256'):
            for value in ('','0'*63,'A'*64,None):
                with self.subTest(name=name,value=value),self.assertRaisesRegex(ValueError,'FREE_CLI_PIN_REQUIRED'):self.make(**{name:value})

    def test_version(self):
        for v in ('latest','v2','2.0.0 --auto','2.0.0\n',None):
            with self.subTest(v=v),self.assertRaisesRegex(ValueError,'FREE_CLI_VERSION'):self.make(version=v)

    def test_offline_only(self):
        p=self.make();self.assertFalse(p.provider_admitted);self.assertFalse(p.live_authorized);self.assertEqual(p.stdin,b'')
        self.assertEqual(p.max_cloud_requests,1);self.assertEqual(p.timeout_seconds,75)
        self.assertIn('independent_model_usage_and_zero_charge_evidence',p.required_checks)

    def test_plan_digest_stable_and_bound(self):
        self.assertEqual(plan_sha256(self.make()),plan_sha256(self.make()))
        for changed in ({'version':'2.0.1'},{'model':'opencode/hy4-flash-free'},{'effective_config_sha256':'d'*64},{'account_evidence_sha256':'d'*64}):
            self.assertNotEqual(plan_sha256(self.make()),plan_sha256(self.make(**changed)))

    def test_no_drift_of_args_limits_or_live_state(self):
        p=self.make()
        for kw in ({'argv':p.argv+('--auto',)},{'stdin':b'secret'},{'live_authorized':True},{'provider_admitted':True},{'timeout_seconds':900},{'max_cloud_requests':2},{'required_checks':()}):
            with self.subTest(kw=kw),self.assertRaisesRegex(ValueError,'FREE_CLI_PLAN_DRIFT'):plan_sha256(replace(p,**kw))
