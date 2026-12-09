"""Offline Antigravity free-account probe plan and bounded transcript classifier.

This module cannot start a process, log in, send a request, reserve a call,
issue a grant, or attest free billing. Its output is a candidate for later
owner-approved qualification in the isolated native host. The exact model,
account route, executable, settings and quota still need runtime evidence.
"""
from dataclasses import dataclass
import json
import math
import re

PROVIDER_ID = 'google-antigravity'
MODEL = 'gemini-4-hydrogen-medium'
PROMPT = 'Return exactly NF-AGY-PROBE-OK as plain text. Do not use any tools.'
EXPECTED_RESPONSE = 'NF-AGY-PROBE-OK'
MAX_STDOUT = 262144
MAX_LINE = 65536
MAX_EVENTS = 128
STATUS = 'RESPONSE_OBSERVED_NO_PROVIDER_ADMISSION'


@dataclass(frozen=True)
class ProbePlan:
    provider_id: str
    requested_model: str
    executable_sha256: str
    executable_version: str
    args: tuple
    stdin: bytes
    timeout_seconds: int
    live_authorized: bool = False


def _require(ok, code):
    if not ok:
        raise ValueError(code)


def build_probe_plan(*, executable_sha256, executable_version):
    """Fixed synthetic prompt over stdin, never an arbitrary task or argv."""
    _require(type(executable_sha256) is str and re.fullmatch(r'[0-9a-f]{64}', executable_sha256), 'AGY_PIN_REQUIRED')
    _require(type(executable_version) is str and re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]{1,48})?', executable_version), 'AGY_VERSION_REQUIRED')
    frame = json.dumps({'event': 'user', 'message': {'content': PROMPT}},
                       ensure_ascii=True, separators=(',', ':')).encode('ascii') + b'\n'
    # The trusted host must independently verify the executable before launch.
    # The CLI timeout is advisory; an external job watchdog remains mandatory.
    return ProbePlan(PROVIDER_ID, MODEL, executable_sha256, executable_version,
                     ('--input-format', 'stream-json', '--output-format', 'stream-json',
                      '--model', MODEL, '--print-timeout', '60s'), frame, 75)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result, 'AGY_DUPLICATE_JSON_KEY')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('AGY_NONFINITE_JSON')


def _finite_float(value):
    number = float(value)
    _require(math.isfinite(number), 'AGY_NONFINITE_JSON')
    return number


def _conversation(value):
    _require(type(value) is str and re.fullmatch(r'[0-9A-Fa-f]{8}(?:-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}', value), 'AGY_CONVERSATION_ID')
    return value


def classify_probe(*, stdout, exit_code, stderr_empty, job_drained):
    """Classify one fixed synthetic transcript, not billing or OS attestation.

    Deliberately rejects unrecognized events/steps, ambiguous results and
    non-empty stderr. A tool request that is soft-denied may exit 0; neither
    exit code alone nor a textual answer establishes a successful probe.
    """
    _require(type(exit_code) is int and exit_code == 0 and stderr_empty is True and job_drained is True, 'AGY_TERMINATION_UNVERIFIED')
    _require(type(stdout) is bytes and 0 < len(stdout) <= MAX_STDOUT and stdout.endswith(b'\n'), 'AGY_TRANSCRIPT_SIZE_OR_TRUNCATION')
    lines = stdout.splitlines()
    _require(2 <= len(lines) <= MAX_EVENTS and all(0 < len(line) <= MAX_LINE for line in lines), 'AGY_TRANSCRIPT_EVENT_LIMIT')
    try:
        events = [json.loads(line.decode('utf-8'), object_pairs_hook=_unique_object,
                             parse_constant=_invalid_constant, parse_float=_finite_float) for line in lines]
    except (UnicodeError, RecursionError, ValueError):
        raise ValueError('AGY_TRANSCRIPT_JSON_REJECTED') from None
    _require(all(type(e) is dict for e in events), 'AGY_EVENT_SCHEMA')
    init, final = events[0], events[-1]
    _require(init.get('event') == 'init' and type(init.get('init')) is dict, 'AGY_INIT_REQUIRED')
    _require(init['init'].get('permission_mode') == 'request-review', 'AGY_PERMISSION_MODE_UNVERIFIED')
    cid = _conversation(init.get('conversation_id'))
    for e in events[1:-1]:
        step = e.get('step_update')
        _require(e.get('event') == 'step_update' and type(step) is dict, 'AGY_UNEXPECTED_EVENT')
        _require(step.get('conversation_id') == cid and step.get('step_type') in ('user_input', 'agent_response', 'checkpoint'), 'AGY_UNEXPECTED_STEP')
    result = final.get('result')
    _require(final.get('event') == 'result' and type(result) is dict, 'AGY_RESULT_REQUIRED')
    _require(result.get('conversation_id') == cid and result.get('status') == 'SUCCESS' and
             type(result.get('num_turns')) is int and result['num_turns'] == 1 and
             type(result.get('response')) is str and result['response'].strip() == EXPECTED_RESPONSE and
             not result.get('error'), 'AGY_PROBE_RESPONSE_REJECTED')
    usage = result.get('usage')
    fields = ('input_tokens', 'output_tokens', 'thinking_tokens', 'cache_read_tokens', 'total_tokens')
    _require(type(usage) is dict and set(usage) == set(fields) and
             all(type(usage[k]) is int and 0 <= usage[k] <= 2**53-1 for k in fields) and
             usage['total_tokens'] == usage['input_tokens'] + usage['output_tokens'] and
             usage['output_tokens'] > 0, 'AGY_USAGE_UNVERIFIED')
    return {'status': STATUS, 'requested_model': MODEL, 'usage': dict(usage),
            'actual_model_attested': False, 'free_account_attested': False,
            'actual_billing_attested': False, 'provider_admitted': False,
            'live_authorized': False}
