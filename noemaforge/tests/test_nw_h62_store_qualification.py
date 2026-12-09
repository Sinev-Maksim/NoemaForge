"""Pure plan and mocked lifecycle tests; native negative access needs Windows."""
import base64
import ctypes as C
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import nw_h62_store_qualification as q

OWNER='S-1-5-21-1-2-3-1001'
SID1='S-1-15-2-1-2-3-4-5-6-7'
SID2='S-1-15-2-8-9-10-11-12-13-14'
RUN='a'*32


class PlanTests(unittest.TestCase):
    def test_exact_disposable_plan(self):
        p=q.make_plan(RUN); self.assertEqual(p['operation'],'DISPOSABLE_KEY_STORE_ONLY')
        self.assertEqual(set(p['profiles']),set(q.ROLES));self.assertEqual(len(set(p['profiles'].values())),2)
        self.assertEqual(p['provider_calls'],0);self.assertIs(p['real_grant'],False)
        self.assertEqual(len(q.approval_for(p)),64)

    def test_plan_rejects_bad_run_id(self):
        for value in (None,'A'*32,'a'*31,'../test','a'*33):
            with self.subTest(value=value),self.assertRaises(ValueError):q.make_plan(value)

    def test_approval_before_native_or_files(self):
        with patch.object(q,'Native') as native, patch.object(q.tempfile,'mkdtemp') as tmp:
            with self.assertRaisesRegex(ValueError,'H62_APPROVAL_DRIFT'):q.qualify(run_id=RUN,approval='b'*64)
            native.assert_not_called();tmp.assert_not_called()

    def test_descriptor_exact_owner_system_and_medium_no_read_write_up(self):
        self.assertEqual(q.descriptor(OWNER),f'O:{OWNER}D:P(A;;0x001f01ff;;;SY)(A;;0x001f01ff;;;{OWNER})S:(ML;;NRNW;;;ME)')
        with self.assertRaises(ValueError):q.descriptor('S-1-5-18')

    def test_fixed_script_only_uses_open_existing(self):
        p=r'C:\lab\canary.bin';k=r'C:\lab\protected\owner-grant-v1.dpapi'
        s=base64.b64decode(q.encoded_client(p,k)).decode('utf-16-le')
        self.assertIn('[IO.FileMode]::Open',s);self.assertIn('[IO.FileAccess]::Read',s);self.assertIn('[IO.FileAccess]::Write',s)
        self.assertIn('ReadAllBytes($good)',s);self.assertNotIn('ReadAllBytes($secret)',s)
        self.assertNotIn('WriteAllBytes',s);self.assertNotIn('CreateNew',s)
        self.assertIn('-2147024891',s);self.assertIn('throw \'not explicit access denied\'',s)
        self.assertIn(base64.b64encode(k.encode()).decode(),s)
        self.assertNotIn('CryptUnprotectData',s)

    def test_script_rejects_unscoped_or_invalid_paths(self):
        for path in (r'\\server\share\owner-grant-v1.dpapi',r'C:\lab\..\owner-grant-v1.dpapi',r'C:\lab\other.dpapi',r'C:\lab\NUL\owner-grant-v1.dpapi'):
            with self.subTest(path=path),self.assertRaises(ValueError):q.encoded_client(r'C:\lab\canary.bin',path)

    def test_case_pass_requires_exit_and_drain(self):
        for code,exit,drain,expected in [(0,True,True,True),(70,True,True,False),(71,True,True,False),(72,True,True,False),(73,True,True,False),(74,True,True,False),(0,False,True,False),(0,True,False,False)]:
            self.assertIs(q.case('reviewer',code,kernel_exit=exit,drained=drain)['pass'],expected)

    def test_case_schema_rejects_bool_exit_or_unknown_role(self):
        with self.assertRaises(ValueError):q.case('reviewer',False,kernel_exit=True,drained=True)
        with self.assertRaises(ValueError):q.case('other',0,kernel_exit=True,drained=True)


