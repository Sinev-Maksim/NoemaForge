#!/usr/bin/env python3
"""Read-only prestart diagnostics for NWEV21; no model, Git writes, or runtime launch.

This is NOT an authorization authority: even when source checks pass, native
review, ToolProxy/epoch/capability/lease, sandbox and Debian target attestations
must be obtained from their respective live control planes.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import socket
import stat
import subprocess
from pathlib import Path
from typing import Any

from evolution_adapters.nwev21_readonly import project_probe
import evolution_execution_contracts_runtime as native_contracts
import night_watch_routing_runtime as native_routing

SHA40 = re.compile(r"^[0-9a-f]{40}$")
REQUIRED_MODULES = (
    "noemaforge/src/night_watch_routing_runtime.py",
    "noemaforge/src/evolution_adapters/night_watch_readonly.py",
    "noemaforge/src/evolution_adapters/nwev21_readonly.py",
    "noemaforge/src/evolution_execution_contracts_runtime.py",
    "noemaforge/src/toolproxy.py",
    "noemaforge/src/epoch.py",
    "noemaforge/src/dev_team_runtime.py",
    "noemaforge/src/worktree_manager.py",
    "noemaforge/contracts/night_watch_routing.schema.json",
)
BLOCKERS = (
    "LIVE_CODERABBIT_AND_INDEPENDENT_EXACT_SHA_REVIEW_NOT_ATTESTED",
    "TOOLPROXY_EPOCH_CAPABILITY_AND_EXCLUSIVE_LEASE_NOT_ATTESTED",
    "GENERATED_TEST_SANDBOX_NOT_ATTESTED",
    "NATIVE_E2E_AND_ARCHITECTURE_APPROVAL_NOT_ATTESTED",
    "DEBIAN_TARGET_ACCEPTANCE_NOT_ATTESTED",
    "NEW_MODEL_CALLS_NOT_AUTHORIZED",
)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            text=True, capture_output=True, timeout=10, check=False,
        )
    except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
        return None


def inspect_source(repo: Path, approved_sha: str) -> dict[str, Any]:
    """Inspect an isolated checkout without changing Git or filesystem state."""
    repo = repo.resolve()
    missing = [p for p in REQUIRED_MODULES if not (repo / p).is_file()]
    missing.extend(
        f"noemaforge/contracts/{filename}"
        for filename in native_contracts.CONTRACT_KINDS.values()
        if not (repo / "noemaforge/contracts" / filename).is_file()
    )
    failures = [f"source_missing:{name}" for name in sorted(set(missing))]
    if not SHA40.fullmatch(approved_sha):
        failures.append("approved_sha_invalid")
    if not repo.is_dir():
        failures.append("repo_missing")
    else:
        status = _git(repo, "status", "--porcelain", "--untracked-files=normal")
        head = _git(repo, "rev-parse", "--verify", "HEAD")
        anc = _git(repo, "merge-base", "--is-ancestor", approved_sha, "HEAD")
        top = _git(repo, "rev-parse", "--show-toplevel")
        if not status or status.returncode != 0:
            failures.append("git_status_unavailable")
        elif status.stdout.strip():
            failures.append("repo_dirty_no_mutation_permitted")
        if not head or head.returncode != 0 or not SHA40.fullmatch(head.stdout.strip()):
            failures.append("git_head_unavailable")
        if not anc or anc.returncode != 0:
            failures.append("approved_sha_not_ancestor_of_head")
        if not top or top.returncode != 0 or Path(top.stdout.strip()).resolve() != repo:
            failures.append("repo_not_exact_git_toplevel")
    return {"ok": not failures, "failures": sorted(failures), "repo": str(repo)}


def inspect_local_controllers(socket_path: Path) -> dict[str, Any]:
    """Existence is observable; it is never sufficient capability proof."""
    try:
        sock = socket_path.stat()
        unix_socket_visible = bool(hasattr(socket, "AF_UNIX") and stat.S_ISSOCK(sock.st_mode))
    except OSError:
        unix_socket_visible = False
    return {
        "toolproxy_unix_socket_observed": unix_socket_visible,
        "sandbox_binary_available": bool(shutil.which("bwrap") or shutil.which("podman")),
        "toolproxy_epoch_capability_verified": False,
        "exclusive_lease_verified": False,
        "sandbox_confinement_verified": False,
    }


def assess(
    *, repo: Path, approved_sha: str, expected_run_id: str, run_dir: Path,
    probe_path: Path, socket_path: Path = Path("/run/noemaforge/toolproxy.sock")
) -> dict[str, Any]:
    """Validate available offline evidence and fail closed on missing native gates."""
    source = inspect_source(repo, approved_sha)
    controllers = inspect_local_controllers(socket_path)
    failures = list(source["failures"])
    documents_valid = False
    try:
        if not run_dir.is_dir():
            raise ValueError("run_dir_unavailable")
        raw = json.loads(probe_path.read_text(encoding="utf-8"))
        preview = project_probe(raw, expected_run_id=expected_run_id, expected_sha=approved_sha)
        docs = preview["documents"]
        doc_failures = [failure for doc in docs for failure in native_contracts.validate_contract_doc(doc)]
        # Re-evaluate the blocked no-provider route with the pinned NF-native router.
        # This is deliberately not live reviewer evidence.
        persona = native_routing.make_persona_state(
            persona_id="nwev21-unconfigured",
            configured=False,
            capabilities=["independent_review"],
            provider_candidates=[],
        )
        # The canonical route requires a named implementer observation even
        # when unavailable. Never supply an eligible or synthetic review vote.
        unavailable_implementer = native_routing.make_provider_state(
            provider_id="claude",
            provider_availability="unavailable",
            surface_readiness="unavailable",
            quality_calibration="unproven",
            metadata_side_effects="unknown",
            independence_key="unobserved-implementer",
            capabilities=[],
        )
        native_route = native_routing.evaluate_review_gate(
            candidate_sha=approved_sha,
            change_scope="code",
            persona=persona,
            implementer_provider="claude",
            providers={"claude": unavailable_implementer},
            optional_copilot=False,
        )
        observed_route = raw["routing_simulation_no_provider_evidence"]
        if (native_route["route"] != observed_route["route"]
                or native_route["review_gate_pass"] is not False
                or set(native_route["blockers"]) != set(observed_route["blockers"])):
            failures.append("native_routing_simulation_mismatch")
        if doc_failures:
            failures.extend("native_contract:" + x for x in doc_failures)
        elif "native_routing_simulation_mismatch" not in failures:
            documents_valid = True
    except (ValueError, KeyError, TypeError, OSError, json.JSONDecodeError) as exc:
        # Keep errors bounded. Do not copy untrusted JSON or local paths to public logs.
        failures.append("offline_probe_invalid:" + type(exc).__name__)

    checks = {
        "A0_exact_approved_source_ancestry": source["ok"],
        "A1_existing_run_and_probe": bool(run_dir.is_dir() and documents_valid),
        "A2_native_preview_contract_validation": documents_valid,
        "A3_independent_live_review": False,
        "A4_toolproxy_epoch_capability_and_lease": False,
        "A5_generated_test_sandbox": False,
        "A6_native_e2e_and_target_acceptance": False,
        "A7_release_publication": False,
    }
    failures.extend(BLOCKERS)
    return {
        "apiVersion": "noemaforge.nwev21-prestart/v1",
        "kind": "NWEV21PrestartDiagnostic",
        "run_id": expected_run_id,
        "approved_lab_sha": approved_sha,
        "mode": "READ_ONLY_NO_LAUNCH",
        "status": "BLOCKED",
        "model_calls_authorized": 0,
        "native_execution_started": False,
        "source": source,
        "controllers": controllers,
        "gates": checks,
        "failures": sorted(set(failures)),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, type=Path)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--probe-json", required=True, type=Path)
    parser.add_argument("--approved-sha", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--toolproxy-socket", type=Path, default=Path("/run/noemaforge/toolproxy.sock"))
    args = parser.parse_args(argv)
    result = assess(
        repo=args.repo, run_dir=args.run_dir, probe_path=args.probe_json,
        approved_sha=args.approved_sha, expected_run_id=args.run_id,
        socket_path=args.toolproxy_socket,
    )
    print(json.dumps(result, indent=2, sort_keys=True))
    return 2  # A blocked run is never a successful start.


if __name__ == "__main__":
    raise SystemExit(main())
