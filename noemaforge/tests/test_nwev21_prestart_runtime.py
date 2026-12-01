"""Fail-closed prestart verification: tests use only temporary local fixtures."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import nwev21_prestart_runtime as prestart
from test_nwev21_readonly import RUN, SHA, fixture


class NWEV21PrestartTests(unittest.TestCase):
    def test_controller_observation_is_not_trust(self):
        with tempfile.TemporaryDirectory() as td:
            state = prestart.inspect_local_controllers(Path(td) / "missing.sock")
            self.assertFalse(state["toolproxy_unix_socket_observed"])
            self.assertFalse(state["exclusive_lease_verified"])
            self.assertFalse(state["toolproxy_epoch_capability_verified"])
            self.assertFalse(state["sandbox_confinement_verified"])

    def test_missing_source_is_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            result = prestart.inspect_source(Path(td), SHA)
            self.assertFalse(result["ok"])
            self.assertIn("git_status_unavailable", result["failures"])
            self.assertTrue(any(x.startswith("source_missing:") for x in result["failures"]))

    def test_valid_offline_projection_does_not_authorize_launch(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            probe = root / "probe.json"
            probe.write_text(json.dumps(fixture()), encoding="utf-8")
            with mock.patch.object(prestart, "inspect_source", return_value={"ok": True, "failures": [], "repo": str(root)}):
                report = prestart.assess(repo=root, run_dir=root, probe_path=probe, expected_run_id=RUN, approved_sha=SHA)
            self.assertEqual(report["status"], "BLOCKED")
            self.assertEqual(report["model_calls_authorized"], 0)
            self.assertFalse(report["native_execution_started"])
            self.assertTrue(report["gates"]["A2_native_preview_contract_validation"])
            for gate in ("A3_independent_live_review", "A4_toolproxy_epoch_capability_and_lease",
                         "A5_generated_test_sandbox", "A6_native_e2e_and_target_acceptance",
                         "A7_release_publication"):
                self.assertFalse(report["gates"][gate], gate)

    def test_forged_review_and_model_claims_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            payload = fixture()
            payload["routing_simulation_no_provider_evidence"]["review_gate_pass"] = True
            payload["model_calls_authorized"] = 20
            probe = root / "forged.json"
            probe.write_text(json.dumps(payload), encoding="utf-8")
            with mock.patch.object(prestart, "inspect_source", return_value={"ok": True, "failures": [], "repo": str(root)}):
                report = prestart.assess(repo=root, run_dir=root, probe_path=probe, expected_run_id=RUN, approved_sha=SHA)
            self.assertEqual(report["status"], "BLOCKED")
            self.assertFalse(report["gates"]["A2_native_preview_contract_validation"])
            self.assertIn("offline_probe_invalid:ValueError", report["failures"])

    def test_native_routing_rejects_extra_unobserved_blocker(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            payload = fixture()
            payload["routing_simulation_no_provider_evidence"]["blockers"].append("UNVERIFIED_EXTRA")
            probe = root / "probe.json"
            probe.write_text(json.dumps(payload), encoding="utf-8")
            with mock.patch.object(prestart, "inspect_source", return_value={"ok": True, "failures": [], "repo": str(root)}):
                report = prestart.assess(repo=root, run_dir=root, probe_path=probe,
                                         expected_run_id=RUN, approved_sha=SHA)
            self.assertEqual(report["status"], "BLOCKED")
            self.assertFalse(report["gates"]["A2_native_preview_contract_validation"])
            self.assertIn("native_routing_simulation_mismatch", report["failures"])

    def test_missing_run_remains_blocked(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with mock.patch.object(prestart, "inspect_source", return_value={"ok": True, "failures": [], "repo": str(root)}):
                report = prestart.assess(repo=root, run_dir=root / "not-exist", probe_path=root / "none.json",
                                         expected_run_id=RUN, approved_sha=SHA)
            self.assertFalse(report["gates"]["A1_existing_run_and_probe"])
            self.assertEqual(report["status"], "BLOCKED")

    def test_no_start_arg_or_success_exit(self):
        with self.assertRaises(SystemExit) as caught:
            prestart.main(["--start"])
        self.assertEqual(caught.exception.code, 2)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            path = root / "p.json"
            path.write_text(json.dumps(fixture()), encoding="utf-8")
            with mock.patch.object(prestart, "inspect_source", return_value={"ok": True, "failures": [], "repo": str(root)}):
                with mock.patch("builtins.print"):
                    rc = prestart.main(["--repo", str(root), "--run-dir", str(root),
                                        "--probe-json", str(path), "--approved-sha", SHA,
                                        "--run-id", RUN])
            self.assertEqual(rc, 2)


if __name__ == "__main__":
    unittest.main()
