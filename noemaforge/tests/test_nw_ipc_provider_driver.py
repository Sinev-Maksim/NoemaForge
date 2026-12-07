"""Offline mock-providers only: never invoke real Claude/Codex or generated code."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
import nw_ipc_execution_bridge as ipc
import nw_ipc_execution_gate as handoff
import nw_continuous_supervisor as sup
from nw_continuous_supervisor import Supervisor
from nw_ipc_provider_driver import (DenyByDefaultPermits, RoundDriver,
    ProviderReceipt, PinnedSubprocessBackend, UnattestedHost, exact_inventory,
    parse_review, exact_git_identity)

SRC = Path('noemaforge/src/windows_toolproxy_ipc.py')
TEST = Path('noemaforge/tests/test_windows_native_toolproxy_ipc.py')

def sha(data): return hashlib.sha256(data).hexdigest()

def git(root, *args):
    p=subprocess.run(['git','-C',str(root),*args],check=False,capture_output=True,timeout=10)
    if p.returncode:raise RuntimeError('git failure '+str(p.stderr))
    return p.stdout.decode().strip()


class FakePermits:
    def __init__(self):self.roles=[]
    def check(self, **kw):self.roles.append(kw['role'])


class FakeBackend:
    def __init__(self, *, anomalies=(), blockers=('B2','B3','B4')):
        self.calls=[]
        self.anomalies=set(anomalies)
        self.blockers=blockers
    def call(self, *, role, prompt, cwd, output, timeout_sec):
        self.calls.append(role)
        if role=='implementer':
            target=cwd/SRC
            lines=target.read_text().splitlines()
            count=int(lines[0].split('=')[1])
            target.write_text(f'value={count+1}\n')
            if 'mutate_test' in self.anomalies:(cwd/TEST).write_text('tampered=1\n')
            if 'extra_file' in self.anomalies:(cwd/'EXTRA.txt').write_text('rogue\n')
            data=b'implementer mock reply'
        else:
            if 'mutate_reviewer' in self.anomalies:(cwd/SRC).write_text('value=199\n')
            data=("Verdict: FAIL\n## Blocking Issues\n" +
                  ''.join(f'- **B{i}: {"blocking" if "B"+str(i) in self.blockers else "resolved"}.**\n' for i in range(1,5))+
                  '## Unverified\nNone.\n## Suggested smallest next patch\nFix it.\nGLOBAL_DECISION: NOT_REQUIRED\n').encode()
            if 'missing_b1' in self.anomalies:data=data.replace(b'B1: resolved',b'B1: ignored')
        output.write_bytes(data)
        estimate='0.45' if role=='implementer' else '0.55'
        if role=='implementer' and 'no_usage' in self.anomalies:estimate=None
        return ProviderReceipt(role,sha(data),estimate,False,0)


class TestDriver(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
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
        # Testing a synthetic owner permit (not connected to the public CLI).
        self.s.grant({'id':'test-grant','work_item_id':'nw-ipc-afpipe',
            'max_implementer_calls':10,'max_reviewer_calls':10,'max_estimated_usd':'100'},
            owner_confirm=True)
        self.permits=FakePermits()
        # Only the test fixture switches in-memory policy; production source
        # and CLI always disable dispatch. This grants no cloud access.
        self.policy_patch=patch.dict(sup.POLICY, {
            'provider_execution_enabled':True,
            'trusted_native_adapter_attested':True})
        self.policy_patch.start();self.addCleanup(self.policy_patch.stop)
    def runone(self, backend=None, permits=None, i=1):
        return RoundDriver(self.s,backend or FakeBackend(),permits if permits is not None else self.permits).one_round(
            task_id='nw-ipc-afpipe', grant_id='test-grant', workspace=self.ws,
            source_rel=SRC, test_rel=TEST, base_test_sha=self.test_sha,
            prompt='Fix B1 B2 B3 B4', output_dir=self.out,
            call_ids=(f'impl{i}',f'review{i}'),timeout_sec=60)

    def test_default_production_policy_blocks_even_fake_permits(self):
        with patch.dict(sup.POLICY, {'provider_execution_enabled':False}):
            with self.assertRaisesRegex(ValueError,'PROVIDER_DISPATCH_POLICY_DISABLED'):
                self.runone(FakeBackend(), permits=FakePermits())
        self.assertEqual(self.s.state()['calls'], {})

    def test_foreground_serve_no_worker_with_default_policy(self):
        with patch.dict(sup.POLICY, {'provider_execution_enabled':False,
                                     'trusted_native_adapter_attested':False}):
            with self.assertRaisesRegex(ValueError,'TRUSTED_IPC_ROUND_HOOK_NOT_ENABLED'):
                self.s.serve(max_ticks=1, trusted_round_hook=lambda s: None)
            with patch.object(sup.time, 'sleep', return_value=None):
                self.s.serve(poll_seconds=1, max_ticks=2)
        self.assertEqual(self.s.state()['calls'], {})

    def test_internal_hook_runs_three_rounds_under_single_host_lease(self):
        rounds=[]
        def hook(s):
            i=len(rounds)+1
            b=FakeBackend(blockers=tuple(f'B{x}' for x in range(i+1, 5)))
            result=RoundDriver(s,b,self.permits).one_round(
                task_id='nw-ipc-afpipe',grant_id='test-grant', workspace=self.ws,
                source_rel=SRC,test_rel=TEST,base_test_sha=self.test_sha,
                prompt='mock-only',output_dir=self.out,
                call_ids=(f'impl{i}',f'review{i}'),timeout_sec=60,
                _lease_already_held=True)
            rounds.append(result)
        with patch.object(sup.time,'sleep', return_value=None):
            self.s.serve(poll_seconds=1,max_ticks=3,trusted_round_hook=hook)
        self.assertEqual([x['round'] for x in rounds],[1,2,3])
        self.assertTrue(self.s.state()['tasks']['nw-ipc-afpipe']['checkpoints'][0]['progress'])
        self.assertFalse(any(c['outcome']=='UNKNOWN_RESERVED' for c in self.s.state()['calls'].values()))

    def test_cross_task_budget_grant_denied_before_model_call(self):
        self.s.register({'id':'unrelated', 'base_sha256':self.sha,
            'allow_paths':[ipc.SOURCE], 'required_gates':['B1','B2','B3','B4'],
            'immutable_tests':True})
        self.s.grant({'id':'other-grant', 'work_item_id':'unrelated',
            'max_implementer_calls':10, 'max_reviewer_calls':10,
            'max_estimated_usd':'100'}, owner_confirm=True)
        backend=FakeBackend()
        with self.assertRaisesRegex(ValueError,'GRANT_TASK_MISMATCH'):
            RoundDriver(self.s,backend,self.permits).one_round(
                task_id='nw-ipc-afpipe', grant_id='other-grant', workspace=self.ws,
                source_rel=SRC, test_rel=TEST, base_test_sha=self.test_sha,
                prompt='mock-only', output_dir=self.out,
                call_ids=('cross-impl','cross-rev'), timeout_sec=60)
        self.assertEqual(backend.calls,[])
        self.assertNotIn('cross-impl',self.s.state()['calls'])

    def test_denies_first_paid_call_when_second_role_budget_would_fail(self):
        self.s.grant({'id':'tight-budget', 'work_item_id':'nw-ipc-afpipe',
            'max_implementer_calls':10, 'max_reviewer_calls':10,
            'max_estimated_usd':'4'}, owner_confirm=True)
        backend=FakeBackend()
        with self.assertRaisesRegex(ValueError,'ROUND_COMBINED_USD_BUDGET'):
            RoundDriver(self.s,backend,self.permits).one_round(
                task_id='nw-ipc-afpipe', grant_id='tight-budget', workspace=self.ws,
                source_rel=SRC, test_rel=TEST, base_test_sha=self.test_sha,
                prompt='mock-only', output_dir=self.out,
                call_ids=('tight-impl','tight-rev'), timeout_sec=60,
                implementer_cap='3', reviewer_cap='3')
        self.assertEqual(backend.calls,[])
        self.assertNotIn('tight-impl',self.s.state()['calls'])

    def test_denies_first_paid_call_when_reviewer_quota_is_zero(self):
        self.s.grant({'id':'no-reviewer', 'work_item_id':'nw-ipc-afpipe',
            'max_implementer_calls':10, 'max_reviewer_calls':0,
            'max_estimated_usd':'100'}, owner_confirm=True)
        backend=FakeBackend()
        with self.assertRaisesRegex(ValueError,'ROUND_REQUIRES_BOTH_ROLE_CALLS'):
            RoundDriver(self.s,backend,self.permits).one_round(
                task_id='nw-ipc-afpipe', grant_id='no-reviewer', workspace=self.ws,
                source_rel=SRC, test_rel=TEST, base_test_sha=self.test_sha,
                prompt='mock-only', output_dir=self.out,
                call_ids=('zero-impl','zero-rev'), timeout_sec=60)
        self.assertEqual(backend.calls,[])
        self.assertNotIn('zero-impl',self.s.state()['calls'])

    def test_denies_without_signed_and_os_attested_permits(self):
        with self.assertRaisesRegex(UnattestedHost,'HOST_SANDBOX'):
            self.runone(permits=DenyByDefaultPermits())
        self.assertEqual(self.s.state()['event_count'],4)

    def test_reviewer_receives_explicit_stable_gates_and_exact_hash(self):
        class Capture(FakeBackend):
            def __init__(self):super().__init__();self.review_prompt=''
            def call(self, **kw):
                if kw['role']=='reviewer':self.review_prompt=kw['prompt']
                return super().call(**kw)
        backend=Capture()
        result=self.runone(backend)
        text=backend.review_prompt
        self.assertIn(result['new_source_sha256'],text)
        self.assertIn(self.test_sha,text)
        for required in ('B1: pipe listener', 'B2: validate-and-send',
                         'B3: preallocation', 'B4: finite/depth-bounded',
                         'DO NOT EDIT', 'source path:line evidence',
                         'No reviewer PASS can authorize release'):
            self.assertIn(required,text)

    def test_one_mock_implementer_and_independent_reviewer_round(self):
        b=FakeBackend()
        result=self.runone(b)
        self.assertEqual(b.calls,['implementer','reviewer'])
        self.assertEqual(result['blockers'],['B2','B3','B4'])
        self.assertEqual(result['status'],'RUNNING')
        self.assertEqual(self.s.state()['event_count'],9)
        self.assertEqual(self.s.state()['tasks']['nw-ipc-afpipe']['rounds'][0]['windows_native_tests_attested'],False)
        self.assertEqual(self.s.state()['calls']['impl1']['outcome'],'COMPLETE')
        self.assertEqual(self.s.state()['calls']['review1']['outcome'],'COMPLETE')
        self.assertEqual(self.s.state()['grants']['test-grant']['estimated_usd_used'],'1.00')

    def test_immutable_tests_changed_halts_after_reservation(self):
        b=FakeBackend(anomalies=('mutate_test',))
        with self.assertRaisesRegex(ValueError,'IMMUTABLE_TESTS_CHANGED'):
            self.runone(b)
        self.assertEqual(b.calls,['implementer'])
        self.assertEqual(self.s.state()['calls']['impl1']['outcome'],'UNKNOWN_RESERVED')

    def test_rogue_file_halts_after_reservation(self):
        b=FakeBackend(anomalies=('extra_file',))
        with self.assertRaisesRegex(ValueError,'IMPLEMENTER_GIT_STATE_CHANGED'):
            self.runone(b)
        self.assertEqual(b.calls,['implementer'])
        self.assertEqual(self.s.state()['calls']['impl1']['outcome'],'UNKNOWN_RESERVED')

    def test_boolean_exit_code_fake_receipt_is_not_success(self):
        class Forged(FakeBackend):
            def call(self, **kw):
                receipt=super().call(**kw)
                if kw['role']=='implementer':
                    return ProviderReceipt(receipt.role, receipt.output_sha256,
                                           receipt.estimated_usd, False, False)
                return receipt
        with self.assertRaisesRegex(ValueError,'IMPLEMENTER_RECEIPT_SCHEMA'):
            self.runone(Forged())
        self.assertEqual(self.s.state()['calls']['impl1']['outcome'],'UNKNOWN_RESERVED')

    def test_mock_output_file_over_budget(self):
        class LargeOutput(FakeBackend):
            def call(self, **kw):
                r=super().call(**kw)
                if kw['role']=='implementer':
                    data=b'x'*(4_000_001)
                    kw['output'].write_bytes(data)
                    return ProviderReceipt(r.role,sha(data),r.estimated_usd,False,0)
                return r
        with self.assertRaisesRegex(ValueError,'IMPLEMENTER_LOG_INVALID_OR_TOO_LARGE'):
            self.runone(LargeOutput())
        self.assertEqual(self.s.state()['calls']['impl1']['outcome'],'UNKNOWN_RESERVED')

    def test_missing_implementer_cost_is_not_zero(self):
        with self.assertRaisesRegex(ValueError,'IMPLEMENTER_USAGE_UNVERIFIED'):
            self.runone(FakeBackend(anomalies=('no_usage',)))
        self.assertEqual(self.s.state()['calls']['impl1']['outcome'],'UNKNOWN_RESERVED')

    def test_missing_blocker_review_does_not_settle(self):
        with self.assertRaisesRegex(ValueError,'REVIEW_MISSING_BLOCKERS'):
            self.runone(FakeBackend(anomalies=('missing_b1',)))
        self.assertEqual(self.s.state()['calls']['review1']['outcome'],'UNKNOWN_RESERVED')

    def test_reviewer_mutation_keeps_unknown_no_retry(self):
        with self.assertRaisesRegex(ValueError,'REVIEWER_MUTATED_CODE'):
            self.runone(FakeBackend(anomalies=('mutate_reviewer',)))
        self.assertEqual(self.s.state()['calls']['review1']['outcome'],'UNKNOWN_RESERVED')

    def test_replayed_call_ids_cannot_proceed(self):
        self.runone()
        with self.assertRaisesRegex(ValueError,'REPLAY_OUTPUT'):
            self.runone(i=1)

    def test_three_improving_rounds_checkpoint(self):
        self.runone(FakeBackend(blockers=('B2','B3','B4')),i=1)
        self.runone(FakeBackend(blockers=('B3','B4')),i=2)
        x=self.runone(FakeBackend(blockers=('B4',)),i=3)
        self.assertEqual(x['status'],'PROGRESS_EVIDENCED')
        t=self.s.state()['tasks']['nw-ipc-afpipe']
        self.assertEqual(len(t['checkpoints']),1)
        self.assertTrue(t['checkpoints'][0]['progress'])

    def test_unrelated_change_to_readme_halts(self):
        class Rogue(FakeBackend):
            def call(self, **kw):
                receipt=super().call(**kw)
                if kw['role']=='implementer':(kw['cwd']/'README.md').write_text('altered\n')
                return receipt
        with self.assertRaisesRegex(ValueError,'IMPLEMENTER_GIT_STATE_CHANGED'):
            self.runone(Rogue())

    def test_no_shell_execution_or_model_calls_on_construct(self):
        nonexistent = self.ws.resolve() / 'nonexistent-test-provider.exe'
        self.assertTrue(nonexistent.is_absolute())
        self.assertFalse(nonexistent.exists())
        backend=PinnedSubprocessBackend(argv_by_role={
            'implementer':(str(nonexistent),'--some-flag'),
            'reviewer':(str(nonexistent),'--other-flag')},
            pinned_exe_sha256={'implementer':'0'*64,'reviewer':'0'*64})
        self.assertEqual(self.s.state()['calls'],{})
        self.assertEqual(backend.argv['reviewer'][1],'--other-flag')

    def test_git_state_attested(self):
        self.assertEqual(len(exact_git_identity(self.ws)[0]),40)
        self.assertIn('README.md',exact_inventory(self.ws))

    def test_review_parser_rejects_unpaired_unresolved_pass(self):
        with self.assertRaisesRegex(ValueError,'FALSE_REVIEW_PASS'):
            parse_review('Verdict: PASS\n' + '\n'.join(f'B{i}: blocking' for i in range(1,5))+'\nGLOBAL_DECISION: NOT_REQUIRED\n')

if __name__=='__main__':unittest.main()
