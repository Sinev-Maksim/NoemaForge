"""Offline safe Codex failure diagnosis: no provider calls, Git, or generated code."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import windows_native_codex_failure as diag


class WindowsNativeCodexFailureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run_id = "20261204T183722"
        self.report = self.root / "recovery-review-report.json"
        self.log = self.root / "codex-recovery.log"
        self.review = self.root / "codex-recovery-review.md"
        self.report.write_text(
            json.dumps({
                "apiVersion": "noemaforge.nw-windows-agent-recovery-review/v1",
                "run_id": self.run_id,
                "status": "REVIEW_BLOCKED",
                "error": "CODEX_PARTIAL_REVIEW_FAILED",
                "recovery_codex_attempts": 1,
            }), encoding="utf-8"
        )

    def test_existing_attempt_with_model_not_found_is_classified_and_private(self):
        secret = "PRIVATE_AUTH_TOKEN_XYZ"
        self.log.write_text(
            "codex.exe: model_not_found: Unknown model gpt-secret-name " + secret,
            encoding="utf-8",
        )
        before = self.log.read_bytes()
        result = diag.inspect_run(self.run_id, self.root)
        self.assertEqual(self.log.read_bytes(), before)
        self.assertEqual(result["codex_error_class"], "MODEL_NOT_FOUND")
        self.assertEqual(result["recorded_reviewer_attempt"], "ONE_ATTEMPT_RECORDED")
        self.assertEqual(result["codex_log_state"], "AVAILABLE")
        self.assertEqual(result["review_file_state"], "MISSING")
        self.assertIsNone(result["codex_process_exit_code"])
        self.assertFalse(result["review_authorized_by_diagnostic"])
        self.assertNotIn(secret, json.dumps(result))
        self.assertNotIn("gpt-secret-name", json.dumps(result))

    def test_auth_expired_and_network_errors_distinguished(self):
        self.log.write_text("OAuth session expired and refresh failed", encoding="utf-8")
        self.assertEqual(diag.inspect_run(self.run_id, self.root)["codex_error_class"],
                         "AUTH_EXPIRED_OR_INVALID")
        self.log.write_text("network error: connection refused", encoding="utf-8")
        self.assertEqual(diag.inspect_run(self.run_id, self.root)["codex_error_class"],
                         "NETWORK_OR_PROVIDER")

    def test_invalid_cli_flag_detected(self):
        self.log.write_text("error: unexpected argument '--sandbox=weird'", encoding="utf-8")
        self.assertEqual(diag.inspect_run(self.run_id, self.root)["codex_error_class"],
                         "CLI_OPTION_UNSUPPORTED")

    def test_missing_log_and_review_do_not_invent_error(self):
        result = diag.inspect_run(self.run_id, self.root)
        self.assertEqual(result["codex_error_class"], "LOG_MISSING")
        self.assertEqual(result["review_file_verdict"], "NOT_ATTESTED")
        self.assertEqual(result["original_reported_error"], "CODEX_PARTIAL_REVIEW_FAILED")

    def test_unknown_provider_text_is_private_and_unclassified(self):
        secret = "PRIVATE_PROMPT_CONTENT_000"
        self.log.write_text("Agent failed: " + secret, encoding="utf-8")
        result = diag.inspect_run(self.run_id, self.root)
        self.assertEqual(result["codex_error_class"], "UNCLASSIFIED_LOCAL_CLI_FAILURE")
        self.assertNotIn(secret, json.dumps(result))

    def test_review_artifact_never_promoted_to_verified_pass(self):
        self.log.write_text("execution failed", encoding="utf-8")
        self.review.write_text("Verdict: PASS\nBut nothing verified", encoding="utf-8")
        result = diag.inspect_run(self.run_id, self.root)
        self.assertEqual(result["review_file_verdict"], "UNVERIFIED_REVIEW_FILE_PASS")
        self.assertEqual(result["review_status_recorded"], "REVIEW_BLOCKED")
        self.assertFalse(result["review_authorized_by_diagnostic"])

    def test_wrong_report_schema_not_counted_as_attempt(self):
        self.report.write_text(json.dumps({"apiVersion": "fake", "run_id": self.run_id}),
                               encoding="utf-8")
        result = diag.inspect_run(self.run_id, self.root)
        self.assertEqual(result["recovery_report_status"], "SCHEMA_MISMATCH")
        self.assertEqual(result["recorded_reviewer_attempt"], "UNKNOWN")

    def test_invalid_run_id_rejected(self):
        with self.assertRaisesRegex(ValueError, "INVALID_RUN_ID"):
            diag.inspect_run("..\\sensitive", self.root)

    def test_unrelated_error_signals_prioritized_without_text(self):
        self.log.write_text("usage limit exceeded, model_not_found, secret QQQ", encoding="utf-8")
        result = diag.inspect_run(self.run_id, self.root)
        self.assertEqual(result["codex_error_class"], "MODEL_NOT_FOUND")
        self.assertEqual(result["codex_error_signals"], ["MODEL_NOT_FOUND", "USAGE_OR_RATE_LIMIT"])
        self.assertNotIn("QQQ", json.dumps(result))

    def test_large_log_not_dumped(self):
        self.log.write_bytes(b"SECRET_ABC" * (diag.MAX_LOG // 9 + 1))
        result = diag.inspect_run(self.run_id, self.root)
        self.assertEqual(result["codex_log_state"], "TOO_LARGE")
        self.assertEqual(result["codex_error_class"], "LOG_TOO_LARGE")
        self.assertFalse(result["raw_log_or_model_text_exposed"])


if __name__ == "__main__":
    unittest.main()