class FakeNative:
    owner=OWNER
    class Accounting(C.Structure):_fields_=[('ActiveProcesses',C.c_uint32)]
    def __init__(self):self.retired=[];self.owned=[];self.active=0;self.wait=0;self.retire_hr=0
    def create_profile(self,name,owned):
        owned.append(name);self.owned.append(name);return (SID1,SID2)[len(self.owned)-1]
    def acl(self,*args):pass
    def WaitForSingleObject(self,*args):return self.wait
    def QueryInformationJobObject(self,job,kind,out,size,ret):out._obj.ActiveProcesses=self.active;return True
    def check(self,fn,*args):return fn(*args)
    def DeleteAppContainerProfile(self,name):self.retired.append(name);return self.retire_hr


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)/'owned';self.root.mkdir()
        self.native=FakeNative();self.fs=Mock(owner=OWNER)
        self.key=b'k'*32;self.pin='1'*64;self.fs.provision.return_value=self.pin
        self.children=[];self.codes=[0,0];self.clean_errors=[]
        def make_child(n,path,role,sid):
            c=Mock();c.pi.hProcess=123;c.job=456;c.exit_code.return_value=self.codes[len(self.children)]
            c.cleanup.return_value=list(self.clean_errors);c.drained=not bool(self.clean_errors);c.clean_stop=c.drained
            self.children.append(c);return c
        def load(**kw):
            if kw['expected_blob_sha256']!=self.pin:raise ValueError('H6_STORE_CIPHERTEXT_PIN_MISMATCH')
            return self.key
        for target,kwargs in [(('Native'),{'return_value':self.native}),(('FixtureStore'),{'return_value':self.fs}),('StoreChild',{'side_effect':make_child})]:
            p=patch.object(q,target,**kwargs);p.start();self.addCleanup(p.stop)
        for obj,target,kwargs in [(q.tempfile,'mkdtemp',{'return_value':str(self.root)}),(q.secrets,'token_bytes',{'return_value':self.key}),(q.store,'load_owner_key',{'side_effect':load})]:
            p=patch.object(obj,target,**kwargs);m=p.start();self.addCleanup(p.stop)
            if target=='load_owner_key':self.load=m

    def runq(self):return q.qualify(run_id=RUN,approval=q.approval_for(q.make_plan(RUN)))

    def test_success_both_roles_cleanup_no_secret(self):
        report=self.runq();self.assertEqual(report['status'],'H62_PROTECTED_STORE_FIXTURE_PASS')
        self.assertEqual(len(report['cases']),2);self.assertTrue(report['cleanup_verified']);self.assertTrue(report['profiles_retired'])
        self.assertEqual(len(self.native.retired),2);self.assertFalse(self.root.exists());self.assertEqual(self.load.call_count,3)
        self.assertFalse(report['real_key_store_attested']);self.assertFalse(report['owner_grant_issued']);self.assertEqual(report['provider_calls'],0)
        for c in self.children:c.cleanup.assert_called_once()

    def test_unexpected_read_allowed_not_pass(self):
        self.codes[0]=72;report=self.runq();self.assertEqual(report['status'],'H62_PROTECTED_STORE_FIXTURE_BLOCKED')
        self.assertEqual(len(report['cases']),1);self.assertFalse(report['cases'][0]['pass']);self.assertTrue(report['cleanup_verified'])
        self.assertEqual(len(self.native.retired),1)

    def test_generic_access_failure_not_pass(self):
        self.codes[0]=71;report=self.runq();self.assertFalse(report['cases'][0]['pass']);self.assertIn('71',report['error'])

    def test_job_not_drained_not_pass(self):
        self.native.active=1;report=self.runq();self.assertEqual(report['status'],'H62_PROTECTED_STORE_FIXTURE_BLOCKED')
        self.assertFalse(report['cases'][0]['job_drained'])

    def test_timeout_not_access_denied(self):
        self.native.wait=258;report=self.runq();self.assertEqual(report['status'],'H62_PROTECTED_STORE_FIXTURE_BLOCKED')
        self.assertEqual(report['cases'],[]);self.assertIn('TIMEOUT',report['error'])

    def test_cleanup_uncertain_retains_journal_and_no_retire(self):
        self.clean_errors.append('DRAIN_UNVERIFIED');report=self.runq()
        self.assertEqual(report['status'],'H62_PROTECTED_STORE_FIXTURE_BLOCKED');self.assertFalse(report['cleanup_verified'])
        self.assertFalse(self.native.retired);self.assertTrue(Path(report['retained_journal']).exists())
        for c in self.children:c.cleanup.assert_called_once()

    def test_profile_retirement_failure_retains_scratch(self):
        self.native.retire_hr=1;report=self.runq();self.assertFalse(report['cleanup_verified']);self.assertTrue(self.root.exists())

    def test_bad_pin_not_rejected_fails_before_profiles(self):
        self.load.side_effect=None;self.load.return_value=self.key
        report=self.runq();self.assertEqual(report['status'],'H62_PROTECTED_STORE_FIXTURE_BLOCKED');self.assertFalse(self.native.owned)

    def test_post_test_key_drift_blocks(self):
        self.load.side_effect=[self.key,ValueError('H6_STORE_CIPHERTEXT_PIN_MISMATCH'),b'x'*32]
        report=self.runq();self.assertEqual(report['status'],'H62_PROTECTED_STORE_FIXTURE_BLOCKED');self.assertTrue(report['owner_key_loaded']);self.assertFalse(report['post_role_key_unchanged'])


