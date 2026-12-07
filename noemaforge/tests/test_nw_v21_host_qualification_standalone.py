"""Offline wrapper regressions. Mock child CLI; NOT Windows or native E2E."""
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

P=Path(__file__).resolve().parents[1]/'tools'/'nw_v21_host_qualification_standalone.py'
spec=importlib.util.spec_from_file_location('host_qualification',P)
q=importlib.util.module_from_spec(spec); spec.loader.exec_module(q)
H='a'*64

def state(seq):
    return {'status':'CHAIN_VERIFIED_NO_MODEL_CALLS','seq':seq,
            'head':q.SEQ2_HEAD if seq==2 else H,'tasks':{q.TASK:'PENDING'},
            'policy':{'provider_execution_enabled':False,'trusted_native_adapter_attested':False,
                      'native_nf_model_calls_authorized':0,'release':'BLOCKED'}}

def prefix(seq):
    rows=[{'kind':'REGISTER','hash':'b'*64},{'kind':'IPC_BIND','hash':q.SEQ2_HEAD}]
    if seq==3:
        rows.append({'kind':'IPC_HANDOFF','prev':q.SEQ2_HEAD,'hash':H,
                     'payload':{'id':q.TASK,'stage':'HANDOFF_ONLY_NO_DISPATCH','archive_sha256':q.EVIDENCE_SHA,
                                'ready_for_provider_dispatch':False,'new_model_calls_authorized':0,
                                'generated_tests_executed':False,'release':'BLOCKED'}})
    return b''.join(json.dumps(x).encode()+b'\n' for x in rows)

def heartbeat():
    return {'status':'PAUSED_RESOURCE','reason':'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL',
            'ledger_seq':3,'ledger_head':H,'provider_calls_executed_by_supervisor':0,'release':'BLOCKED'}

class WrapperTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.ledger=self.root/'events.jsonl'; self.ledger.write_bytes(prefix(2))
        self.commands=[]; self.seq=2; self.bad_tick=False
    def invoke(self, target,module,args):
        self.commands.append((module,str(args[0])))
        if module=='nw_ipc_execution_bridge.py':
            return [{'status':'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH','provider_execution_authorized':False,
                     'workspace':{'verified_worktree_inventory_files':2376},'release':'BLOCKED'}]
        if args[0]=='verify': return [state(self.seq)]
        if args[0]=='ipc-handoff':
            self.seq=3; self.ledger.write_bytes(prefix(3))
            return [{'status':'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH','real_provider_dispatch':False,'ledger_seq':3,'release':'BLOCKED'}]
        if args[0]=='serve':
            tick=heartbeat()
            if self.bad_tick: tick['provider_calls_executed_by_supervisor']=1
            return [tick.copy(),tick.copy()]
        raise AssertionError(args)
    def runq(self,record):
        return q.qualify(self.root,self.root,self.root/'workspace',self.root/'evidence.zip',record,self.invoke)
    def test_default_does_not_append_or_serve(self):
        r=self.runq(False); self.assertEqual(r['seq'],2)
        self.assertEqual(self.ledger.read_bytes(),prefix(2)); self.assertFalse(r['handoff_appended'])
        self.assertEqual(len(self.commands),2)
    def test_append_once_two_ticks(self):
        r=self.runq(True); self.assertEqual(r['seq'],3); self.assertEqual(r['foreground_ticks'],2)
        self.assertTrue(r['handoff_appended']); self.assertEqual(self.ledger.read_bytes(),prefix(3))
    def test_idempotent_existing_handoff(self):
        self.runq(True); self.commands.clear(); r=self.runq(True)
        self.assertFalse(r['handoff_appended']); self.assertEqual(self.ledger.read_bytes(),prefix(3))
        self.assertNotIn(('nw_continuous_supervisor.py','ipc-handoff'),self.commands)
        self.assertIn(('nw_ipc_execution_bridge.py','--workspace'),self.commands)
    def test_missing_ledger_does_not_create(self):
        self.ledger.unlink()
        with self.assertRaises(FileNotFoundError): self.runq(True)
        self.assertFalse(self.ledger.exists()); self.assertFalse(self.commands)
    def test_changed_seq2_head(self):
        s=state(2); s['head']='c'*64
        with self.assertRaisesRegex(q.Blocked,'STAGE4_LEDGER_HEAD_DRIFT'):q.verify_status(s)
    def test_later_sequence_does_not_replay(self):
        with self.assertRaisesRegex(q.Blocked,'UNEXPECTED_LEDGER_SEQUENCE'):q.verify_status(state(4))
    def test_policy_enabled_blocks(self):
        s=state(2); s['policy']['provider_execution_enabled']=True
        with self.assertRaisesRegex(q.Blocked,'MODEL_OR_RELEASE_POLICY_DRIFT'):q.verify_status(s)
    def test_bogus_handoff_no_replay(self):
        self.seq=3; self.ledger.write_bytes(prefix(3).replace(b'HANDOFF_ONLY_NO_DISPATCH',b'APPROVED'))
        with self.assertRaisesRegex(q.Blocked,'HANDOFF_CONTENT_DRIFT'):self.runq(True)
        self.assertEqual(len(self.commands),1)
    def test_foreground_unexpected_call_fails(self):
        self.bad_tick=True
        with self.assertRaisesRegex(q.Blocked,'FOREGROUND_HEARTBEAT_DRIFT'):self.runq(True)
    def test_wrong_task_blocks(self):
        s=state(2); s['tasks']={'other':'PENDING'}
        with self.assertRaisesRegex(q.Blocked,'TASK_STATE_DRIFT'):q.verify_status(s)
    def test_extract_only_pinned_module(self):
        data=b'print(1)\n'; z=io.BytesIO()
        with zipfile.ZipFile(z,'w') as f:
            f.writestr('old/module.py',b'not pinned'); f.writestr('new/module.py',data)
            f.writestr('../../unsafe.py',b'bad')
        with patch.object(q,'BLOBS',{'module.py':q.git_blob(data)}):q.extract_pinned(z.getvalue(),self.root)
        self.assertEqual((self.root/'module.py').read_bytes(),data)
        self.assertFalse((self.root/'unsafe.py').exists())
    def test_no_matching_blob_stops(self):
        z=io.BytesIO()
        with zipfile.ZipFile(z,'w') as f:f.writestr('module.py',b'wrong')
        with patch.object(q,'BLOBS',{'module.py':q.git_blob(b'right')}):
            with self.assertRaisesRegex(q.Blocked,'V21_PINNED_MODULES_MISSING'):q.extract_pinned(z.getvalue(),self.root)
    def test_reparse_rejected(self):
        link=self.root/'link'
        try:link.symlink_to(self.ledger)
        except OSError:self.skipTest('Host symlink not supported')
        with self.assertRaisesRegex(q.Blocked,'REPARSE_PATH_BLOCKED'):q.read(link)
    def test_cli_linux_rejects(self):
        with patch.object(q.os,'name','posix'):
            self.assertEqual(q.main([]),2)



