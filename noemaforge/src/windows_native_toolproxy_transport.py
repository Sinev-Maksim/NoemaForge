#!/usr/bin/env python3
"""Windows-native Named Pipe transport smoke test. Never invokes NoemaForge tools.

Python's socket.AF_UNIX may be unavailable on Windows despite WinSock support.
Use Python stdlib multiprocessing.connection AF_PIPE on actual Windows.
This probe does NOT secure or authorize ToolProxy: Windows named-pipe ACL,
capability/epoch/lease, sandbox, reviews and model calls remain unverified.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import secrets
import sys
import threading
import uuid
from multiprocessing.connection import Listener, Client
from typing import Any

API_VERSION = "noemaforge.windows-native-transport-probe/v2"
PROBE_REQUEST = b"NF_WINDOWS_NATIVE_IPC_PROBE_v1"
PROBE_RESPONSE = b"NF_WINDOWS_NATIVE_IPC_ACK_v1"


def _is_windows_runtime() -> bool:
    return sys.platform == "win32"


def _validate_root(root: pathlib.Path) -> str | None:
    if not root.is_absolute():
        return "ROOT_NOT_ABSOLUTE"
    if root.is_symlink() or not root.is_dir():
        return "ROOT_MISSING_OR_SYMLINK"
    return None


def _pipe_roundtrip() -> bool:
    """One-use Windows named pipe and fresh random authentication secret.

    This is an IPC *mechanics* smoke only. The standard library authkey does
    not establish Windows pipe ACLs, peer identity, ToolProxy authority or a
    privileged service trust boundary. No user-supplied pipe name is accepted.
    """
    address = "\\\\.\\pipe\\NoemaForge_NWEV21_Probe_" + uuid.uuid4().hex
    authkey = secrets.token_bytes(32)
    result: dict[str, bool] = {"ok": False}

    with Listener(address=address, family="AF_PIPE", authkey=authkey) as listener:
        def serve_one() -> None:
            try:
                with listener.accept() as server:
                    request = server.recv_bytes(128)
                    if request == PROBE_REQUEST:
                        server.send_bytes(PROBE_RESPONSE)
                        result["ok"] = True
            except (OSError, EOFError, ValueError):
                result["ok"] = False

        worker = threading.Thread(target=serve_one, daemon=True)
        worker.start()
        with Client(address=address, family="AF_PIPE", authkey=authkey) as client:
            client.send_bytes(PROBE_REQUEST)
            response = client.recv_bytes(128)
        worker.join(timeout=3)
        return bool(result["ok"] and response == PROBE_RESPONSE and not worker.is_alive())


def assess(root: pathlib.Path, *, smoke: bool = False, platform: str | None = None) -> dict[str, Any]:
    """Fail closed. A transport smoke is never a privileged NF-runtime gate."""
    observed = False
    failures: list[str] = []
    actual_platform = sys.platform
    reported_platform = actual_platform if platform is None else platform
    if reported_platform != "win32" or not _is_windows_runtime():
        failures.append("NATIVE_WINDOWS_REQUIRED")
    issue = _validate_root(root)
    if issue:
        failures.append(issue)
    if not smoke:
        failures.append("NATIVE_IPC_SMOKE_NOT_RUN")
    if smoke and not failures:
        try:
            observed = _pipe_roundtrip()
        except (OSError, EOFError, ValueError, TimeoutError) as exc:
            failures.append("WINDOWS_PIPE_ERROR:" + type(exc).__name__)
        if not observed:
            failures.append("NATIVE_IPC_ROUNDTRIP_UNVERIFIED")

    return {
        "apiVersion": API_VERSION,
        "platform": reported_platform,
        "mode": "WIN32_NAMED_PIPE_TRANSPORT_ONLY",
        "backend": "AF_PIPE",
        "native_ipc_roundtrip_observed": observed,
        "failures": sorted(set(failures)),
        "toolproxy_windows_acl_attested": False,
        "toolproxy_capability_epoch_lease_attested": False,
        "windows_generated_test_sandbox_attested": False,
        "independent_exact_sha_review_attested": False,
        "native_e2e_attested": False,
        "model_calls_authorized": 0,
        "native_runtime_started": False,
        "status": "BLOCKED",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Native Windows named-pipe transport probe; never runs NF tools")
    parser.add_argument("--socket-root", type=pathlib.Path, required=True,
                        help="Existing healthy Windows NTFS workspace (not an AF_PIPE path)")
    parser.add_argument("--smoke", action="store_true", help="Opt in to one temporary local named-pipe roundtrip")
    args = parser.parse_args(argv)
    report = assess(args.socket_root, smoke=args.smoke)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    # Return 0 means IPC mechanics only, NOT NF readiness or security acceptance.
    return 0 if args.smoke and report["native_ipc_roundtrip_observed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
