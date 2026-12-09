"""Offline tests of the fixed documented protocol; no actual CLI execution."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import nw_antigravity_probe as agy

CID = 'c3b66b04-872b-4fbe-a3a4-058a026ef20a'
USAGE = dict(input_tokens=10, output_tokens=5, thinking_tokens=2, cache_read_tokens=0, total_tokens=15)


def events():
    return [{'event': 'init', 'conversation_id': CID, 'init': {'permission_mode': 'request-review'}},
            {'event': 'step_update', 'step_update': {'conversation_id': CID, 'step_type': 'agent_response'}},
            {'event': 'result', 'result': {'conversation_id': CID, 'status': 'SUCCESS',
                                         'response': agy.EXPECTED_RESPONSE + '\n', 'num_turns': 1, 'usage': USAGE.copy()}}]


def transcript(items):
    return b''.join(json.dumps(item, separators=(',', ':')).encode() + b'\n' for item in items)


class PlanTests(unittest.TestCase):
    def test_exact_pinned_model_one_prompt_no_auto_permissions(self):
        plan = agy.build_probe_plan(executable_sha256='a'*64, executable_version='1.5.22')
        self.assertEqual(plan.args, ('--input-format', 'stream-json', '--output-format', 'stream-json', '--model', 'gemini-4-hydrogen-medium', '--print-timeout', '60s'))
        self.assertEqual(json.loads(plan.stdin), {'event': 'user', 'message': {'content': agy.PROMPT}})
        self.assertEqual(plan.stdin.count(b'\n'), 1)
        self.assertEqual(plan.timeout_seconds, 75)
        self.assertFalse(plan.live_authorized)

    def test_invalid_pin(self):
        for p in (None, '', 'A'*64, 'x'*64, 'a'*63):
            with self.subTest(p=p), self.assertRaises(ValueError):
                agy.build_probe_plan(executable_sha256=p, executable_version='1.5.22')

    def test_invalid_version(self):
        for v in (None, 'latest', '1.2', '1.2.3 --allow-all', '1.2.3\n'):
            with self.subTest(v=v), self.assertRaises(ValueError):
                agy.build_probe_plan(executable_sha256='a'*64, executable_version=v)


class ClassifierTests(unittest.TestCase):
    def check(self, data=None, **kw):
        return agy.classify_probe(**{'stdout': transcript(events()) if data is None else data,
                                     'exit_code': 0, 'stderr_empty': True, 'job_drained': True, **kw})

    def test_correct_transcript_does_not_admit_or_attest_billing(self):
        report = self.check()
        self.assertEqual(report['status'], agy.STATUS)
        self.assertEqual(report['usage'], USAGE)
        for key in ('actual_model_attested', 'free_account_attested', 'actual_billing_attested', 'provider_admitted', 'live_authorized'):
            self.assertIs(report[key], False)
        self.assertNotIn(CID, json.dumps(report))

    def test_bad_exit_or_stderr_or_job(self):
        for kw in ({'exit_code': 1}, {'exit_code': False}, {'stderr_empty': False}, {'job_drained': False}):
            with self.subTest(kw=kw), self.assertRaisesRegex(ValueError, 'AGY_TERMINATION_UNVERIFIED'): self.check(**kw)

    def test_truncated_oversized_or_nonbytes(self):
        for data in (b'', b'x'*(agy.MAX_STDOUT+1), transcript(events())[:-1], 'not bytes'):
            with self.subTest(length=len(data)), self.assertRaises(ValueError): self.check(data)

    def test_bad_json_duplicate_nonfinite(self):
        for data in (b'{"event":"init","event":"result"}\n{}\n', b'{"a":NaN}\n{}\n', b'{"a":1e9999}\n{}\n', b'\xff\n{}\n'):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, 'AGY_TRANSCRIPT_JSON_REJECTED'): self.check(data)

    def test_permission_mode_not_review_rejected(self):
        e = events(); e[0]['init']['permission_mode'] = 'auto'
        with self.assertRaisesRegex(ValueError, 'AGY_PERMISSION_MODE_UNVERIFIED'): self.check(transcript(e))

    def test_unexpected_tool_or_event(self):
        for step in ('tool_call', 'run_command', 'write_to_file'):
            e = events(); e[1]['step_update']['step_type'] = step
            with self.subTest(step=step), self.assertRaisesRegex(ValueError, 'AGY_UNEXPECTED_STEP'): self.check(transcript(e))
        e = events(); e[1]['event'] = 'tool_call'
        with self.assertRaisesRegex(ValueError, 'AGY_UNEXPECTED_EVENT'): self.check(transcript(e))

    def test_multiple_results_and_extra_event_rejected(self):
        e = events()
        for items in (e + [e[-1]], e + [e[1]], e[1:], e[:-1]):
            with self.subTest(count=len(items)), self.assertRaises(ValueError): self.check(transcript(items))

    def test_error_or_wrong_response_or_multiple_turns(self):
        for bad in ({'status': 'ERROR'}, {'status': 'WAITING'}, {'response': 'other'}, {'num_turns': 2}, {'num_turns': True}, {'error': 'failure'}):
            e = events(); e[-1]['result'].update(bad)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'AGY_PROBE_RESPONSE_REJECTED'): self.check(transcript(e))

    def test_conversation_mismatch(self):
        e = events(); e[1]['step_update']['conversation_id'] = 'other'
        with self.assertRaisesRegex(ValueError, 'AGY_UNEXPECTED_STEP'): self.check(transcript(e))
        e = events(); e[-1]['result']['conversation_id'] = 'other'
        with self.assertRaisesRegex(ValueError, 'AGY_PROBE_RESPONSE_REJECTED'): self.check(transcript(e))

    def test_usage_missing_malformed_or_inconsistent(self):
        for usage in ({}, {**USAGE, 'total_tokens': 13}, {**USAGE, 'output_tokens': 0}, {**USAGE, 'input_tokens': True}, {**USAGE, 'thinking_tokens': -1}, {**USAGE, 'total_tokens': 2**100}):
            e = events(); e[-1]['result']['usage'] = usage
            with self.subTest(usage=usage), self.assertRaisesRegex(ValueError, 'AGY_USAGE_UNVERIFIED'): self.check(transcript(e))

    def test_line_and_event_bounds(self):
        with self.assertRaises(ValueError): self.check(b'x'*(agy.MAX_LINE+1)+b'\n{}\n')
        e = events()
        with self.assertRaisesRegex(ValueError, 'AGY_TRANSCRIPT_EVENT_LIMIT'): self.check(transcript([e[0]]+[e[1]]*agy.MAX_EVENTS+[e[-1]]))


if __name__ == '__main__':
    unittest.main()
