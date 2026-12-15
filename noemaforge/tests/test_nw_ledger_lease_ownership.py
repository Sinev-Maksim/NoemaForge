"""Local disposable OS lock tests, not independent witness/host attestation."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'tools')]
import nw_continuous_supervisor as nw


class LedgerLeaseTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.ledger = nw.Ledger(Path(td.name))

    def test_scope_and_expiry(self):
        with self.assertRaisesRegex(ValueError, '^LEDGER_LEASE_REQUIRED$'):
            self.ledger.require_lease()
        with self.ledger.lease():
            self.ledger.require_lease()
        with self.assertRaisesRegex(ValueError, '^LEDGER_LEASE_REQUIRED$'):
            self.ledger.require_lease()

    def test_reentry_does_not_invalidate_outer_lease(self):
        with self.ledger.lease():
            with self.assertRaisesRegex(RuntimeError, '^ANOTHER_SUPERVISOR_ACTIVE_OR_LOCK_UNAVAILABLE$'):
                with self.ledger.lease():
                    self.fail('unexpected reentry')
            self.ledger.require_lease()

    def test_wrong_thread_and_process_identity(self):
        errors = []
        def other():
            try:
                self.ledger.require_lease()
            except ValueError as exc:
                errors.append(str(exc))
        with self.ledger.lease():
            thread = threading.Thread(target=other)
            thread.start(); thread.join()
            self.assertEqual(errors, ['LEDGER_LEASE_REQUIRED'])
            with patch.object(nw.os, 'getpid', return_value=os.getpid()+1):
                with self.assertRaisesRegex(ValueError, '^LEDGER_LEASE_REQUIRED$'):
                    self.ledger.require_lease()
            self.ledger.require_lease()

    def test_separate_instances_contend(self):
        other = nw.Ledger(self.ledger.root)
        with self.ledger.lease():
            with self.assertRaisesRegex(RuntimeError, 'ANOTHER_SUPERVISOR_ACTIVE'):
                with other.lease():
                    self.fail('unexpected overlapping lock')
            self.ledger.require_lease()
        with other.lease():
            other.require_lease()

    def test_actual_process_contention_and_release(self):
        code = """
import sys
from nw_continuous_supervisor import Ledger
ledger = Ledger(sys.argv[1])
try:
    with ledger.lease():
        ledger.require_lease()
        print('ACQUIRED')
except RuntimeError as exc:
    print(str(exc))
"""
        cmd = [sys.executable, '-B', '-W', 'error::ResourceWarning', '-c', code,
               str(self.ledger.root)]
        with self.ledger.lease():
            child = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=10)
            self.assertEqual(child.stdout.strip(), 'ANOTHER_SUPERVISOR_ACTIVE_OR_LOCK_UNAVAILABLE')
            self.ledger.require_lease()
        child = subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=10)
        self.assertEqual(child.stdout.strip(), 'ACQUIRED')

    def test_same_object_thread_contention(self):
        errors = []
        def other():
            try:
                with self.ledger.lease():
                    errors.append('UNEXPECTED_ACQUISITION')
            except RuntimeError as exc:
                errors.append(str(exc))
        with self.ledger.lease():
            thread = threading.Thread(target=other)
            thread.start(); thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(errors, ['ANOTHER_SUPERVISOR_ACTIVE_OR_LOCK_UNAVAILABLE'])
            self.ledger.require_lease()

    def test_body_exception_releases_without_fault(self):
        with self.assertRaisesRegex(RuntimeError, 'body failure'):
            with self.ledger.lease():
                raise RuntimeError('body failure')
        with self.ledger.lease():
            self.ledger.require_lease()

    def test_unlock_uncertainty_is_sticky(self):
        real_exit = nw.ExclusiveHostLease.__exit__
        def uncertain(instance, *exc):
            real_exit(instance, *exc)
            raise OSError('uncertain release')
        with patch.object(nw.ExclusiveHostLease, '__exit__', uncertain):
            with self.assertRaisesRegex(OSError, 'uncertain release'):
                with self.ledger.lease():
                    self.ledger.require_lease()
        with self.assertRaisesRegex(ValueError, '^LEDGER_LEASE_FAULTED$'):
            self.ledger.require_lease()
        with self.assertRaisesRegex(ValueError, '^LEDGER_LEASE_FAULTED$'):
            with self.ledger.lease():
                self.fail('fault ignored')

    def test_suppressed_body_error_is_sticky(self):
        real_exit = nw.ExclusiveHostLease.__exit__
        def suppress(instance, *exc):
            real_exit(instance, *exc)
            return True
        with patch.object(nw.ExclusiveHostLease, '__exit__', suppress):
            with self.assertRaisesRegex(ValueError, '^LEDGER_LEASE_SUPPRESSED$'):
                with self.ledger.lease():
                    raise RuntimeError('body failure')
        with self.assertRaisesRegex(ValueError, '^LEDGER_LEASE_FAULTED$'):
            self.ledger.require_lease()


if __name__ == '__main__':
    unittest.main()
