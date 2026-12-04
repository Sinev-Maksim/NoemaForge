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

    def test_optin_model_hint_from_failed_review_header(self):
        self.log.write_text(
            "OpenAI Codex CLI\nmodel: gpt-6.1-sol\n"
            "Error response: model_not_found\nsecret=PRIVATE_CONFIG_TOKEN\n",
            encoding="utf-8",
        )
        opts = self.root / ".codex"
        opts.mkdir()
        (opts / "config.toml").write_text(
            'model = "gpt-6.1-sol"\napi_key = "PRIVATE_CREDENTIAL"\n'
            '[profiles.test]\nmodel = "gpt-6.2-sol"\n',
            encoding="utf-8",
        )
        result = diag.inspect_run(
            self.run_id, self.root, show_model_id=True, home=self.root
        )
        self.assertEqual(result["failed_review_logged_model_id"], "gpt-6.1-sol")
        self.assertEqual(result["failed_review_model_evidence"], "CODEX_LOCAL_LOG_HEADER")
        self.assertEqual(result["user_codex_config_model_id"], "gpt-6.1-sol")
        self.assertFalse(result["model_access_confirmed"])
        self.assertNotIn("PRIVATE_", json.dumps(result))

    def test_default_does_not_expose_model(self):
        self.log.write_text("model: gpt-6.1-sol\nmodel_not_found\n", encoding="utf-8")
        result = diag.inspect_run(self.run_id, self.root)
        self.assertIsNone(result["failed_review_logged_model_id"])
        self.assertFalse(result["model_id_diagnostic_opt_in"])
        self.assertNotIn("gpt-6.1-sol", json.dumps(result))

    def test_model_hint_is_not_entitlement(self):
        self.log.write_text("model: gpt-6.2-sol\nmodel_not_found\n", encoding="utf-8")
        result = diag.inspect_run(self.run_id, self.root, show_model_id=True, home=self.root)
        self.assertEqual(result["failed_review_logged_model_id"], "gpt-6.2-sol")
        self.assertFalse(result["model_access_confirmed"])
        self.assertEqual(result["recommended_model_action"], "SELECT_AVAILABLE_MODEL_WITH_CODEX_INTERACTIVE_SLASH_MODEL")

    def test_no_model_hint_from_private_prompt(self):
        self.log.write_text(
            "model_not_found\nUser prompt mentions model gpt-6.1-sol\n"
            "Secret PRIVATE_PROMPT_XYZ\n",
            encoding="utf-8",
        )
        result = diag.inspect_run(self.run_id, self.root, show_model_id=True, home=self.root)
        self.assertIsNone(result["failed_review_logged_model_id"])
        self.assertNotIn("PRIVATE_", json.dumps(result))

    def test_invalid_config_model_not_exposed(self):
        self.log.write_text("model_not_found\n", encoding="utf-8")
        opts = self.root / ".codex"
        opts.mkdir()
        (opts / "config.toml").write_text(
            'model = "danger:SECRET_PRIVATE_TOKEN"\n', encoding="utf-8"
        )
        result = diag.inspect_run(self.run_id, self.root, show_model_id=True, home=self.root)
        self.assertIsNone(result["user_codex_config_model_id"])
        self.assertNotIn("SECRET_", json.dumps(result))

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