class ProtectTests(unittest.TestCase):
    class Blob(C.Structure):
        _fields_=[('cbData',C.c_uint32),('pbData',C.POINTER(C.c_ubyte))]

    def fake_store(self, *, size=8, fail=False):
        native=object.__new__(q.FixtureStore)
        native.Blob=self.Blob;native.H=C.c_void_p
        cipher=(C.c_ubyte*8)(*range(8));seen={}
        def crypt(src, description, entropy, reserved, prompt, flags, dst):
            record=src._obj;seen.update(plain=C.string_at(record.pbData,record.cbData),
                                       flags=flags,entropy=entropy,prompt=prompt,description=description)
            if fail:return False
            dst._obj.cbData=size;dst._obj.pbData=C.cast(cipher,C.POINTER(C.c_ubyte));return True
        native.CryptProtectData=crypt;native.LocalFree=Mock(return_value=None)
        def check(fn,*args):
            if not fn(*args):raise ValueError('FIXTURE_PROTECT_FAILURE')
        native.check=check
        return native,seen,cipher

    def test_protect_user_scope_and_domain_separation(self):
        n,seen,cipher=self.fake_store();key=b'z'*q.store.KEY_BYTES
        self.assertEqual(n.protect(key),bytes(cipher));self.assertEqual(seen['plain'],q.store.KEY_MAGIC+key)
        self.assertEqual(seen['flags'],1);self.assertIsNone(seen['entropy']);self.assertIsNone(seen['prompt'])
        n.LocalFree.assert_called_once()

    def test_protect_failure_no_output_free(self):
        n,seen,cipher=self.fake_store(fail=True)
        with self.assertRaisesRegex(ValueError,'FIXTURE_PROTECT_FAILURE'):n.protect(b'z'*q.store.KEY_BYTES)
        self.assertEqual(seen['flags'],1);n.LocalFree.assert_not_called()

    def test_invalid_cipher_size_still_releases_output(self):
        n,seen,cipher=self.fake_store(size=q.store.MAX_BLOB+1)
        with self.assertRaisesRegex(ValueError,'H62_PROTECT_SIZE'):n.protect(b'z'*q.store.KEY_BYTES)
        n.LocalFree.assert_called_once()

    def test_source_buffer_zeroed_on_success_and_failure(self):
        real=C.memset
        for fail in (False,True):
            n,seen,cipher=self.fake_store(fail=fail);calls=[]
            def wipe(ptr, value, size):
                before=C.string_at(ptr,size);result=real(ptr,value,size)
                calls.append((before,C.string_at(ptr,size)));return result
            with patch.object(q.C,'memset',side_effect=wipe):
                if fail:
                    with self.assertRaises(ValueError):n.protect(b'z'*q.store.KEY_BYTES)
                else:n.protect(b'z'*q.store.KEY_BYTES)
            self.assertEqual(calls,[(q.store.KEY_MAGIC+b'z'*q.store.KEY_BYTES,b'\0'*(len(q.store.KEY_MAGIC)+q.store.KEY_BYTES))])
