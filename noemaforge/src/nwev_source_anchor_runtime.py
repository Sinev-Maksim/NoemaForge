#!/usr/bin/env python3
"""
=== NoemaForge File Header ===
File: noemaforge/src/nwev_source_anchor_runtime.py
Zone: evolution/control-plane
Version: 0.33.0
Created: 2026-11-29
Modified: 2026-11-29
Purpose: DEV-012 pure offline source/mode preflight. Never authorizes execution.
Inputs: Caller-supplied source/ref/mode claims. The source SHA MUST be verified separately.
Outputs: Candidate-only, fail-closed JSON-compatible plan.
Side effects: None. No subprocess, Git changes, provider calls, or network.
Tests: noemaforge/tests/test_nwev_source_anchor_runtime.py
Notes: This candidate is NOT NF-native approval or an accepted DEV iteration.
=== End NoemaForge File Header ===
"""
from __future__ import annotations

import re
from typing import Any, Mapping

EXTERNAL_OPERATOR_LAB = "EXTERNAL_OPERATOR_LAB"
NF_NATIVE = "NF_NATIVE"
LAB_APPROVED_SHA = "ab12cb61959066fe3f5b7ad12360e497441fabd1"
_SHA = re.compile(r"[0-9a-f]{40}", re.ASCII)


def evaluate_source_anchor(candidate: Mapping[str, Any] | None) -> dict[str, Any]:
    """Evaluate an UNTRUSTED source/mode claim without granting any authority.

    Exact SHA equality is a necessary planning condition, never independent
    Git ancestry, operator approval, ToolProxy, epoch, reviewer or sandbox proof.
    NF_NATIVE remains blocked until those real gates are wired and verified.
    """
    data = candidate if isinstance(candidate, Mapping) else {}
    mode = data.get("execution_mode")
    observed = data.get("observed_git_sha")
    approved = data.get("approved_git_sha")
    blockers: list[str] = []

    if mode not in (EXTERNAL_OPERATOR_LAB, NF_NATIVE):
        blockers.append("EXECUTION_MODE_NOT_EXPLICIT_OR_INVALID")
    for field, value in (("OBSERVED_GIT_SHA", observed), ("APPROVED_GIT_SHA", approved)):
        if not isinstance(value, str) or _SHA.fullmatch(value) is None:
            blockers.append(field + "_NOT_EXACT_40_HEX")

    if isinstance(observed, str) and isinstance(approved, str):
        if _SHA.fullmatch(observed) and _SHA.fullmatch(approved) and observed != approved:
            blockers.append("SOURCE_PIN_MISMATCH")

    if mode == EXTERNAL_OPERATOR_LAB and approved != LAB_APPROVED_SHA:
        blockers.append("LAB_APPROVAL_IS_SCOPED_TO_ORIGINAL_BASE_ONLY")

    if mode == NF_NATIVE:
        blockers.append("NF_NATIVE_OPERATOR_AND_RUNTIME_GATES_NOT_PROVEN")

    candidate_valid = not blockers and mode == EXTERNAL_OPERATOR_LAB
    return {
        "apiVersion": "nwev.source-anchor-candidate/v1",
        "kind": "NWEVSourceAnchorCandidate",
        "evidence_level": "UNVERIFIED_INPUT_CLAIMS",
        "execution_mode": mode if mode in (EXTERNAL_OPERATOR_LAB, NF_NATIVE) else None,
        "observed_git_sha": observed if isinstance(observed, str) and _SHA.fullmatch(observed) else None,
        "approved_git_sha": approved if isinstance(approved, str) and _SHA.fullmatch(approved) else None,
        "candidate_valid": candidate_valid,
        "status": "PROPOSED_LAB_ANCHOR_ONLY" if candidate_valid else "BLOCKED",
        "blockers": blockers,
        "native_runtime_connected": False,
        "model_calls_authorized": 0,
        "dev_iterations_accepted": 0,
        "execution_authorized": False,
        "release": "BLOCKED",
        "publication": False,
    }
