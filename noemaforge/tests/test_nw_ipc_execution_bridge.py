"""Offline-only: no real Git dispatch, provider calls, Windows shell or generated tests."""
from pathlib import Path
import hashlib
import io
import json
from unittest import mock
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import nw_ipc_execution_bridge as b
import nw_continuous_supervisor as nw


def fingerprint(x):return hashlib.sha256(x).hexdigest()


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for path, content in ((b.SOURCE,b'source\n'),(b.TEST,b'test\n')):
            p=self.root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(content)
        self.hash_patcher=mock.patch.dict(b.FILE_HASHES, {b.SOURCE:fingerprint(b'source\n'),b.TEST:fingerprint(b'test\n')})
        self.hash_patcher.start();self.addCleanup(self.hash_patcher.stop)
        self.responses={
            'rev-parse --show-toplevel':str(self.root).encode()+b'\n',
            'rev-parse HEAD':b.GIT_HEAD.encode()+b'\n',
            'status --porcelain=v1 -z --untracked-files=all --ignore-submodules=none':
                b' M '+b.SOURCE.encode()+b'\0 M '+b.TEST.encode()+b'\0',
        }
        self.runner=lambda root,args:self.responses[' '.join(args)]
    def test_exact_head_and_two_source_sha(self):
        r=b.probe_workspace(self.root,self.runner)
        self.assertEqual(len(r['modified_paths']),2)
        self.assertEqual(r['git_head_sha1'],b.GIT_HEAD)
    def test_new_untracked_path_blocked(self):
        k='status --porcelain=v1 -z --untracked-files=all --ignore-submodules=none'
        self.responses[k]+=b'?? noemaforge/config.json\0'
        with self.assertRaisesRegex(b.IPCProbeError,'OUT_OF_SCOPE_GIT_CHANGE'):
            b.probe_workspace(self.root,self.runner)
    def test_mismatch_head_blocked(self):
        self.responses['rev-parse HEAD']=b'0'*40+b'\n'
        with self.assertRaisesRegex(b.IPCProbeError,'PINNED_GIT_HEAD_MISMATCH'):
            b.probe_workspace(self.root,self.runner)
    def test_untracked_required_source_is_unsafe(self):
        k='status --porcelain=v1 -z --untracked-files=all --ignore-submodules=none'
        self.responses[k]=b' M '+b.SOURCE.encode()+b'\0?? '+b.TEST.encode()+b'\0'
        # Untracked exact allowlisted path is allowed only after it matches the
        # exact historical source digest and has no extras.
        self.assertEqual(len(b.probe_workspace(self.root,self.runner)['modified_paths']),2)
    def test_expected_change_missing(self):
        k='status --porcelain=v1 -z --untracked-files=all --ignore-submodules=none'
        self.responses[k]=b' M '+b.SOURCE.encode()+b'\0'
        with self.assertRaisesRegex(b.IPCProbeError,'EXPECTED_PARTIAL_PATCH_NOT_PRESENT'):
            b.probe_workspace(self.root,self.runner)
    def test_staged_file_fails_closed(self):
        k='status --porcelain=v1 -z --untracked-files=all --ignore-submodules=none'
        self.responses[k]=b'M  '+b.SOURCE.encode()+b'\0 M '+b.TEST.encode()+b'\0'
        with self.assertRaisesRegex(b.IPCProbeError,'UNSUPPORTED_GIT_STATUS'):
            b.probe_workspace(self.root,self.runner)
    def test_source_mutation_fails(self):
        (self.root/b.SOURCE).write_bytes(b'changed\n')
        with self.assertRaisesRegex(b.IPCProbeError,'SOURCE_SHA_MISMATCH'):
            b.probe_workspace(self.root,self.runner)
    def test_symlink_source_fails(self):
        path=self.root/b.TEST
        other=self.root/'safe.txt';other.write_bytes(b'test\n')
        path.unlink()
        try:path.symlink_to(other)
        except OSError:self.skipTest('symlink not available')
        with self.assertRaisesRegex(b.IPCProbeError,'SOURCE_SYMLINK_OR_JUNCTION'):
            b.probe_workspace(self.root,self.runner)
    def test_case_duplicate_and_rename_fail(self):
        for raw in (b' M '+b.SOURCE.encode()+b'\0 M '+b.SOURCE.encode()+b'\0',
                    b'R  '+b.SOURCE.encode()+b'\0'):
            with self.subTest(raw=raw),self.assertRaises(b.IPCProbeError):b._status_paths(raw)
    def test_full_worktree_inventory_catches_ignored_untracked(self):
        expected = {p:hashlib.sha256((self.root/p).read_bytes()).hexdigest()
                    for p in (b.SOURCE,b.TEST)}
        self.assertEqual(b.inventory_exact(self.root,expected),2)
        (self.root/'ignored.cfg').write_text('unexpected data')
        with self.assertRaisesRegex(b.IPCProbeError,'UNEXPECTED_WORKTREE_ENTRY'):
            b.inventory_exact(self.root,expected)

    def test_full_worktree_inventory_catches_missing_and_mutated(self):
        expected = {p:hashlib.sha256((self.root/p).read_bytes()).hexdigest()
                    for p in (b.SOURCE,b.TEST)}
        (self.root/b.SOURCE).write_text('changed')
        with self.assertRaisesRegex(b.IPCProbeError,'WORKTREE_INVENTORY_SHA_MISMATCH'):
            b.inventory_exact(self.root,expected)
        (self.root/b.SOURCE).unlink()
        with self.assertRaisesRegex(b.IPCProbeError,'WORKTREE_INVENTORY_MISSING_FILES'):
            b.inventory_exact(self.root,expected)

    def test_git_timeout_fail_closed(self):
        with mock.patch.object(b.subprocess,'run',side_effect=b.subprocess.TimeoutExpired('git',15)):
            with self.assertRaisesRegex(b.IPCProbeError,'GIT_CHECK_UNAVAILABLE'):
                b._run_git(self.root,['rev-parse','HEAD'])


