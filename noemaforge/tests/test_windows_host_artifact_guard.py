"""H1 artifact policy and lifetime, with actual hash streaming and fake Win32."""
from contextlib import contextmanager
from dataclasses import replace
import hashlib
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1]/p) for p in ('src','tests')]
import windows_host_artifact_guard as a
import windows_canonical_db_guard as g
from test_windows_canonical_db_guard import Fake, ROOT, OWNER

I = 'S-1-15-2-1-2-3-4-5-6-7'
R = 'S-1-15-2-2-2-3-4-5-6-7'
ART = ROOT/'candidate.exe'
RAW = b'synthetic fixture\x00' * 8192
PIN = a.ArtifactPin(str(ART), OWNER, 123, 3, 9, len(RAW), hashlib.sha256(RAW).hexdigest(), (I,R))

def desc(flags, control, label_flags, *, directory):
    return g.Descriptor(OWNER, control,
        ((0,flags,g.FULL,OWNER),(0,flags,g.FULL,g.SYSTEM),(0,flags,a.RX,I),(0,flags,a.RX,R)),
        ((17,label_flags,1,g.MEDIUM),))
DIR = desc(3,0x9814,3,directory=True)
FILE = desc(0,0x8814,16,directory=False)

class FakeNative(Fake):
    def __init__(self):
        super().__init__(); self.paths[ART]=g.Identity(123,9,False)
        self.desc[ROOT]=DIR; self.desc[ART]=FILE; self.raw=RAW; self.hashes=0
    @contextmanager
    def open_claim(self,path):
        with self.open(path,directory=False) as handle: yield handle
    def hash_artifact(self,h,size):
        self.hashes+=1
        return a.hash_exact(io.BytesIO(self.raw).read,size)

class PinPolicyTests(unittest.TestCase):
    def test_exact_policies(self):
        a.verify_artifact_descriptor(PIN,DIR,directory=True)
        for f in (FILE,desc(16,0x8c14,16,directory=False),desc(0,0x1014,0,directory=False)):
            a.verify_artifact_descriptor(PIN,f,directory=False)
    def test_role_sid_canonical(self):
        self.assertEqual(a.role_sid(I),I)
        for bad in ('S-1-1-0','S-1-15-2-1-2-3-4-5-6-07','S-1-15-2-1-2-3-4-5-6-4294967296',None):
            with self.subTest(bad=bad), self.assertRaises(ValueError): a.role_sid(bad)
    def test_bad_pins(self):
        for kw in ({'path':r'C:\candidate.exe'},{'path':r'C:\protected\..\x'},{'path':str(ART)+':ads'},
                   {'file_index':3},{'file_index':True},{'size':0},{'size':a.MAX_BYTES+1},
                   {'sha256':'F'*64},{'readers':(I,I)},{'readers':[]},{'readers':()}, {'volume':-1}):
            with self.subTest(kw=kw),self.assertRaises(ValueError): replace(PIN,**kw)
    def test_extra_or_writable_ace_refused(self):
        for d in (replace(FILE,dacl=FILE.dacl+((0,0,a.RX,'S-1-1-0'),)),
                  replace(FILE,dacl=FILE.dacl[:-1]+((0,0,g.FULL,R),)),
                  replace(FILE,dacl=FILE.dacl[:-1]+((0,0,a.RX,'S-1-1-0'),)),
                  replace(FILE,dacl=FILE.dacl[:-1]+(FILE.dacl[-2],))):
            with self.subTest(d=d),self.assertRaises(ValueError):a.verify_artifact_descriptor(PIN,d,directory=False)
    def test_file_policy_drift(self):
        for d in (replace(FILE,owner=g.SYSTEM), replace(FILE,control=0x14),
                  replace(FILE,control=0x8810),replace(FILE,label=((17,16,3,g.MEDIUM),)),
                  replace(FILE,label=((17,16,0,g.MEDIUM),)),replace(FILE,label=((17,16,1,'S-1-16-4096'),))):
            with self.subTest(d=d),self.assertRaises(ValueError):a.verify_artifact_descriptor(PIN,d,directory=False)
    def test_directory_policy_drift(self):
        for d in (replace(DIR,control=0x8814),replace(DIR,label=FILE.label),
                  replace(DIR,dacl=FILE.dacl),replace(DIR,dacl=DIR.dacl[:-1])):
            with self.subTest(d=d),self.assertRaises(ValueError):a.verify_artifact_descriptor(PIN,d,directory=True)
    def test_hash_stream_bounded(self):
        f=io.BytesIO(RAW); calls=[]
        def read(n):calls.append(n);return f.read(min(n,117))
        self.assertEqual(a.hash_exact(read,len(RAW)),PIN.sha256)
        self.assertEqual(calls[-1],1);self.assertLessEqual(max(calls),a.CHUNK)
    def test_hash_rejects_bad_reads(self):
        for data in (b'',b'abc',bytearray(b'x'),None):
            with self.subTest(data=data),self.assertRaises(ValueError):a.hash_exact(lambda n:data,1)
        with self.assertRaisesRegex(ValueError,'SIZE_DRIFT'):a.hash_exact(io.BytesIO(b'ab').read,1)
    def test_non_windows(self):
        with patch.object(g.sys,'platform','linux'),self.assertRaisesRegex(ValueError,'WINDOWS64_REQUIRED'):
            a.retain_artifact_guard(PIN)

