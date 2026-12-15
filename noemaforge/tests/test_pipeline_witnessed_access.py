"""Local broker-bound lease adapter tests on the actual scratch Writer fixture.

No independent OS identity, real grant, installed host or provider execution.
"""
from argparse import Namespace
from pathlib import Path
from types import SimpleNamespace
import sys
import threading
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / p) for p in ('src', 'tools')]
import pipeline_lease_atomic as a
import test_nw_witnessed_writers as fixture


class ProtectedLeaseTests(unittest.TestCase):
    setUp = fixture.WriterTests.setUp
    connect = fixture.WriterTests.connect
    files = fixture.WriterTests.files
    observe = fixture.WriterTests.observe
    new_client = fixture.WriterTests.new_client
    head = fixture.WriterTests.head

    def legacy_connect(self, state):
        self.fail('protected route fell back to legacy database initialization')

    def access(self, *, state=None, **kw):
        return a.lease_access(self.path.parent if state is None else state,
                              connect_legacy=self.legacy_connect,
                              **({'protected_writers': self.w} | kw))

    def cmd(self, action, **kw):
        args = Namespace(**({'lease_action': action, 'owner': 'broker', 'task_id': 'task',
                             'priority': 50, 'ttl_seconds': 600, 'lease_id': 'lease-1',
                             'reason': None, 'preempt': False, 'limit': 20} | kw))
        with self.access() as (conn, client):
            self.assertIs(client, self.client)
            return a.command(conn, args, safe_id=lambda x: x, runtime_snapshot=lambda: {},
                             transition_client=client)

    def test_explicit_none_and_fake_binding_never_fall_back(self):
        for value in (None, SimpleNamespace(_client=self.client), self.client):
            with self.subTest(value=type(value)), self.assertRaisesRegex(a.LeaseError, '^lease_witness_client_required$'):
                with self.access(protected_writers=value): self.fail('admitted')
        self.assertEqual(self.head().generation, 0)

    def test_ordinary_legacy_route_remains_compatible(self):
        with a.lease_access(self.path.parent, connect_legacy=lambda p: self.db) as (conn, client):
            self.assertIs(conn, self.db)
            self.assertIsNone(client)

    def test_legacy_command_status_and_release(self):
        def cli(action, **kw):
            args = Namespace(**({'lease_action': action, 'owner': 'ordinary', 'task_id': 'task',
                                 'priority': 50, 'ttl_seconds': 600, 'lease_id': 'ordinary-1',
                                 'reason': None, 'preempt': False, 'limit': 20} | kw))
            return a.command(self.db, args, safe_id=lambda x:x, runtime_snapshot=lambda:{})
        self.assertTrue(cli('acquire')['ok'])
        status = cli('status')
        self.assertEqual(status['active']['lease_id'], 'ordinary-1')
        self.assertEqual(status['items'][0]['lease_id'], 'ordinary-1')
        self.assertFalse(self.db.in_transaction)
        self.assertEqual(cli('preempt', lease_id=None)['state'], 'preempted')
        self.assertIsNone(cli('status')['active'])
        self.assertEqual(cli('preempt', lease_id=None), {'ok':True,'changed':False,'reason':'no_active_lease'})
        self.assertEqual(cli('status', limit=-1), {'ok':False,'error':'lease_invalid_limit'})
        self.assertEqual(self.head().generation, 0)  # intentionally unprotected API fixture

    def test_client_identity_drift_cannot_yield_legacy(self):
        def drift():
            self.w._client = None
        with self.s.ledger.lease(), patch.object(self.w, 'read', side_effect=drift):
            try:
                with self.assertRaisesRegex(a.LeaseError, '^lease_witness_client_drift$'):
                    with self.access(): self.fail('admitted')
            finally:
                self.w._client = self.client
        self.assertEqual(self.head().generation, 0)

    def test_missing_lease_refused_without_prepare(self):
        old = self.head()
        with self.assertRaisesRegex(a.LeaseError, '^lease_witness_lease_required$'):
            self.cmd('acquire')
        self.assertEqual(old, self.head())

    def test_other_thread_lease_refused(self):
        errors = []
        def work():
            try: self.cmd('status')
            except Exception as exc: errors.append(str(exc))
        with self.s.ledger.lease():
            thread = threading.Thread(target=work); thread.start(); thread.join()
        self.assertEqual(errors, ['lease_witness_lease_required'])
        self.assertEqual(self.head().generation, 0)

    def test_wrong_state_does_not_create_database(self):
        wrong = self.root / 'not-provisioned'
        with self.s.ledger.lease(), self.assertRaisesRegex(a.LeaseError, '^lease_witness_scope_drift$'):
            with self.access(state=wrong): self.fail('admitted')
        self.assertFalse(wrong.exists())
        self.assertEqual(self.head().generation, 0)

    def test_protected_acquire_status_release(self):
        with self.s.ledger.lease():
            self.assertTrue(self.cmd('acquire')['ok'])
            self.assertEqual(self.head().generation, 1)
            status = self.cmd('status')
            self.assertEqual(status['active']['lease_id'], 'lease-1')
            self.assertEqual(status['items'][0]['lease_id'], 'lease-1')
            self.assertEqual(self.head().generation, 1)
            self.assertEqual(self.cmd('release'), {'ok': True, 'lease_id': 'lease-1', 'state': 'released'})
            self.assertIsNone(self.cmd('status')['active'])
            self.assertEqual(self.head().generation, 2)
            self.assertEqual(self.head().state_sha256, self.observe().digest.digest())

    def test_busy_and_explicit_preemption(self):
        with self.s.ledger.lease():
            self.assertTrue(self.cmd('acquire')['ok'])
            self.assertEqual(self.cmd('acquire', lease_id='lease-2')['error'], 'lease_busy')
            self.assertEqual(self.head().generation, 1)
            self.assertEqual(self.cmd('preempt', lease_id=None)['error'], 'lease_invalid_id')
            self.assertEqual(self.head().generation, 1)
            self.assertEqual(self.cmd('preempt')['state'], 'preempted')
            self.assertEqual(self.head().generation, 2)

    def test_pending_witness_refuses_all_access(self):
        self.endpoint.prepare(current=self.observe().digest, generation=0, operation_id='pending')
        old = self.head()
        with self.s.ledger.lease(), self.assertRaisesRegex(a.LeaseError, '^lease_witness_pending$'):
            self.cmd('acquire')
        self.assertEqual(old, self.head())
        self.assertEqual(self.db.execute('SELECT count(*) FROM llm_leases').fetchone()[0], 0)

    def test_raw_legacy_mutation_detected_not_adopted(self):
        old = self.head()
        a.acquire(self.db, owner='legacy', task_id='task', lease_id='raw')
        with self.s.ledger.lease(), self.assertRaisesRegex(a.LeaseError, '^lease_witness_state_drift$'):
            self.cmd('status')
        self.assertEqual(old, self.head())

    def test_status_rows_and_active_under_same_barrier(self):
        calls = []
        original = a.active_snapshot
        def active(conn):
            self.assertTrue(self.lock.locked()); self.assertTrue(conn.in_transaction)
            calls.append('active'); return original(conn)
        with self.s.ledger.lease():
            self.assertTrue(self.cmd('acquire')['ok'])
            with patch.object(a, 'active_snapshot', side_effect=active):
                with self.access() as (conn, client):
                    def runtime():
                        self.assertFalse(self.lock.locked()); calls.append('runtime'); return {}
                    result = a.command(conn, Namespace(lease_action='status', limit=20),
                                       safe_id=lambda x:x, runtime_snapshot=runtime, transition_client=client)
                    self.assertFalse(conn.in_transaction)
            self.assertEqual(result['active']['lease_id'], result['items'][0]['lease_id'])
        self.assertEqual(calls, ['active', 'runtime'])

    def test_invalid_limit_does_not_poison_clean_client(self):
        with self.s.ledger.lease():
            self.assertEqual(self.cmd('status', limit=-1), {'ok':False,'error':'lease_invalid_limit'})
            self.assertTrue(self.cmd('status')['ok'])
        self.assertEqual(self.head().generation, 0)

    def test_physical_pending_refused_and_not_reported_free(self):
        with self.s.ledger.lease():
            self.assertTrue(self.cmd('acquire')['ok'])
            self.client.reserve(self.db, operation_id='physical-open', scope=fixture.SCOPE)
            self.assertEqual(self.cmd('status'), {'ok':False, 'error':'lease_physical_fence_pending'})
            self.assertEqual(self.cmd('release'), {'ok':False, 'error':'lease_physical_fence_pending'})
            self.assertFalse(self.client._faulted)
        self.assertEqual(self.head().generation, 2)


if __name__ == '__main__': unittest.main()
