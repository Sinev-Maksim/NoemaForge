"""Read-only claim guard policy and lifetime tests; Win32 is simulated."""
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/p) for p in ('src','tools','tests')]
import windows_claim_guard as c
import windows_canonical_db_guard as g
from test_windows_canonical_db_guard import Fake, ROOT, OWNER, DIR, FILE

PIN=c.ClaimPin(str(ROOT),OWNER,123,3)
ARGS=dict(call_id='call-1',launch_sha256='a'*64,owner_grant_sha256='b'*64,host_epoch='c'*64)
CLAIM=ROOT/'call-1.claim.json'


class FakeNative(Fake):
    def __init__(self):
        super().__init__();self.contents={};self.reads=0
    @contextmanager
    def open_claim(self,path):
        with self.open(path,directory=False) as h:yield h
    def read_claim(self,h,expected_size):
        self.reads+=1;raw=self.contents[self.opened[h][0]]
        c.need(len(raw)==expected_size,'CLAIM_GUARD_SIZE_DRIFT');return raw
    def write_fixture(self):
        self.paths[CLAIM]=g.Identity(123,5,False);self.desc[CLAIM]=FILE
        self.contents[CLAIM]=c.claim_record(**ARGS)


class ClaimPolicyTests(unittest.TestCase):
    def test_exact_record(self):
        expected=('{'+'"call_id":"call-1","host_epoch":"'+'c'*64+'","launch_sha256":"'+'a'*64+
                  '","owner_grant_sha256":"'+'b'*64+'"}\n').encode('ascii')
        self.assertEqual(c.claim_record(**ARGS),expected)
    def test_unsafe_ids(self):
        for x in ('../bad','CON','nul','call.json','call:ads','A','a/b','a\\b','x'*81):
            with self.subTest(x=x),self.assertRaisesRegex(ValueError,'CLAIM_GUARD_CALL_ID'):
                c.claim_record(**{**ARGS,'call_id':x})
    def test_bad_digest(self):
        for x in ('a'*63,'A'*64,None):
            with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_DIGEST'):c.claim_record(**{**ARGS,'host_epoch':x})
    def test_pin(self):
        for kw in ({'directory_index':True},{'volume':-1},{'directory_index':0},{'directory':r'C:\a\..\b'}):
            with self.assertRaises(ValueError):replace(PIN,**kw)
    def test_non_windows(self):
        with patch.object(g.sys,'platform','linux'),self.assertRaisesRegex(ValueError,'WINDOWS64_REQUIRED'):c.retain_claim_guard(PIN)


class ClaimGuardTests(unittest.TestCase):
    def setUp(self):self.n=FakeNative()
    def begin(self):
        guard=c._ClaimGuard(PIN,self.n);self.addCleanup(guard.close);return guard
    def retained(self):
        guard=self.begin();self.n.write_fixture();guard.retain_claim(**ARGS);return guard
    def test_claim_root_and_file_held(self):
        guard=self.begin();self.assertEqual(len(self.n.opened),3)
        self.n.write_fixture();guard.retain_claim(**ARGS);self.assertEqual(len(self.n.opened),4)
        guard.verify();self.assertEqual(self.n.reads,4);guard.close();self.assertFalse(self.n.opened)
        self.assertEqual(len(set(self.n.closes)),len(self.n.closes))
    def test_root_pin_drift(self):
        self.n.paths[ROOT]=g.Identity(123,7,True)
        with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_ROOT_PIN_DRIFT'):self.begin()
        self.assertFalse(self.n.opened)
    def test_root_acl_drift_before_claim(self):
        guard=self.begin();self.n.desc[ROOT]=replace(DIR,dacl=DIR.dacl[:1])
        self.n.write_fixture()
        with self.assertRaisesRegex(ValueError,'DB_GUARD_DACL_DRIFT'):guard.retain_claim(**ARGS)
        self.assertIsNone(guard.claim)
    def test_root_acl_drift_after_claim(self):
        guard=self.retained();self.n.desc[ROOT]=replace(DIR,dacl=DIR.dacl[:1])
        with self.assertRaisesRegex(ValueError,'DB_GUARD_DACL_DRIFT'):guard.verify()
        self.n.desc[ROOT]=DIR
        with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_UNAVAILABLE'):guard.verify()
    def test_directory_replaced(self):
        guard=self.retained();self.n.paths[ROOT]=g.Identity(123,99,True)
        with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_NAME_DRIFT'):guard.verify()
    def test_ancestor_replaced(self):
        guard=self.retained();self.n.paths[ROOT.parent]=g.Identity(123,99,True)
        with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_NAME_DRIFT'):guard.verify()
    def test_file_replaced(self):
        guard=self.retained();self.n.paths[CLAIM]=g.Identity(123,99,False)
        with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_CLAIM_IDENTITY_DRIFT'):guard.verify()
    def test_file_dacl_drift(self):
        guard=self.retained();self.n.desc[CLAIM]=replace(FILE,dacl=FILE.dacl[:1])
        with self.assertRaisesRegex(ValueError,'DB_GUARD_DACL_DRIFT'):guard.verify()
    def test_file_label_drift(self):
        guard=self.retained();self.n.desc[CLAIM]=replace(FILE,label=())
        with self.assertRaisesRegex(ValueError,'DB_GUARD_FILE_MIC'):guard.verify()
    def test_file_same_size_content_drift(self):
        guard=self.retained();self.n.contents[CLAIM]=self.n.contents[CLAIM].replace(b'a'*64,b'd'*64)
        with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_CONTENT_DRIFT'):guard.verify()
    def test_file_size_drift(self):
        guard=self.retained();self.n.contents[CLAIM]+=b'x'
        with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_SIZE_DRIFT'):guard.verify()
    def test_missing_claim_does_not_create(self):
        guard=self.begin()
        with self.assertRaisesRegex(ValueError,'DB_GUARD_OPEN_2'):guard.retain_claim(**ARGS)
        self.assertNotIn(CLAIM,self.n.paths)
    def test_second_claim_refused(self):
        guard=self.retained()
        with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_UNAVAILABLE'):guard.retain_claim(**ARGS)
    def test_token_drift(self):
        guard=self.retained();self.n.token_ok=False
        with self.assertRaisesRegex(ValueError,'DB_GUARD_BROKER_TOKEN'):guard.verify()
    def test_close_then_refuse(self):
        guard=self.retained();guard.close()
        with self.assertRaisesRegex(ValueError,'CLAIM_GUARD_UNAVAILABLE'):guard.verify()


if __name__=='__main__':unittest.main()
