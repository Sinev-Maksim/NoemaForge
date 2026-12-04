#!/usr/bin/env python3
"""Read-only projection of an external NWEV21 probe into blocked NF Evolution previews.

This adapter never executes code, calls providers, writes events, or grants approval.
Its output is non-authoritative; trust and native validation must happen elsewhere.
"""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

API_VERSION = "noemaforge.evolution-execution/v1"
PROVENANCE = "UAT request findings resolution"
EXPECTED_ACTION = "infra01-offline-contract-probe"
REQUIRED_ROUTE_BLOCKERS = (
    "CODERABBIT_REQUIRED_UNAVAILABLE",
    "GIT_HELPER_UNAVAILABLE",
    "IMPLEMENTER_UNAVAILABLE",
    "PERSONA_NOT_CONFIGURED",
)
REQUIRED_BLOCKERS = (
    "NATIVE_ROUTER_AND_OBSERVER_ABSENT_AT_PINNED_NF_BASE",
    "INDEPENDENT_REVIEW_AND_CODERABBIT_LIVE_EVIDENCE_ABSENT",
    "TOOLPROXY_EPOCH_CAPABILITY_AND_EXCLUSIVE_LEASE_UNVERIFIED",
    "GENERATED_TEST_SANDBOX_UNVERIFIED",
    "NATIVE_E2E_AND_ARCHITECTURE_APPROVAL_PENDING",
    "DEBIAN_TARGET_ACCEPTANCE_UNAVAILABLE",
)