class GuardTests(unittest.TestCase):
    def setUp(self):self.n=FakeNative()
    def retain(self,pin=PIN):
        guard=a._ArtifactGuard(pin,self.n);self.addCleanup(guard.close);return guard
    def test_held_through_verification(self):
        guard=self.retain();self.assertEqual(len(self.n.opened),4);guard.verify();self.assertEqual(self.n.hashes,2)
        self.assertEqual(len(self.n.opened),4);guard.close();self.assertFalse(self.n.opened)
        self.assertEqual(len(set(self.n.closes)),len(self.n.closes))
        with self.assertRaisesRegex(ValueError,'UNAVAILABLE'):guard.verify()
    def test_wrong_parent_pin(self):
        with self.assertRaisesRegex(ValueError,'PARENT_PIN_DRIFT'):self.retain(replace(PIN,parent_index=8))
        self.assertFalse(self.n.opened)
    def test_wrong_file_pin(self):
        with self.assertRaisesRegex(ValueError,'FILE_PIN_DRIFT'):self.retain(replace(PIN,file_index=8))
        self.assertFalse(self.n.opened)
    def test_wrong_hash(self):
        with self.assertRaisesRegex(ValueError,'CONTENT_DRIFT'):self.retain(replace(PIN,sha256='a'*64))
        self.assertFalse(self.n.opened)
    def test_same_size_change_sticky(self):
        guard=self.retain();self.n.raw=b'x'*len(RAW)
        with self.assertRaisesRegex(ValueError,'CONTENT_DRIFT'):guard.verify()
        self.n.raw=RAW
        with self.assertRaisesRegex(ValueError,'UNAVAILABLE'):guard.verify()
    def test_file_replaced(self):
        guard=self.retain();self.n.paths[ART]=g.Identity(123,10,False)
        with self.assertRaisesRegex(ValueError,'FILE_PIN_DRIFT'):guard.verify()
    def test_ancestor_replaced(self):
        guard=self.retain();self.n.paths[ROOT.parent]=g.Identity(123,10,True)
        with self.assertRaisesRegex(ValueError,'NAME_DRIFT'):guard.verify()
    def test_acl_drift(self):
        guard=self.retain();self.n.desc[ROOT]=replace(DIR,dacl=DIR.dacl[:-1])
        with self.assertRaisesRegex(ValueError,'DACL_DRIFT'):guard.verify()
    def test_mic_drift_during_hash(self):
        guard=self.retain();real_hash=self.n.hash_artifact
        def changed(h,size):
            result=real_hash(h,size);self.n.desc[ART]=replace(FILE,label=());return result
        with patch.object(self.n,'hash_artifact',changed),self.assertRaisesRegex(ValueError,'FILE_DACL|FILE_MIC'):guard.verify()
    def test_missing_no_create(self):
        del self.n.paths[ART]
        with self.assertRaisesRegex(ValueError,'OPEN_2'):self.retain()
        self.assertNotIn(ART,self.n.paths);self.assertFalse(self.n.opened)
    def test_volume_token_drift(self):
        for field,value,code in (('vol',124,'VOLUME_DRIFT'),('token_ok',False,'BROKER_TOKEN')):
            with self.subTest(field=field):
                self.n=FakeNative();guard=self.retain();setattr(self.n,field,value)
                with self.assertRaisesRegex(ValueError,code):guard.verify()
                guard.close()


# Trusted synthetic runtime pins, not installed provider executables.
IMPL = a.ArtifactPin(r'C:\NW\impl-bin\claude.exe',OWNER,123,20,21,4,'a'*64,(I,))
REV = a.ArtifactPin(r'C:\NW\rev-bin\codex.exe',OWNER,123,22,23,5,'b'*64,(R,))
TEST = a.ArtifactPin(r'C:\NW\work\noemaforge\tests\test_windows_native_toolproxy_ipc.py',OWNER,123,24,25,6,'c'*64,(I,R))
RUNTIME = a.RuntimeArtifactPins(IMPL,REV,TEST)
SCOPE = dict(role='implementer',exe_path=IMPL.path,exe_size=IMPL.size,exe_sha256=IMPL.sha256,
             profiles=(('implementer',I,r'C:\NW\claude-auth'),('reviewer',R,r'C:\NW\codex-auth')),
             workspace=r'C:\NW\work',output_dir=r'C:\NW\out',ledger_root=r'C:\NW\ledger',
             scratch_dir=r'C:\NW\temp',owner_home=r'C:\Users\Owner')