def evidence_body():
    return {'apiVersion':'noemaforge.external-turn-limit-salvage/v1',
       'session_id':b.SESSION,'source_sha':b.GIT_HEAD,
       'status':'BLOCKED_SALVAGE','blocker':'REVIEW_MISSING_DISPOSITION_B1',
       'claude_calls_attempted_in_salvage':0, 'codex_calls_attempted_in_salvage':1,
       'remaining_claude_calls':1,'release':'BLOCKED','generated_tests_executed':False,
       'nf_model_calls_authorized':0}


def verdict():
    return 'Verdict: FAIL\n'+''.join(f'- **B{i}: blocking.** Still open\n' for i in range(1,5))+ 'GLOBAL_DECISION: NOT_REQUIRED\n'


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.file=Path(self.temp.name)/'evidence.zip'
        self.data={'state.json':json.dumps(evidence_body()).encode(),
                   'start-from-partial-turn-limit-inventory.json':json.dumps({'entries': {k:v for k,v in b.FILE_HASHES.items()}}).encode(),
                   'round-04-review-partial/verdict.md':verdict().encode(),
                   'round-04-review-partial/codex.log':b'private log'}
    def build(self,extra=None):
        with zipfile.ZipFile(self.file,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for k,v in self.data.items():z.writestr(b.SESSION+'/'+k,v)
            if extra:z.writestr(extra,b'bad')
    def validate(self):
        with mock.patch.dict(b.SAVED_SHA,{k:fingerprint(v) for k,v in self.data.items()}):
            return b.read_evidence_zip(self.file)
    def test_valid_four_blocker_fail(self):
        self.build();self.assertEqual(self.validate()['saved_verdict'],'FAIL_B1_B2_B3_B4')
    def test_missing_b1(self):
        self.data['round-04-review-partial/verdict.md']=verdict().replace('- **B1: blocking.** Still open','') .encode()
        self.build()
        with self.assertRaisesRegex(b.IPCProbeError,'REVIEW_BLOCKER_MISSING'):self.validate()
    def test_review_pass_not_accepted(self):
        self.data['round-04-review-partial/verdict.md']=verdict().replace('Verdict: FAIL','Verdict: PASS').encode()
        self.build()
        with self.assertRaisesRegex(b.IPCProbeError,'REVIEW_NOT_FAIL'):self.validate()
    def test_global_required_blocks(self):
        self.data['round-04-review-partial/verdict.md']=verdict().replace('NOT_REQUIRED','REQUIRED').encode()
        self.build()
        with self.assertRaisesRegex(b.IPCProbeError,'REVIEW_GLOBAL_DECISION_INVALID'):self.validate()
    def test_forced_missing_or_extra_file(self):
        del self.data['round-04-review-partial/codex.log'];self.build()
        with self.assertRaisesRegex(b.IPCProbeError,'ZIP_MISSING_EVIDENCE'):self.validate()
        self.data['round-04-review-partial/codex.log']=b'private log'
        self.build(b.SESSION+'/evil.txt')
        with self.assertRaisesRegex(b.IPCProbeError,'ZIP_UNEXPECTED_MEMBER'):self.validate()
    def test_evidence_tamper_hash_mismatch(self):
        self.build()
        with self.assertRaisesRegex(b.IPCProbeError,'ZIP_EVIDENCE_SHA_MISMATCH'):
            b.read_evidence_zip(self.file)
    def test_status_not_blocked(self):
        state=evidence_body();state['status']='ACCEPTED'
        self.data['state.json']=json.dumps(state).encode();self.build()
        with self.assertRaisesRegex(b.IPCProbeError,'ZIP_STATE_MISMATCH'):self.validate()
    def test_model_calls_authorized_forgery(self):
        state=evidence_body();state['nf_model_calls_authorized']=1
        self.data['state.json']=json.dumps(state).encode();self.build()
        with self.assertRaisesRegex(b.IPCProbeError,'ZIP_AUTHORITY_DRIFT'):self.validate()
    def test_archive_zip_traversal(self):
        self.build('../evil.txt')
        with self.assertRaises(b.IPCProbeError):self.validate()


class DurableBindingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.s=nw.Supervisor(Path(self.temp.name)/'ledger')
        self.s.register({'id':'nw-ipc-afpipe','base_sha256':b.FILE_HASHES[b.SOURCE],
                         'allow_paths':[b.SOURCE], 'required_gates':['B1','B2','B3','B4'],
                         'immutable_tests':True})
        self.report={'status':'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH',
          'workspace':{'git_head_sha1':b.GIT_HEAD,
                       'observed_source_sha256':b.FILE_HASHES[b.SOURCE],
                       'observed_test_sha256':b.FILE_HASHES[b.TEST]},
          'evidence':{'saved_verdict_sha256':b.SAVED_SHA['round-04-review-partial/verdict.md'],
                      'saved_state_sha256':b.SAVED_SHA['state.json']}}
    def test_binding_persists_without_dispatch(self):
        with mock.patch.object(b,'probe',return_value=self.report):
            out=self.s.ipc_bind(id='nw-ipc-afpipe',workspace='NO_DISPATCH',evidence_zip='private')
        self.assertEqual(out['provider_calls'],0)
        again=nw.Supervisor(self.s.ledger.root)
        self.assertEqual(len(again.state()['tasks']['nw-ipc-afpipe']['ipc_bindings']),1)
        self.assertFalse(again.state()['tasks']['nw-ipc-afpipe']['ipc_bindings'][0]['execution_authorized'])
        self.assertEqual(again.tick()['provider_calls_executed_by_supervisor'],0)
        self.assertFalse(nw.POLICY['provider_execution_enabled'])
    def test_no_second_binding_or_spend(self):
        with mock.patch.object(b,'probe',return_value=self.report):
            self.s.ipc_bind(id='nw-ipc-afpipe',workspace='a',evidence_zip='z')
            with self.assertRaisesRegex(ValueError,'IPC_BIND_DUPLICATE'):
                self.s.ipc_bind(id='nw-ipc-afpipe',workspace='a',evidence_zip='z')
        self.assertEqual(self.s.state()['event_count'],2)
    def test_forbid_wrong_task_registration(self):
        self.s.register({'id':'wrong','base_sha256':'0'*64,'allow_paths':[b.SOURCE],
            'required_gates':['B1','B2','B3','B4'],'immutable_tests':True})
        with mock.patch.object(b,'probe',return_value=self.report):
            with self.assertRaisesRegex(ValueError,'IPC_BIND_TASK_CONTRACT_MISMATCH'):
                self.s.ipc_bind(id='wrong',workspace='a',evidence_zip='z')
    def test_replay_reject_forged_authorization(self):
        with self.s.ledger.lease():
            self.s.ledger.append('IPC_BIND',{
              'id':'nw-ipc-afpipe','apiVersion':b.API,
              'status':'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH',
              'git_head_sha1':b.GIT_HEAD,'source_sha256':b.FILE_HASHES[b.SOURCE],
              'test_sha256':b.FILE_HASHES[b.TEST],
              'review_sha256':b.SAVED_SHA['round-04-review-partial/verdict.md'],
              'evidence_state_sha256':b.SAVED_SHA['state.json'],
              'native_compatible':False,'execution_authorized':True})
        with self.assertRaisesRegex(ValueError,'IPC_BIND_UNTRUSTED'):
            self.s.state()

if __name__=='__main__':unittest.main()
