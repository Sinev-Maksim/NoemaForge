"""Pure H3 persistent WFP filter manifest, not an installer or an attestation.

Only block filters for two freshly provisioned package SIDs are proposed.
No global firewall changes, allow override, WFP calls, DNS or proxy connection.
An independent installer must derive and verify the actual owned package SIDs,
validate all filter conditions against the host, and get explicit owner approval.
"""
from copy import deepcopy
import hashlib
import ipaddress
import re
import uuid
from nw_host_policy_preview import policy_preview
from nw_native_cli_accounting import require
from nw_native_cli_grant import canonical


def build_wfp_plan(*, plan_id, role_sids, proxy_ip=None, proxy_port=None):
    require(isinstance(plan_id, str) and re.fullmatch(r'[0-9a-f]{32}', plan_id) is not None, 'WFP_PLAN_ID')
    base = policy_preview(role_sids, proxy_ip=proxy_ip, proxy_port=proxy_port)
    endpoint = base['proxy_endpoint']
    # First implementation only proposes a single IPv4 proxy tuple. Block
    # IPv6 completely; no assumption about byte-array NOT_EQUAL semantics.
    require(endpoint is None or ipaddress.ip_address(endpoint['ip']).version == 4, 'WFP_IPV4_PROXY_REQUIRED')
    namespace = uuid.UUID(hex=plan_id)
    key = lambda name: str(uuid.uuid5(namespace, name))
    filters = []
    for role, sid in sorted(role_sids.items()):
        def block(layer, suffix, *conditions):
            filters.append({'key':key(role+':'+layer+':'+suffix), 'role':role,
                            'layer':'FWPM_LAYER_'+layer, 'action':'FWP_ACTION_BLOCK',
                            'flags':['FWPM_FILTER_FLAG_PERSISTENT'],
                            'conditions':[{'field':'FWPM_CONDITION_ALE_PACKAGE_ID', 'match':'FWP_MATCH_EQUAL', 'type':'FWP_SID', 'value':sid}, *conditions]})
        def cond(field, match, kind, value):
            return {'field':'FWPM_CONDITION_'+field,'match':'FWP_MATCH_'+match,'type':kind,'value':value}
        if endpoint is None:
            block('ALE_AUTH_CONNECT_V4','all')
        else:
            block('ALE_AUTH_CONNECT_V4','other-protocol',cond('IP_PROTOCOL','NOT_EQUAL','FWP_UINT8',6))
            block('ALE_AUTH_CONNECT_V4','other-address',cond('IP_REMOTE_ADDRESS','NOT_EQUAL','FWP_UINT32',int(ipaddress.IPv4Address(endpoint['ip']))))
            block('ALE_AUTH_CONNECT_V4','other-port',cond('IP_PROTOCOL','EQUAL','FWP_UINT8',6),cond('IP_REMOTE_PORT','NOT_EQUAL','FWP_UINT16',endpoint['port']))
        block('ALE_AUTH_CONNECT_V6','all')
        block('ALE_AUTH_LISTEN_V4','all')
        block('ALE_AUTH_LISTEN_V6','all')
    out = {'schema':'noemaforge.nw-wfp-plan/v1','plan_id':plan_id,'role_sids':deepcopy(role_sids),
           'mode':base['mode'],'proxy_endpoint':endpoint,'provider_key':key('provider'),
           'sublayer_key':key('sublayer'),'filters':filters,
           'provider_flags':['FWPM_PROVIDER_FLAG_PERSISTENT'],
           'sublayer_flags':['FWPM_SUBLAYER_FLAG_PERSISTENT'],
           'install_transaction_required':True,'exact_active_readback_required':True,
           'rollback':{'filter_keys':[f['key'] for f in reversed(filters)],'sublayer_key':key('sublayer'),'provider_key':key('provider'),
                       'require_owned_fingerprint':True,'require_retired_role_profiles_and_no_processes':True,
                       'retain_on_uncertainty':True},
           'apply_authorized':False,'effective_os_policy_attested':False,'provider_hostname_attested':False,
           'live_dispatch_authorized':False,'release':'BLOCKED'}
    out['manifest_sha256'] = hashlib.sha256(canonical(out)).hexdigest()
    return out


def validate_wfp_plan(plan):
    require(type(plan) is dict, 'WFP_PLAN_SCHEMA')
    endpoint = plan.get('proxy_endpoint')
    require(endpoint is None or type(endpoint) is dict and set(endpoint)=={'ip','port','protocol'}, 'WFP_ENDPOINT_SCHEMA')
    expected = build_wfp_plan(plan_id=plan.get('plan_id'),role_sids=plan.get('role_sids'),
                              proxy_ip=endpoint['ip'] if endpoint else None,proxy_port=endpoint['port'] if endpoint else None)
    require(plan==expected, 'WFP_PLAN_DRIFT')
    return expected['manifest_sha256']
