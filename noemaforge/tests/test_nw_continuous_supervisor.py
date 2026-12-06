"""Offline-only: no provider calls, Windows shell, NF code, or generated tests."""
import contextlib
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

# Import correctly when run from the NoemaForge repository test tree.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import nw_continuous_supervisor as nw


def h(label):
    return hashlib.sha256(label.encode('utf-8')).hexdigest()


def task(id='ipc'):
    return {'id': id, 'base_sha256': h('base'),
            'allow_paths': ['noemaforge/src/windows_toolproxy_ipc.py'],
            'required_gates': ['B1', 'B2', 'B3', 'B4'], 'immutable_tests': True}


def evidence(round, blockers, id='ipc', **more):
    e = {'id': id, 'round': round, 'candidate_sha256': h(f'source-{id}-{round}'),
         'review_sha256': h(f'codex-{id}-{round}'), 'blockers': list(blockers),
         'passed_gates': [], 'verdict': 'PASS' if not blockers else 'FAIL',
         'implementer': 'claude', 'reviewer': 'codex', 'independent': True,
         'global_decision': 'NOT_REQUIRED', 'scope_verified': True,
         'immutable_tests_unchanged': True, 'sandbox_attested': False,
         'windows_native_tests_attested': False, 'regression_attested': False}
    e.update(more)
    return e


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.sup = nw.Supervisor(self.root)
        self.sup.register(task())

    def recorded(self):
        return self.sup.state()['tasks']['ipc']

    def test_idle_heartbeat_no_provider_calls(self):
        hb = self.sup.tick()
        self.assertEqual(hb['status'], 'PAUSED_RESOURCE')
        self.assertIn('ADAPTER_NOT_ATTESTED', hb['reason'])
        self.assertEqual(hb['provider_calls_executed_by_supervisor'], 0)
        self.assertEqual(hb['release'], 'BLOCKED')
        self.assertTrue(self.sup.ledger.heartbeat.is_file())

    def test_review_progress_three_rounds_no_stop(self):
        self.sup.attest_round(evidence(1, ['B1', 'B2', 'B3', 'B4']))
        self.sup.attest_round(evidence(2, ['B1', 'B2', 'B3']))
        r = self.sup.attest_round(evidence(3, ['B1', 'B2']))
        self.assertEqual(r['status'], 'PROGRESS_EVIDENCED')
        self.assertEqual(self.recorded()['checkpoints'], [{'round': 3, 'progress': True,
            'source_sha256': h('source-ipc-3'), 'review_sha256': h('codex-ipc-3')}])
        self.assertNotEqual(self.recorded()['status'], 'STOPPED_RECURSION')

    def test_66_rounds_and_22_checkpoints(self):
        # Every round proves one more deterministic stable failing gate removed.
        ids = ['G' + str(i) for i in range(70)]
        self.sup.register({'id': 'long', 'base_sha256': h('base'),
                           'allow_paths': ['noemaforge/src/module.py'],
                           'required_gates': ['G0'], 'immutable_tests': True})
        for n in range(1, 67):
            result = self.sup.attest_round(evidence(n, ids[n-1:], id='long'))
            self.assertNotEqual(result['status'], 'STOPPED_RECURSION')
        st = self.sup.state()['tasks']['long']
        self.assertEqual(len(st['rounds']), 66)
        self.assertEqual([x['round'] for x in st['checkpoints']], list(range(3,67,3)))
        self.assertEqual(len(st['checkpoints']), 22)

    def test_stagnation_two_per_canonical_policy(self):
        self.sup.attest_round(evidence(1, ['B1', 'B2']))
        self.sup.attest_round(evidence(2, ['B1', 'B2']))
        r = self.sup.attest_round(evidence(3, ['B1', 'B2']))
        self.assertEqual(r['status'], 'STOPPED_RECURSION')
        self.assertEqual(r['reason'], 'STABLE_TASK_STAGNATION_LIMIT')
        self.assertEqual(len(self.recorded()['checkpoints']), 1)

    def test_immediate_candidate_replay(self):
        self.sup.attest_round(evidence(1, ['B1', 'B2']))
        e = evidence(2, ['B1'])
        e['candidate_sha256'] = h('source-ipc-1')
        r = self.sup.attest_round(e)
        self.assertEqual(r['reason'], 'REPEATED_SOURCE_OR_REVIEW_SHA')

    def test_immediate_review_replay(self):
        self.sup.attest_round(evidence(1, ['B1', 'B2']))
        e = evidence(2, ['B1'])
        e['review_sha256'] = h('codex-ipc-1')
        self.assertEqual(self.sup.attest_round(e)['status'], 'STOPPED_RECURSION')

    def test_new_unrelated_task_unaffected_by_recursion(self):
        self.sup.register(task('unrelated'))
        self.sup.attest_round(evidence(1, ['B1']))
        e = evidence(2, ['B1']); e['candidate_sha256'] = h('source-ipc-1')
        self.sup.attest_round(e)
        r = self.sup.attest_round(evidence(1, ['B1'], id='unrelated'))
        self.assertEqual(r['status'], 'RUNNING')

    def test_advisory_pass_not_native_acceptance(self):
        self.sup.attest_round(evidence(1, ['B1']))
        r = self.sup.attest_round(evidence(2, [], passed_gates=['B1','B2','B3','B4']))
        self.assertEqual(r['status'], 'CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED')

    def test_untrusted_all_true_attestations_cannot_grant_acceptance(self):
        self.sup.attest_round(evidence(1, ['B1']))
        r = self.sup.attest_round(evidence(2, [], passed_gates=['B1','B2','B3','B4'],
                         sandbox_attested=True, windows_native_tests_attested=True,
                         regression_attested=True))
        self.assertEqual(r['status'], 'CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED')
        self.assertEqual(self.sup.tick()['release'], 'BLOCKED')

    def test_self_review_rejected_without_append(self):
        e=evidence(1, ['B1']);e['reviewer']='claude'
        before=self.sup.state()['event_count']
        with self.assertRaisesRegex(ValueError, 'SELF_REVIEW_FORBIDDEN'):
            self.sup.attest_round(e)
        self.assertEqual(before,self.sup.state()['event_count'])

    def test_test_tree_immutable(self):
        t=task('evil');t['allow_paths'].append('noemaforge/tests/test_x.py')
        with self.assertRaisesRegex(ValueError,'BAD_SCOPE'):
            self.sup.register(t)

    def test_out_of_scope_not_acceptable(self):
        e=evidence(1, ['B1']);e['scope_verified']=False
        with self.assertRaisesRegex(ValueError,'SCOPE_NOT_VERIFIED'):
            self.sup.attest_round(e)

    def test_exact_sha_and_order_mandatory(self):
        e=evidence(2,['B1'])
        with self.assertRaisesRegex(ValueError,'ROUND_OUT_OF_ORDER'):
            self.sup.attest_round(e)
        e=evidence(1,['B1']);e['candidate_sha256']='bad'
        with self.assertRaisesRegex(ValueError,'BAD_SHA256'):
            self.sup.attest_round(e)

    def test_global_decision_blocks(self):
        e=evidence(1,['B1'],global_decision='REQUIRED')
        self.assertEqual(self.sup.attest_round(e)['status'], 'BLOCKED_GLOBAL_DECISION')

    def test_ledger_tampering_detected(self):
        p=self.sup.ledger.path
        original=p.read_bytes()
        p.write_bytes(original.replace(b'ipc',b'zip'))
        with self.assertRaisesRegex(ValueError,'LEDGER_TAMPER_OR_CORRUPTION'):
            self.sup.state()

    def test_ledger_torn_write_fails_closed(self):
        with open(self.sup.ledger.path,'ab') as f:f.write(b'{')
        with self.assertRaisesRegex(ValueError,'TORN_LEDGER'):
            self.sup.state()

    def test_lock_exclusivity(self):
        with self.sup.ledger.lease():
            with self.assertRaises(RuntimeError):
                with self.sup.ledger.lease():
                    pass

    def test_daemon_exclusive_lease_lifetime(self):
        # Simulates a second 24/7 supervisor while first has the OS lease.
        with self.sup.ledger.lease():
            with self.assertRaises(RuntimeError):
                nw.Supervisor(self.root).serve(poll_seconds=1, max_ticks=1)

    def test_grant_rejected_without_owner(self):
        grant={'id':'a','work_item_id':'ipc','max_implementer_calls':1,
                'max_reviewer_calls':1,'max_estimated_usd':'3'}
        with self.assertRaisesRegex(ValueError,'OWNER_GRANT_REQUIRED'):
            self.sup.grant(grant)
        self.assertEqual(self.sup.state()['grants'],{})

    def test_reservation_crash_prevents_replay(self):
        grant={'id':'a','work_item_id':'ipc','max_implementer_calls':1,
                'max_reviewer_calls':1,'max_estimated_usd':'3'}
        self.sup.grant(grant,owner_confirm=True)
        self.sup.reserve(grant_id='a',call_id='first',role='implementer',estimated_max_usd='2')
        self.assertEqual(self.sup.tick()['status'],'STOPPED_INTEGRITY')
        sup2=nw.Supervisor(self.root) # simulated restart
        with self.assertRaisesRegex(ValueError,'AMBIGUOUS_PREVIOUS_PROVIDER_CALL'):
            sup2.reserve(grant_id='a',call_id='second',role='reviewer',estimated_max_usd='1')

    def test_failed_attempt_charged_and_estimated_budget(self):
        grant={'id':'a','work_item_id':'ipc','max_implementer_calls':2,
                'max_reviewer_calls':2,'max_estimated_usd':'3'}
        self.sup.grant(grant,owner_confirm=True)
        self.sup.reserve(grant_id='a',call_id='first',role='implementer',estimated_max_usd='3')
        self.sup.settle(call_id='first',outcome='ERROR',estimated_usd='2.193929')
        with self.assertRaisesRegex(ValueError,'USD_BUDGET_EXHAUSTED'):
            self.sup.reserve(grant_id='a',call_id='second',role='implementer',estimated_max_usd='3')
        self.assertEqual(self.sup.state()['grants']['a']['calls_used']['implementer'],1)

    def test_zero_budget_never_dispatches(self):
        # No 'grant' CLI and no ProviderAdapter; no potential external dispatch.
        self.assertFalse(nw.POLICY['provider_execution_enabled'])
        self.assertEqual(self.sup.tick()['provider_calls_executed_by_supervisor'],0)

    def test_type_safe_failure_and_gate_contradiction(self):
        with self.assertRaisesRegex(ValueError,'CONTRADICTORY_REVIEW_PASS'):
            self.sup.attest_round(evidence(1,['B1'],verdict='PASS'))
        with self.assertRaisesRegex(ValueError,'CONTRADICTORY_GATES'):
            self.sup.attest_round(evidence(1,['B1'],passed_gates=['B1']))

    def test_host_crash_reloads_existing_ledger(self):
        self.sup.attest_round(evidence(1,['B1','B2']))
        self.sup.attest_round(evidence(2,['B1']))
        reopened=nw.Supervisor(self.root)
        self.assertEqual(len(reopened.state()['tasks']['ipc']['rounds']),2)
        self.assertEqual(reopened.tick()['status'],'PAUSED_RESOURCE')

    def test_heartbeat_does_not_change_event_count(self):
        before=self.sup.state()['event_count']
        for _ in range(4):self.sup.tick()
        self.assertEqual(self.sup.state()['event_count'],before)

    def test_cli_inspect_only(self):
        status=nw.main(['status','--root',str(self.root)])
        verify=nw.main(['verify','--root',str(self.root)])
        self.assertEqual((status,verify),(0,0))

