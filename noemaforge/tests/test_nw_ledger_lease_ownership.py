"""Local disposable OS lock tests, not independent witness/host attestation."""
from pathlib import Path
import os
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
