"""Private-safe classifier tests: no providers, external network or NF runtime."""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import windows_native_claude_result as m


class ClaudeResultTests(unittest.TestCase):
    def _render(self, data: dict, prefix: str = "") -> dict:
        return m.classify(prefix + json.dumps(data))

    def test_api_rate_limit_error_hidden_under_success_subtype(self):
        item = self._render({
            "type": "result", "subtype": "success", "is_error": True,
            "result": "API Error: Rate limit reached",
            "duration_api_ms": 0, "total_cost_usd": 0, "num_turns": 1,
        })
        self.assertEqual(item["error_class"], "API_RATE_LIMIT")
        self.assertTrue(item["contradictory_success_envelope"])
        self.assertFalse(item["verified_success"])
        self.assertFalse(item["provider_call_proven"])
        self.assertEqual(item["total_cost_usd_estimated"], 0)

    def test_private_provider_error_text_never_exposed(self):
        private = "PRIVATE_AUTH_TOKEN_AND_PROMPT_ABC123"
        item = self._render({
            "type": "result", "subtype": "success", "is_error": True,
            "errors": [], "result": "Not logged in - Please run /login " + private,
        }, prefix="claude.exe: NativeCommandError\n")
        self.assertEqual(item["error_class"], "AUTHENTICATION_ERROR")
        self.assertFalse(item["verified_success"])
        self.assertNotIn(private, json.dumps(item))
        self.assertFalse(item["raw_output_exposed"])

    def test_credit_limit(self):
        item = self._render({
            "type": "result", "subtype": "success", "is_error": True,
            "result": "Credit balance is too low",
        })
        self.assertEqual(item["error_class"], "BILLING_OR_CREDIT_ERROR")
        self.assertFalse(item["verified_success"])

    def test_real_success_proves_only_result_not_code(self):
        item = self._render({
            "type": "result", "subtype": "success", "is_error": False,
            "result": "Files edited", "num_turns": 3,
            "usage": {"input_tokens": 400, "output_tokens": 200},
        })
        self.assertTrue(item["verified_success"])
        self.assertTrue(item["provider_call_proven"])
        self.assertEqual(item["error_class"], "NONE")
        self.assertEqual(item["input_tokens"], 400)
        self.assertEqual(item["output_tokens"], 200)
        self.assertNotIn("Files edited", json.dumps(item))

    def test_nested_tool_result_cannot_masquerade_as_outer_claude_success(self):
        item = m.classify(json.dumps({"type": "tool_result", "subtype": "success", "is_error": False}))
        self.assertFalse(item["result_present"])
        self.assertFalse(item["verified_success"])

    def test_last_full_result_preferred(self):
        data = (
            json.dumps({"type": "result", "subtype": "success", "is_error": False}) + "\n"
            + json.dumps({"type": "result", "subtype": "success", "is_error": True,
                          "result": "API Error: Rate limit reached"})
        )
        item = m.classify(data)
        self.assertFalse(item["verified_success"])
        self.assertEqual(item["error_class"], "API_RATE_LIMIT")

    def test_malformed_and_empty_log_fail_closed(self):
        for text in ("", '{"type":"result","subtype":"success","is_error":false', "other: {not json}"):
            item = m.classify(text)
            self.assertFalse(item["verified_success"])
            self.assertEqual(item["error_class"], "RESULT_UNAVAILABLE")

    def test_bom_file_ps51_and_no_writes(self):
        with tempfile.TemporaryDirectory() as td:
            p = pathlib.Path(td) / "claude-1.json"
            raw = json.dumps({
                "type": "result", "subtype": "success", "is_error": True,
                "result": "API Error: 529 overloaded",
            }).encode("utf-8")
            p.write_bytes(b"\xef\xbb\xbf" + raw)
            before = p.read_bytes()
            item = m.inspect(p)
            self.assertEqual(p.read_bytes(), before)
            self.assertEqual(item["error_class"], "API_PROVIDER_ERROR")
            self.assertEqual(item["log_bytes"], len(before))

    def test_unclassified_error_stays_blocked_and_private(self):
        secret = "PRIVATE_SECRET_MODEL_OUTPUT_ABC"
        item = self._render({
            "type": "result", "subtype": "success", "is_error": True,
            "result": "Unknown custom condition " + secret,
        })
        self.assertFalse(item["verified_success"])
        self.assertEqual(item["error_class"], "CLAUDE_REPORTED_ERROR")
        self.assertNotIn(secret, json.dumps(item))


if __name__ == "__main__":
    unittest.main()
