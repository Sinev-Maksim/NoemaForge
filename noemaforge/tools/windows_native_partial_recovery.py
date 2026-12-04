#!/usr/bin/env python3
"""Read-only, fail-closed recovery gate for a stopped Windows developer-agent run.

Does not execute agent-written code, tests, provider CLIs, or NF runtime.
Does not edit the existing worktree, source, index, report or agent logs.
May be used as preflight for a separately authorized read-only Codex review.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any

from windows_native_claude_result import inspect as inspect_claude

API = "noemaforge.nw-windows-agent-partial-recovery/v1"
RUN_ID = re.compile(r"^[0-9]{8}T[0-9]{6}$")
SHA = re.compile(r"^[a-f0-9]{40}$")
ALLOWED = re.compile(
    r"^noemaforge/(?:src/(?:windows_native_|windows_toolproxy_)|"
    r"tests/test_(?:windows_native_|windows_toolproxy_))[A-Za-z0-9_]+\.py$"
)


def parse_changes(raw: bytes) -> list[dict[str, str]]:
    """Parse porcelain v1 -z; reject rename/copy and nonstandard paths."""
    items = raw.split(b"\0")
    if items and items[-1] == b"":
        items.pop()
    result = []
    for record in items:
        if len(record) < 4 or record[2:3] != b" ":
            raise ValueError("GIT_PORCELAIN_INVALID")
        status = record[:2].decode("ascii", "replace")
        # No renamed, copied, deleted, type-changed, conflicted or staged
        # files. Intent-to-add is allowed, but never created by this reader.
        if status not in {"??", " M", "M ", "A ", "AM", "MM", " M"}:
            raise ValueError("GIT_STATUS_UNSUPPORTED")
        try:
            path = record[3:].decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError("GIT_PATH_NON_UTF8") from None
        path = path.replace("\\", "/")
        if not ALLOWED.fullmatch(path):
            raise ValueError("OUT_OF_SCOPE_CHANGE")
        result.append({"status": status, "path": path})
    if len(result) != len({x["path"] for x in result}):
        raise ValueError("DUPLICATE_GIT_PATH")
    return result


def _git(worktree: Path, *args: str) -> bytes:
    try:
        proc = subprocess.run(
            ["git", "-C", str(worktree), *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ValueError("GIT_COMMAND_UNAVAILABLE") from exc
    if proc.returncode:
        raise ValueError("GIT_COMMAND_FAILED")
    return proc.stdout


def _validate_worktree(worktree: Path, run_id: str, home: Path) -> Path:
    base = (home / ".noemaforge").resolve()
    resolved = worktree.resolve(strict=True)
    if resolved.parent != base or resolved.name != "nw-agent-" + run_id:
        raise ValueError("UNEXPECTED_WORKTREE_PATH")
    if worktree.is_symlink() or not resolved.is_dir():
        raise ValueError("WORKTREE_REPARSE_OR_MISSING")
    return resolved


def inspect_run(
    report_path: Path, *, expected_run_id: str, home: Path | None = None
) -> dict[str, Any]:
    if not RUN_ID.fullmatch(expected_run_id):
        raise ValueError("INVALID_RUN_ID")
    if report_path.is_symlink() or not report_path.is_file():
        raise ValueError("RUN_REPORT_MISSING_OR_SYMLINK")
    if report_path.stat().st_size > 100_000:
        raise ValueError("RUN_REPORT_TOO_LARGE")
    try:
        record = json.loads(report_path.read_text(encoding="utf-8-sig"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("RUN_REPORT_UNREADABLE") from exc
    if not isinstance(record, dict) or record.get("apiVersion") != "noemaforge.windows-agent-lane/v1":
        raise ValueError("INVALID_RUN_SCHEMA")
    base_sha = record.get("source_sha")
    if not isinstance(base_sha, str) or not SHA.fullmatch(base_sha):
        raise ValueError("INVALID_SOURCE_SHA")
    if record.get("status") != "BLOCKED":
        raise ValueError("EXPECTED_BLOCKED_RUN")
    if record.get("codex_calls_attempted") != 0:
        raise ValueError("PREVIOUS_CODEX_ATTEMPT_PRESENT")
    if record.get("claude_calls_attempted") != 1:
        raise ValueError("UNEXPECTED_CLAUDE_ATTEMPT_COUNT")
    if "TURN_LIMIT" not in str(record.get("error", "")):
        raise ValueError("EXPECTED_TURN_LIMIT")
    worktree_text = record.get("worktree")
    if not isinstance(worktree_text, str) or not worktree_text:
        raise ValueError("WORKTREE_PATH_UNAVAILABLE")
    worktree = _validate_worktree(Path(worktree_text), expected_run_id, home or Path.home())
    head = _git(worktree, "rev-parse", "HEAD").decode("ascii").strip()
    if head != base_sha:
        raise ValueError("WORKTREE_HEAD_MISMATCH")
    changes = parse_changes(_git(worktree, "status", "--porcelain=v1", "-z", "--untracked-files=all"))
    if not changes:
        raise ValueError("PARTIAL_DIFF_MISSING")
    syntax = []
    for change in changes:
        target = worktree / change["path"]
        if not target.is_file() or target.is_symlink() or target.stat().st_size > 2_000_000:
            raise ValueError("GENERATED_FILE_INVALID")
        raw = target.read_bytes()
        change["bytes"] = len(raw)
        change["sha256"] = hashlib.sha256(raw).hexdigest()
        try:
            ast.parse(raw.decode("utf-8"), filename=change["path"])
        except (UnicodeError, SyntaxError) as exc:
            syntax.append({"path": change["path"], "status": "INVALID_PYTHON_SYNTAX",
                           "line": getattr(exc, "lineno", None)})
        else:
            syntax.append({"path": change["path"], "status": "AST_PARSE_PASS"})
    source_exists = (worktree / "noemaforge/src/windows_toolproxy_ipc.py").is_file()
    test_exists = (worktree / "noemaforge/tests/test_windows_native_toolproxy_ipc.py").is_file()
    if "noemaforge/src/windows_toolproxy_ipc.py" not in {x["path"] for x in changes}:
        source_exists = False
    if "noemaforge/tests/test_windows_native_toolproxy_ipc.py" not in {x["path"] for x in changes}:
        test_exists = False

    log = report_path.parent / "claude-1.json"
    envelope = inspect_claude(log)
    if envelope.get("subtype") != "error_max_turns" or envelope.get("is_error") is not True:
        raise ValueError("CLAUDE_RESULT_NOT_TURN_LIMIT")
    safe = {
        "apiVersion": API,
        "run_id": expected_run_id,
        "source_sha": base_sha,
        "worktree": str(worktree),
        "status": "PARTIAL_CODE_PRESERVED",
        "original_claude_attempts": 1,
        "original_claude_turns": envelope.get("num_turns"),
        "original_claude_cost_estimate_usd": envelope.get("total_cost_usd_estimated"),
        "codex_attempts_in_original_run": 0,
        "changed": changes,
        "static_syntax": syntax,
        "expected_source_present": source_exists,
        "expected_test_present": test_exists,
        "can_request_readonly_codex_review": all(x["status"] == "AST_PARSE_PASS" for x in syntax),
        "generated_tests_executed": False,
        "windows_generated_test_sandbox_attested": False,
        "native_nf_model_calls_authorized": 0,
        "release": "BLOCKED",
        "changes_committed_or_pushed": False,
        "privacy": "METADATA_ONLY_NO_SOURCE_OR_RAW_AGENT_LOG",
        "next": "REVIEW_UNCOMMITTED_PARTIAL_DIFF_FIRST",
    }
    return safe


def main() -> int:
    p = argparse.ArgumentParser(description="Inspect saved Windows agent worktree without executing generated code")
    p.add_argument("--run-id", required=True)
    p.add_argument("--report", type=Path, required=True)
    args = p.parse_args()
    try:
        result = inspect_run(args.report, expected_run_id=args.run_id)
    except (ValueError, OSError) as exc:
        print(json.dumps({"apiVersion": API, "status": "BLOCKED",
                          "reason": str(exc), "review_authorized": False}))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
