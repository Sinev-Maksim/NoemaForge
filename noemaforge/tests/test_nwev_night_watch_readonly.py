#!/usr/bin/env python3
"""
=== NoemaForge File Header ===
File: noemaforge/tests/test_nwev_night_watch_readonly.py
Zone: release/package
Version: 0.33.0
Created: 2026-11-30
Modified: 2026-11-30
Purpose: Cover fail-closed read-only projection of an existing NWEV21 offline probe.
Inputs: Synthetic JSON-shaped probe fixtures, not a live run or provider.
Outputs: unittest verdicts.
Side effects: None.
Tests: python noemaforge/tests/test_nwev_night_watch_readonly.py
Notes: These tests DO NOT authorize a native run or attest operator evidence.
=== End NoemaForge File Header ===
"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from evolution_execution_contracts_runtime import validate_contract_doc
from evolution_adapters.night_watch_readonly import (
    PINNED_RUN,
    PINNED_SHA,
    project_nwev21_offline_probe,
)

TIMESTAMP = "2026-11-23T13:08:39Z"
REMAINING = [
    "NATIVE_ROUTER_AND_OBSERVER_ABSENT_AT_PINNED_NF_BASE",
    "INDEPENDENT_REVIEW_AND_CODERABBIT_LIVE_EVIDENCE_ABSENT",
    "TOOLPROXY_EPOCH_CAPABILITY_AND_EXCLUSIVE_LEASE_UNVERIFIED",
    "GENERATED_TEST_SANDBOX_UNVERIFIED",
    "NATIVE_E2E_AND_ARCHITECTURE_APPROVAL_PENDING",
    "DEBIAN_TARGET_ACCEPTANCE_UNAVAILABLE",
]


def synthetic_probe():
    return {
        "ok": True,
        "action": "infra01-offline-contract-probe",
        "run_id": PINNED_RUN,
        "approved_sha": PINNED_SHA,
        "parent_pin_verified": True,
        "frozen_tests_verified": 574,
        "external_lab": True,
        "no_writes": True,
        "native_night_watch_routing_sealed_reference": True,
        "routing_simulation_no_provider_evidence": {
            "coderabbit_required": True,
            "review_gate_pass": False,
            "route": "LOCAL_REVIEW_CODE_BLOCK",
            "blockers": [
                "CODERABBIT_REQUIRED_UNAVAILABLE",
                "GIT_HELPER_UNAVAILABLE",
                "IMPLEMENTER_UNAVAILABLE",
                "PERSONA_NOT_CONFIGURED",
            ],
        },
        "nf_evolution_preview_validation": {
            "validated_kinds": [
                "EvolutionWorkItem",
                "EvolutionReleaseGateResult",
            ],
            "method": "conservative_schema_subset_stdlib",
            "status": "PREVIEW_ONLY_NOT_PERSISTED_NATIVE_EVENTS",
            "not_emitted_due_to_missing_evidence": [
                "EvolutionRun",
                "EvolutionEvent",
                "EvolutionAgentRequest",
                "EvolutionAgentResult",
                "EvolutionResourceLease",
                "EvolutionMutationEvidence",
                "EvolutionIndependentReviewEvidence",
            ],
        },
        "remaining_blockers": list(REMAINING),
        "dev_iterations_accepted": 0,
        "model_calls_authorized": 0,
        "native_runtime_connected": False,
        "release": "BLOCKED",
        "publication": False,
        "next": "NWEV-INFRA-01_NATIVE_ADAPTER_IMPLEMENTATION",
    }


class ReadOnlyProjectionTests(unittest.TestCase):
    def project(self, payload=None, *, source_run_created_at=TIMESTAMP):
        return project_nwev21_offline_probe(
            synthetic_probe() if payload is None else payload,
            source_run_created_at=source_run_created_at,
        )

    def assert_no_authority(self, outcome):
        self.assertEqual("BLOCKED", outcome["status"])
        self.assertEqual("UNVERIFIED_INPUT_CLAIMS", outcome["evidence_level"])
        self.assertFalse(outcome["native_runtime_connected"])
        self.assertFalse(outcome["emitted_native_events"])
        self.assertFalse(outcome["execution_authorized"])
        self.assertEqual(0, outcome["model_calls_authorized"])
        self.assertEqual(0, outcome["dev_iterations_accepted"])
        self.assertFalse(outcome["publication"])
        self.assertEqual("BLOCKED", outcome["release"])

    def test_exact_pinned_probe_yields_only_two_blocked_previews(self):
        outcome = self.project()
        self.assertTrue(outcome["ok"], outcome)
        self.assert_no_authority(outcome)
        self.assertEqual(
            ["EvolutionWorkItem", "EvolutionReleaseGateResult"],
            [x["kind"] for x in outcome["preview_contracts"]],
        )
        for doc in outcome["preview_contracts"]:
            self.assertEqual([], validate_contract_doc(doc))
        work, gate = outcome["preview_contracts"]
        self.assertEqual([], work["allowed_actions"])
        self.assertEqual("blocked", work["status"])
        self.assertEqual("blocked", gate["status"])
        self.assertFalse(gate["operator_approved"])
        self.assertEqual([], gate["evidence_refs"])
        self.assertEqual(sorted(REMAINING), gate["failures"])

    def test_wrong_run_id_blocks_without_any_preview(self):
        payload = synthetic_probe()
        payload["run_id"] = "NWEV-OTHER"
        out = self.project(payload)
        self.assertFalse(out["ok"])
        self.assertEqual([], out["preview_contracts"])
        self.assert_no_authority(out)

    def test_sha_mismatch_blocks(self):
        payload = synthetic_probe()
        payload["approved_sha"] = "f" * 40
        self.assertFalse(self.project(payload)["ok"])

    def test_model_calls_cannot_be_forged(self):
        payload = synthetic_probe()
        payload["model_calls_authorized"] = 1
        self.assertFalse(self.project(payload)["ok"])

    def test_integer_does_not_substitute_for_bool(self):
        payload = synthetic_probe()
        payload["no_writes"] = 1
        self.assertFalse(self.project(payload)["ok"])

    def test_reviewer_gate_cannot_be_promoted(self):
        payload = synthetic_probe()
        payload["routing_simulation_no_provider_evidence"]["review_gate_pass"] = True
        self.assertFalse(self.project(payload)["ok"])

    def test_missing_coderabbit_blocker_fails_closed(self):
        payload = synthetic_probe()
        payload["routing_simulation_no_provider_evidence"]["blockers"].remove(
            "CODERABBIT_REQUIRED_UNAVAILABLE"
        )
        self.assertFalse(self.project(payload)["ok"])

    def test_native_runtime_flag_blocks(self):
        payload = synthetic_probe()
        payload["native_runtime_connected"] = True
        self.assertFalse(self.project(payload)["ok"])

    def test_missing_blocker_blocks(self):
        payload = synthetic_probe()
        payload["remaining_blockers"].remove(
            "GENERATED_TEST_SANDBOX_UNVERIFIED"
        )
        self.assertFalse(self.project(payload)["ok"])

    def test_review_evidence_cannot_be_invented(self):
        payload = synthetic_probe()
        payload["nf_evolution_preview_validation"]["not_emitted_due_to_missing_evidence"].remove(
            "EvolutionIndependentReviewEvidence"
        )
        self.assertFalse(self.project(payload)["ok"])

    def test_untrusted_probe_is_blocked(self):
        out = project_nwev21_offline_probe(None, source_run_created_at=TIMESTAMP)
        self.assertFalse(out["ok"])
        self.assert_no_authority(out)

    def test_invalid_or_naive_timestamp_blocks(self):
        for value in ("invalid", "2026-11-23T13:08:39", ""):
            with self.subTest(value=value):
                out = self.project(source_run_created_at=value)
                self.assertFalse(out["ok"])
                self.assert_no_authority(out)

    def test_duplicate_blockers_fail_closed(self):
        payload = synthetic_probe()
        payload["remaining_blockers"].append(payload["remaining_blockers"][0])
        self.assertFalse(self.project(payload)["ok"])

    def test_extra_caller_claims_never_promote_to_native(self):
        payload = synthetic_probe()
        payload.update({
            "operator_approved": True,
            "epoch_verified": True,
            "exclusive_lease": True,
            "github_review": "approved",
        })
        out = self.project(payload)
        self.assertTrue(out["ok"])
        self.assert_no_authority(out)

    def test_execution_does_not_read_write_or_spawn_processes(self):
        with mock.patch("builtins.open", side_effect=AssertionError("unexpected IO")), (
            mock.patch("subprocess.run", side_effect=AssertionError("unexpected process"))
        ):
            out = self.project()
        self.assertTrue(out["ok"])
        self.assert_no_authority(out)


if __name__ == "__main__":
    unittest.main()
