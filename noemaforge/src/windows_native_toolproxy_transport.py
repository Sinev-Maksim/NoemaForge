#!/usr/bin/env python3
"""Experimental Win32 AF_UNIX ToolProxy transport probe (never executes tools).

WinSock supports AF_UNIX on modern Windows. The existing NF ToolProxy policy,
stream/capability tokens, epochs, sandbox and exclusive lease are NOT certified
by this transport probe. No background service or model is launched here.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import socket
import socketserver
import sys
import tempfile
import threading
from typing import Any

API_VERSION = "noemaforge.windows-native-transport-probe/v1"
PROBE_REQUEST = b"NF_WINDOWS_NATIVE_IPC_PROBE_v1"
PROBE_RESPONSE = b"NF_WINDOWS_NATIVE_IPC_ACK_v1"


class ThreadedNativeUnixServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    """socketserver.TCPServer with AF_UNIX, including when UnixStreamServer is absent.

    This is transport only; never bind a privileged ToolProxy Handler until
    Windows ACL, capability/epoch and sandbox acceptance are independently proven.
    """
    address_family = getattr(socket, "AF_UNIX", -1)
    daemon_threads = True
    allow_reuse_address = False


class _ProbeOnlyHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(3)
        received = self.request.recv(len(PROBE_REQUEST) + 1)
        if received == PROBE_REQUEST:
            self.request.sendall(PROBE_RESPONSE)


def _validate_root(root: pathlib.Path) -> str | None:
    if not root.is_absolute():
        return "ROOT_NOT_ABSOLUTE"
    if root.is_symlink() or not root.is_dir():
        return "ROOT_MISSING_OR_SYMLINK"
    return None


def _native_ipc_roundtrip(root: pathlib.Path) -> bool:
    """Create and close one socket under a fresh temporary directory.

    Never remove an existing socket file; fresh unique path prevents takeover.
    This proves bytes transport only, not Windows NTFS ACL or ToolProxy security.
    """
    with tempfile.TemporaryDirectory(prefix="nft_", dir=str(root)) as dirname:
        endpoint = pathlib.Path(dirname) / "p.sock"
        # sockaddr_un.sun_path length is bounded; leave room for trailing NUL.
        if len(os.fsencode(endpoint)) > 103:
            raise ValueError("AF_UNIX_SOCKET_PATH_TOO_LONG")
        with ThreadedNativeUnixServer(str(endpoint), _ProbeOnlyHandler) as server:
            thread = threading.Thread(target=server.handle_request, daemon=True)
            thread.start()
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(3)
                client.connect(str(endpoint))
                client.sendall(PROBE_REQUEST)
                response = client.recv(len(PROBE_RESPONSE) + 1)
            thread.join(timeout=3)
            return response == PROBE_RESPONSE and not thread.is_alive()


def assess(root: pathlib.Path, *, smoke: bool = False, platform: str | None = None) -> dict[str, Any]:
    """Fail-closed Windows-native transport diagnostic, never a runtime gate pass."""
    platform = sys.platform if platform is None else platform
    failures: list[str] = []
    available = hasattr(socket, "AF_UNIX") and socket.AF_UNIX >= 0
    if platform != "win32":
        failures.append("NATIVE_WINDOWS_REQUIRED")
    if not available:
        failures.append("AF_UNIX_UNAVAILABLE")
    root_issue = _validate_root(root)
    if root_issue:
        failures.append(root_issue)
    observed = False
    if smoke and not failures:
        try:
            observed = _native_ipc_roundtrip(root)
        except (OSError, ValueError, TimeoutError) as exc:
            failures.append(type(exc).__name__)
        if not observed:
            failures.append("NATIVE_IPC_ROUNDTRIP_UNVERIFIED")
    if not smoke:
        failures.append("NATIVE_IPC_SMOKE_NOT_RUN")
    return {
        "apiVersion": API_VERSION,
        "platform": platform,
        "mode": "WIN32_AF_UNIX_TRANSPORT_ONLY",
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
    parser = argparse.ArgumentParser(description="Native Windows AF_UNIX transport probe only; never runs NF tools")
    parser.add_argument("--socket-root", type=pathlib.Path, required=True, help="Existing healthy Windows NTFS folder")
    parser.add_argument("--smoke", action="store_true", help="Opt in to one temporary local socket roundtrip")
    args = parser.parse_args(argv)
    report = assess(args.socket_root, smoke=args.smoke)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2))
    return 0 if args.smoke and report["native_ipc_roundtrip_observed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
