"""Pure replay of native CLI external-lab accounting, not an authorization service.

The caller must authenticate an owner grant and host permit independently.
USD fields in this mode are *client estimates* for Claude only. Codex usage
is counted in attempts and observed tokens. Actual charges are always unknown.
No process invocation, model call, filesystem write or automatic retry here.
"""
from decimal import Decimal
from copy import deepcopy
import re

KINDS = frozenset({'LAB_GRANT', 'LAB_RESERVE', 'LAB_RECEIPT'})
MODE = 'NATIVE_CLI_EXTERNAL_LAB'
ROLES = ('implementer', 'reviewer')
PINS = {
    'implementer': '345996b4bdbae21d817f750fae2f34cbf8d81224a5444c78136091d121beb298',
    'reviewer': 'dd13bdb162a184fa04039488b234a8258ef9b76f84e926c505d5742b19249a6a',
}
TOKENS = ('input_tokens', 'cached_input_tokens', 'output_tokens')


def require(ok, code):
    if not ok:
        raise ValueError(code)


def ident(value):
    require(isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', value), 'LAB_BAD_ID')
    return value


def sha(value):
    require(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value), 'LAB_BAD_SHA256')
    return value


def money(value):
    require(isinstance(value, str) and re.fullmatch(r'\d{1,8}(?:\.\d{1,6})?', value), 'LAB_BAD_ESTIMATE')
    return Decimal(value)


def schema(p, fields):
    require(type(p) is dict and set(p) == set(fields.split()), 'LAB_EVENT_SCHEMA')


class LabAccounting:
    def __init__(self):
        self.grants = {}
        self.calls = {}
        self.log_hashes = set()

    def unresolved(self):
        return any(c['outcome'] != 'COMPLETE' for c in self.calls.values())

    def apply(self, kind, p, tasks):
        """Replay a verified ledger event. A grant digest is not a signature check."""
        require(kind in KINDS, 'LAB_BAD_EVENT')
        if kind == 'LAB_GRANT':
            schema(p, 'id task_id mode owner_grant_sha256 max_implementer_calls max_reviewer_calls max_claude_estimated_usd')
            gid = ident(p['id']); task = ident(p['task_id'])
            require(p['mode'] == MODE and task in tasks and gid not in self.grants, 'LAB_GRANT_SCOPE')
            sha(p['owner_grant_sha256'])
            require(not any(g['owner_grant_sha256'] == p['owner_grant_sha256'] for g in self.grants.values()), 'LAB_OWNER_GRANT_REPLAY')
            for k in ('max_implementer_calls', 'max_reviewer_calls'):
                require(type(p[k]) is int and 1 <= p[k] <= 100000, 'LAB_BAD_CALL_LIMIT')
            require(money(p['max_claude_estimated_usd']) > 0, 'LAB_ESTIMATE_CAP_REQUIRED')
            self.grants[gid] = {**p, 'attempts': dict.fromkeys(ROLES, 0), 'claude_estimated_usd_used': '0', 'codex_observed_tokens': dict.fromkeys(TOKENS, 0)}
            return
        if kind == 'LAB_RESERVE':
            schema(p, 'id grant_id role exe_sha256 claude_estimate_cap_usd')
            cid = ident(p['id']); gid = ident(p['grant_id']); role = p['role']
            require(role in ROLES and gid in self.grants and cid not in self.calls, 'LAB_RESERVE_SCOPE_OR_REPLAY')
            require(not self.unresolved(), 'LAB_UNKNOWN_PRIOR_CALL_NO_RETRY')
            require(not any(other != gid and grant['attempts']['implementer'] != grant['attempts']['reviewer']
                            for other, grant in self.grants.items()), 'LAB_PREVIOUS_GRANT_REVIEW_PENDING')
            require(p['exe_sha256'] == PINS[role], 'LAB_EXE_IDENTITY_DRIFT')
            g = self.grants[gid]
            require(g['attempts'][role] < g['max_' + role + '_calls'], 'LAB_CALL_CAP')
            if role == 'implementer':
                cap = money(p['claude_estimate_cap_usd'])
                require(cap > 0 and money(g['claude_estimated_usd_used']) + cap <= money(g['max_claude_estimated_usd']), 'LAB_CLAUDE_ESTIMATE_CAP')
                # Preserve a reviewer slot before spending an implementer call.
                require(g['attempts']['implementer'] == g['attempts']['reviewer'] and g['attempts']['reviewer'] < g['max_reviewer_calls'], 'LAB_REVIEWER_SLOT_REQUIRED')
            else:
                require(p['claude_estimate_cap_usd'] is None, 'LAB_CODEX_NOT_USD')
                require(g['attempts']['implementer'] == g['attempts']['reviewer'] + 1, 'LAB_REVIEWER_WITHOUT_IMPLEMENTER')
            g['attempts'][role] += 1
            self.calls[cid] = {**p, 'outcome': 'UNKNOWN_RESERVED', 'actual_billed_usd': None}
            return
        schema(p, 'id role log_sha256 outcome claude_estimated_usd codex_tokens actual_billed_usd')
        cid = ident(p['id']); log_hash = sha(p['log_sha256'])
        require(cid in self.calls and log_hash not in self.log_hashes, 'LAB_RECEIPT_REPLAY_OR_UNKNOWN_CALL')
        call = self.calls[cid]; g = self.grants[call['grant_id']]; role = call['role']
        require(call['outcome'] == 'UNKNOWN_RESERVED' and p['role'] == role, 'LAB_RECEIPT_ROLE_OR_REPLAY')
        require(p['actual_billed_usd'] is None, 'LAB_ACTUAL_BILLING_UNKNOWN')
        require(p['outcome'] in ('COMPLETE', 'UNKNOWN'), 'LAB_BAD_OUTCOME')
        if p['outcome'] == 'UNKNOWN':
            require(p['claude_estimated_usd'] is None and p['codex_tokens'] is None, 'LAB_UNKNOWN_USAGE_NOT_SETTLED')
        elif role == 'implementer':
            amount = money(p['claude_estimated_usd'])
            require(p['codex_tokens'] is None and amount <= money(call['claude_estimate_cap_usd']), 'LAB_CLAUDE_ESTIMATE_OVERSHOOT')
            g['claude_estimated_usd_used'] = str(money(g['claude_estimated_usd_used']) + amount)
        else:
            tokens = p['codex_tokens']
            require(p['claude_estimated_usd'] is None and type(tokens) is dict and set(tokens) == set(TOKENS), 'LAB_CODEX_USAGE_SCHEMA')
            require(all(type(v) is int and 0 <= v <= 10**12 for v in tokens.values()), 'LAB_CODEX_USAGE_RANGE')
            require(tokens['cached_input_tokens'] <= tokens['input_tokens'], 'LAB_CODEX_CACHED_INPUT_RANGE')
            for k in TOKENS:
                g['codex_observed_tokens'][k] += tokens[k]
        call.update(deepcopy(p))
        self.log_hashes.add(log_hash)

    def snapshot(self):
        return {'mode': MODE, 'grants': deepcopy(self.grants), 'calls': deepcopy(self.calls),
                'unresolved': self.unresolved(), 'billing_authoritative': False,
                'actual_billed_usd': None, 'dispatch_authorized': False}