class RuntimeScopeTests(unittest.TestCase):
    def test_both_roles_exact(self):
        self.assertEqual(RUNTIME.select(**SCOPE),(IMPL,TEST))
        self.assertEqual(RUNTIME.select(**(SCOPE|dict(role='reviewer',exe_path=REV.path,exe_size=REV.size,exe_sha256=REV.sha256))),(REV,TEST))
    def test_wrong_executable_scope(self):
        for kw in ({'exe_path':REV.path},{'exe_size':5},{'exe_size':True},{'exe_sha256':'d'*64},{'role':'unknown'}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):RUNTIME.select(**(SCOPE|kw))
    def test_wrong_baseline_and_workspace(self):
        RUNTIME.check_baseline(workspace=SCOPE['workspace'],baseline_sha256=TEST.sha256)
        for kw in ({'workspace':r'C:\NW\other'},{'baseline_sha256':'d'*64},{'workspace':None}):
            with self.subTest(kw=kw),self.assertRaises(ValueError):RUNTIME.check_baseline(**(dict(workspace=SCOPE['workspace'],baseline_sha256=TEST.sha256)|kw))
    def test_bad_runtime_pins(self):
        for kwargs in ({'baseline':replace(TEST,owner='S-1-5-21-9-8-7-6')},{'reviewer':replace(REV,readers=(I,))},
                       {'reviewer':replace(REV,path=r'C:\NW\impl-bin\codex.exe')},
                       {'baseline':replace(TEST,readers=(I,))},{'baseline':replace(TEST,file_index=IMPL.file_index)},
                       {'baseline':replace(TEST,parent_index=IMPL.parent_index)},{'implementer':replace(IMPL,path=r'C:\NW\bin\other.exe')}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):replace(RUNTIME,**kwargs)
    def test_wrong_role_sid(self):
        with self.assertRaisesRegex(ValueError,'RUNTIME_READERS'):
            RUNTIME.select(**(SCOPE|dict(profiles=(('implementer',R,r'C:\NW\claude-auth'),('reviewer',I,r'C:\NW\codex-auth')))))
    def test_overlap_with_protected_and_worker_roots(self):
        RUNTIME.check_protected_roots(r'C:\NW\keys',r'C:\NW\state',r'C:\NW\claims')
        with self.assertRaisesRegex(ValueError,'PROTECTED_ROOT_OVERLAP'):RUNTIME.check_protected_roots(r'C:\NW\impl-bin\secret')
        for k in ('output_dir','ledger_root','scratch_dir'):
            with self.subTest(k=k),self.assertRaisesRegex(ValueError,'RUNTIME_ROOT_OVERLAP'):RUNTIME.select(**(SCOPE|{k:r'C:\NW\impl-bin'}))
    def test_pair_lifetime_and_failed_second_open(self):
        from unittest.mock import Mock
        first,second=Mock(),Mock()
        with patch.object(a,'retain_artifact_guard',side_effect=(first,second)) as retain:
            guard=a.retain_runtime_artifacts(RUNTIME,**SCOPE);guard.verify();guard.close()
            self.assertEqual([x.args[0] for x in retain.call_args_list],[IMPL,TEST])
            for x in (first,second):x.verify.assert_called_once();x.close.assert_called_once()
        first.reset_mock()
        with patch.object(a,'retain_artifact_guard',side_effect=(first,ValueError('bad test'))),self.assertRaisesRegex(ValueError,'bad test'):
            a.retain_runtime_artifacts(RUNTIME,**SCOPE)
        first.close.assert_called_once()
    def test_pair_sticky_and_cleanup_both(self):
        from unittest.mock import Mock
        first,second=Mock(),Mock();second.verify.side_effect=ValueError('drift');second.close.side_effect=ValueError('close failed')
        with patch.object(a,'retain_artifact_guard',side_effect=(first,second)):
            guard=a.retain_runtime_artifacts(RUNTIME,**SCOPE)
            with self.assertRaisesRegex(ValueError,'drift'):guard.verify()
            with self.assertRaisesRegex(ValueError,'UNAVAILABLE'):guard.verify()
            with self.assertRaisesRegex(ValueError,'close failed'):guard.close()
            first.close.assert_called_once();second.close.assert_called_once();self.assertTrue(guard.faulted)

if __name__=='__main__':unittest.main()
