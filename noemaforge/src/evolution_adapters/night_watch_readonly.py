#!/usr/bin/env python3
"""
=== NoemaForge File Header ===
File: noemaforge/src/evolution_adapters/night_watch_readonly.py
Zone: evolution/control-plane
Version: 0.33.0
Created: 2026-11-30
Modified: 2026-11-30
Purpose: Project a bounded NWEV21 offline probe into blocked NF Evolution previews.
Inputs: Untrusted offline probe JSON and separately supplied run timestamp.
Outputs: Candidate-only EvolutionWorkItem and EvolutionReleaseGateResult previews.
Side effects: None; no filesystem, subprocess, providers, Git, network or events.
Tests: noemaforge/tests/test_nwev_night_watch_readonly.py
Notes: Input fields remain UNVERIFIED_CLAIMS until separately attested. Never emit native evidence.
=== End NoemaForge File Header ===
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from evolution_execution_contracts_runtime import (
    API_VERSION,
    PROVENANCE,
    validate_contract_doc,
)

PINNED_RUN = "NWEV21-20261123T130839Z-2100f6c96"
PINNED_SHA = "ab12cb61959066fe3f5b7ad12360e497441fabd1"
FROZEN_TEST_COUNT = 574

REQUIRED_BLOCKERS = frozenset({
    "NATIVE_ROUTER_AND_OBSERVER_ABSENT_AT_PINNED_NF_BASE",
    "INDEPENDENT_REVIEW_AND_CODERABBIT_LIVE_EVIDENCE_ABSENT",
    "TOOLPROXY_EPOCH_CAPABILITY_AND_EXCLUSIVE_LEASE_UNVERIFIED",
    "GENERATED_TEST_SANDBOX_UNVERIFIED",
    "NATIVE_E2E_AND_ARCHITECTURE_APPROVAL_PENDING",
    "DEBIAN_TARGET_ACCEPTANCE_UNAVAILABLE",
})
REQUIRED_ROUTE_BLOCKERS = frozenset({
    "CODERABBIT_REQUIRED_UNAVAILABLE",
    "GIT_HELPER_UNAVAILABLE",
    "IMPLEMENTER_UNAVAILABLE",
    "PERSONA_NOT_CONFIGURED",
})
NOT_EMITTED = frozenset({
    "EvolutionRun",
    "EvolutionEvent",
    "EvolutionAgentRequest",
    "EvolutionAgentResult",
    "EvolutionResourceLease",
    "EvolutionMutationEvidence",
    "EvolutionIndependentReviewEvidence",
})
FORBIDDEN = [
    "model_invoke",
    "apply",
    "commit",
    "push",
    "merge",
    "release",
    "epoch_switch",
]


def _strict_str_set(value: Any) -> set[str] | None:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        return None
    if len(set(value)) != len(value):
        return None
    return set(value)


def _valid_timestamp(value: Any) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.tzinfo is not None and dt.utcoffset() is not None
    except ValueError:
        return False


def project_nwev21_offline_probe(
    probe: Mapping[str, Any] | None, *, source_run_created_at: str
) -> dict[str, Any]:
    """Fail closed: generate only two blocked, non-persisted contract previews.

    The caller MUST attest the run, source checksum and provenance separately.
    A matching JSON payload by itself never authorizes or proves any native action.
    """
    failures: list[str] = []
    data = probe if isinstance(probe, Mapping) else {}
    expected = {
        "ok": True,
        "action": "infra01-offline-contract-probe",
        "run_id": PINNED_RUN,
        "approved_sha": PINNED_SHA,
        "parent_pin_verified": True,
        "frozen_tests_verified": FROZEN_TEST_COUNT,
        "external_lab": True,
        "no_writes": True,
        "native_night_watch_routing_sealed_reference": True,
        "dev_iterations_accepted": 0,
        "model_calls_authorized": 0,
        "native_runtime_connected": False,
        "release": "BLOCKED",
        "publication": False,
        "next": "NWEV-INFRA-01_NATIVE_ADAPTER_IMPLEMENTATION",
    }
    for key, value in expected.items():
        # bool is an int in Python. Require exact type, not only equality.
        if key not in data or type(data[key]) is not type(value) or data[key] != value:
            failures.append("PROBE_INVARIANT_INVALID:" + key)

    routing = data.get("routing_simulation_no_provider_evidence")
    if not isinstance(routing, Mapping):
        failures.append("ROUTING_EVIDENCE_MISSING")
    else:
        for key, value in (
            ("coderabbit_required", True),
            ("review_gate_pass", False),
            ("route", "LOCAL_REVIEW_CODE_BLOCK"),
        ):
            if type(routing.get(key)) is not type(value) or routing.get(key) != value:
                failures.append("ROUTING_INVARIANT_INVALID:" + key)
        route_blockers = _strict_str_set(routing.get("blockers"))
        if route_blockers is None or not REQUIRED_ROUTE_BLOCKERS.issubset(route_blockers):
            failures.append("ROUTING_BLOCKERS_NOT_PROVEN")

    preview = data.get("nf_evolution_preview_validation")
    if not isinstance(preview, Mapping):
        failures.append("PREVIEW_EVIDENCE_MISSING")
    else:
        if _strict_str_set(preview.get("validated_kinds")) != {
            "EvolutionWorkItem", "EvolutionReleaseGateResult"
        }:
            failures.append("PREVIEW_KINDS_INVALID")
        if preview.get("method") != "conservative_schema_subset_stdlib":
            failures.append("PREVIEW_VALIDATOR_UNEXPECTED")
        if preview.get("status") != "PREVIEW_ONLY_NOT_PERSISTED_NATIVE_EVENTS":
            failures.append("PREVIEW_CLAIM_UNSAFE")
        if _strict_str_set(preview.get("not_emitted_due_to_missing_evidence")) != NOT_EMITTED:
            failures.append("MISSING_EVIDENCE_KINDS_INVALID")

    remaining = _strict_str_set(data.get("remaining_blockers"))
    if remaining is None or not REQUIRED_BLOCKERS.issubset(remaining):
        failures.append("REMAINING_BLOCKERS_INCOMPLETE")
    if not _valid_timestamp(source_run_created_at):
        failures.append("RUN_TIMESTAMP_NOT_ATTESTED_OR_INVALID")

    envelope: dict[str, Any] = {
        "kind": "NWEVOfflineProjectionCandidate",
        "run_id": PINNED_RUN,
        "status": "BLOCKED",
        "evidence_level": "UNVERIFIED_INPUT_CLAIMS",
        "native_runtime_connected": False,
        "emitted_native_events": False,
        "model_calls_authorized": 0,
        "dev_iterations_accepted": 0,
        "execution_authorized": False,
        "release": "BLOCKED",
        "publication": False,
        "ok": False,
        "failures": failures,
        "preview_contracts": [],
    }
    if failures:
        return envelope

    work_item: dict[str, Any] = {
        "apiVersion": API_VERSION,
        "kind": "EvolutionWorkItem",
        "work_item_id": "NWEV-INFRA-01",
        "run_id": PINNED_RUN,
        "status": "blocked",
        "provenance": PROVENANCE,
        "objective": "NF-native adapter integration requires independently verified runtime gates",
        "requires_operator_approval": True,
        "toolproxy_required": True,
        "allowed_actions": [],
        "forbidden_actions": list(FORBIDDEN),
    }
    gate: dict[str, Any] = {
        "apiVersion": API_VERSION,
        "kind": "EvolutionReleaseGateResult",
        "gate_id": "NWEV21-NATIVE-INTEGRATION-BLOCKED",
        "run_id": PINNED_RUN,
        "created_at": source_run_created_at,
        "provenance": PROVENANCE,
        "gate_type": "manual",
        "status": "blocked",
        "operator_approved": False,
        "evidence_refs": [],
        "failures": sorted(remaining),
    }
    for doc in (work_item, gate):
        errors = validate_contract_doc(doc)
        if errors:
            envelope["failures"].extend("NF_CONTRACT:" + e for e in errors)
    if envelope["failures"]:
        return envelope

    envelope["ok"] = True  # candidate shape only, NOT authorization
    envelope["preview_contracts"] = [work_item, gate]
    return envelope
