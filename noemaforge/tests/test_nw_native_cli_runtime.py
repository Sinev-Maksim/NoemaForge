"""Pure/synthetic runtime qualification, never model or real Windows credential access."""
import contextlib
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from dataclasses import replace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
from nw_native_cli_accounting import PINS
from nw_native_cli_launch import (RoleProfile, build_plan, build_environment, validate_profiles, windows_path)
from nw_native_cli_recovery import recovery_state, verify_completed_pair
from nw_native_cli_streams import collect_streams
from nw_native_cli_transport import NativeTransport, HostLaunchLease
from nw_native_cli_round_driver import TransportResult


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.args = dict(role='implementer', call_id='c1', model='sonnet', prompt='synthetic task', timeout_sec=60, claude_estimate_cap_usd='3')
        self.profiles = (RoleProfile('implementer','NoemaForge.NW.Claude.'+'a'*32,'S-1-15-2-1-2-3-4-5-6-7',r'C:\NW\claude-auth'),
                         RoleProfile('reviewer','NoemaForge.NW.Codex.'+'b'*32,'S-1-15-2-2-2-3-4-5-6-7',r'C:\NW\codex-auth'))
        self.paths = dict(workspace=r'C:\NW\work',ledger=r'C:\NW\ledger',output=r'C:\NW\out',owner_home=r'C:\Users\Owner')

    def test_pinned_implementer(self):
        p=build_plan(**self.args); self.assertEqual(p.exe_sha256,PINS['implementer']); self.assertEqual(p.version,'2.1.322')
        self.assertIn('--max-budget-usd',p.argv); self.assertIn('--strict-mcp-config',p.argv)
        self.assertNotIn('--dangerously-skip-permissions',p.argv); self.assertNotIn('synthetic task',p.argv)
        self.assertEqual(p.stdin,b'synthetic task')
        self.assertNotEqual(p.digest(),build_plan(**(self.args|{'prompt':'different'})).digest())

    def test_pinned_reviewer(self):
        p=build_plan(**(self.args|dict(role='reviewer',model='gpt-6.2-astra',claude_estimate_cap_usd=None)))
        self.assertEqual(p.version,'0.162.1'); self.assertIn('read-only',p.argv); self.assertIn('model_reasoning_effort="xhigh"',p.argv)
        self.assertEqual(p.argv[-1],'-'); self.assertNotIn('--max-budget-usd',p.argv)

    def test_bad_arguments(self):
        for kw in ({'model':''},{'model':'--unsafe'},{'prompt':'\0bad'},{'timeout_sec':True},{'max_turns':0},
                   {'role':'reviewer','claude_estimate_cap_usd':'0'},{'claude_estimate_cap_usd':'0'}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):build_plan(**(self.args|kw))

    def test_local_windows_path_boundary(self):
        for raw in ('C:relative',r'\\server\share',r'C:\NW\..\x',r'C:\NW\x:stream',r'C:\NW\CON.txt',r'C:\NW\x.',r'C:\NW\x '):
            with self.subTest(raw=raw),self.assertRaises(ValueError):windows_path(raw)
        self.assertEqual(str(windows_path(r'C:\NW\work')),r'C:\NW\work')

    def test_profiles_disjoint(self):
        self.assertEqual(validate_profiles(self.profiles,**self.paths),self.profiles)
        a,b=self.profiles
        for bad in (replace(b,sid=a.sid),replace(b,config_dir=a.config_dir),replace(b,config_dir=self.paths['workspace']),
                    replace(b,config_dir=r'C:\Users\Owner\.codex'),replace(b,config_dir=r'C:\Users'),replace(b,moniker=a.moniker)):
            with self.subTest(bad=bad),self.assertRaises(ValueError):validate_profiles((a,bad),**self.paths)

    def test_environment_no_secret_inheritance(self):
        host={'LOCALAPPDATA':r'C:\Users\Owner\AppData\Local','APPDATA':r'C:\Users\Owner\AppData\Roaming',
              'USERPROFILE':r'C:\Users\Owner','OPENAI_API_KEY':'synthetic','HTTP_PROXY':'synthetic','CLAUDE_CONFIG_DIR':'wrong'}
        env=build_environment('reviewer',self.profiles[1],system_dir=r'C:\Windows\System32',scratch_dir=r'C:\NW\scratch',host_paths=host)
        self.assertEqual(env['CODEX_HOME'],self.profiles[1].config_dir);self.assertEqual(env['PATH'],r'C:\Windows\System32')
        self.assertNotIn('OPENAI_API_KEY',env);self.assertNotIn('HTTP_PROXY',env);self.assertNotIn('CLAUDE_CONFIG_DIR',env)


class RecoveryTests(unittest.TestCase):
    def state(self):return {'tasks':{'ipc':{'status':'RUNNING'}},'calls':{},'lab_accounting':{'unresolved':False,'round_commit_pending':False,'grants':{}}}
    def test_recovery_precedence(self):
        s=self.state(); self.assertEqual(recovery_state(s),'ELIGIBLE_FOR_PREFLIGHT')
        s['lab_accounting']['grants']['g']={'pending_implementer_call_id':'i1'}
        self.assertEqual(recovery_state(s),'IMPLEMENTER_COMPLETE_REVIEW_RECOVERY_REQUIRED')
        s['lab_accounting']['round_commit_pending']=True;self.assertEqual(recovery_state(s),'REVIEW_COMMIT_RECOVERY_REQUIRED')
        s['lab_accounting']['unresolved']=True;self.assertEqual(recovery_state(s),'UNKNOWN_CALL_NO_RETRY')
    def test_advisory_pass_not_worker_eligible(self):
        s=self.state(); s['tasks']['ipc']['status']='CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED'
        self.assertEqual(recovery_state(s),'NO_ELIGIBLE_TASK')
    def test_legacy_unknown_blocks(self):
        s=self.state();s['calls']['c']={'outcome':'UNKNOWN'};self.assertEqual(recovery_state(s),'UNKNOWN_CALL_NO_RETRY')
    def test_recovery_without_completed_pair_fails(self):
        with self.assertRaisesRegex(ValueError,'LAB_RECOVERY_PHASE_MISMATCH'):
            verify_completed_pair(self.state(),grant_id='g',candidate_sha256='a'*64,baseline_test_sha256='b'*64,reviewer_stdout=b'',review_utf8=b'')


