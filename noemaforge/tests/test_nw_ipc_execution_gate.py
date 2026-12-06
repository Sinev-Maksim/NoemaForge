"""Offline-only: no actual provider calls, Windows shell or agent-written tests."""
from __future__ import annotations

from copy import deepcopy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import nw_ipc_execution_bridge as ipc
import nw_ipc_execution_gate as gate
import nw_continuous_supervisor as nw

TASK_ID='nw-ipc-afpipe'
ZIP_BYTES=b'fixture-only'


def report():
    return {
        'status': 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH',
        'provider_execution_authorized': False,
        'native_runner_compatible': False,
        'provider_calls_executed_by_probe': 0,
        'generated_tests_executed_by_probe': False,
        'nf_native_calls_authorized': 0,
        'release': 'BLOCKED',
        'workspace': {
            'git_head_sha1': ipc.GIT_HEAD,
            'observed_source_sha256': ipc.FILE_HASHES[ipc.SOURCE],
            'observed_test_sha256': ipc.FILE_HASHES[ipc.TEST],
            'verified_worktree_inventory_files': 2376,
            'modified_paths': [ipc.SOURCE, ipc.TEST],
        },
        'evidence': {
            'saved_verdict': 'FAIL_B1_B2_B3_B4',
            'saved_verdict_sha256': ipc.SAVED_SHA['round-04-review-partial/verdict.md'],
            'saved_state_sha256': ipc.SAVED_SHA['state.json'],
            'saved_claude_calls_consumed': 1,
            'saved_codex_calls_consumed': 1,
            'remaining_calls_legacy_owner_authorization': {'claude':1,'codex':1},
        },
    }


class ExecutionHandoffTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup)
        self.s=nw.Supervisor(Path(td.name)/'state')
        self.s.register({'id':TASK_ID,'base_sha256':ipc.FILE_HASHES[ipc.SOURCE],
                         'allow_paths':[ipc.SOURCE], 'required_gates':['B1','B2','B3','B4'],
                         'immutable_tests':True})
        self.s.ledger.append('IPC_BIND', {
            'id':TASK_ID, 'apiVersion':ipc.API,
            'status':'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH',
            'git_head_sha1':ipc.GIT_HEAD,
            'source_sha256':ipc.FILE_HASHES[ipc.SOURCE],
            'test_sha256':ipc.FILE_HASHES[ipc.TEST],
            'review_sha256':ipc.SAVED_SHA['round-04-review-partial/verdict.md'],
            'evidence_state_sha256':ipc.SAVED_SHA['state.json'],
            'native_compatible':False,'execution_authorized':False,
        })
        self.report=report()
    def proposal(self):
        return gate.construct_handoff(self.s.state(),TASK_ID,self.report,
                                      zip_sha256=hashlib.sha256(ZIP_BYTES).hexdigest())
    def test_supervisor_public_cli_integration(self):
        import contextlib, io, json
        stdout=io.StringIO()
        with (mock.patch.object(ipc, 'probe', return_value=self.report),
              mock.patch.object(ipc, 'read_plain', return_value=ZIP_BYTES),
              contextlib.redirect_stdout(stdout)):
            rc=nw.main(['ipc-handoff', '--root', str(self.s.ledger.root),
                         '--task-id', TASK_ID, '--workspace', 'unused',
                         '--evidence-zip','unused'])
        self.assertEqual(rc,0)
        res=json.loads(stdout.getvalue().strip())
        self.assertFalse(res['real_provider_dispatch'])
        self.assertEqual(self.s.state()['event_count'],3)

    def test_cli_no_dispatch_on_unverified_evidence(self):
        import contextlib, io
        stderr=io.StringIO()
        with (mock.patch.object(ipc, 'probe', side_effect=ipc.IPCProbeError('MISMATCH')),
              contextlib.redirect_stderr(stderr)):
            rc=nw.main(['ipc-handoff', '--root', str(self.s.ledger.root),
                        '--task-id', TASK_ID, '--workspace','unused',
                        '--evidence-zip','unused'])
        self.assertEqual(rc,2)
        self.assertIn('FAIL_CLOSED=MISMATCH', stderr.getvalue())
        self.assertEqual(self.s.state()['event_count'],2)

    def test_build_handoff_without_cloud_calls(self):
        p=self.proposal()
        self.assertEqual(p['unresolved_stable_blockers'],['B1','B2','B3','B4'])
        self.assertFalse(p['ready_for_provider_dispatch'])
        self.assertEqual(p['legacy_calls_remaining_at_snapshot'],{'implementer':1,'reviewer':1})
        self.assertEqual(p['new_model_calls_authorized'],0)
        self.assertEqual(self.s.state()['event_count'],2)
    def test_seal_handoff_just_once_and_replay_restart(self):
        with mock.patch.object(ipc,'probe',return_value=self.report),mock.patch.object(ipc,'read_plain',return_value=ZIP_BYTES):
            out=gate.prepare(self.s,task_id=TASK_ID,workspace=Path('unused'),evidence_zip=Path('unused'))
            self.assertEqual(out['ledger_seq'],3)
            self.assertEqual(out['status'],'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH')
            self.assertFalse(out['real_provider_dispatch'])
            self.assertEqual(self.s.state()['event_count'],3)
            second=nw.Supervisor(self.s.ledger.root)
            self.assertEqual(second.state()['tasks'][TASK_ID]['ipc_handoffs'][0]['review_sha256'],
                             ipc.SAVED_SHA['round-04-review-partial/verdict.md'])
            with self.assertRaisesRegex(gate.ExecutionGateError,'ALREADY_RECORDED'):
                gate.prepare(second,task_id=TASK_ID,workspace=Path('unused'),evidence_zip=Path('unused'))
            self.assertEqual(second.state()['event_count'],3)
            self.assertEqual(second.tick()['status'],'PAUSED_RESOURCE')
    def test_one_missing_binding_fails(self):
        s=deepcopy(self.s.state());s['tasks'][TASK_ID]['ipc_bindings']=[]
        with self.assertRaisesRegex(gate.ExecutionGateError,'EXACTLY_ONE_IPC_BIND_REQUIRED'):
            gate.construct_handoff(s,TASK_ID,self.report,zip_sha256='1'*64)
    def test_false_positive_provider_authority_fails(self):
        for field,val in [('provider_execution_authorized',True),('native_runner_compatible',True),
                          ('provider_calls_executed_by_probe',1),('generated_tests_executed_by_probe',True),
                          ('nf_native_calls_authorized',1),('release','PASS')]:
            with self.subTest(field=field):
                r=deepcopy(self.report);r[field]=val
                with self.assertRaisesRegex(gate.ExecutionGateError,'IPC_PROBE_AUTHORITY_DRIFT'):
                    gate.construct_handoff(self.s.state(),TASK_ID,r,zip_sha256='2'*64)
    def test_source_sha_drift_fails(self):
        r=deepcopy(self.report);r['workspace']['observed_source_sha256']='a'*64
        with self.assertRaisesRegex(gate.ExecutionGateError,'IPC_WORKTREE_NOT_EXACTLY_ATTESTED'):
            gate.construct_handoff(self.s.state(),TASK_ID,r,zip_sha256='2'*64)
    def test_modified_paths_and_inventory_fails(self):
        for field,value in [('modified_paths',[ipc.SOURCE]),('verified_worktree_inventory_files',2375)]:
            with self.subTest(field=field):
                r=deepcopy(self.report);r['workspace'][field]=value
                with self.assertRaisesRegex(gate.ExecutionGateError,'IPC_WORKTREE_NOT_EXACTLY_ATTESTED'):
                    gate.construct_handoff(self.s.state(),TASK_ID,r,zip_sha256='2'*64)
    def test_legacy_budget_not_recognized_as_fresh_grant(self):
        r=deepcopy(self.report)
        r['evidence']['remaining_calls_legacy_owner_authorization']={'claude':3,'codex':3}
        with self.assertRaisesRegex(gate.ExecutionGateError,'REVIEW_OR_BUDGET_DRIFT'):
            gate.construct_handoff(self.s.state(),TASK_ID,r,zip_sha256='2'*64)
    def test_review_pass_forgery_not_allowed(self):
        r=deepcopy(self.report);r['evidence']['saved_verdict']='PASS'
        with self.assertRaisesRegex(gate.ExecutionGateError,'REVIEW_OR_BUDGET_DRIFT'):
            gate.construct_handoff(self.s.state(),TASK_ID,r,zip_sha256='2'*64)
    def test_unreconciled_provider_reservation_blocks(self):
        s=deepcopy(self.s.state())
        s['calls']['uncertain']={'outcome':'UNKNOWN_RESERVED'}
        with self.assertRaisesRegex(gate.ExecutionGateError,'PROVIDER_CALL_OUTCOME_UNRECONCILED'):
            gate.construct_handoff(s,TASK_ID,self.report,zip_sha256='2'*64)
    def test_not_eligible_after_terminal(self):
        s=deepcopy(self.s.state());s['tasks'][TASK_ID]['status']='STOPPED_RECURSION'
        with self.assertRaisesRegex(gate.ExecutionGateError,'TASK_NOT_ELIGIBLE_FOR_HANDOFF'):
            gate.construct_handoff(s,TASK_ID,self.report,zip_sha256='2'*64)
    def test_policy_forgery_does_not_authorize_model(self):
        s=deepcopy(self.s.state());s['policy']=dict(s['policy'],provider_execution_enabled=True)
        with self.assertRaisesRegex(gate.ExecutionGateError,'SUPERVISOR_AUTHORITY_UNEXPECTED'):
            gate.construct_handoff(s,TASK_ID,self.report,zip_sha256='2'*64)
    def test_unknown_task_fails(self):
        with self.assertRaisesRegex(gate.ExecutionGateError,'IPC_WORK_ITEM_NOT_REGISTERED'):
            gate.construct_handoff(self.s.state(),'wrong',self.report,zip_sha256='2'*64)
    def test_archive_sha_validated(self):
        with self.assertRaisesRegex(gate.ExecutionGateError,'BAD_ARCHIVE_SHA'):
            gate.construct_handoff(self.s.state(),TASK_ID,self.report,zip_sha256='wrong')
    def test_replay_rejects_rewritten_authorization(self):
        p=self.proposal();p['ready_for_provider_dispatch']=True
        with self.s.ledger.lease():self.s.ledger.append('IPC_HANDOFF',p)
        with self.assertRaisesRegex(ValueError,'IPC_HANDOFF_CANNOT_AUTHORIZE_EXECUTION'):
            self.s.state()
    def test_replay_rejects_tampered_ledger_head(self):
        p=self.proposal();p['prior_ledger_head']='f'*64
        with self.s.ledger.lease():self.s.ledger.append('IPC_HANDOFF',p)
        with self.assertRaisesRegex(ValueError,'IPC_HANDOFF_CANNOT_AUTHORIZE_EXECUTION'):
            self.s.state()
    def test_replay_rejects_wrong_budget_snapshot(self):
        p=self.proposal();p['legacy_calls_remaining_at_snapshot']={'implementer':99,'reviewer':99}
        with self.s.ledger.lease():self.s.ledger.append('IPC_HANDOFF',p)
        with self.assertRaisesRegex(ValueError,'IPC_HANDOFF_CANNOT_AUTHORIZE_EXECUTION'):
            self.s.state()
    def test_real_transport_always_unavailable(self):
        with self.assertRaisesRegex(gate.ExecutionGateError,'REAL_PROVIDER_DISPATCH_NOT_IMPLEMENTED_OR_AUTHORIZED'):
            gate.no_dispatch(shell='Claude',model='Codex')
    def test_duplicate_handoff_event_fails_replay(self):
        p=self.proposal()
        with self.s.ledger.lease():
            self.s.ledger.append('IPC_HANDOFF',p)
            p2=dict(p);p2['prior_ledger_head']=self.s.state()['head_hash']
            self.s.ledger.append('IPC_HANDOFF',p2)
            with self.assertRaisesRegex(ValueError,'IPC_HANDOFF_MISSING_BIND_OR_REPLAY'):
                self.s.state()
    def test_no_model_call_or_extra_ledger_effect_on_preflight_failure(self):
        with mock.patch.object(ipc,'probe',side_effect=ipc.IPCProbeError('HOST_NOT_READY')):
            with self.assertRaisesRegex(ipc.IPCProbeError,'HOST_NOT_READY'):
                gate.prepare(self.s,task_id=TASK_ID,workspace=Path('unused'),evidence_zip=Path('unused'))
        self.assertEqual(self.s.state()['event_count'],2)
    def test_absence_of_new_budget_keeps_paused(self):
        self.assertEqual(self.s.tick()['reason'],'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL')
        self.assertEqual(self.s.state()['grants'],{})

if __name__=='__main__':unittest.main()
