"""Windows AF_UNIX transport proof: intentionally never attests privileged NF runtime."""
from __future__ import annotations

import pathlib
import socket
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import windows_native_toolproxy_transport as m


class NativeWindowsTransportTests(unittest.TestCase):
    def test_non_windows_fails_closed_even_when_unix_available(self):
        with tempfile.TemporaryDirectory() as td:
            report = m.assess(pathlib.Path(td), smoke=True, platform="linux")
            self.assertIn("NATIVE_WINDOWS_REQUIRED", report["failures"])
            self.assertFalse(report["native_ipc_roundtrip_observed"])
            self.assertFalse(report["native_runtime_started"])

    def test_inspection_is_read_only_and_cannot_authorize(self):
        with tempfile.TemporaryDirectory() as td:
            before = list(pathlib.Path(td).iterdir())
            report = m.assess(pathlib.Path(td), smoke=False, platform="win32")
            self.assertEqual(list(pathlib.Path(td).iterdir()), before)
            self.assertIn("NATIVE_IPC_SMOKE_NOT_RUN", report["failures"])
            self.assertEqual(report["model_calls_authorized"], 0)
            self.assertEqual(report["status"], "BLOCKED")

    def test_missing_and_relative_root_denied(self):
        for path, expected in ((pathlib.Path("relative"), "ROOT_NOT_ABSOLUTE"),
                               (pathlib.Path(tempfile.gettempdir()) / "nonexistent-nwev-native-foo", "ROOT_MISSING_OR_SYMLINK")):
            report = m.assess(path, smoke=True, platform="win32")
            self.assertIn(expected, report["failures"])
            self.assertFalse(report["native_ipc_roundtrip_observed"])

    def test_probe_uses_af_unix_and_cleans_up(self):
        if not hasattr(socket, "AF_UNIX"):
            self.skipTest("AF_UNIX not supported by this test host")
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            # This tests the algorithm on CI's Linux socket implementation;
            # only actual Windows operator output may attest WinSock AF_UNIX.
            if len(bytes(str(root / "nft_XXXXXXXX" / "p.sock"), "utf-8")) > 103:
                self.skipTest("test runner temporary path too long")
            report = m.assess(root, smoke=True, platform="win32")
            self.assertTrue(report["native_ipc_roundtrip_observed"], report)
            self.assertFalse(report["toolproxy_windows_acl_attested"])
            self.assertFalse(report["toolproxy_capability_epoch_lease_attested"])
            self.assertFalse(report["windows_generated_test_sandbox_attested"])
            self.assertEqual(list(root.iterdir()), [])

    def test_probe_failure_never_attests_security(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(m, "_native_ipc_roundtrip", side_effect=OSError("unavailable")):
                report = m.assess(pathlib.Path(td), smoke=True, platform="win32")
            self.assertIn("NATIVE_IPC_ROUNDTRIP_UNVERIFIED", report["failures"])
            self.assertFalse(report["toolproxy_windows_acl_attested"])
            self.assertFalse(report["native_runtime_started"])

    def test_native_server_is_not_tcp(self):
        self.assertEqual(m.ThreadedNativeUnixServer.address_family, getattr(socket, "AF_UNIX", -1))
        self.assertFalse(m.ThreadedNativeUnixServer.allow_reuse_address)


if __name__ == "__main__":
    unittest.main()
