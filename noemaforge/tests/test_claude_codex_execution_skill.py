"""Offline agent skill structure and safety tests. No provider or network calls."""
from __future__ import annotations

from pathlib import Path
import json
import re
import unittest

ROOT = Path(__file__).resolve().parents[2]
CODEX = ROOT / ".agents/skills/claude-codex-execution/SKILL.md"
CLAUDE = ROOT / ".claude/skills/claude-codex-execution/SKILL.md"
EVIDENCE = ROOT / "noemaforge/docs/reference/CLAUDE_CODEX_EXECUTION_EVIDENCE.md"


class ClaudeCodexExecutionSkillTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.skill = CODEX.read_text(encoding="utf-8")
        cls.mirror = CLAUDE.read_text(encoding="utf-8")
        cls.history = EVIDENCE.read_text(encoding="utf-8")

    def test_exact_skill_mirror(self):
        self.assertEqual(self.skill, self.mirror)

    def test_standard_agent_skill_frontmatter_and_name(self):
        match = re.match(r"^---\n(.*?)\n---\n", self.skill, re.S)
        self.assertIsNotNone(match)
        rows = match.group(1).splitlines()
        self.assertEqual([x.split(":", 1)[0] for x in rows], ["name", "description"])
        self.assertEqual(rows[0], "name: claude-codex-execution")
        self.assertLessEqual(len(rows[1].split(":", 1)[1].strip()), 1024)
        self.assertEqual(CODEX.parent.name, "claude-codex-execution")
        self.assertIn("claude_codex_execution", self.skill)

    def test_security_and_scope_requirements(self):
        for phrase in ("model_calls_authorized=0", "release=BLOCKED",
                       "No WSL2", "independent reviewer", "exact pinned SHA",
                       "is_error=false", "NO_DIFF", "never", "NOT_PERSISTED"):
            self.assertIn(phrase.lower(), self.skill.lower())

    def test_executable_review_evidence_rules(self):
        for phrase in ("Claude", "Codex", "PowerShell 5.1",
                       "git add -N", "CodeRabbit", "CLI", "tests",
                       "max-turns", "budget", "read-only"):
            self.assertIn(phrase.lower(), self.skill.lower())

    def test_historical_console_cases_and_provenance(self):
        for phrase in ("2026-06-26", "2026-07-10", "2026-11-11",
                       "2026-12-04", "HISTORICAL_CHAT",
                       "VERIFIED_OPERATOR_OUTPUT", "5d2f361", "77bc295",
                       "subtype=success", "is_error=true"):
            self.assertIn(phrase, self.history)

    def test_historical_merge_is_not_a_permission(self):
        self.assertIn("do not carry the old", self.skill.lower())
        self.assertIn("historical approval never authorizes merges", self.history.lower())
        self.assertIn("never** automatically", self.skill.lower())

    def test_docs_hygiene_narrow_skill_allowlist(self):
        path = ROOT / "noemaforge/configs/docs-hygiene-policy.json"
        policy = json.loads(path.read_text(encoding="utf-8"))
        allowed = policy["policy"]["approved_markdown_prefixes"]
        self.assertIn(".agents/skills/claude-codex-execution/", allowed)
        self.assertIn(".claude/skills/claude-codex-execution/", allowed)
        self.assertNotIn(".agents/skills/", allowed)
        self.assertNotIn(".claude/skills/", allowed)

    def test_no_fake_windows_attestation(self):
        self.assertIn("Windows CI does not prove native NF ToolProxy", self.skill)
        self.assertIn("not a proven OS sandbox", self.history)
        self.assertIn("raw terminal logs reopened", self.history)


if __name__ == "__main__":
    unittest.main()