import base64
import hashlib

class StandaloneTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
    def test_extract_exact_blob(self):
        raw=b'print(42)\n'; name='module.py'
        with patch.object(q,'PINNED_SOURCES',{name:base64.b64encode(raw).decode()}), patch.object(q,'BLOBS',{name:q.git_blob(raw)}):
            q.extract_embedded(self.root)
        self.assertEqual((self.root/name).read_bytes(),raw)
    def test_no_write_on_mismatch(self):
        sources={'one.py':base64.b64encode(b'ok').decode(),'two.py':base64.b64encode(b'wrong').decode()}
        with patch.object(q,'PINNED_SOURCES',sources),patch.object(q,'BLOBS',{'one.py':q.git_blob(b'ok'),'two.py':q.git_blob(b'right')}):
            with self.assertRaisesRegex(q.Blocked,'EMBEDDED_SOURCE_SHA_MISMATCH_TWO_PY'):q.extract_embedded(self.root)
        self.assertEqual(list(self.root.iterdir()),[])
    def test_missing_resource_label(self):
        for name in ('STAGE4_LEDGER_ROOT','STAGE4_LEDGER','IPC_WORKTREE','V21_ZIP'):
            with self.subTest(name=name), self.assertRaisesRegex(q.Blocked,name+'_MISSING'):
                q.required_path(self.root/'missing',name)
    def test_duplicate_evidence_matches_exact_hash(self):
        path=self.root/'evidence.zip'; correct=self.root/'evidence (2).zip'
        correct.write_bytes(b'correct'); (self.root/'evidence (1).zip').write_bytes(b'bad')
        with patch.object(q,'EVIDENCE_SHA',hashlib.sha256(b'correct').hexdigest()):
            self.assertEqual(q.locate_evidence(path,self.root,True),correct)
            with self.assertRaisesRegex(q.Blocked,'SAVED_EVIDENCE_ZIP_MISSING'):q.locate_evidence(path,self.root,False)
    def test_no_evidence_no_fallback_to_arbitrary_zip(self):
        (self.root/'another.zip').write_bytes(b'correct')
        with patch.object(q,'EVIDENCE_SHA',hashlib.sha256(b'correct').hexdigest()):
            with self.assertRaisesRegex(q.Blocked,'SAVED_EVIDENCE_ZIP_MISSING'):q.locate_evidence(self.root/'evidence.zip',self.root,True)

if __name__=='__main__':unittest.main()
