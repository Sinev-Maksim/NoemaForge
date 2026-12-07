"""Non-applying H3/H6 planning helpers. No firewall writes or grant issuance.

A deny complement avoids assuming a broad Windows Firewall block can be
safely overridden by a later allow. This is a tuple policy specification,
not installed WFP filters, proxy identity proof, or live authorization.
"""
from copy import deepcopy
import hashlib
import ipaddress
import json
import re
from nw_native_cli_accounting import require, sha, ident, money, PINS, MODE
from nw_native_cli_grant import FIELDS, MAX_GRANT_LIFETIME, canonical
from nw_native_cli_launch import VERSIONS
from nw_windows_host_evidence import scope_fingerprint


def policy_preview(role_sids, *, proxy_ip=None, proxy_port=None):
    require(type(role_sids) is dict and set(role_sids)==set(PINS) and
            all(isinstance(s,str) and re.fullmatch(r'S-1-15-2(?:-\d{1,10}){7}',s) for s in role_sids.values()) and
            len(set(role_sids.values()))==2,'HOST_POLICY_ROLE_SCOPE')
    require((proxy_ip is None)==(proxy_port is None),'HOST_POLICY_ENDPOINT_PAIR')
    endpoint=None;denied={}
    for family in (4,6):
        network=ipaddress.ip_network('0.0.0.0/0' if family==4 else '::/0')
        denied[str(family)]=[str(network)]
    if proxy_ip is not None:
        require(isinstance(proxy_ip,str) and '%' not in proxy_ip,'HOST_POLICY_IP_LITERAL')
        addr=ipaddress.ip_address(proxy_ip)
        require(addr.is_global and not addr.is_multicast and not addr.is_unspecified and
                not getattr(addr,'ipv4_mapped',None),'HOST_POLICY_PUBLIC_ENDPOINT_REQUIRED')
        require(type(proxy_port) is int and 1<=proxy_port<=65535,'HOST_POLICY_PORT')
        endpoint={'ip':str(addr),'port':proxy_port,'protocol':'tcp'}
        full=ipaddress.ip_network('0.0.0.0/0' if addr.version==4 else '::/0')
        denied[str(addr.version)]=[str(n) for n in full.address_exclude(ipaddress.ip_network(addr))]
    plan={'schema':'noemaforge.nw-egress-preview/v1','role_sids':deepcopy(role_sids),
          'mode':'DENY_ALL' if endpoint is None else 'PROXY_TUPLE_ONLY_PROPOSED',
          'proxy_endpoint':endpoint,'blocked_remote_cidrs':denied,
          'block_non_tcp':True,'block_tcp_other_ports':True,
          'persistent_deny_required':True,'apply_authorized':False,
          'provider_hostname_attested':False,'effective_os_policy_attested':False,
          'rollback':'Remove only exact owned filters after verified job drain; never change global profiles.'}
    plan['plan_sha256']=hashlib.sha256(canonical(plan)).hexdigest()
    return plan


def tuple_decision(plan, *, role, remote_ip, remote_port, protocol):
    """Reference model of proposed tuple semantics, never an OS decision."""
    require(role in plan['role_sids'],'HOST_POLICY_ROLE_SCOPE')
    addr=ipaddress.ip_address(remote_ip)
    require(type(remote_port) is int and 0<=remote_port<=65535,'HOST_POLICY_PORT')
    ep=plan['proxy_endpoint']
    return ('PROPOSED_PROXY_TUPLE_MATCH' if ep is not None and protocol=='tcp' and
            str(addr)==ep['ip'] and remote_port==ep['port'] else 'PROPOSED_DENY')


def unsigned_grant_preview(*, state, grant_id, scope, host_epoch, models,
                           implementer_calls, reviewer_calls, estimate_cap_usd,
                           max_turns, not_before, expires):
    """Produce reviewable unsigned payload for the existing HMAC grant verifier.

    Scope candidate_sha256 is the source at grant creation (stable baseline),
    NOT a mutable in-round candidate. Later exact lineage is the ledger's job.
    Caller must independently authenticate the OS facts and actual workspace.
    No signing key, signing operation, ledger append, or grant authorization.
    """
    ident(grant_id);sha(host_epoch)
    require(type(state) is dict and type(scope) is dict,'HOST_GRANT_PREVIEW_SCHEMA')
    require(set(scope)=={'task_id','git_head_sha1','candidate_sha256','baseline_test_sha256',
                         'role_sid','auth_sha256','acl_sha256','egress_sha256','toolproxy_epoch_sha256'},'HOST_GRANT_SCOPE_SCHEMA')
    task_id=ident(scope['task_id']);head=sha(state['head_hash']);task=state['tasks'][task_id]
    require(task['status'] in ('PENDING','PAUSED_RESOURCE','RUNNING','PROGRESS_EVIDENCED') and
            len(task['ipc_bindings'])==len(task['ipc_handoffs'])==1 and task['immutable_tests'] is True,'HOST_GRANT_TASK_NOT_READY')
    lab=state['lab_accounting']
    require(not state['grants'] and not state['calls'] and not lab['unresolved'] and
            not lab['round_commit_pending'] and grant_id not in lab['grants'] and
            all(g['pending_implementer_call_id'] is None and g['pending_reviewer_call_id'] is None for g in lab['grants'].values()),
            'HOST_GRANT_PRIOR_CALL_OR_ROUND_PENDING')
    current=task['rounds'][-1]['candidate_sha256'] if task['rounds'] else task['base_sha256']
    require(scope['candidate_sha256']==current and
            scope['git_head_sha1']==task['ipc_handoffs'][0]['git_head_sha1'] and
            scope['baseline_test_sha256']==task['ipc_handoffs'][0]['test_sha256'],'HOST_GRANT_BASELINE_DRIFT')
    require(type(models) is dict and set(models)==set(PINS) and all(isinstance(m,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}',m) for m in models.values()),'HOST_GRANT_EXPLICIT_MODELS')
    require(type(implementer_calls) is int and type(reviewer_calls) is int and
            1<=implementer_calls<=reviewer_calls<=100000,'HOST_GRANT_CALL_LIMIT')
    require(money(estimate_cap_usd)>0 and type(max_turns) is int and 1<=max_turns<=100,'HOST_GRANT_ESTIMATE_OR_TURNS')
    require(type(not_before) is int and type(expires) is int and 0<expires-not_before<=MAX_GRANT_LIFETIME,'HOST_GRANT_TIME_WINDOW')
    payload={'id':grant_id,'task_id':task_id,'mode':MODE,'approved_ledger_head':head,
             'owner_host_epoch':host_epoch,'scope_sha256':scope_fingerprint(**scope),
             'egress_policy_sha256':scope['egress_sha256'],'acl_policy_sha256':scope['acl_sha256'],
             'models':deepcopy(models),'exe_sha256':dict(PINS),'versions':dict(VERSIONS),
             'max_implementer_calls':implementer_calls,'max_reviewer_calls':reviewer_calls,
             'max_claude_estimated_usd':estimate_cap_usd,'max_turns':max_turns,
             'not_before':not_before,'expires':expires,'actual_billing_unknown':True,
             'accepted_native_subscription_mode':True}
    require(set(payload)==FIELDS,'HOST_GRANT_SCHEMA_DRIFT')
    return {'status':'UNSIGNED_PROPOSAL_NOT_AUTHORIZED','payload':payload,
            'draft_sha256':hashlib.sha256(canonical(payload)).hexdigest(),
            'signing_required':True,'os_attestation_required':True,'dispatch_authorized':False,
            'ledger_modified':False,'release':'BLOCKED'}