class StreamTests(unittest.TestCase):
    def run_pump(self,streams,exit_codes,limit=10,timeout=2):
        closed=[]; clock=[0]
        def read(name,n):
            val=streams[name].pop(0) if streams[name] else b''
            return val
        def now(): clock[0]+=.01;return clock[0]
        out=collect_streams(read_chunk=read,poll_exit=lambda:exit_codes.pop(0) if exit_codes else None,
                            close_job=lambda:closed.append(True),timeout_sec=timeout,per_stream_limit=limit,now=now,sleep=lambda _:None)
        return out,closed
    def test_separate_streams(self):
        out,closed=self.run_pump({'stdout':[b'json',None,b''], 'stderr':[b'warn',b'']},[None,0])
        self.assertEqual(out,(0,b'json',b'warn'));self.assertEqual(closed,[True])
    def test_output_limit_kills(self):
        with self.assertRaises(ValueError):self.run_pump({'stdout':[b'01234567890'], 'stderr':[None]},[None])
    def test_timeout(self):
        with self.assertRaisesRegex(ValueError,'LAB_PROCESS_TIMEOUT'):
            self.run_pump({'stdout':[b''], 'stderr':[b'']},[],timeout=1)
    def test_bad_callback(self):
        with self.assertRaisesRegex(ValueError,'LAB_STREAM_READ_INVALID'):
            self.run_pump({'stdout':['not bytes'], 'stderr':[b'']},[None])


class TransportTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);r=Path(td.name).resolve();self.work=r/'work';self.work.mkdir();self.out=r/'out';self.out.mkdir()
        self.res={'id':'c1','grant_id':'g','role':'implementer','outcome':'UNKNOWN_RESERVED','exe_sha256':PINS['implementer'],'claude_estimate_cap_usd':'3'}
        self.g={'pending_implementer_call_id':'c1','owner_grant_sha256':'f'*64}
        self.state={'policy':{'provider_execution_enabled':False,'trusted_native_adapter_attested':False,'native_nf_model_calls_authorized':0},'lab_accounting':{'calls':{'c1':self.res},'grants':{'g':self.g}}}
        self.s=type('S',(),{'state':lambda _:self.state})();self.models={'implementer':'sonnet','reviewer':'gpt-6.2-astra'};self.events=[]
    def call(self,t):return t.call(role='implementer',call_id='c1',prompt='synthetic',cwd=self.work,stdout=self.out/'stdout',stderr=self.out/'stderr',timeout_sec=60,claude_estimate_cap_usd='3')
    def enable_fixture(self):
        self.state['policy'].update(provider_execution_enabled=True,trusted_native_adapter_attested=True)
        gate=patch('nw_production_composition.require_live_transport',return_value=None)
        gate.start();self.addCleanup(gate.stop)
    def test_policy_blocks_before_host(self):
        with self.assertRaisesRegex(ValueError,'PROVIDER_DISPATCH_POLICY_DISABLED'):self.call(NativeTransport(self.s,models=self.models,authority=object(),engine=object()))
    def test_missing_engine(self):
        self.enable_fixture()
        with self.assertRaisesRegex(ValueError,'LAB_VERIFIED_HOST_ENGINE_REQUIRED'):self.call(NativeTransport(self.s,models=self.models))
    def test_no_reservation(self):
        self.enable_fixture();self.res['outcome']='COMPLETE'
        with self.assertRaisesRegex(ValueError,'LAB_TRANSPORT_RESERVATION_MISMATCH'):self.call(NativeTransport(self.s,models=self.models,authority=object(),engine=object()))
    def test_bound_host_lease(self):
        self.enable_fixture();events=self.events
        class Authority:
            @contextlib.contextmanager
            def acquire(self,*,plan,reservation,grant,workspace,output_dir):
                events.append('acquire');yield HostLaunchLease(plan.role,plan.call_id,plan.digest(),grant['owner_grant_sha256'],'a'*64,'synthetic',object());events.append('release')
            def check(self,lease,*,plan,phase):events.append(phase)
        class Engine:
            def execute(self,*,plan,lease,authority,cwd,stdout,stderr):
                authority.check(lease,plan=plan,phase='before_resume');data=b'{"synthetic":true}';stdout.write_bytes(data);stderr.write_bytes(b'')
                return TransportResult(plan.role,plan.call_id,plan.exe_sha256,hashlib.sha256(data).hexdigest(),0,False)
        r=self.call(NativeTransport(self.s,models=self.models,authority=Authority(),engine=Engine()));self.assertEqual(r.exit_code,0)
        self.assertEqual(events,['acquire','before_launch','before_resume','after_exit','release'])
    def test_wrong_lease_blocks_engine(self):
        self.enable_fixture()
        class Authority:
            @contextlib.contextmanager
            def acquire(self,*,plan,**kw):yield HostLaunchLease(plan.role,plan.call_id,'0'*64,'f'*64,'a'*64,'synthetic',object())
        with self.assertRaisesRegex(ValueError,'LAB_HOST_LEASE_SCOPE'):self.call(NativeTransport(self.s,models=self.models,authority=Authority(),engine=object()))

if __name__=='__main__':unittest.main()
