"""Offline simulated provider E2E; never contacts any model or NF runtime."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import argparse
import hashlib

SOURCE = Path(__file__).resolve().parents[1] / 'tools' / 'windows_native_autonomous_repair.py'
if not SOURCE.is_file():
    SOURCE = Path(__file__).with_name('NW-Autonomous-Repair.py')
spec = importlib.util.spec_from_file_location('nw_autonomous_repair', SOURCE)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

REVIEW_FAIL = 'Verdict: FAIL\nBlocking Issues:\n- File needs correction\nUnverified:\n- Tests not run\nSuggested smallest next patch:\n- Modify source\n'
REVIEW_PASS = 'Verdict: PASS\nBlocking Issues:\nNone\nUnverified:\n- Tests not run\nSuggested smallest next patch:\nNone\n'

FAKE_CLI = r'''#!/usr/bin/env python3
import json, os, pathlib, sys
args=sys.argv[1:]
if args[:2] in (['auth','status'],['login','status']):
    sys.exit(0)
input_text=sys.stdin.read()
if '-p' in args:
    dest=pathlib.Path.cwd()/'noemaforge/src/windows_toolproxy_ipc.py'
    if os.environ.get('FAKE_NO_DIFF') != '1':
        dest.write_text(dest.read_text(encoding='utf-8')+'\n#fixed\n',encoding='utf-8')
    if os.environ.get('FAKE_OUT_SCOPE') == '1':
        (pathlib.Path.cwd()/'surprise.py').write_text('evil', encoding='utf-8')
    print(json.dumps({'type':'result','subtype':'success','is_error':False,
       'num_turns':3,'total_cost_usd':1.5,'result':'done'}))
    sys.exit(0)
if 'exec' in args:
    out=pathlib.Path(args[args.index('--output-last-message')+1])
    outcome=os.environ.get('FAKE_VERDICT','PASS')
    text='Verdict: '+outcome+'\nBlocking Issues:\n'+('None' if outcome=='PASS' else '- not fixed')+'\nUnverified:\n- no tests\nSuggested smallest next patch:\n- revision\n'
    out.write_text(text, encoding='utf-8')
    print('fake Codex review finished')
    sys.exit(0)
sys.exit(1)
'''


class SimulatedControllerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.repo = self.home/'.noemaforge'/'nw_native_cb00'
        self.tools = self.repo/'noemaforge'/'tools'
        self.tools.mkdir(parents=True)
        for name in ('windows_native_partial_recovery.py','windows_native_claude_result.py'):
            (self.tools/name).write_text('#trusted fixture', encoding='utf-8')
        self.local = self.home/'AppData'/'Local'
        self.evidence = self.local/'NoemaForge'/'agent-runs'/mod.RUN
        self.evidence.mkdir(parents=True)
        (self.evidence/'run-report.json').write_text('{}', encoding='utf-8')
        self.worktree = self.home/'.noemaforge'/('nw-agent-'+mod.RUN)
        self.source = self.worktree/'noemaforge'/'src'/'windows_toolproxy_ipc.py'
        self.test = self.worktree/'noemaforge'/'tests'/'test_windows_native_toolproxy_ipc.py'
        for p in (self.source,self.test):
            p.parent.mkdir(parents=True,exist_ok=True)
        self.source.write_text('x=1\n', encoding='utf-8')
        self.test.write_text('def test_x():\n    assert True\n', encoding='utf-8')
        self.hashes = {
            'noemaforge/src/windows_toolproxy_ipc.py': hashlib.sha256(self.source.read_bytes()).hexdigest(),
            'noemaforge/tests/test_windows_native_toolproxy_ipc.py': hashlib.sha256(self.test.read_bytes()).hexdigest(),
        }
        review = self.evidence/('codex-review-attempt-'+mod.REVIEW_ID)
        review.mkdir()
        (review/'verdict.md').write_text(REVIEW_FAIL, encoding='utf-8')
        (review/'attempt.json').write_text(json.dumps({
           'run_id':mod.RUN, 'source_sha':mod.SOURCE_SHA,
           'status':'ADVISORY_FAIL_BLOCKERS_REMAIN', 'exit_code':0,
           'verdict':'Verdict: FAIL','review_output_file_present':True,
           'model_id':'gpt-6.2-astra',
           'initial_file_fingerprints':';'.join(f'{key}:{self.hashes[key]}' for key in sorted(self.hashes)),
        }),encoding='utf-8')
        self.cli_root = self.home/'bin'
        self.cli_root.mkdir()
        for name in ['claude.exe','codex.exe']:
            p=self.cli_root/name
            p.write_text(FAKE_CLI,encoding='utf-8')
            p.chmod(0o755)

    def fake_inspect(self, inspector, report, worktree=None):
        return {
          'status':'PARTIAL_CODE_PRESERVED', 'source_sha':mod.SOURCE_SHA,
          'native_nf_model_calls_authorized':0,
          'worktree':str(self.worktree),
          'can_request_readonly_codex_review':True,
          'expected_source_present':True, 'expected_test_present':True,
          '_hashes': {
             'noemaforge/src/windows_toolproxy_ipc.py':hashlib.sha256(self.source.read_bytes()).hexdigest(),
             'noemaforge/tests/test_windows_native_toolproxy_ipc.py':hashlib.sha256(self.test.read_bytes()).hexdigest(),
          },
        }

    def fake_cli(self,name):
        return str(self.cli_root/(name+'.exe'))

    def result(self):
        rows=list(self.evidence.glob('auto-repair-*/state.json'))
        self.assertEqual(len(rows),1)
        return json.loads(rows[0].read_text(encoding='utf-8'))

    def run_case(self,env=None,run=True):
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(mod, 'windows_guard', return_value=None))
            stack.enter_context(mock.patch.object(Path, 'home', return_value=self.home))
            stack.enter_context(mock.patch.dict(os.environ, {'LOCALAPPDATA':str(self.local),**(env or {})}))
            stack.enter_context(mock.patch.object(mod, 'git', side_effect=lambda *x:'' if 'status' in x else mod.RUNNER_SHA))
            stack.enter_context(mock.patch.object(mod, 'inspect_source', side_effect=self.fake_inspect))
            stack.enter_context(mock.patch.object(mod, 'active_codex_exec',return_value=False))
            stack.enter_context(mock.patch.object(mod, 'status_probe',return_value=None))
            stack.enter_context(mock.patch.object(mod, 'available_exe',side_effect=self.fake_cli))
            stack.enter_context(mock.patch.object(mod, 'successful_claude',return_value={
                'result_subtype':'success','turns':3,'cost_usd_estimated':1.5,'result_parse_mode':'COMPLETE_JSON'}))
            stack.enter_context(mock.patch.dict(mod.EXPECTED_INITIAL_HASHES,self.hashes))
            output=io.StringIO()
            with contextlib.redirect_stdout(output):
                ret=mod.run_cycle(argparse.Namespace(run=run))
            return ret,output.getvalue()

    def test_one_round_review_pass(self):
        ret,output=self.run_case()
        self.assertEqual(ret,0,output)
        state=self.result()
        self.assertEqual(state['status'],'CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED')
        self.assertEqual(state['claude_calls_attempted'],1)
        self.assertEqual(state['codex_calls_attempted'],1)
        self.assertEqual(state['release'],'BLOCKED')
        self.assertFalse(state['generated_tests_executed'])
        self.assertEqual(state['claude_cost_usd_estimated'],1.5)

    def test_bounded_three_rounds_no_silent_more_calls(self):
        ret,output=self.run_case(env={'FAKE_VERDICT':'FAIL'})
        self.assertEqual(ret,2,output)
        state=self.result()
        self.assertEqual(state['status'],'MAX_ROUNDS_REACHED')
        self.assertEqual(state['claude_calls_attempted'],3)
        self.assertEqual(state['codex_calls_attempted'],3)
        self.assertEqual(state['claude_cost_usd_estimated'],4.5)

    def test_reject_out_of_scope_write(self):
        ret,output=self.run_case(env={'FAKE_OUT_SCOPE':'1'})
        self.assertEqual(ret,2,output)
        state=self.result()
        self.assertEqual(state['status'],'BLOCKED_SCOPE')
        self.assertEqual(state['claude_calls_attempted'],1)
        self.assertEqual(state['codex_calls_attempted'],0)

    def test_reject_no_diff(self):
        ret,output=self.run_case(env={'FAKE_NO_DIFF':'1'})
        self.assertEqual(ret,2,output)
        state=self.result()
        self.assertEqual(state['status'],'BLOCKED_NO_DIFF')
        self.assertEqual(state['codex_calls_attempted'],0)

    def test_inspection_is_readonly_no_ledger(self):
        ret,output=self.run_case(run=False)
        self.assertEqual(ret,0,output)
        self.assertIn('INSPECT_ONLY_COMPLETE; NO_MODEL_CALLS',output)
        self.assertFalse(list(self.evidence.glob('auto-repair-*')))

if __name__ == '__main__':
    unittest.main(verbosity=2)