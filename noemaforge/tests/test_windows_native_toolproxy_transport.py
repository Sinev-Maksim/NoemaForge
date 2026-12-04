"""Fail-closed tests for native Windows AF_PIPE IPC probe, not privileged NF."""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import windows_native_toolproxy_transport as m


class NativeWindowsTransportTests(unittest.TestCase):
    def test_non_windows_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            report = m.assess(pathlib.Path(td), smoke=True, platform="linux")
            self.assertIn("NATIVE_WINDOWS_REQUIRED", report["failures"])
            self.assertFalse(report["native_ipc_roundtrip_observed"])
            self.assertFalse(report["native_runtime_started"])

    def test_inspection_is_read_only_and_cannot_authorize(self):
        with tempfile.TemporaryDirectory() as td:
            before = list(pathlib.Path(td).iterdir())
            report = m.assess(pathlib.Path(td), smoke=False)
            self.assertEqual(list(pathlib.Path(td).iterdir()), before)
            self.assertIn("NATIVE_IPC_SMOKE_NOT_RUN", report["failures"])
            self.assertEqual(report["model_calls_authorized"], 0)
            self.assertEqual(report["status"], "BLOCKED")

    def test_missing_and_relative_root_denied(self):
        with tempfile.TemporaryDirectory() as td:
            for path, expected in (
                (pathlib.Path("relative"), "ROOT_NOT_ABSOLUTE"),
                (pathlib.Path(td) / "absent", "ROOT_MISSING_OR_SYMLINK"),
            ):
                report = m.assess(path, smoke=True)
                self.assertIn(expected, report["failures"])
                self.assertFalse(report["native_ipc_roundtrip_observed"])

    def test_real_native_named_pipe_on_windows(self):
        if sys.platform != "win32":
            self.skipTest("Native Win32 AF_PIPE requires Windows; CI Linux is not target evidence")
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            report = m.assess(root, smoke=True)
            self.assertTrue(report["native_ipc_roundtrip_observed"], report)
            self.assertFalse(report["toolproxy_windows_acl_attested"])
            self.assertFalse(report["toolproxy_capability_epoch_lease_attested"])
            self.assertFalse(report["windows_generated_test_sandbox_attested"])
            self.assertEqual(report["status"], "BLOCKED")
            self.assertEqual(list(root.iterdir()), [])

    def test_mock_success_never_grants_native_runtime(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(m, "_is_windows_runtime", return_value=True), \
                 mock.patch.object(m, "_pipe_roundtrip", return_value=True) as pipe:
                report = m.assess(pathlib.Path(td), smoke=True, platform="win32")
            pipe.assert_called_once_with()
            self.assertTrue(report["native_ipc_roundtrip_observed"])
            self.assertEqual(report["backend"], "AF_PIPE")
            self.assertEqual(report["model_calls_authorized"], 0)
            self.assertFalse(report["native_runtime_started"])
            self.assertFalse(report["independent_exact_sha_review_attested"])
            self.assertFalse(report["toolproxy_windows_acl_attested"])
            self.assertEqual(report["status"], "BLOCKED")

    def test_mock_ipc_failure_never_attests_security(self):
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(m, "_is_windows_runtime", return_value=True), \
                 mock.patch.object(m, "_pipe_roundtrip", side_effect=OSError("unavailable")):
                report = m.assess(pathlib.Path(td), smoke=True, platform="win32")
            self.assertIn("NATIVE_IPC_ROUNDTRIP_UNVERIFIED", report["failures"])
            self.assertIn("WINDOWS_PIPE_ERROR:OSError", report["failures"])
            self.assertFalse(report["toolproxy_windows_acl_attested"])
            self.assertFalse(report["native_runtime_started"])

    def test_runtime_platform_mismatch_denied(self):
        if sys.platform == "win32":
            return
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(m, "_pipe_roundtrip", side_effect=AssertionError("must not run")):
                report = m.assess(pathlib.Path(td), smoke=True, platform="win32")
            self.assertIn("NATIVE_WINDOWS_REQUIRED", report["failures"])

    def test_root_symlink_denied_where_supported(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            target = root / "target"
            target.mkdir()
            link = root / "link"
            try:
                link.symlink_to(target, target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("Creating symlinks requires host support or privileges")
            report = m.assess(link, smoke=True)
            self.assertIn("ROOT_MISSING_OR_SYMLINK", report["failures"])


if __name__ == "__main__":
    unittest.main()
