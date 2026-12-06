"""Offline-only: byte-verify sealed runner; never execute native code/model calls."""
from pathlib import Path
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
import nw_native_v385_bridge as bridge

FROZEN = Path(os.environ.get('NW_FROZEN_ARCHIVE','/nonexistent-frozen.zip'))

def task(base=bridge.EXACT_BASE,**kw):
    obj={'id':'ipc','git_base_sha1':base,'allowed_paths':['noemaforge/src/windows_toolproxy_ipc.py'],
         'immutable_tests':True,'required_gates':['B1','B2','B3','B4']}
    obj.update(kw)
    return obj

def report(**kw):
    obj={'apiVersion':bridge.REPORT_API,'exactBase':bridge.EXACT_BASE,
         'terminalReason':'IMPLEMENTATION_COMPLETE_INDEPENDENT_REVIEW_PENDING',
         'localGatePassed':True,'remoteIndependentReviewRequired':True,
         'codeRabbitRequiredForCodeChange':True,'githubWrites':False,
         'gcpWrites':False,'mergePerformed':False,'mainUatComplete':False,
         'finalPatchSha256':'a'*64,'policy':{'stagnationLimitPerTask':2,'globalIterationLimit':0}}
    obj.update(kw)
    return obj

class StrictSchemaTests(unittest.TestCase):
    def test_valid(self):self.assertEqual(bridge.task_contract(task())['id'],'ipc')
    def test_wrong_base_format(self):
        with self.assertRaisesRegex(bridge.VerificationError,'BASE_SHA1'):
            bridge.task_contract(task('a'*64))
    def test_mutable_tests_rejected(self):
        with self.assertRaisesRegex(bridge.VerificationError,'NATIVE_IMMUTABLE_TESTS'):
            bridge.task_contract(task(allowed_paths=['noemaforge/tests/test_windows_native_toolproxy_ipc.py']))
    def test_immutable_flag_required(self):
        with self.assertRaisesRegex(bridge.VerificationError,'NATIVE_TEST_IMMUTABILITY_REQUIRED'):
            bridge.task_contract(task(immutable_tests=False))
    def test_traversal_and_duplicate_scope(self):
        for scope in (['noemaforge/../secret'],['noemaforge/src/a.py']*2,['/absolute']):
            with self.subTest(scope=scope),self.assertRaises(bridge.VerificationError):
                bridge.task_contract(task(allowed_paths=scope))
    def test_windows_casefold_collision_rejected(self):
        with self.assertRaisesRegex(bridge.VerificationError,'BAD_SCOPE'):
            bridge.task_contract(task(allowed_paths=['noemaforge/src/a.py','noemaforge/src/A.py']))
    def test_bad_gate(self):
        with self.assertRaises(bridge.VerificationError):
            bridge.task_contract(task(required_gates=['B1','B1']))
    def test_schema_extra(self):
        with self.assertRaises(bridge.VerificationError):
            bridge.task_contract({**task(),'enables_provider':True})

class ReportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'report.json'
    def check(self,**kw):
        self.path.write_text(json.dumps(report(**kw)),encoding='utf-8')
        return bridge.inspect_native_report(self.path)
    def test_valid_local_pass_is_not_independent(self):
        ob=self.check()
        self.assertEqual(ob['status'],'NATIVE_REPORT_OBSERVATION_ONLY')
        self.assertFalse(ob['independent_acceptance'])
        self.assertEqual(ob['nf_native_acceptance'],'BLOCKED')
        self.assertEqual(ob['report_sha256'],hashlib.sha256(self.path.read_bytes()).hexdigest())
    def test_forged_remote_acceptance(self):
        with self.assertRaisesRegex(bridge.VerificationError,'REPORT_UNEXPECTED_PRIVILEGE_OR_ACCEPTANCE'):
            self.check(mainUatComplete=True)
    def test_unsupported_git_base(self):
        with self.assertRaisesRegex(bridge.VerificationError,'REPORT_BASE_MISMATCH'):
            self.check(exactBase='899b5dfc55f1911aa4a8094db9cff6f5e60fce54')
    def test_policy_drift(self):
        with self.assertRaisesRegex(bridge.VerificationError,'REPORT_POLICY_DRIFT'):
            self.check(policy={'stagnationLimitPerTask':4,'globalIterationLimit':0})
    def test_missing_independent_review_gate(self):
        with self.assertRaisesRegex(bridge.VerificationError,'REPORT_SEPARATION_OF_DUTIES_MISSING'):
            self.check(remoteIndependentReviewRequired=False)
    def test_forged_merge(self):
        with self.assertRaisesRegex(bridge.VerificationError,'REPORT_UNEXPECTED_PRIVILEGE_OR_ACCEPTANCE'):
            self.check(mergePerformed=True)
    def test_invalid_unicode_nonfinite_json(self):
        self.path.write_text('{"a":NaN}',encoding='utf-8')
        with self.assertRaises(bridge.VerificationError):
            bridge.inspect_native_report(self.path)
    def test_symlink_report(self):
        link=self.path.with_name('link.json');self.path.write_text('{}')
        try:link.symlink_to(self.path)
        except OSError:self.skipTest('symlink not supported')
        with self.assertRaises(bridge.VerificationError):bridge.inspect_native_report(link)

