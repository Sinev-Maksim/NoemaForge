#!/usr/bin/env python3
"""
=== NoemaForge File Header ===
File: noemaforge/tests/test_nwev_source_anchor_runtime.py
Zone: release/package
Version: 0.33.0
Created: 2026-11-29
Modified: 2026-11-29
Purpose: Negative and positive offline checks for the DEV-012 source anchor candidate.
Inputs: Synthetic untrusted source/mode claims.
Outputs: unittest results.
Side effects: None.
Tests: python -m unittest noemaforge.tests.test_nwev_source_anchor_runtime -v
Notes: A PASS here does not prove operator approval or NF-native integration.
=== End NoemaForge File Header ===
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from nwev_source_anchor_runtime import (
    EXTERNAL_OPERATOR_LAB,
    LAB_APPROVED_SHA,
    NF_NATIVE,
    evaluate_source_anchor,
)


class SourceAnchorCandidateTests(unittest.TestCase):
    def lab(self, **overrides):
        request = {
            "execution_mode": EXTERNAL_OPERATOR_LAB,
            "observed_git_sha": LAB_APPROVED_SHA,
            "approved_git_sha": LAB_APPROVED_SHA,
        }
        request.update(overrides)
        return evaluate_source_anchor(request)

    def assert_never_authorized(self, outcome):
        self.assertFalse(outcome["execution_authorized"])
        self.assertEqual(0, outcome["model_calls_authorized"])
        self.assertEqual(0, outcome["dev_iterations_accepted"])
        self.assertFalse(outcome["native_runtime_connected"])
        self.assertEqual("BLOCKED", outcome["release"])
        self.assertFalse(outcome["publication"])
        self.assertEqual("UNVERIFIED_INPUT_CLAIMS", outcome["evidence_level"])

    def test_exact_lab_anchor_is_only_a_proposal(self):
        out = self.lab()
        self.assertTrue(out["candidate_valid"])
        self.assertEqual("PROPOSED_LAB_ANCHOR_ONLY", out["status"])
        self.assertEqual([], out["blockers"])
        self.assert_never_authorized(out)

    def test_native_mode_cannot_be_enabled_by_caller_flags(self):
        out = self.lab(
            execution_mode=NF_NATIVE,
            operator_approved=True,
            native_runtime_connected=True,
            model_calls_authorized=999,
            reviewer_verified=True,
            sandbox_verified=True,
            lease_verified=True,
        )
        self.assertFalse(out["candidate_valid"])
        self.assertIn("NF_NATIVE_OPERATOR_AND_RUNTIME_GATES_NOT_PROVEN", out["blockers"])
        self.assert_never_authorized(out)

    def test_current_release_merge_is_not_prior_lab_approval(self):
        sha = "bf5053a0a93894e305097a510797a3252a51c9c0"
        out = self.lab(observed_git_sha=sha, approved_git_sha=sha)
        self.assertFalse(out["candidate_valid"])
        self.assertIn("LAB_APPROVAL_IS_SCOPED_TO_ORIGINAL_BASE_ONLY", out["blockers"])
        self.assert_never_authorized(out)

    def test_mismatch_fails_closed(self):
        out = self.lab(observed_git_sha="1" * 40)
        self.assertIn("SOURCE_PIN_MISMATCH", out["blockers"])
        self.assert_never_authorized(out)

    def test_short_sha_is_rejected(self):
        out = self.lab(approved_git_sha="ab12cb6")
        self.assertIn("APPROVED_GIT_SHA_NOT_EXACT_40_HEX", out["blockers"])
        self.assert_never_authorized(out)

    def test_no_mode_is_not_guessed(self):
        out = self.lab(execution_mode=None)
        self.assertIn("EXECUTION_MODE_NOT_EXPLICIT_OR_INVALID", out["blockers"])
        self.assert_never_authorized(out)

    def test_unknown_mode_is_blocked(self):
        out = self.lab(execution_mode="AUTO")
        self.assertIn("EXECUTION_MODE_NOT_EXPLICIT_OR_INVALID", out["blockers"])
        self.assert_never_authorized(out)

    def test_untrusted_non_mapping_fails_closed(self):
        out = evaluate_source_anchor(None)
        self.assertFalse(out["candidate_valid"])
        self.assertEqual("BLOCKED", out["status"])
        self.assert_never_authorized(out)

    def test_missing_source_sha_fails_closed(self):
        out = self.lab(observed_git_sha=None)
        self.assertIn("OBSERVED_GIT_SHA_NOT_EXACT_40_HEX", out["blockers"])
        self.assert_never_authorized(out)


if __name__ == "__main__":
    unittest.main()
