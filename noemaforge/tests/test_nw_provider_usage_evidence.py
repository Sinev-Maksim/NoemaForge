"""Offline fixtures only; no provider dispatch or model-written test execution."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

MODULE = Path(__file__).resolve().parents[1] / 'tools' / 'nw_provider_usage_evidence.py'
spec = importlib.util.spec_from_file_location('nw_provider_usage_evidence', MODULE)
usage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usage)


def claude(**kw):
    values = {'type':'result', 'subtype':'success', 'is_error':False,
              'num_turns':11, 'duration_api_ms':1234, 'total_cost_usd':2.1939292}
    values.update(kw)
    return json.dumps(values, separators=(',', ':')).encode()


class UsageEvidenceTests(unittest.TestCase):
    def test_rounds_up_real_seven_digit_cost(self):
        result=usage.classify(claude(), 'claude')
        self.assertEqual(result['estimated_usd_ceiling_6dp'], '2.193930')
        self.assertTrue(result['cost_rounded_up'])
        self.assertFalse(result['billing_authoritative'])
        self.assertFalse(result['usable_for_settlement'])

    def test_error_max_turns_does_not_produce_spend_receipt(self):
        result=usage.classify(claude(subtype='error_max_turns',is_error=True), 'claude')
        self.assertEqual(result['status'], 'PROVIDER_RESULT_NOT_SUCCESS')
        self.assertNotIn('estimated_usd_ceiling_6dp', result)

    def test_contradictory_success_envelope_rejected(self):
        r=usage.classify(claude(is_error=True), 'claude')
        self.assertEqual(r['status'], 'PROVIDER_RESULT_NOT_SUCCESS')

    def test_unavailable_cost_never_zero(self):
        r=usage.classify(claude(total_cost_usd=None), 'claude')
        self.assertEqual(r['status'], 'CLAUDE_COST_UNKNOWN')
        self.assertNotIn('estimated_usd_ceiling_6dp',r)

    def test_reject_exponent_ambiguity(self):
        with self.assertRaisesRegex(usage.EvidenceError, 'BAD_COST_NUMBER'):
            usage.classify(b'{"type":"result","subtype":"success","is_error":false,"num_turns":1,"duration_api_ms":1,"total_cost_usd":1e300}', 'claude')

    def test_reject_negative_cost(self):
        with self.assertRaisesRegex(usage.EvidenceError, 'BAD_COST_NUMBER'):
            usage.classify(claude(total_cost_usd=-1), 'claude')

    def test_reject_nan(self):
        with self.assertRaisesRegex(usage.EvidenceError, 'NONFINITE_JSON'):
            usage.classify(b'{"type":"result","total_cost_usd":NaN}', 'claude')

    def test_jsonl_valid_claude(self):
        r=usage.classify(b'{"type":"system"}\n'+claude()+b'\n','claude')
        self.assertEqual(r['status'], 'CLIENT_ESTIMATE_ONLY_NOT_BILLING')

    def test_multiple_claude_result_rejected(self):
        with self.assertRaisesRegex(usage.EvidenceError,'CLAUDE_RESULT_COUNT_NOT_ONE'):
            usage.classify(claude()+b'\n'+claude()+b'\n','claude')

    def test_codex_tokens_no_dollar_proof(self):
        raw=b'{"type":"turn.completed","usage":{"input_tokens":25,"output_tokens":8}}\n'
        r=usage.classify(raw,'codex')
        self.assertEqual(r['status'],'CODEX_TOKENS_NOT_DOLLAR_RECEIPT')
        self.assertEqual(r['token_usage']['input_tokens'],25)
        self.assertNotIn('estimated_usd_ceiling_6dp',r)

    def test_codex_failure_must_not_claim_complete(self):
        r=usage.classify(b'{"type":"turn.failed"}\n','codex')
        self.assertEqual(r['status'],'CODEX_COMPLETION_NOT_ATTESTED')

    def test_token_boolean_not_integer(self):
        r=usage.classify(b'{"type":"turn.completed","usage":{"input_tokens":true,"output_tokens":12}}\n','codex')
        self.assertNotIn('input_tokens',r['token_usage'])

    def test_oversized_input(self):
        with self.assertRaisesRegex(usage.EvidenceError,'EMPTY_OR_OVERSIZED_LOG'):
            usage.classify(b'x'*(usage.MAX_LOG_BYTES+1),'claude')

    def test_no_sensitive_log_echo_on_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'evidence.json'; p.write_bytes(b'{secret:VERY_PRIVATE_TOKEN}')
            proc=subprocess.run([sys.executable,str(MODULE),'--provider','claude','--log',str(p)],
                                capture_output=True,text=True)
            self.assertEqual(proc.returncode,2)
            self.assertNotIn('VERY_PRIVATE_TOKEN',proc.stdout+proc.stderr)

    def test_symlink_log_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            real=Path(d)/'real.json'; real.write_bytes(claude())
            sym=Path(d)/'sym.json'
            try: sym.symlink_to(real)
            except OSError: self.skipTest('Host does not support symlinks')
            with self.assertRaisesRegex(usage.EvidenceError,'LOG_NOT_PLAIN_FILE'):
                usage._read_plain(sym)

    def test_no_cloud_or_dispatch_calls(self):
        content=MODULE.read_text(encoding='utf-8')
        self.assertNotIn('subprocess.run(',content)
        self.assertNotIn('requests.',content)
        self.assertNotIn('httpx.',content)
        self.assertNotIn('os.system(',content)


if __name__ == '__main__':
    unittest.main()
