"""Map bounded CLI stdout to external-lab accounting evidence.

This is pure evidence transformation, not an authenticated transport, grant,
model dispatcher or authoritative billing service. Failed validation leaves
an existing reservation unresolved. No raw log is printed or persisted here.
"""
import hashlib
import json
from decimal import Decimal
from dataclasses import dataclass
from nw_native_cli_accounting import PINS, TOKENS, ident, sha, money, require
from nw_provider_usage_evidence import classify, MAX_LOG_BYTES, MAX_LINE_BYTES, MAX_LINES


def _pairs(items):
    obj = {}
    for key, value in items:
        require(key not in obj, 'CLI_DUPLICATE_JSON_KEY')
        obj[key] = value
    return obj


def _constant(_):
    raise ValueError('CLI_NONFINITE_JSON')


def _load(text):
    return json.loads(text, object_pairs_hook=_pairs, parse_float=Decimal, parse_constant=_constant)


def _events(raw, role):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_LOG_BYTES and b'\x00' not in raw,
            'CLI_STDOUT_SIZE_OR_FORMAT')
    try:
        text = raw.decode('utf-8-sig')
        if role == 'implementer':
            try:
                value = _load(text)
            except json.JSONDecodeError:
                value = None
            if value is not None:
                require(type(value) is dict, 'CLI_EVENT_NOT_OBJECT')
                return [value]
        lines = text.splitlines()
        require(0 < len(lines) <= MAX_LINES, 'CLI_EVENT_COUNT')
        events = []
        for line in lines:
            require(0 < len(line.encode('utf-8')) <= MAX_LINE_BYTES, 'CLI_EVENT_SIZE')
            value = _load(line)
            require(type(value) is dict, 'CLI_EVENT_NOT_OBJECT')
            events.append(value)
        return events
    except (UnicodeError, json.JSONDecodeError, RecursionError, OverflowError) as exc:
        raise ValueError('CLI_STDOUT_INVALID_JSON') from exc


@dataclass(frozen=True)
class ReceiptEvidence:
    accounting_payload: dict
    review_utf8: bytes | None
    review_sha256: str | None


def prepare_receipt(*, reservation, observed_exe_sha256, observed_stdout_sha256,
                    exit_code, timed_out, stdout, candidate_sha256=None, test_sha256=None):
    """Use only broker-owned stdout; never trust a model-supplied receipt.

    Transport identity and call-to-log provenance must be verified by the
    caller. This function checks consistency, not authenticity. A successful
    receipt is only a call-completion observation, not reviewer acceptance.
    """
    require(type(reservation) is dict and reservation.get('outcome') == 'UNKNOWN_RESERVED',
            'CLI_RESERVATION_REQUIRED')
    cid = ident(reservation.get('id')); role = reservation.get('role')
    require(role in PINS and reservation.get('exe_sha256') == PINS[role] and
            observed_exe_sha256 == PINS[role], 'CLI_EXE_IDENTITY_DRIFT')
    require(type(exit_code) is int and exit_code == 0 and timed_out is False,
            'CLI_OUTCOME_UNKNOWN_NO_RETRY')
    events = _events(stdout, role)
    log_hash = hashlib.sha256(stdout).hexdigest()
    require(sha(observed_stdout_sha256) == log_hash, 'CLI_STDOUT_HASH_DRIFT')
    payload = {'id': cid, 'role': role, 'log_sha256': log_hash, 'outcome': 'COMPLETE',
               'claude_estimated_usd': None, 'codex_tokens': None, 'actual_billed_usd': None}
    candidate_sha256 = sha(candidate_sha256); test_sha256 = sha(test_sha256)
    payload.update(candidate_sha256=candidate_sha256, baseline_test_sha256=test_sha256, review_sha256=None)
    require(not any(event.get('type') in ('error', 'turn.failed') for event in events),
            'CLI_FAILED_EVENT')
    if role == 'implementer':
        require(events[-1].get('type') == 'result', 'CLI_CLAUDE_RESULT_NOT_TERMINAL')
        result = classify(stdout, 'claude')
        require(result.get('status') == 'CLIENT_ESTIMATE_ONLY_NOT_BILLING' and
                result.get('billing_authoritative') is False, 'CLI_CLAUDE_ESTIMATE_UNKNOWN')
        estimate = result['estimated_usd_ceiling_6dp']
        require(money(estimate) <= money(reservation.get('claude_estimate_cap_usd')),
                'CLI_CLAUDE_ESTIMATE_OVER_CAP')
        payload['claude_estimated_usd'] = estimate
        return ReceiptEvidence(payload, None, None)
    require(reservation.get('claude_estimate_cap_usd') is None, 'CLI_CODEX_NOT_USD')
    require(events[-1].get('type') == 'turn.completed', 'CLI_CODEX_RESULT_NOT_TERMINAL')
    require(sum(event.get('type') == 'turn.started' for event in events) == 1,
            'CLI_CODEX_TURN_COUNT')
    result = classify(stdout, 'codex')
    require(result.get('status') == 'CODEX_TOKENS_NOT_DOLLAR_RECEIPT' and
            result.get('billing_authoritative') is False, 'CLI_CODEX_USAGE_UNKNOWN')
    tokens = result.get('token_usage')
    require(type(tokens) is dict and set(tokens) == set(TOKENS) and
            tokens['cached_input_tokens'] <= tokens['input_tokens'], 'CLI_CODEX_USAGE_INCOMPLETE')
    messages = [event['item'] for event in events[:-1]
                if event.get('type') == 'item.completed' and type(event.get('item')) is dict
                and event['item'].get('type') == 'agent_message']
    require(bool(messages) and isinstance(messages[-1].get('text'), str), 'CLI_CODEX_REVIEW_MISSING')
    review = messages[-1]['text']
    data = review.encode('utf-8', errors='strict')
    require(0 < len(data) < 100_000, 'CLI_REVIEW_SIZE')
    lines = review.splitlines()
    for key, value in (('CANDIDATE_SHA256', candidate_sha256), ('BASELINE_TEST_SHA256', test_sha256)):
        matching = [line for line in lines if line.startswith(key + ':')]
        require(matching == [key + ': ' + value], 'CLI_REVIEW_SHA_BINDING_' + key)
    payload['codex_tokens'] = tokens
    payload['review_sha256'] = hashlib.sha256(data).hexdigest()
    return ReceiptEvidence(payload, data, payload['review_sha256'])
