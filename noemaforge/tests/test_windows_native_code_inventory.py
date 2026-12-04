"""Deterministic code inventory tests; no real NF writes, providers or network."""
from __future__ import annotations

import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
import windows_native_code_inventory as mod


def _git(path: pathlib.Path, *args: str) -> None:
    cp = subprocess.run(
        ["git", "-C", str(path), *args],
        capture_output=True, text=True, timeout=15, check=False,
    )
    if cp.returncode:
        raise AssertionError(f"fixture git command failed: {args}: {cp.stderr}")


class WindowsNativeCodeInventoryTests(unittest.TestCase):
    def test_scoped_paths(self):
        self.assertTrue(mod.in_scope("noemaforge/src/toolproxy.py"))
        self.assertTrue(mod.in_scope(".github/workflows/autonomous-pipeline.yml"))
        self.assertTrue(mod.in_scope("AGENTS.md"))
        self.assertFalse(mod.in_scope(".git/config"))
        self.assertFalse(mod.in_scope("private/secrets.json"))
        self.assertFalse(mod.in_scope("noemaforge/data/token.json"))

    def test_python_symbols_imports_and_risk_tag(self):
        item = mod.index_content(
            "noemaforge/src/sample.py",
            'from epoch import current_epoch_id\n\ndef run():\n    return "AF_PIPE"\n',
            5, "a" * 64,
        )
        self.assertEqual(item["parse_status"], "OK")
        self.assertIn("run", item["symbols"])
        self.assertIn("epoch", item["imports"])
        self.assertIn("win32_ipc", item["tags"])
        self.assertIn("auth_epoch", item["tags"])

    def test_syntax_error_visible_not_ignored(self):
        item = mod.index_content("noemaforge/src/x.py", "def (", 5, "0" * 64)
        self.assertEqual(item["parse_status"], "SYNTAX_ERROR")

    def test_real_tracked_git_fixture_inventory_is_read_only(self):
        with tempfile.TemporaryDirectory() as td:
            repo = pathlib.Path(td) / "repo"
            repo.mkdir()
            (repo / "noemaforge/src").mkdir(parents=True)
            (repo / "noemaforge/tests").mkdir(parents=True)
            (repo / "noemaforge/src/epoch.py").write_text(
                "def current_epoch_id(): return 'e'\n", encoding="utf-8"
            )
            (repo / "noemaforge/src/main.py").write_text(
                "from epoch import current_epoch_id\n\ndef main(): return current_epoch_id()\n",
                encoding="utf-8",
            )
            (repo / "noemaforge/tests/test_x.py").write_text(
                "def test_main(): pass\n", encoding="utf-8"
            )
            (repo / "outside_secret.txt").write_text("no", encoding="utf-8")
            _git(repo, "init", "-q")
            _git(repo, "config", "user.email", "test@example.invalid")
            _git(repo, "config", "user.name", "test")
            _git(repo, "add", ".")
            _git(repo, "commit", "-qm", "test snapshot")
            before = subprocess.check_output(
                ["git", "-C", str(repo), "status", "--porcelain"],
                text=True,
            )
            result = mod.inventory(repo)
            after = subprocess.check_output(
                ["git", "-C", str(repo), "status", "--porcelain"],
                text=True,
            )
            self.assertEqual(before, after)
            self.assertEqual(result["stats"]["indexed"], 3)
            self.assertEqual(result["stats"]["tracked_total"], 4)
            self.assertTrue(result["source_sha"])
            paths = [f["path"] for f in result["files"]]
            self.assertNotIn("outside_secret.txt", paths)
            module = next(f for f in result["files"] if f["path"].endswith("main.py"))
            self.assertEqual(module["internal_dependencies"], ["noemaforge/src/epoch.py"])
            self.assertEqual(result["status"], "INVENTORY_ONLY_NO_MODEL_AUTHORITY")

    def test_max_scope_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            repo = pathlib.Path(td)
            _git(repo, "init", "-q")
            with self.assertRaises(ValueError):
                mod.inventory(repo, max_files=0)


if __name__ == "__main__":
    unittest.main()
