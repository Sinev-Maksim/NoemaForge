#!/usr/bin/env python3
"""Read-only, private-safe Claude Code -p JSON result classification.

Raw Claude logs can contain credentials, prompts, tool data and private text.
This script NEVER emits result text, errors text, messages or raw logs.
It only reports an allowlisted error category, bounded numeric metadata and
whether the provider returned an internally inconsistent success envelope.
No provider calls, writes, worktree modifications or retry.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
from typing import Any

API = "noemaforge.windows-claude-result/v1"
MAX_BYTES = 5_000_000
SAFE_WORD = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_RESULT_PREFIX = re.compile(r'\{\s*"type"\s*:\s*"result"', re.I)
_TAGS = (
    ("AUTH_OAUTH_SESSION_EXPIRED", r"failed to authenticate:\s*oauth session expired and could not be refreshed|login expired\b|this login reached its time limit"),
    ("API_RATE_LIMIT", r"\brate[ -]?limit(?:ed|ing)?\b|too many requests|\b429\b"),
    ("AUTHENTICATION_ERROR", r"not logged in|please (?:run )?/login|authentication[_ -]?fail|unauthori[sz]ed|invalid[_ -]?api[_ -]?key|token expired|\b401\b"),
    ("BILLING_OR_CREDIT_ERROR", r"credit balance is too low|credit[s]? exhausted|insufficient credit|payment required|billing error|insufficient funds|\b402\b"),
    ("PERMISSION_DENIED", r"permission[s]? denied|blocked by permissions|not permitted|policy restriction|permission prompt"),
    ("INVALID_CLI_ARGUMENT", r"unknown option|unrecognized option|unknown argument|invalid option|unexpected argument"),
    ("BUDGET_LIMIT", r"budget limit reached|maximum budget|spend cap"),
    ("TURN_LIMIT", r"maximum number of turns|max turns reached|turn limit"),
    ("CONTEXT_LIMIT", r"context (?:window|length|limit)|prompt is too long|tokens exceeded"),
    ("MODEL_UNAVAILABLE", r"model (?:is )?(?:not available|not found|unsupported)|model_not_found"),
    ("API_PROVIDER_ERROR", r"api error.*(?:\b5\d\d\b|overloaded)|\b(?:500|502|503|504|529)\b|service unavailable|overloaded"),
    ("NETWORK_ERROR", r"econnreset|etimedout|network error|connection refused|fetch failed|dns lookup failed"),
)
_DECODER = json.JSONDecoder()


def _word(value: Any) -> str | None:
    return value if isinstance(value, str) and SAFE_WORD.fullmatch(value) else None


def _number(value: Any, *, min_value: float = 0, max_value: float = 1e9) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not min_value <= value <= max_value:
        return None
    return value


def _is_result_envelope(value: Any) -> bool:
    return isinstance(value, dict) and value.get("type") == "result"


def _get_result(text: str) -> tuple[dict[str, Any] | None, str]:
    """Recover a top-level result without assuming JSON dictionary key order.

    Recovery modes must never be treated as proof of provider success. In
    particular, Windows PowerShell 5.1 Out-File can insert soft line wraps.
    """
    stripped = text.lstrip("\ufeff \r\n\t")
    try:
        whole = json.loads(stripped)
    except (ValueError, json.JSONDecodeError):
        whole = None
    if _is_result_envelope(whole):
        return whole, "COMPLETE_JSON"

    # Claude --output-format stream-json and noisy CLI logs can contain
    # multiple complete top-level JSON objects, one per line.
    matches: list[dict[str, Any]] = []
    lines = [line for line in text.splitlines() if line.strip()]
    json_lines_only = bool(lines)
    for line in lines:
        try:
            frame = json.loads(line.lstrip("\ufeff \r\n\t"))
        except (ValueError, json.JSONDecodeError):
            json_lines_only = False
            break
        if not isinstance(frame, dict):
            json_lines_only = False
            break
        if _is_result_envelope(frame):
            matches.append(frame)
    # A non-JSON prefix (for example PowerShell NativeCommandError) means the
    # recovered payload is embedded/untrusted, even if a later line is valid.
    if json_lines_only and matches:
        return matches[-1], "JSON_LINES"

    # Native stderr can prepend non-JSON material. Locate complete result
    # objects in that case, but do not grant success from embedded objects.
    candidates: list[dict[str, Any]] = []
    for opening in list(re.finditer(r"\{", text))[-1024:]:
        try:
            frame, _ = _DECODER.raw_decode(text[opening.start():])
        except (ValueError, json.JSONDecodeError):
            continue
        if _is_result_envelope(frame):
            candidates.append(frame)
    if candidates:
        return candidates[-1], "EMBEDDED_JSON_UNTRUSTED"

    # Conservative salvage for *old* WinPS 5.1 Out-File wrapped stdout.
    # Never promote a recovered envelope to successful implementation.
    if len(text) <= 100000:
        joined = "".join(text.splitlines()).lstrip("\ufeff \r\n\t")
        try:
            salvaged = json.loads(joined)
        except (ValueError, json.JSONDecodeError):
            salvaged = None
        if _is_result_envelope(salvaged):
            return salvaged, "REFLOWED_JSON_UNTRUSTED"
    return None, "UNPARSEABLE"


def classify(text: str, *, log_bytes: int | None = None) -> dict[str, Any]:
    payload, parse_mode = _get_result(text)
    report: dict[str, Any] = {
        "apiVersion": API,
        "type": "CLAUDE_PRINT_RESULT",
        "result_present": payload is not None,
        "parse_mode": parse_mode,
        "log_lines": len(text.splitlines()),
        "has_type_result_marker": bool(re.search(r'"type"\s*:\s*"result"', text)),
        "has_is_error_marker": bool(re.search(r'"is_error"\s*:', text)),
        "has_subtype_marker": bool(re.search(r'"subtype"\s*:', text)),
        "subtype": None,
        "is_error": None,
        "verified_success": False,
        "contradictory_success_envelope": False,
        "error_class": "RESULT_UNAVAILABLE",
        "has_nonempty_result_text": False,
        "has_error_array": False,
        "num_turns": None,
        "duration_ms": None,
        "duration_api_ms": None,
        "total_cost_usd_estimated": None,
        "input_tokens": None,
        "output_tokens": None,
        "raw_output_exposed": False,
        "provider_call_proven": False,
        "log_bytes": log_bytes,
    }
    if payload is None:
        return report
    subtype = _word(payload.get("subtype"))
    is_error = payload.get("is_error")
    report["subtype"] = subtype
    report["is_error"] = is_error if type(is_error) is bool else None
    report["num_turns"] = _number(payload.get("num_turns"), max_value=100000)
    report["duration_ms"] = _number(payload.get("duration_ms"))
    report["duration_api_ms"] = _number(payload.get("duration_api_ms"))
    report["total_cost_usd_estimated"] = _number(payload.get("total_cost_usd"), max_value=1000000)
    usage = payload.get("usage")
    if isinstance(usage, dict):
        report["input_tokens"] = _number(usage.get("input_tokens"))
        report["output_tokens"] = _number(usage.get("output_tokens"))
    errors = payload.get("errors")
    pieces: list[str] = []
    result = payload.get("result")
    if isinstance(result, str):
        report["has_nonempty_result_text"] = bool(result.strip())
        pieces.append(result[:30000])
    if isinstance(errors, list):
        report["has_error_array"] = bool(errors)
        for error in errors[:16]:
            if isinstance(error, str):
                pieces.append(error[:2000])
            elif isinstance(error, dict):
                # Any nested error text remains LOCAL; only known categories leave this process.
                for field in ("message", "code", "type"):
                    if isinstance(error.get(field), str):
                        pieces.append(error[field][:2000])
    for key in ("api_error_type", "api_error_origin", "error"):
        value = payload.get(key)
        if isinstance(value, str):
            pieces.append(value[:2000])
    text_to_classify = "\n".join(pieces)
    report["contradictory_success_envelope"] = subtype == "success" and is_error is True
    if is_error is False and subtype == "success" and parse_mode in {"COMPLETE_JSON", "JSON_LINES"}:
        report["verified_success"] = True
        report["error_class"] = "NONE"
    else:
        report["error_class"] = ("CLAUDE_REPORTED_ERROR" if is_error is True else
                                 "UNTRUSTED_RECOVERED_RESULT" if is_error is False and subtype == "success" else
                                 "INCOMPLETE_OR_UNKNOWN_RESULT")
        for name, expression in _TAGS:
            if re.search(expression, text_to_classify, re.I):
                report["error_class"] = name
                break
        if report["error_class"] == "CLAUDE_REPORTED_ERROR" and re.search(r"\bapi error\b", text_to_classify, re.I):
            report["error_class"] = "API_ERROR_UNCLASSIFIED"
        if report["error_class"] == "CLAUDE_REPORTED_ERROR" and subtype in {
            "error_max_turns", "error_during_execution", "error_max_budget_usd",
            "error_context_window", "error_max_structured_output_retries",
        }:
            report["error_class"] = "CLAUDE_RESULT_" + subtype.upper()
    # Usage fields demonstrate tokens reported by the CLI, not actual billing.
    if (report["input_tokens"] or 0) > 0 or (report["output_tokens"] or 0) > 0:
        report["provider_call_proven"] = True
    return report


def inspect(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.is_symlink():
        result = classify("")
        result["error_class"] = "LOG_FILE_MISSING_OR_SYMLINK"
        return result
    size = path.stat().st_size
    if size > MAX_BYTES:
        result = classify("", log_bytes=size)
        result["error_class"] = "LOG_SIZE_LIMIT"
        return result
    # PowerShell 5.1 Out-File -Encoding UTF8 emits UTF-8 BOM.
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return classify(text, log_bytes=size)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Classify Claude result without printing private text or invoking models")
    p.add_argument("--log", required=True, type=Path)
    args = p.parse_args(argv)
    print(json.dumps(inspect(args.log), ensure_ascii=False, sort_keys=True))
    # This command is a forensic reader. It returns 0 even if result is error,
    # because the caller consumes verified_success/error_class separately.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