@unittest.skipUnless(FROZEN.is_file(),'Private, hashed frozen library package not present')
class RealFrozenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries=bridge.loaded_release(FROZEN)
    def test_exact_frozen_base_eligible_only_for_that_base(self):
        good=bridge.qualify(FROZEN,task())
        self.assertEqual(good['status'],'NATIVE_BASE_MATCH_REQUIRES_HOST_AND_OWNER_GATE')
        self.assertEqual(good['model_calls'],0)
        bad=bridge.qualify(FROZEN,task('899b5dfc55f1911aa4a8094db9cff6f5e60fce54'))
        self.assertEqual(bad['status'],'NATIVE_EXACT_BASE_MISMATCH_BLOCKED')
        self.assertFalse(bad['provider_execution_authorized'])
    def test_install_bytes_match(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for k,v in self.entries.items():
                p=root/k;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(v)
            val=bridge.verify_installed_release(self.entries,root)
            self.assertEqual(val['installed_members_verified'],35)
            self.assertEqual(bridge.qualify(FROZEN,task(),root)['installed']['installed_members_verified'],35)
    def test_installed_extra_file_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for k,v in self.entries.items():
                p=root/k;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(v)
            (root/'rogue.exe').write_bytes(b'x')
            with self.assertRaisesRegex(bridge.VerificationError,'INSTALL_EXTRA_FILE'):
                bridge.verify_installed_release(self.entries,root)
    def test_installed_mutation_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            for k,v in self.entries.items():
                p=root/k;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(v)
            p=root/'RUN_AGENT_SELF_HEAL.ps1';p.write_bytes(p.read_bytes()+b'\n')
            with self.assertRaisesRegex(bridge.VerificationError,'INSTALL_CONTENT_MISMATCH'):
                bridge.verify_installed_release(self.entries,root)
    def test_actual_bridge_binding_into_durable_supervisor(self):
        import nw_continuous_supervisor as nw
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            sup=nw.Supervisor(root/'ledger')
            sup.register({'id':'ipc','base_sha256':'a'*64,
                          'allow_paths':['noemaforge/src/windows_toolproxy_ipc.py'],
                          'required_gates':['B1','B2','B3','B4'],'immutable_tests':True})
            taskfile=root/'task.json'
            taskfile.write_text(json.dumps(task('899b5dfc55f1911aa4a8094db9cff6f5e60fce54')))
            result=sup.native_bind(archive=FROZEN,task_file=taskfile)
            self.assertEqual(result['status'],'NATIVE_EXACT_BASE_MISMATCH_BLOCKED')
            self.assertEqual(sup.tick()['provider_calls_executed_by_supervisor'],0)
            self.assertEqual(nw.Supervisor(root/'ledger').state()['tasks']['ipc']['native_bindings'][0]['status'],
                             'NATIVE_EXACT_BASE_MISMATCH_BLOCKED')
            self.assertFalse(nw.POLICY['provider_execution_enabled'])
    def test_archive_bad_bytes(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'archive.zip';p.write_bytes(FROZEN.read_bytes()[:-30])
            with self.assertRaisesRegex(bridge.VerificationError,'OUTER_SHA_MISMATCH'):
                bridge.loaded_release(p)

if __name__=='__main__':unittest.main(verbosity=2)
