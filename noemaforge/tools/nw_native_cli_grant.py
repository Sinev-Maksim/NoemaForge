"""Authenticated owner grant verification and permanent launch claims.

No signing UI, key installation, live grant issuance or dispatch. The secret
must be provisioned by a trusted owner-side service inaccessible to providers.
A signature is not OS sandbox/egress attestation; both are independently needed.
"""
import hashlib
import hmac
import json
from pathlib import Path
import os
import re
import time
from nw_native_cli_accounting import MODE, PINS, ident, sha, money, require
from nw_native_cli_launch import VERSIONS
from nw_native_cli_round_driver import _plain

MAX_GRANT_LIFETIME = 24 * 3600
FIELDS = frozenset('id task_id mode approved_ledger_head owner_host_epoch scope_sha256 egress_policy_sha256 acl_policy_sha256 models exe_sha256 versions max_implementer_calls max_reviewer_calls max_claude_estimated_usd max_turns not_before expires actual_billing_unknown accepted_native_subscription_mode'.split())


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def verify_owner_grant(envelope, *, trusted_key, expected_task_id, expected_head, expected_host_epoch,
                       expected_scope_sha256, now=None):
    """Verify a locally signed, exact-scope grant; do not record or use it here."""
    require(type(trusted_key) is bytes and len(trusted_key) >= 32, 'LAB_OWNER_TRUST_ANCHOR_REQUIRED')
    require(type(envelope) is dict and set(envelope) == {'payload', 'hmac_sha256'}, 'LAB_SIGNED_GRANT_SCHEMA')
    p = envelope['payload']; tag = sha(envelope['hmac_sha256'])
    require(type(p) is dict and set(p) == FIELDS, 'LAB_GRANT_PAYLOAD_SCHEMA')
    raw = canonical(p); require(len(raw) <= 8192, 'LAB_GRANT_SIZE')
    require(hmac.compare_digest(tag, hmac.new(trusted_key, raw, hashlib.sha256).hexdigest()), 'LAB_OWNER_SIGNATURE_INVALID')
    ident(p['id']); ident(p['task_id'])
    require(p['task_id'] == expected_task_id and p['mode'] == MODE and
            sha(p['approved_ledger_head']) == sha(expected_head) and
            sha(p['owner_host_epoch']) == sha(expected_host_epoch) and
            sha(p['scope_sha256']) == sha(expected_scope_sha256), 'LAB_OWNER_GRANT_SCOPE_DRIFT')
    sha(p['egress_policy_sha256']); sha(p['acl_policy_sha256'])
    require(p['exe_sha256'] == PINS and p['versions'] == VERSIONS, 'LAB_OWNER_GRANT_PROVIDER_DRIFT')
    require(type(p['models']) is dict and set(p['models']) == set(PINS) and
            all(isinstance(v, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}', v) for v in p['models'].values()), 'LAB_OWNER_MODELS_REQUIRED')
    require(p['actual_billing_unknown'] is True and p['accepted_native_subscription_mode'] is True, 'LAB_OWNER_ACCOUNTING_ACK_REQUIRED')
    for k in ('max_implementer_calls', 'max_reviewer_calls'):
        require(type(p[k]) is int and 1 <= p[k] <= 100000, 'LAB_OWNER_CALL_LIMIT')
    require(p['max_reviewer_calls'] >= p['max_implementer_calls'], 'LAB_OWNER_REVIEW_CAPACITY_REQUIRED')
    require(money(p['max_claude_estimated_usd']) > 0 and type(p['max_turns']) is int and 1 <= p['max_turns'] <= 100, 'LAB_OWNER_ESTIMATE_OR_TURN_LIMIT')
    current = int(time.time()) if now is None else now
    require(type(current) is int and type(p['not_before']) is int and type(p['expires']) is int and
            0 < p['expires'] - p['not_before'] <= MAX_GRANT_LIFETIME and p['not_before'] <= current < p['expires'], 'LAB_OWNER_GRANT_EXPIRED_OR_INVALID')
    return {'id': p['id'], 'task_id': p['task_id'], 'mode': MODE,
            'owner_grant_sha256': hashlib.sha256(canonical(envelope)).hexdigest(),
            'max_implementer_calls': p['max_implementer_calls'], 'max_reviewer_calls': p['max_reviewer_calls'],
            'max_claude_estimated_usd': p['max_claude_estimated_usd']}


def verify_recorded_grant(supervisor, envelope, *, trusted_key, expected_host_epoch, expected_scope_sha256,
                          reservation, plan, now=None):
    """Revalidate signature and actual recorded grant/reservation, under host lease."""
    rows = supervisor.ledger.read(); state = supervisor.state()
    lab = state['lab_accounting']; gid = reservation['grant_id']; cid = reservation['id']
    require(cid in lab['calls'] and lab['calls'][cid] == reservation and reservation['outcome'] == 'UNKNOWN_RESERVED', 'LAB_SIGNED_GRANT_RESERVATION_DRIFT')
    matches = [r for r in rows if r['kind'] == 'LAB_GRANT' and r['payload']['id'] == gid]
    require(len(matches) == 1, 'LAB_SIGNED_GRANT_EVENT_REQUIRED')
    row = matches[0]; recorded = row['payload']; task = lab['grants'][gid]['task_id']
    payload = verify_owner_grant(envelope, trusted_key=trusted_key, expected_task_id=task,
                expected_head=row['prev'], expected_host_epoch=expected_host_epoch,
                expected_scope_sha256=expected_scope_sha256, now=now)
    require(payload == recorded and all(lab['grants'][gid][k] == v for k, v in payload.items()), 'LAB_SIGNED_GRANT_LEDGER_MISMATCH')
    signed = envelope['payload']; role = reservation['role']
    require(plan.role == role and plan.call_id == cid and plan.model == signed['models'][role] and
            plan.exe_sha256 == signed['exe_sha256'][role] and plan.version == signed['versions'][role], 'LAB_SIGNED_GRANT_LAUNCH_MISMATCH')
    if role == 'implementer':
        require('--max-turns' in plan.argv and int(plan.argv[plan.argv.index('--max-turns')+1]) <= signed['max_turns'] and
                '--max-budget-usd' in plan.argv and plan.argv[plan.argv.index('--max-budget-usd')+1] == reservation['claude_estimate_cap_usd'], 'LAB_SIGNED_GRANT_CLAUDE_LIMIT_DRIFT')
    return payload


def claim_launch(root, *, call_id, launch_sha256, owner_grant_sha256, host_epoch):
    """Permanent one-use claim in a separately OS-verified broker-only directory.

    Call only after a genuine reserved call and verified host/owner authority.
    The caller must attest ACLs and exclusive host lease; lexical/regular-file
    checks alone are not authorization. Never remove an ambiguous claim.
    """
    ident(call_id); sha(launch_sha256); sha(owner_grant_sha256); sha(host_epoch)
    require(re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,79}', call_id) is not None and
            re.fullmatch(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])', call_id) is None, 'LAB_CLAIM_ID_UNSAFE')
    root = Path(root); _plain(root, directory=True)
    p = root / (call_id + '.claim.json')
    # The canonical name is stable on case-insensitive Windows volumes.
    require(not os.path.lexists(p), 'LAB_LAUNCH_ALREADY_CLAIMED')
    record = {'call_id': call_id, 'launch_sha256': launch_sha256,
              'owner_grant_sha256': owner_grant_sha256, 'host_epoch': host_epoch}
    try:
        with p.open('xb') as f:
            f.write(canonical(record) + b'\n'); f.flush(); os.fsync(f.fileno())
    except FileExistsError as exc:
        raise ValueError('LAB_LAUNCH_ALREADY_CLAIMED') from exc
    expected = canonical(record) + b'\n'
    require(_plain(p).st_size == len(expected) and p.read_bytes() == expected, 'LAB_LAUNCH_CLAIM_WRITE_UNVERIFIED')
    return p
