"""Negative/fail-closed tests for the NWEV21 read-only external probe projection."""
import copy
import importlib.util
import pathlib
import unittest

MODULE = pathlib.Path(__file__).resolve().parents[1] / "src/evolution_adapters/nwev21_readonly.py"
spec = importlib.util.spec_from_file_location("nwev21_readonly", MODULE)
adapter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(adapter)
RUN = "NWEV21-20261123T130839Z-2100f6c96"
SHA = "ab12cb61959066fe3f5b7ad12360e497441fabd1"


def fixture():
    return {
        "ok": True, "action": "infra01-offline-contract-probe", "run_id": RUN,
        "approved_sha": SHA, "parent_pin_verified": True, "frozen_tests_verified": 574,
        "external_lab": True, "no_writes": True,
        "native_night_watch_routing_sealed_reference": True,
        "routing_simulation_no_provider_evidence": {
            "coderabbit_required": True, "review_gate_pass": False,
            "route": "LOCAL_REVIEW_CODE_BLOCK",
            "blockers": list(adapter.REQUIRED_ROUTE_BLOCKERS)},
        "nf_evolution_preview_validation": {
            "validated_kinds": ["EvolutionWorkItem", "EvolutionReleaseGateResult"],
            "status": "PREVIEW_ONLY_NOT_PERSISTED_NATIVE_EVENTS",
            "method": "conservative_schema_subset_stdlib",
            "not_emitted_due_to_missing_evidence": ["EvolutionRun", "EvolutionEvent",
                "EvolutionAgentRequest", "EvolutionAgentResult", "EvolutionResourceLease",
                "EvolutionMutationEvidence", "EvolutionIndependentReviewEvidence"]},
        "remaining_blockers": list(adapter.REQUIRED_BLOCKERS),
        "dev_iterations_accepted": 0, "model_calls_authorized": 0,
        "native_runtime_connected": False, "release": "BLOCKED", "publication": False,
    }


class ReadOnlyProjectionTests(unittest.TestCase):
    def project(self, payload):
        return adapter.project_probe(payload, expected_run_id=RUN, expected_sha=SHA)

    def test_blocks_and_does_not_emit(self):
        result = self.project(fixture())
        self.assertEqual([x["kind"] for x in result["documents"]], ["EvolutionWorkItem", "EvolutionReleaseGateResult"])
        self.assertEqual([x["status"] for x in result["documents"]], ["blocked", "blocked"])
        self.assertFalse(result["native_events_emitted"])
        self.assertEqual(result["model_calls_authorized"], 0)
        self.assertEqual(result["source_frozen_test_files"], 574)

    def test_rejects_bad_claims(self):
        cases = [
            ("ok", False), ("action", "evolution-run"), ("run_id", "wrong"),
            ("approved_sha", "wrong"), ("parent_pin_verified", False),
            ("frozen_tests_verified", 0), ("frozen_tests_verified", True),
            ("external_lab", False), ("no_writes", False),
            ("native_runtime_connected", True), ("release", "PASS"),
            ("publication", True), ("model_calls_authorized", 1),
            ("dev_iterations_accepted", 1), ("dev_iterations_accepted", False),
            ("model_calls_authorized", False),
            ("native_night_watch_routing_sealed_reference", False),
        ]
        for field, value in cases:
            with self.subTest(field=field, value=value):
                payload = fixture()
                payload[field] = value
                with self.assertRaises(ValueError):
                    self.project(payload)

    def test_rejects_review_optimism(self):
        for field, value in [("review_gate_pass", True), ("coderabbit_required", False), ("route", "LOCAL_REVIEW_GATE_PASS")]:
            with self.subTest(field=field):
                payload = fixture()
                payload["routing_simulation_no_provider_evidence"][field] = value
                with self.assertRaises(ValueError):
                    self.project(payload)

    def test_rejects_missing_blockers_and_persisted_events(self):
        for blocker in adapter.REQUIRED_BLOCKERS:
            with self.subTest(blocker=blocker):
                payload = fixture()
                payload["remaining_blockers"].remove(blocker)
                with self.assertRaises(ValueError):
                    self.project(payload)
        payload = fixture()
        payload["nf_evolution_preview_validation"]["status"] = "PERSISTED"
        with self.assertRaises(ValueError):
            self.project(payload)

    def test_rejects_missing_routing_and_preview_evidence(self):
        for blocker in adapter.REQUIRED_ROUTE_BLOCKERS:
            payload = fixture()
            payload["routing_simulation_no_provider_evidence"]["blockers"].remove(blocker)
            with self.subTest(blocker=blocker), self.assertRaises(ValueError):
                self.project(payload)
        for field, value in [("method", "unknown"),
                             ("not_emitted_due_to_missing_evidence", []),
                             ("validated_kinds", "EvolutionWorkItem")]:
            payload = fixture()
            payload["nf_evolution_preview_validation"][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.project(payload)

    def test_no_mutation(self):
        payload = fixture()
        original = copy.deepcopy(payload)
        self.project(payload)
        self.assertEqual(payload, original)


if __name__ == "__main__":
    unittest.main()