if __name__ == '__main__':
    unittest.main(verbosity=2)

# Additional tests are discovered by unittest even though this class is placed after
# the module's manual __main__ block. No model/native execution ever occurs.
class NativeBridgeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.sup=nw.Supervisor(self.root/'ledger')
        self.sup.register(task())
        self.contract={'id':'ipc','git_base_sha1':'899b5dfc55f1911aa4a8094db9cff6f5e60fce54',
                       'allowed_paths':['noemaforge/src/windows_toolproxy_ipc.py'],
                       'immutable_tests':True,'required_gates':['B1','B2','B3','B4']}
        self.contract_path=self.root/'task.json'
        self.contract_path.write_text(json.dumps(self.contract))
        self.zip_path=self.root/'private.zip'

    def test_native_mismatch_binding_is_auditable_and_does_not_dispatch(self):
        from unittest import mock
        with mock.patch('nw_native_v385_bridge.qualify',return_value={
            'outer_sha256': h('archive'),
            'native_sealed_git_base_sha1':'a3c172f5d60113876f0c103010de411fc30b8c38',
            'status':'NATIVE_EXACT_BASE_MISMATCH_BLOCKED','installed':None}):
            r=self.sup.native_bind(archive=self.zip_path,task_file=self.contract_path)
        self.assertEqual(r['status'],'NATIVE_EXACT_BASE_MISMATCH_BLOCKED')
        self.assertFalse(r['native_runner_executed'])
        self.assertEqual(self.sup.state()['event_count'],2)
        self.assertEqual(len(nw.Supervisor(self.root/'ledger').state()['tasks']['ipc']['native_bindings']),1)
        self.assertFalse(nw.POLICY['provider_execution_enabled'])

    def test_native_duplicate_binding_is_rejected(self):
        from unittest import mock
        with mock.patch('nw_native_v385_bridge.qualify',return_value={
            'outer_sha256': h('archive'),
            'native_sealed_git_base_sha1':'a3c172f5d60113876f0c103010de411fc30b8c38',
            'status':'NATIVE_EXACT_BASE_MISMATCH_BLOCKED','installed':None}):
            self.sup.native_bind(archive=self.zip_path,task_file=self.contract_path)
            before=self.sup.state()['event_count']
            with self.assertRaisesRegex(ValueError,'NATIVE_BIND_DUPLICATE'):
                self.sup.native_bind(archive=self.zip_path,task_file=self.contract_path)
        self.assertEqual(self.sup.state()['event_count'],before)

    def test_native_scope_mismatch_rejected_without_append(self):
        from unittest import mock
        self.contract['allowed_paths']=['noemaforge/src/different.py']
        self.contract_path.write_text(json.dumps(self.contract))
        with mock.patch('nw_native_v385_bridge.qualify',return_value={
            'outer_sha256': h('archive'),
            'native_sealed_git_base_sha1':'a3c172f5d60113876f0c103010de411fc30b8c38',
            'status':'NATIVE_EXACT_BASE_MISMATCH_BLOCKED','installed':None}):
            with self.assertRaisesRegex(ValueError,'NATIVE_BIND_SCOPE_MISMATCH'):
                self.sup.native_bind(archive=self.zip_path,task_file=self.contract_path)
        self.assertEqual(self.sup.state()['event_count'],1)

    def test_tampered_native_event_detected_on_replay(self):
        from unittest import mock
        with mock.patch('nw_native_v385_bridge.qualify',return_value={
            'outer_sha256': h('archive'),
            'native_sealed_git_base_sha1':'a3c172f5d60113876f0c103010de411fc30b8c38',
            'status':'NATIVE_EXACT_BASE_MISMATCH_BLOCKED','installed':None}):
            self.sup.native_bind(archive=self.zip_path,task_file=self.contract_path)
        p=self.sup.ledger.path
        p.write_bytes(p.read_bytes().replace(b'NATIVE_EXACT_BASE_MISMATCH_BLOCKED',b'NATIVE_BASE_MATCH_REQUIRES_HOST_AND_OWNER_GATE'))
        with self.assertRaises(ValueError):
            self.sup.state()

    def test_unrelated_task_cannot_receive_native_binding(self):
        self.contract['id']='other'
        self.contract_path.write_text(json.dumps(self.contract))
        with self.assertRaises(Exception):
            self.sup.native_bind(archive=self.zip_path,task_file=self.contract_path)
        self.assertEqual(self.sup.state()['event_count'],1)
