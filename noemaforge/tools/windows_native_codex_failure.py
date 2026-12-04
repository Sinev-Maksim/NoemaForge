#!/usr/bin/env python3
"""Read-only, private-safe diagnosis of a previously attempted Codex review.

No Codex/Claude invocation, Git operation, source changes, credentials, or
model output. All log interpretation is heuristic: never invent a provider
exit code or reviewer verdict when the old runner did not record one.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
from typing import Any

API = "noemaforge.windows-codex-review-failure/v1"
RUN_ID = re.compile(r"^[0-9]{8}T[0-9]{6}$")
MAX_LOG = 4_000_000
MAX_REPORT = 100_000
PATTERNS = [
    ("MODEL_NOT_FOUND", r"\bmodel_not_found\b|\bunknown model\b|\bmodel\b.{0,70}\b(?:not found|does not exist|not available)\b"),
    ("AUTH_EXPIRED_OR_INVALID", r"\bauthentication[_ -]?(?:failed|error)\b|oauth.{0,70}\b(?:expired|refresh|invalid)\b|token.{0,45}\b(?:expired|invalid)\b|\bunauthorized\b|\b401\b|login required|not logged in"),
    ("MODEL_PERMISSION_OR_ENTITLEMENT", r"\b(?:model|organization|project).{0,80}(?:permission|not authorized|access denied|not allowed|not enabled)\b|\b403\b"),
    ("USAGE_OR_RATE_LIMIT", r"\brate.?limit\b|\brate_limit\b|\b429\b|too many requests|usage limit|quota exceeded|out of credits"),
    ("SANDBOX_OR_TRUST", r"\b(?:sandbox|read.only)\b.{0,60}\b(?:denied|blocked|unavailable|unsupported|permission)\b|not in a trusted directory|untrusted repository|workspace.*not writable"),
    ("CLI_OPTION_UNSUPPORTED", r"unknown (?:option|argument|flag)|unrecognized (?:option|argument)|unexpected argument|invalid (?:argument|option)|found argument .*not expected"),
    ("CONFIGURATION_ERROR", r"(?:error|failed).{0,45}(?:reading|parsing|loading) config|invalid toml|failed to load configuration"),
    ("NETWORK_OR_PROVIDER", r"\b(?:network error|connection reset|connection refused|dns lookup failed|timed out|etimedout|econnreset|service unavailable)\b|\b(?:500|502|503|504|529)\b"),
    ("OUTPUT_ARTIFACT_FAILURE", r"permission denied.{0,60}(?:review|output)|cannot (?:write|create).{0,80}(?:review|output)|access to the path is denied"),
]
_SAFE_VERDICTS = {"Verdict: PASS", "Verdict: FAIL"}


MODEL_ID = re.compile(r"^(?:gpt-|codex-|o[0-9])[-A-Za-z0-9._/]{1,80}$")


def _safe_model_id(value: str) -> str | None:
    candidate = value.strip().strip("\"'")
    return candidate if MODEL_ID.fullmatch(candidate) else None


def _model_used_in_log(log: str) -> tuple[str | None, str]:
    """Get the logged CLI model label, not infer entitlement from documentation.

    Only inspect an anchored codex CLI header or a model_not_found error field;
    never extract arbitrary model-looking strings from user prompts.
    """
    header = re.search(
        r"(?im)^\s*model(?: name)?\s*:\s*['\"]?([A-Za-z0-9._/-]{3,83})['\"]?\s*$",
        log
    )
    if header:
        model = _safe_model_id(header.group(1))
        if model:
            return model, "CODEX_LOCAL_LOG_HEADER"
    error_line = re.search(
        r"(?im)^(?=[^\r\n]*\bmodel_not_found\b)[^\r\n]{0,1500}$", log
    )
    if error_line:
        quoted = re.search(
            r"(?i)\bmodel\b\s*['\":= ]+\s*['\"]?(gpt-[A-Za-z0-9._/-]{2,80}|codex-[A-Za-z0-9._/-]{2,80}|o[0-9][A-Za-z0-9._/-]{2,80})",
            error_line.group(0)
        )
        if quoted:
            model = _safe_model_id(quoted.group(1))
            if model:
                return model, "CODEX_MODEL_NOT_FOUND_ERROR"
    return None, "UNKNOWN"


def _read_user_config_model(home: Path) -> str | None:
    """Only top-level TOML model label, without outputting other config lines."""
    config = home / ".codex" / "config.toml"
    if not config.is_file() or config.is_symlink() or config.stat().st_size > 500_000:
        return None
    content = config.read_text(encoding="utf-8-sig", errors="replace")
    for line in content.splitlines():
        if line.strip().startswith("["):
            break
        match = re.match(r"^\s*model\s*=\s*['\"]([^'\"]+)['\"]\s*(?:#.*)?$", line)
        if match:
            return _safe_model_id(match.group(1))
    return None


def _safe_count(text: str, patt: str) -> int:
    return min(len(re.findall(patt, text, re.IGNORECASE)), 10000)


def classify(log: str, *, present: bool, too_large: bool = False) -> dict[str, Any]:
    """Return only stable enum/count/booleans; never raw log or model names."""
    if too_large:
        return {"error_class": "LOG_TOO_LARGE", "classified": False, "error_signals": []}
    if not present:
        return {"error_class": "LOG_MISSING", "classified": False, "error_signals": []}
    flags = [label for label, regexp in PATTERNS if re.search(regexp, log, re.I | re.S)]
    return {
        "error_class": flags[0] if flags else "UNCLASSIFIED_LOCAL_CLI_FAILURE",
        "classified": bool(flags),
        "error_signals": flags[:4],
    }


def _read_bounded(path: Path, limit: int) -> tuple[str | None, str]:
    """Read only ordinary non-symlink files from the designated run directory."""
    if path.is_symlink():
        return None, "SYMLINK_REJECTED"
    if not path.exists():
        return None, "MISSING"
    if not path.is_file():
        return None, "NOT_A_FILE"
    size = path.stat().st_size
    if size > limit:
        return None, "TOO_LARGE"
    return path.read_text(encoding="utf-8-sig", errors="replace"), "AVAILABLE"


def inspect_run(run_id: str, base: Path, *, show_model_id: bool = False, home: Path | None = None) -> dict[str, Any]:
    if not RUN_ID.fullmatch(run_id):
        raise ValueError("INVALID_RUN_ID")
    if base.is_symlink() or not base.is_dir():
        raise ValueError("RUN_EVIDENCE_DIRECTORY_UNAVAILABLE")
    report_file = base / "recovery-review-report.json"
    raw_report, report_state = _read_bounded(report_file, MAX_REPORT)
    report: dict[str, Any] | None = None
    if raw_report is not None:
        try:
            candidate = json.loads(raw_report)
            if isinstance(candidate, dict) and candidate.get("apiVersion") == "noemaforge.nw-windows-agent-recovery-review/v1":
                report = candidate
            else:
                report_state = "SCHEMA_MISMATCH"
        except ValueError:
            report_state = "INVALID_JSON"
    log_file = base / "codex-recovery.log"
    raw_log, log_state = _read_bounded(log_file, MAX_LOG)
    review_file = base / "codex-recovery-review.md"
    raw_review, review_state = _read_bounded(review_file, MAX_LOG)
    classification = classify(raw_log or "", present=raw_log is not None,
                              too_large=log_state == "TOO_LARGE")
    verdict = "NOT_ATTESTED"
    if raw_review is not None:
        first_line = raw_review.splitlines()[0].strip() if raw_review.splitlines() else ""
        if first_line in _SAFE_VERDICTS:
            verdict = "UNVERIFIED_REVIEW_FILE_" + first_line.split(": ", 1)[1]
        elif raw_review.strip():
            verdict = "UNRECOGNIZED_REVIEW_FILE"
        else:
            verdict = "EMPTY_REVIEW_FILE"
    prior = "UNKNOWN"
    if report is not None and report.get("run_id") == run_id:
        prior = "ONE_ATTEMPT_RECORDED" if report.get("recovery_codex_attempts") == 1 else "LEDGER_NOT_SINGLE_ATTEMPT"
    elif report is not None:
        report_state = "RUN_ID_MISMATCH"
    selected_model, model_evidence = (
        _model_used_in_log(raw_log) if raw_log is not None and
        classification["error_class"] == "MODEL_NOT_FOUND"
        else (None, "UNKNOWN")
    )
    config_model = _read_user_config_model(home or Path.home()) if show_model_id else None
    return {
        "apiVersion": API,
        "run_id": run_id,
        "mode": "EXISTING_LOG_INSPECTION_ONLY_NO_MODEL_CALLS",
        "recovery_report_status": report_state,
        "original_reported_error": "CODEX_PARTIAL_REVIEW_FAILED" if report and report.get("error") == "CODEX_PARTIAL_REVIEW_FAILED" else "OTHER_OR_UNKNOWN",
        "recorded_reviewer_attempt": prior,
        "review_status_recorded": (
            "REVIEW_BLOCKED" if report and report.get("status") == "REVIEW_BLOCKED"
            else "OTHER_OR_UNKNOWN"
        ),
        "codex_log_state": log_state,
        "codex_log_bytes": log_file.stat().st_size if log_state == "AVAILABLE" else None,
        "codex_log_lines": len(raw_log.splitlines()) if raw_log is not None else None,
        "codex_error_class": classification["error_class"],
        "codex_error_signals": classification["error_signals"],
        "model_id_diagnostic_opt_in": show_model_id,
        "failed_review_logged_model_id": selected_model if show_model_id else None,
        "failed_review_model_evidence": model_evidence if show_model_id else "REDACTED_BY_DEFAULT",
        "user_codex_config_model_id": config_model if show_model_id else None,
        "model_access_confirmed": False,
        "recommended_model_action": (
            "SELECT_AVAILABLE_MODEL_WITH_CODEX_INTERACTIVE_SLASH_MODEL"
            if classification["error_class"] == "MODEL_NOT_FOUND" else
            "INVESTIGATE_OTHER_ERROR"
        ),
        "review_file_state": review_state,
        "review_file_bytes": review_file.stat().st_size if review_state == "AVAILABLE" else None,
        "review_file_verdict": verdict,
        "codex_process_exit_code": None,  # old controller didn't persist it
        "original_cli_exit_code_available": False,
        "source_changed_by_diagnostic": False,
        "review_authorized_by_diagnostic": False,
        "raw_log_or_model_text_exposed": False,
        "next": "PRESERVE_REVIEW_ATTEMPT_AND_CORRECT_CONFIRMED_FAILURE_ONLY",
        "nf_model_calls_authorized": 0,
        "release": "BLOCKED",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Diagnose preserved Codex review with sanitized metadata only")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--show-model-id", action="store_true",
                        help="Opt in to returning safe model ID from log/config (not raw text)")
    args = parser.parse_args()
    root = os.environ.get("LOCALAPPDATA")
    if not root:
        print(json.dumps({"apiVersion": API, "status": "BLOCKED", "reason": "LOCALAPPDATA_UNAVAILABLE"}))
        return 2
    evidence = Path(root) / "NoemaForge" / "agent-runs" / args.run_id
    try:
        result = inspect_run(args.run_id, evidence, show_model_id=args.show_model_id)
    except (OSError, ValueError):
        print(json.dumps({"apiVersion": API, "status": "BLOCKED", "reason": "EVIDENCE_UNAVAILABLE_OR_INVALID"}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
