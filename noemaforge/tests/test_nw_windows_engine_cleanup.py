"""Pure cleanup invariants: no Win32 calls, provider or owner files."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from nw_windows_cli_engine import wait_root_exit, unlink_stdin_after_exit


def winerror(code):
    exc=OSError('synthetic')
    exc.winerror=code
    return exc


class CleanupTests(unittest.TestCase):
    def test_wait_requires_signaled_process(self):
        wait=Mock(return_value=0)
        wait_root_exit(wait)
        wait.assert_called_once_with(5000)

    def test_wait_timeout_and_failed_status_never_pass(self):
        for status in (258,0xffffffff):
            with self.subTest(status=status),self.assertRaisesRegex(ValueError,'LAB_ROOT_EXIT_WAIT_STATUS_'):
                wait_root_exit(lambda _:status)

    def test_sharing_violation_retry_only_then_success(self):
        p=Mock();p.unlink.side_effect=[winerror(32),winerror(33),None]
        clock=Mock(side_effect=[0,0.1,0.2]); sleeper=Mock()
        unlink_stdin_after_exit(p,now=clock,sleep=sleeper)
        self.assertEqual(p.unlink.call_count,3)
        self.assertEqual(sleeper.call_count,2)

    def test_sharing_violation_deadline_fails(self):
        p=Mock();p.unlink.side_effect=winerror(32)
        with self.assertRaisesRegex(ValueError,'LAB_STDIN_UNLINK_WIN32_32'):
            unlink_stdin_after_exit(p,now=Mock(side_effect=[0,2]),sleep=Mock())
        self.assertEqual(p.unlink.call_count,1)

    def test_permission_error_never_retried_or_ignored(self):
        p=Mock();p.unlink.side_effect=winerror(5);sleeper=Mock()
        with self.assertRaisesRegex(ValueError,'LAB_STDIN_UNLINK_WIN32_5'):
            unlink_stdin_after_exit(p,now=lambda:0,sleep=sleeper)
        self.assertEqual(p.unlink.call_count,1)
        sleeper.assert_not_called()

if __name__=='__main__':unittest.main()
