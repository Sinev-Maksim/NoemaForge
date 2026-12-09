"""Offline plans for candidate free-account CLI probes (not launch authority).

No subprocess, credentials, networking, billing or provider admission. The
caller must supply independently verified executable and effective-settings
pins; these values alone are not evidence. Current grant v1 is unchanged.
"""
from dataclasses import dataclass
import hashlib
import json
import re

OPENCODE_MODELS = frozenset({'opencode/deepseek-v4.1-flash-free', 'opencode/hy4-flash-free'})
PROVIDERS = frozenset({'opencode', 'mistral-vibe'})
STATUS = 'PLAN_ONLY_NO_PROVIDER_ADMISSION'
PROMPT = 'Return exactly NF-FREE-CLI-PROBE-OK as plain text. Do not use any tools.'
MAX_OUTPUT = 262144


def require(ok, code):
    if not ok:
        raise ValueError(code)


def digest(value):
    require(type(value) is str and re.fullmatch('[0-9a-f]{64}', value), 'FREE_CLI_PIN_REQUIRED')
    return value


@dataclass(frozen=True)
class Plan:
    provider: str
    requested_model: str
    account_route: str
    executable_sha256: str
    version: str
    effective_config_sha256: str
    account_evidence_sha256: str
    argv: tuple
    stdin: bytes
    required_checks: tuple
    timeout_seconds: int = 75
    stdout_limit: int = MAX_OUTPUT
    stderr_limit: int = 65536
    max_cloud_requests: int = 1
    live_authorized: bool = False
    provider_admitted: bool = False
    status: str = STATUS


def build_plan(*, provider, model, executable_sha256, version,
               effective_config_sha256, account_evidence_sha256):
    require(type(provider) is str and provider in PROVIDERS, 'FREE_CLI_PROVIDER')
    for value in (executable_sha256, effective_config_sha256, account_evidence_sha256):
        digest(value)
    require(type(version) is str and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]{1,48})?', version), 'FREE_CLI_VERSION')
    common = ('owner_approval_for_exact_probe', 'durable_one_use_reservation',
              'verified_free_account_no_overage', 'no_paid_fallback',
              'exact_model_and_provider_endpoint', 'verified_executable_and_dependency_pins',
              'isolated_effective_config_no_tools_plugins_mcp_subagents',
              'isolated_credentials_and_egress', 'one_external_job_watchdog',
              'independent_model_usage_and_zero_charge_evidence')
    if provider == 'opencode':
        require(type(model) is str and model in OPENCODE_MODELS, 'FREE_CLI_OPENCODE_MODEL')
        # The documented default is a shared user daemon; standalone is mandatory.
        argv=('run','--standalone','--model',model,'--agent','nw-probe','--format','json',PROMPT)
        route='OPENCODE_OFFICIAL_FREE_MODEL'
        checks=common+('standalone_private_server_only','no_attach_or_shared_daemon','no_auto_approval','verify_internal_model_call_bound')
    else:
        # Only an exact alias from independently checked Vibe-account catalogue
        # evidence is acceptable. The alias syntax is not proof of entitlement.
        require(type(model) is str and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,95}',model)
                and model.lower() not in ('auto','default','latest','free'), 'FREE_CLI_VIBE_MODEL')
        argv=('--agent','nw-probe','--model',model,'--prompt',PROMPT,'--max-turns','1','--output','json')
        route='MISTRAL_VIBE_FREE_ACCOUNT'
        checks=common+('vibe_specific_account_auth_not_studio_payg','pay_as_you_go_disabled',
                       'strict_no_tools_agent_and_effective_policy','verify_internal_model_call_bound')
    return Plan(provider,model,route,executable_sha256,version,effective_config_sha256,
                account_evidence_sha256,argv,b'',checks)


def plan_sha256(plan):
    require(type(plan) is Plan and plan == build_plan(provider=plan.provider,model=plan.requested_model,
        executable_sha256=plan.executable_sha256,version=plan.version,effective_config_sha256=plan.effective_config_sha256,
        account_evidence_sha256=plan.account_evidence_sha256), 'FREE_CLI_PLAN_DRIFT')
    # Never accept arbitrary argv, caller-adjusted limits or live flags.
    raw=json.dumps({**vars(plan),'stdin':plan.stdin.hex()},sort_keys=True,separators=(',',':'),allow_nan=False).encode('ascii')
    return hashlib.sha256(raw).hexdigest()
