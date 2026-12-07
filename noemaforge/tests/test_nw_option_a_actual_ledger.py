"""Actual supervisor/ledger/scope guard with synthetic provider transport only.
Temporary Git repository; no product checkout, real provider, or Windows policy.
"""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import nw_ipc_execution_bridge as ipc
import nw_ipc_execution_gate as handoff
import nw_continuous_supervisor as sup
from nw_continuous_supervisor import Supervisor
from nw_native_cli_accounting import MODE, PINS
from nw_native_cli_round_driver import NativeCliRoundDriver, TransportResult
from nw_native_cli_recovery import recovery_state, verify_completed_pair

SRC = Path('noemaforge/src/windows_toolproxy_ipc.py')
TEST = Path('noemaforge/tests/test_windows_native_toolproxy_ipc.py')

def sha(data): return hashlib.sha256(data).hexdigest()

def git(root,*args):
    p=subprocess.run(['git','-C',str(root),*args],check=False,capture_output=True,timeout=10)
    if p.returncode:raise RuntimeError('fixture git failure')
    return p.stdout.decode().strip()

class Permits:
    def __init__(self):self.review_checks=0;self.interrupt=False
    def check(self,**kw):
        if kw['role']=='reviewer':
            self.review_checks+=1
            if self.interrupt and self.review_checks==2:raise ValueError('FIXTURE_REVIEW_INTERRUPTED')

class SyntheticTransport:
    def __init__(self,s,blockers=('B1','B2','B3'),fail=False):self.s=s;self.calls=[];self.blockers=blockers;self.fail=fail
    def call(self,*,role,call_id,prompt,cwd,stdout,stderr,timeout_sec,claude_estimate_cap_usd):
        assert self.s.state()['lab_accounting']['calls'][call_id]['outcome']=='UNKNOWN_RESERVED'
        self.calls.append(role)
        if role=='implementer':
            target=cwd/SRC;n=int(target.read_text().split('=')[1]);target.write_bytes(f'value={n+1}\n'.encode())
            raw=json.dumps(dict(type='result',subtype='success',is_error=False,num_turns=3,duration_api_ms=1000,total_cost_usd=1.5,session_id='synthetic-'+call_id)).encode()
        else:
            report=('Verdict: '+('FAIL' if self.blockers else 'PASS')+'\nCANDIDATE_SHA256: '+sha((cwd/SRC).read_bytes())+
                    '\nBASELINE_TEST_SHA256: '+sha((cwd/TEST).read_bytes())+'\n'+
                    ''.join(f'B{i}: '+('blocking' if 'B'+str(i) in self.blockers else 'resolved')+'\n' for i in range(1,5))+
                    'GLOBAL_DECISION: NOT_REQUIRED')
            events=[{'type':'turn.started'},{'type':'item.completed','item':{'type':'agent_message','text':report}},
                    {'type':'turn.completed','usage':{'input_tokens':100,'cached_input_tokens':20,'output_tokens':10}}]
            raw=b'\n'.join(json.dumps(e).encode() for e in events)+b'\n'
        stdout.write_bytes(raw);stderr.write_bytes(b'fixture only')
        return TransportResult(role,call_id,PINS[role],sha(raw),1 if self.fail else 0,False)

class ActualLedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.ws=self.root/'worktree';self.ws.mkdir()
        self.out=self.root/'outputs';self.out.mkdir()
        (self.ws/SRC).parent.mkdir(parents=True)
        (self.ws/TEST).parent.mkdir(parents=True)
        self.source_bytes=b'value=1\n'
        self.test_bytes=b'assert True\n'
        (self.ws/SRC).write_bytes(self.source_bytes)
        (self.ws/TEST).write_bytes(self.test_bytes)
        git(self.ws,'init','-q')
        (self.ws/'README.md').write_text('tracked\n')
        git(self.ws,'add','README.md')
        git(self.ws,'-c','user.name=Unit Test','-c','user.email=test@example.invalid','commit','-qm','baseline')
        self.sha=sha(self.source_bytes)
        self.test_sha=sha(self.test_bytes)
        self.original_head=ipc.GIT_HEAD
        self.original_hashes=ipc.FILE_HASHES.copy()
        ipc.GIT_HEAD=git(self.ws,'rev-parse','HEAD')
        ipc.FILE_HASHES[ipc.SOURCE]=self.sha
        ipc.FILE_HASHES[ipc.TEST]=self.test_sha
        def restore():
            ipc.GIT_HEAD=self.original_head
            ipc.FILE_HASHES.clear();ipc.FILE_HASHES.update(self.original_hashes)
        self.addCleanup(restore)
        self.s=Supervisor(self.root/'state')
        self.s.register({'id':'nw-ipc-afpipe','base_sha256':self.sha,
               'allow_paths':[ipc.SOURCE],'required_gates':['B1','B2','B3','B4'],
               'immutable_tests':True})
        p={'id':'nw-ipc-afpipe','apiVersion':ipc.API,
           'status':'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH',
           'git_head_sha1':ipc.GIT_HEAD, 'source_sha256':self.sha,
           'test_sha256':self.test_sha,'review_sha256':ipc.SAVED_SHA['round-04-review-partial/verdict.md'],
           'evidence_state_sha256':ipc.SAVED_SHA['state.json'],
           'native_compatible':False,'execution_authorized':False}
        with self.s.ledger.lease():
            self.s.ledger.append('IPC_BIND',p)
            head=self.s.state()['head_hash']
            self.s.ledger.append('IPC_HANDOFF',{
              'id':'nw-ipc-afpipe','apiVersion':handoff.API,'stage':'HANDOFF_ONLY_NO_DISPATCH',
              'prior_ledger_head':head, 'git_head_sha1':ipc.GIT_HEAD,
              'source_sha256':self.sha,'test_sha256':self.test_sha,
              'review_sha256':ipc.SAVED_SHA['round-04-review-partial/verdict.md'],
              'evidence_state_sha256':ipc.SAVED_SHA['state.json'],
              'archive_sha256':'d'*64,'unresolved_stable_blockers':['B1','B2','B3','B4'],
              'legacy_calls_consumed':{'implementer':1,'reviewer':1},
              'legacy_calls_remaining_at_snapshot':{'implementer':1,'reviewer':1},
              'ready_for_provider_dispatch':False,'new_model_calls_authorized':0,
              'generated_tests_executed':False,'pending_gates':list(handoff.BLOCKERS),
              'release':'BLOCKED'})
            self.assertEqual(self.s.state()['event_count'],3)
        self.permits=Permits()
        self.policy_patch=patch.dict(sup.POLICY,{'provider_execution_enabled':True,'trusted_native_adapter_attested':True})
        self.policy_patch.start();self.addCleanup(self.policy_patch.stop)
        # Test-only typed grant fixture, never an actual owner grant.
        with self.s.ledger.lease():
            self.s.ledger.append('LAB_GRANT',{'id':'g1','task_id':'nw-ipc-afpipe','mode':MODE,
               'owner_grant_sha256':'f'*64,'max_implementer_calls':4,'max_reviewer_calls':4,'max_claude_estimated_usd':'12'})
        self.assertEqual(self.s.state()['event_count'],4)

    def runone(self,transport=None,i=1):
        output=self.out/f'round{i}';output.mkdir()
        return NativeCliRoundDriver(self.s,transport or SyntheticTransport(self.s),permits=self.permits).one_round(
            task_id='nw-ipc-afpipe',grant_id='g1',workspace=self.ws,base_test_sha=self.test_sha,prompt='synthetic only',
            output_dir=output,call_ids=(f'i{i}',f'r{i}'),implementer_cap='3',timeout_sec=60)

    def no_hook(self):
        before=self.s.state()['head_hash']
        with patch.object(sup.time,'sleep',return_value=None):
            self.s.serve(poll_seconds=1,max_ticks=2,trusted_round_hook=lambda _:self.fail('worker must not run'))
        self.assertEqual(self.s.state()['head_hash'],before)

    def test_three_rounds_real_replay_and_checkpoint(self):
        for i in range(1,4):
            self.runone(SyntheticTransport(self.s,blockers=tuple('B'+str(x) for x in range(i+1,5))),i=i)
        state=Supervisor(self.root/'state').state()
        self.assertEqual(state['event_count'],19);self.assertEqual(len(state['tasks']['nw-ipc-afpipe']['rounds']),3)
        self.assertTrue(state['tasks']['nw-ipc-afpipe']['checkpoints'][0]['progress'])
        self.assertFalse(state['lab_accounting']['unresolved']);self.assertFalse(state['lab_accounting']['round_commit_pending'])
        self.assertIsNone(state['lab_accounting']['actual_billed_usd'])
        calls=state['lab_accounting']['calls']
        self.assertEqual(len(calls),6)
        self.assertEqual(len({call['log_sha256'] for call in calls.values()}),6)

    def test_implementer_complete_review_interrupt_no_new_hook(self):
        self.permits.interrupt=True
        with self.assertRaisesRegex(ValueError,'FIXTURE_REVIEW_INTERRUPTED'):self.runone()
        self.assertEqual(recovery_state(self.s.state()),'IMPLEMENTER_COMPLETE_REVIEW_RECOVERY_REQUIRED');self.no_hook()

    def test_review_complete_commit_interrupt_read_only_recovery(self):
        original=self.s._append_lab_event_locked
        def append(kind,payload):
            if kind=='LAB_ROUND':raise ValueError('FIXTURE_COMMIT_INTERRUPTED')
            return original(kind,payload)
        with patch.object(self.s,'_append_lab_event_locked',side_effect=append):
            with self.assertRaisesRegex(ValueError,'FIXTURE_COMMIT_INTERRUPTED'):self.runone()
        state=self.s.state(); self.assertEqual(recovery_state(state),'REVIEW_COMMIT_RECOVERY_REQUIRED')
        output=self.out/'round1'
        r=verify_completed_pair(state,grant_id='g1',candidate_sha256=sha((self.ws/SRC).read_bytes()),
           baseline_test_sha256=self.test_sha,reviewer_stdout=(output/'r1.stdout.jsonl').read_bytes(),
           review_utf8=(output/'r1.review.md').read_bytes())
        self.assertEqual(r['status'],'REVIEW_ARTIFACTS_MATCH_COMMITTED_RECEIPTS');self.assertFalse(r['ledger_modified'])
        self.no_hook()

    def test_unknown_call_no_hook(self):
        with self.assertRaisesRegex(ValueError,'LAB_CALL_OUTCOME_UNKNOWN_NO_RETRY'):
            self.runone(SyntheticTransport(self.s,fail=True))
        self.assertEqual(recovery_state(self.s.state()),'UNKNOWN_CALL_NO_RETRY');self.no_hook()

    def test_advisory_pass_not_live_worker_eligible(self):
        result=self.runone(SyntheticTransport(self.s,blockers=()))
        self.assertEqual(result['status'],'CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED')
        self.assertEqual(recovery_state(self.s.state()),'NO_ELIGIBLE_TASK');self.no_hook()

    def test_disabled_policy_no_provider_attempt(self):
        transport=SyntheticTransport(self.s)
        with patch.dict(sup.POLICY,{'provider_execution_enabled':False}):
            with self.assertRaisesRegex(ValueError,'PROVIDER_DISPATCH_POLICY_DISABLED'):self.runone(transport)
        self.assertFalse(transport.calls);self.assertEqual(self.s.state()['event_count'],4)

if __name__=='__main__':unittest.main()
