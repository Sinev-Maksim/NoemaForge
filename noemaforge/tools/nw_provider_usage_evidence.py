#!/usr/bin/env python3
"""Read-only, bounded provider usage classification for Night Watch external lab.

IMPORTANT: Client-reported cost is NOT independent billing authority. This
module does not authorize or dispatch models, run tests, settle a grant, or
assert NF-native acceptance. Malformed/unknown cost stays blocked.
"""
from __future__ import annotations

import argparse
from decimal import Decimal, InvalidOperation, ROUND_CEILING
import hashlib
import json
from pathlib import Path
import re
import sys

API = 'noemaforge.nw-provider-usage-evidence/v1'
MAX_LOG_BYTES = 2_000_000
MAX_LINE_BYTES = 1_000_000
MAX_LINES = 4_000
MAX_COST_USD = Decimal('99999')
MICRO_USD = Decimal('0.000001')


class EvidenceError(ValueError):
    pass


def require(ok: bool, code: str) -> None:
    if not ok:
        raise EvidenceError(code)


def _decimal(s: str) -> Decimal:
    # Reject NaN/Infinity and prevent arbitrary exponent / digit expansion.
    require(isinstance(s, str) and re.fullmatch(r'\d{1,8}(?:\.\d{1,14})?', s) is not None,
            'BAD_COST_NUMBER')
    try:
        d = Decimal(s)
    except InvalidOperation as e:
        raise EvidenceError('BAD_COST_NUMBER') from e
    require(d.is_finite() and d <= MAX_COST_USD, 'COST_OUT_OF_RANGE')
    return d


def _read_plain(path: Path) -> bytes:
    require(not path.is_symlink() and path.is_file(), 'LOG_NOT_PLAIN_FILE')
    require(path.stat().st_size <= MAX_LOG_BYTES, 'LOG_TOO_LARGE')
    with path.open('rb') as f:
        raw = f.read(MAX_LOG_BYTES + 1)
    require(len(raw) <= MAX_LOG_BYTES, 'LOG_TOO_LARGE')
    return raw


def _decode_events(raw: bytes) -> list[dict]:
    require(raw and len(raw) <= MAX_LOG_BYTES, 'EMPTY_OR_OVERSIZED_LOG')
    require(b'\x00' not in raw, 'LOG_CONTAINS_NUL')
    try:
        content = raw.decode('utf-8-sig')
    except UnicodeError as e:
        raise EvidenceError('LOG_NOT_UTF8') from e
    try:
        # For Claude's single, formatted JSON envelope.
        obj = json.loads(content, parse_float=Decimal, parse_constant=lambda _: (_ for _ in ()).throw(EvidenceError('NONFINITE_JSON')))
        require(isinstance(obj, dict), 'LOG_NOT_OBJECT')
        return [obj]
    except (json.JSONDecodeError, RecursionError):
        pass
    # JSONL provider stdout. Do not repair/reflow malformed private logs.
    parts = content.splitlines()
    require(0 < len(parts) <= MAX_LINES, 'JSONL_LINE_COUNT')
    objects = []
    for line in parts:
        require(0 < len(line.encode('utf-8')) <= MAX_LINE_BYTES, 'JSONL_BAD_LINE_SIZE')
        try:
            value = json.loads(line, parse_float=Decimal,
                               parse_constant=lambda _: (_ for _ in ()).throw(EvidenceError('NONFINITE_JSON')))
        except (json.JSONDecodeError, RecursionError) as e:
            raise EvidenceError('INVALID_JSONL') from e
        require(isinstance(value, dict), 'JSONL_NOT_OBJECT')
        objects.append(value)
    return objects


def _safe_token_counts(value: object) -> dict:
    if not isinstance(value, dict):
        return {}
    result = {}
    for key in ('input_tokens', 'cached_input_tokens', 'output_tokens'):
        n = value.get(key)
        if type(n) is int and 0 <= n <= 10**12:
            result[key] = n
    return result


def classify(raw: bytes, provider: str) -> dict:
    """Return ONLY sanitized proof hints. No plaintext provider fields escape."""
    require(provider in ('claude', 'codex'), 'UNSUPPORTED_PROVIDER')
    objects = _decode_events(raw)
    result = {'apiVersion': API, 'provider': provider,
              'log_sha256': hashlib.sha256(raw).hexdigest(),
              'billing_authoritative': False, 'model_execution_authorized': False,
              'generated_tests_executed': False, 'release': 'BLOCKED'}
    if provider == 'claude':
        endings = [o for o in objects if o.get('type') == 'result']
        require(len(endings) == 1, 'CLAUDE_RESULT_COUNT_NOT_ONE')
        last = endings[0]
        if last.get('subtype') != 'success' or last.get('is_error') is not False:
            result.update(status='PROVIDER_RESULT_NOT_SUCCESS', usable_for_settlement=False)
            return result
        turns = last.get('num_turns')
        api_ms = last.get('duration_api_ms')
        require(type(turns) is int and 0 < turns <= 10000 and
                type(api_ms) is int and 0 < api_ms <= 86_400_000,
                'CLAUDE_EXECUTION_NOT_EVIDENCED')
        cost = last.get('total_cost_usd')
        if type(cost) is int:
            raw_cost = str(cost)
        elif isinstance(cost, Decimal):
            raw_cost = str(cost)
        else:
            result.update(status='CLAUDE_COST_UNKNOWN', usable_for_settlement=False)
            return result
        usd = _decimal(raw_cost)
        upper = usd.quantize(MICRO_USD, rounding=ROUND_CEILING)
        result.update(status='CLIENT_ESTIMATE_ONLY_NOT_BILLING',
                      estimated_usd_ceiling_6dp=format(upper, '.6f'),
                      cost_rounded_up=(upper != usd),
                      num_turns=turns, duration_api_ms=api_ms,
                      usable_for_settlement=False)
        return result
    # Codex JSONL turn-completed may include token usage, but NOT a dollar
    # amount/cap proof; never synthesize USD from token counts or a price table.
    completed = [o for o in objects if o.get('type') == 'turn.completed']
    failed = [o for o in objects if o.get('type') == 'turn.failed']
    require(len(completed) <= 1, 'CODEX_DUPLICATE_TURN_COMPLETED')
    if failed or not completed:
        result.update(status='CODEX_COMPLETION_NOT_ATTESTED', usable_for_settlement=False)
        return result
    result.update(status='CODEX_TOKENS_NOT_DOLLAR_RECEIPT',
                  token_usage=_safe_token_counts(completed[0].get('usage')),
                  usable_for_settlement=False)
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description='Night Watch read-only provider usage evidence')
    p.add_argument('--provider', choices=['claude', 'codex'], required=True)
    p.add_argument('--log', required=True, type=Path)
    a = p.parse_args(argv)
    try:
        result = classify(_read_plain(a.log), a.provider)
        print(json.dumps(result, sort_keys=True, separators=(',', ':')))
        return 0 if result['status'] == 'CLIENT_ESTIMATE_ONLY_NOT_BILLING' else 2
    except (EvidenceError, OSError, ValueError, UnicodeError) as e:
        # Emit a fixed code only; log paths, content, tokens and errors stay private.
        code = str(e) if isinstance(e, EvidenceError) else 'INVALID_PRIVATE_LOG'
        print('FAIL_CLOSED=' + code, file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