def project_probe(probe: Mapping[str, Any], *, expected_run_id: str, expected_sha: str) -> dict[str, Any]:
    """Produce blocked preview docs; never promote an external probe to native proof."""
    if not isinstance(probe, Mapping) or not expected_run_id or not expected_sha:
        raise ValueError("invalid_probe_or_pin")
    if not re.fullmatch(r"[0-9a-f]{40}", expected_sha):
        raise ValueError("invalid_exact_sha")
    if not re.fullmatch(r"NWEV21-(\d{8}T\d{6}Z)-[0-9a-f]+", expected_run_id):
        raise ValueError("invalid_run_id")
    if probe.get("action") != EXPECTED_ACTION:
        raise ValueError("wrong_probe_action")
    if probe.get("run_id") != expected_run_id or probe.get("approved_sha") != expected_sha:
        raise ValueError("probe_pin_mismatch")
    if probe.get("external_lab") is not True or probe.get("no_writes") is not True:
        raise ValueError("probe_not_readonly_external_lab")
    if probe.get("ok") is not True or probe.get("parent_pin_verified") is not True:
        raise ValueError("probe_integrity_not_verified")
    if type(probe.get("frozen_tests_verified")) is not int or probe["frozen_tests_verified"] < 1:
        raise ValueError("frozen_test_manifest_not_verified")
    routing = probe.get("routing_simulation_no_provider_evidence")
    if not isinstance(routing, Mapping):
        raise ValueError("routing_observation_missing")
    if routing.get("review_gate_pass") is not False or routing.get("coderabbit_required") is not True:
        raise ValueError("unexpected_review_gate_claim")
    if routing.get("route") != "LOCAL_REVIEW_CODE_BLOCK":
        raise ValueError("unexpected_routing_result")
    route_blockers = routing.get("blockers")
    if not isinstance(route_blockers, list) or not all(isinstance(b, str) for b in route_blockers):
        raise ValueError("invalid_routing_blockers")
    if not set(REQUIRED_ROUTE_BLOCKERS).issubset(route_blockers):
        raise ValueError("missing_routing_blockers")
    if probe.get("native_night_watch_routing_sealed_reference") is not True:
        raise ValueError("sealed_routing_reference_not_verified")
    observed = probe.get("remaining_blockers")
    if not isinstance(observed, list) or not all(isinstance(x, str) for x in observed):
        raise ValueError("invalid_blocker_list")
    missing = sorted(set(REQUIRED_BLOCKERS) - set(observed))
    if missing:
        raise ValueError("required_blocker_missing:" + ",".join(missing))
    if probe.get("native_runtime_connected") is not False or probe.get("release") != "BLOCKED":
        raise ValueError("native_or_release_claim_unexpected")
    if (probe.get("publication") is not False or type(probe.get("model_calls_authorized")) is not int
            or probe.get("model_calls_authorized") != 0):
        raise ValueError("unsafe_authorization_claim")
    if type(probe.get("dev_iterations_accepted")) is not int or probe.get("dev_iterations_accepted") != 0:
        raise ValueError("unexpected_iteration_count")
    previews = probe.get("nf_evolution_preview_validation")
    if not isinstance(previews, Mapping) or previews.get("status") != "PREVIEW_ONLY_NOT_PERSISTED_NATIVE_EVENTS":
        raise ValueError("native_event_persistence_not_disproved")
    if (not isinstance(previews.get("validated_kinds"), list) or
            set(previews["validated_kinds"]) != {"EvolutionWorkItem", "EvolutionReleaseGateResult"}):
        raise ValueError("preview_kinds_mismatch")
    if previews.get("method") != "conservative_schema_subset_stdlib":
        raise ValueError("preview_validation_method_unexpected")
    expected_unemitted = {"EvolutionRun", "EvolutionEvent", "EvolutionAgentRequest",
                          "EvolutionAgentResult", "EvolutionResourceLease",
                          "EvolutionMutationEvidence", "EvolutionIndependentReviewEvidence"}
    if (not isinstance(previews.get("not_emitted_due_to_missing_evidence"), list) or
            set(previews["not_emitted_due_to_missing_evidence"]) != expected_unemitted):
        raise ValueError("unemitted_events_mismatch")
    run_stamp = expected_run_id.split("-", 2)[1]
    try:
        created_at = datetime.strptime(run_stamp, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError("invalid_run_timestamp") from exc

    work_item = {
        "apiVersion": API_VERSION,
        "kind": "EvolutionWorkItem",
        "work_item_id": "NWEV-INFRA-01_NATIVE_ADAPTER_IMPLEMENTATION",
        "run_id": expected_run_id,
        "status": "blocked",
        "provenance": PROVENANCE,
        "objective": "Integrate NF-native Night Watch adapters with independent review and capability evidence",
        "requires_operator_approval": True,
        "toolproxy_required": True,
        "allowed_actions": ["read_only_inspection", "offline_contract_validation"],
        "forbidden_actions": ["model_invoke", "apply", "merge", "release", "publish", "bypass_toolproxy"],
    }
    gate = {
        "apiVersion": API_VERSION,
        "kind": "EvolutionReleaseGateResult",
        "gate_id": "nwev21-native-integration-gate",
        "run_id": expected_run_id,
        "created_at": created_at.isoformat().replace("+00:00", "Z"),  # Run timestamp, not observed provider evidence.
        "provenance": PROVENANCE,
        "gate_type": "automated",
        "status": "blocked",
        "operator_approved": False,
        "evidence_refs": [],
        "failures": sorted(set(observed)),
    }
    return {
        "mode": "EXTERNAL_OPERATOR_LAB_READ_ONLY",
        "classification": "UNTRUSTED_OPERATOR_PROBE_PREVIEW",
        "native_events_emitted": False,
        "native_runtime_connected": False,
        "model_calls_authorized": 0,
        "release": "BLOCKED",
        "source_frozen_test_files": probe["frozen_tests_verified"],
        "documents": [work_item, gate],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe-json", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--sha", required=True)
    args = parser.parse_args()
    # No output file option: stdout only, no execution hooks or imports from probe.
    raw = json.loads(args.probe_json.read_text(encoding="utf-8"))
    print(json.dumps(project_probe(raw, expected_run_id=args.run_id, expected_sha=args.sha), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
