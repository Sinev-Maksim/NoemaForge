"""Offline safe recovery tests: Git fixtures only; never execute generated code."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import windows_native_partial_recovery as mod


def _git(repo: Path, *args: str) -> str:
    p = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True, text=True, timeout=30, check=False,
    )
    if p.returncode:
        raise AssertionError(f"Git fixture {args} failed: {p.stderr}")
    return p.stdout.strip()


class WindowsNativePartialRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.run_id = "20261204T183722"
        self.root = self.home / ".noemaforge" / ("nw-agent-" + self.run_id)
        self.root.mkdir(parents=True)
        _git(self.root, "init", "-q")
        _git(self.root, "config", "user.name", "test")
        _git(self.root, "config", "user.email", "test@example.invalid")
        (self.root / "README.txt").write_text("baseline", encoding="utf-8")
        _git(self.root, "add", ".")
        _git(self.root, "commit", "-qm", "base")
        self.sha = _git(self.root, "rev-parse", "HEAD")
        self.logs = self.home / "evidence"
        self.logs.mkdir()
        self.report = self.logs / "run-report.json"
        self.write_report()
        self.write_log()
        self.source = self.root / "noemaforge/src/windows_toolproxy_ipc.py"
        self.test = self.root / "noemaforge/tests/test_windows_native_toolproxy_ipc.py"
        self.source.parent.mkdir(parents=True)
        self.test.parent.mkdir(parents=True)
        self.source.write_text("def f():\n    return 'placeholder'\n", encoding="utf-8")
        self.test.write_text("def test_f():\n    assert True\n", encoding="utf-8")

    def write_report(self, **overrides):
        report = {
            "apiVersion": "noemaforge.windows-agent-lane/v1",
            "source_sha": self.sha,
            "status": "BLOCKED",
            "error": "CLAUDE_FAILED_ROUND_1: TURN_LIMIT",
            "claude_calls_attempted": 1,
            "codex_calls_attempted": 0,
            "worktree": str(self.root),
        }
        report.update(overrides)
        self.report.write_text(json.dumps(report), encoding="utf-8")

    def write_log(self):
        result = {
            "type": "result", "subtype": "error_max_turns",
            "is_error": True, "num_turns": 11,
            "total_cost_usd": 1.383748,
            "result": "Maximum turns reached PRIVATE_LOG_CONTENT",
        }
        self.logs.joinpath("claude-1.json").write_text(json.dumps(result), encoding="utf-8")

    def test_existing_two_files_recovered_without_writes_or_code_execution(self):
        before = _git(self.root, "status", "--porcelain")
        result = mod.inspect_run(self.report, expected_run_id=self.run_id, home=self.home)
        after = _git(self.root, "status", "--porcelain")
        self.assertEqual(before, after)
        self.assertEqual(result["status"], "PARTIAL_CODE_PRESERVED")
        self.assertEqual(result["source_sha"], self.sha)
        self.assertEqual(len(result["changed"]), 2)
        self.assertTrue(result["expected_source_present"])
        self.assertTrue(result["expected_test_present"])
        self.assertTrue(result["can_request_readonly_codex_review"])
        self.assertFalse(result["generated_tests_executed"])
        self.assertEqual(result["original_claude_turns"], 11)
        self.assertEqual(result["original_claude_cost_estimate_usd"], 1.383748)
        self.assertNotIn("PRIVATE_LOG_CONTENT", json.dumps(result))

    def test_out_of_scope_edit_denied(self):
        (self.root / "AGENTS.md").write_text("new", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "OUT_OF_SCOPE_CHANGE"):
            mod.inspect_run(self.report, expected_run_id=self.run_id, home=self.home)

    def test_unexpected_sha_denied(self):
        self.write_report(source_sha="a" * 40)
        with self.assertRaisesRegex(ValueError, "WORKTREE_HEAD_MISMATCH"):
            mod.inspect_run(self.report, expected_run_id=self.run_id, home=self.home)

    def test_prior_codex_attempt_denied(self):
        self.write_report(codex_calls_attempted=1)
        with self.assertRaisesRegex(ValueError, "PREVIOUS_CODEX_ATTEMPT_PRESENT"):
            mod.inspect_run(self.report, expected_run_id=self.run_id, home=self.home)

    def test_missing_python_syntax_does_not_execute_code(self):
        self.test.write_text("def broken(:\n    raise SystemExit(99)\n", encoding="utf-8")
        result = mod.inspect_run(self.report, expected_run_id=self.run_id, home=self.home)
        self.assertFalse(result["can_request_readonly_codex_review"])
        self.assertEqual(result["static_syntax"][-1]["status"], "INVALID_PYTHON_SYNTAX")

    def test_unsupported_git_status_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "GIT_STATUS_UNSUPPORTED"):
            mod.parse_changes(b"R  noemaforge/src/windows_native_a.py\0old\0")

    def test_renamed_untrusted_worktree_rejected(self):
        self.write_report(worktree=str(self.root.parent / "other_repo"))
        (self.root.parent / "other_repo").mkdir()
        with self.assertRaisesRegex(ValueError, "UNEXPECTED_WORKTREE_PATH"):
            mod.inspect_run(self.report, expected_run_id=self.run_id, home=self.home)

    def test_result_must_really_be_turn_limit(self):
        log = json.loads(self.logs.joinpath("claude-1.json").read_text(encoding="utf-8"))
        log["subtype"] = "success"
        self.logs.joinpath("claude-1.json").write_text(json.dumps(log), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "CLAUDE_RESULT_NOT_TURN_LIMIT"):
            mod.inspect_run(self.report, expected_run_id=self.run_id, home=self.home)


if __name__ == "__main__":
    unittest.main()
