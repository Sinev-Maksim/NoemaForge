"""Disposable Windows owner store qualification. No production key or grant.

Uses the qualified H54 profile/Job ABI and H55 owned-child cleanup. The
operator explicitly approves a fresh plan before creating any profile/store.
No provider executable, network capability, arbitrary command or real grant.
"""
import base64
import ctypes as C
import hashlib
import hmac
import json
import os
from pathlib import Path, PureWindowsPath
import re
import secrets
import shutil
import subprocess
import tempfile
import time

from nw_h54_role_fixture import Native, ROLES, canonical, require
from nw_h55_product_fixture import Child
import windows_owner_key_store as store


def make_plan(run_id):
    require(type(run_id) is str and re.fullmatch('[0-9a-f]{32}', run_id), 'H62_RUN_ID')
    return {'run_id': run_id, 'operation': 'DISPOSABLE_KEY_STORE_ONLY',
            'profiles': {r: 'NoemaForge.NW.H62.' + r + '.' + run_id for r in ROLES},
            'provider_calls': 0, 'real_grant': False}


def approval_for(plan):
    return hashlib.sha256(canonical(plan)).hexdigest()


def descriptor(owner):
    owner = store._sid(owner, 'S-1-5-21', 4)
    return f'O:{owner}D:P(A;;0x001f01ff;;;SY)(A;;0x001f01ff;;;{owner})S:(ML;;NRNW;;;ME)'


def encoded_client(canary, protected):
    # The only data in this fixed script are paths in the fresh fixture.
    # No key or plaintext is present in the child command line.
    canary, protected = str(canary), str(protected)
    for value in (canary, protected):
        store._root(value)
    require(PureWindowsPath(protected).name == store.KEY_FILE and PureWindowsPath(canary).name == 'canary.bin', 'H62_CLIENT_PATH_SCOPE')
    def b64(s): return base64.b64encode(s.encode('utf-8')).decode('ascii')
    script = r'''
$ErrorActionPreference='Stop'
$good=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__GOOD__'))
$secret=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__PROTECTED__'))
function Denied($path,$mode) {
  $f=$null
  try {
    $f=[IO.File]::Open($path,[IO.FileMode]::Open,$mode,[IO.FileShare]::ReadWrite)
    return $false
  } catch {
    $e=$_.Exception
    while ($null -ne $e.InnerException) {$e=$e.InnerException}
    if (($e -is [UnauthorizedAccessException]) -or ($e.HResult -eq -2147024891)) {return $true}
    throw 'not explicit access denied'
  } finally {if ($null -ne $f) {$f.Dispose()}}
}
$result=70
try {
  $b=[IO.File]::ReadAllBytes($good)
  if (($b.Length -ne 1) -or ($b[0] -ne 78)) {throw 'positive canary failed'}
  $result=71
  if (-not (Denied $secret ([IO.FileAccess]::Read))) {exit 72}
  $result=73
  if (-not (Denied $secret ([IO.FileAccess]::Write))) {exit 74}
  $result=0
} catch {}
exit $result
'''.replace('__GOOD__',b64(canary)).replace('__PROTECTED__',b64(protected))
    return base64.b64encode(script.encode('utf-16-le')).decode('ascii')


class FixtureStore(store._NativeOwnerStore):
    def __init__(self):
        super().__init__()
        W,H,D,B,P = self.W,self.H,self.D,self.B,self.P
        K=C.WinDLL('kernel32',use_last_error=True); crypt=C.WinDLL('crypt32',use_last_error=True)
        def bind(dll,name,result,*args):
            fn=getattr(dll,name);fn.restype=result;fn.argtypes=args;setattr(self,name,fn)
        bind(K,'CreateDirectoryW',B,W.LPCWSTR,C.POINTER(self.SA))
        bind(K,'WriteFile',B,H,P,D,C.POINTER(D),P)
        bind(K,'FlushFileBuffers',B,H)
        bind(crypt,'CryptProtectData',B,C.POINTER(self.Blob),W.LPCWSTR,P,P,P,D,C.POINTER(self.Blob))

    def protect(self, key):
        raw=bytearray(store.KEY_MAGIC + key)
        source=(C.c_ubyte*len(raw)).from_buffer(raw)
        src=self.Blob(len(raw),source);dst=self.Blob()
        try:
            # Current user only; UI forbidden, never CRYPTPROTECT_LOCAL_MACHINE.
            self.check(self.CryptProtectData,C.byref(src),'NF disposable qualification',None,None,None,1,C.byref(dst))
            require(bool(dst.pbData) and 0<dst.cbData<=store.MAX_BLOB,'H62_PROTECT_SIZE')
            return C.string_at(dst.pbData,dst.cbData)
        finally:
            C.memset(source,0,len(raw))
            if dst.pbData:
                require(not bool(self.LocalFree(C.cast(dst.pbData,self.H))),'H62_PROTECT_FREE')

    def provision(self, path, key):
        self.verify_broker(self.owner);self.verify_drive(store._root(str(path)))
        require(not os.path.lexists(path),'H62_STORE_EXISTS')
        ciphertext=self.protect(key)
        sd=self.P();h=None
        try:
            self.check(self.ConvertStringSecurityDescriptorToSecurityDescriptorW,descriptor(self.owner),1,C.byref(sd),None)
            sa=self.SA(C.sizeof(self.SA),sd,False)
            self.check(self.CreateDirectoryW,str(path),C.byref(sa))
            with self.open(path,directory=True) as directory:
                self.verify_policy(directory,self.owner)
                file=path/store.KEY_FILE
                # CREATE_NEW, no inherited handles; exact owner/SYSTEM descriptor.
                h=self.CreateFileW(str(file),0x0012019f,0,C.byref(sa),1,0x00200000,None)
                require(h not in (None,0,C.c_void_p(-1).value),'H62_FILE_CREATE_FAILED')
                self.not_inheritable(h);self.verify_path(h,file);self.verify_policy(h,self.owner)
                data=C.create_string_buffer(ciphertext);written=self.D()
                self.check(self.WriteFile,h,data,len(ciphertext),C.byref(written),None)
                require(written.value==len(ciphertext),'H62_FILE_WRITE_SHORT')
                self.check(self.FlushFileBuffers,h)
        finally:
            try:
                if h not in (None,0,C.c_void_p(-1).value):self.check(self.CloseHandle,h)
            finally:
                if sd:require(not bool(self.LocalFree(sd)),'H62_SD_FREE')
        return hashlib.sha256(ciphertext).hexdigest()


class StoreChild(Child):
    def prepare_store(self, canary, protected):
        n=self.n;R,S=C.byref,C.sizeof;H,D,B,P,Z=n.H,n.D,n.B,n.P,n.Z
        sid=P();attrs=None;initialized=False
        try:
            n.check(n.ConvertStringSidToSidW,self.sid,R(sid))
            self.job=n.check(n.CreateJobObjectW,None,None);n.not_inheritable(self.job)
            limits=n.Extended();limits.Basic.LimitFlags=0x2008;limits.Basic.ActiveProcessLimit=1
            n.check(n.SetInformationJobObject,self.job,9,R(limits),S(limits));actual=n.Extended()
            n.check(n.QueryInformationJobObject,self.job,9,R(actual),S(actual),None)
            require(actual.Basic.LimitFlags==0x2008 and actual.Basic.ActiveProcessLimit==1,'H62_JOB_LIMIT_DRIFT')
            size=Z();n.InitializeProcThreadAttributeList(None,2,0,R(size));require(0<size.value<=65536,'H62_ATTR_SIZE')
            attrs=C.create_string_buffer(size.value);n.check(n.InitializeProcThreadAttributeList,attrs,2,0,R(size));initialized=True
            jobs=(H*1)(self.job);caps=n.Caps(sid,None,0,0)
            n.check(n.UpdateProcThreadAttribute,attrs,0,0x2000D,jobs,S(jobs),None,None)
            n.check(n.UpdateProcThreadAttribute,attrs,0,0x20009,R(caps),S(caps),None,None)
            si=n.StartupEx();si.StartupInfo.cb=S(si);si.Attributes=C.cast(attrs,P)
            cmd=C.create_unicode_buffer(subprocess.list2cmdline([str(n.ps),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded_client(canary,protected)]))
            home=self.root/'home';scratch=self.root/'temp';app=home/'AppData'
            env={'SystemRoot':str(n.system.parent),'WINDIR':str(n.system.parent),'SystemDrive':n.system.drive,'PATH':str(n.system),
                 'HOME':str(home),'USERPROFILE':str(home),'APPDATA':str(app/'Roaming'),'LOCALAPPDATA':str(app/'Local'),'TEMP':str(scratch),'TMP':str(scratch)}
            block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
            n.check(n.CreateProcessW,str(n.ps),cmd,None,None,False,0x00080000|0x4|0x08000000|0x400,C.cast(block,P),str(self.root),R(si),R(self.pi))
            member=B();n.check(n.IsProcessInJob,self.pi.hProcess,self.job,R(member))
            require(member.value and n.token_facts(self.pi.hProcess)==(n.owner,self.sid) and n.ticks(self.pi.hProcess)>0,'H62_CHILD_IDENTITY')
            n.not_inheritable(self.pi.hProcess);n.not_inheritable(self.pi.hThread)
        finally:
            if initialized:n.DeleteProcThreadAttributeList(attrs)
            if sid:require(not bool(n.LocalFree(sid)),'H62_SID_FREE')


def case(role, exit_code, *, kernel_exit, drained):
    require(role in ROLES and type(exit_code) is int and type(kernel_exit) is bool and type(drained) is bool,'H62_CASE_SCHEMA')
    passed = exit_code==0 and kernel_exit and drained
    return {'role':role,'exit_code':exit_code,'kernel_exit_verified':kernel_exit,'job_drained':drained,
            'positive_canary_and_read_write_denied':passed,'pass':passed}


def qualify(*, run_id, approval):
    plan=make_plan(run_id);require(approval==approval_for(plan),'H62_APPROVAL_DRIFT')
    n=Native();native=FixtureStore();require(native.owner==n.owner,'H62_OWNER_DRIFT')
    root=Path(tempfile.mkdtemp(prefix='nw-h62-store-')).resolve();journal=root/'cleanup.jsonl'
    owned=[];children={};sids=set();rows=[];cleanup=[];primary=None;loaded=False;pin_rejected=False;unchanged=False
    def record(event,**fields):
        with journal.open('a',encoding='utf-8') as f:
            f.write(json.dumps({'event':event,**fields},sort_keys=True)+'\n');f.flush();os.fsync(f.fileno())
    try:
        record('approved',plan=plan)
        protected=root/'protected';key=secrets.token_bytes(store.KEY_BYTES)
        pin=native.provision(protected,key)
        args=dict(root=str(protected),expected_owner_sid=n.owner,expected_blob_sha256=pin)
        require(hmac.compare_digest(store.load_owner_key(**args),key),'H62_KEY_ROUNDTRIP');loaded=True
        bad=('0' if pin[0]!='0' else '1')+pin[1:]
        try:store.load_owner_key(**{**args,'expected_blob_sha256':bad})
        except ValueError as exc:require(str(exc)=='H6_STORE_CIPHERTEXT_PIN_MISMATCH','H62_PIN_UNEXPECTED_ERROR');pin_rejected=True
        require(pin_rejected,'H62_BAD_PIN_ACCEPTED')
        for role in ROLES:
            sid=n.create_profile(plan['profiles'][role],owned);record('created',role=role,moniker=owned[-1])
            require(sid not in sids,'H62_ROLE_SID_COLLISION');sids.add(sid)
            path=root/role;home=path/'home';app=home/'AppData';scratch=path/'temp'
            for p in (app/'Local',app/'Roaming',scratch):p.mkdir(parents=True,exist_ok=True)
            principal='*'+sid
            n.acl(root,'/grant',principal+':(RX)');n.acl(path,'/grant',principal+':(RX)')
            for p in (home,scratch):n.acl(p,'/grant',principal+':(OI)(CI)(M)');n.acl(p,'/setintegritylevel','(OI)(CI)L')
            canary=scratch/'canary.bin'
            with canary.open('xb') as f:f.write(b'N')
            child=StoreChild(n,path,role,sid);children[role]=child
            child.prepare_store(canary,protected/store.KEY_FILE)
            child.resume()
            require(n.WaitForSingleObject(child.pi.hProcess,10000)==0,'H62_CLIENT_EXIT_TIMEOUT_'+role)
            code=child.exit_code()
            # Observe job drain before the next role; retain handles until the
            # single cleanup pass (never retry a possibly closed handle).
            acc=n.Accounting();n.check(n.QueryInformationJobObject,child.job,1,C.byref(acc),C.sizeof(acc),None)
            row=case(role,code,kernel_exit=True,drained=acc.ActiveProcesses==0)
            rows.append(row);record('case',result=row)
            require(row['pass'],'H62_ROLE_NEGATIVE_FAILED_'+role+'_'+str(code))
        require(hmac.compare_digest(store.load_owner_key(**args),key),'H62_POST_TEST_KEY_DRIFT');unchanged=True
    except BaseException as e:primary=e
    finally:
        for c in children.values():
            try:cleanup.extend(c.cleanup())
            except BaseException:cleanup.append('H62_CHILD_CLEANUP_FAILED')
        if not cleanup and all(c.drained and c.clean_stop for c in children.values()):
            for name in reversed(owned):
                hr=n.DeleteAppContainerProfile(name)
                if hr!=0:cleanup.append('H62_PROFILE_RETIRE_'+format(hr&0xffffffff,'08X'))
                else:
                    try:record('retired',moniker=name)
                    except OSError:cleanup.append('H62_JOURNAL_WRITE_FAILED')
        else:cleanup.append('H62_PROFILE_RETIRE_WITHHELD')
        if not cleanup:
            try:shutil.rmtree(root)
            except OSError:cleanup.append('H62_SCRATCH_REMOVE_FAILED')
    ok=primary is None and not cleanup and loaded and pin_rejected and unchanged and len(rows)==len(owned)==2 and all(r['pass'] for r in rows)
    return {'status':'H62_PROTECTED_STORE_FIXTURE_PASS' if ok else 'H62_PROTECTED_STORE_FIXTURE_BLOCKED',
            'owner_key_loaded':loaded,'bad_pin_rejected':pin_rejected,'post_role_key_unchanged':unchanged,
            'cases':rows,'cleanup_verified':not cleanup,'profiles_retired':len(owned)==2 and not cleanup,
            'cleanup_errors':cleanup,'error':str(primary)[:160] if primary else None,
            'retained_journal':str(journal) if cleanup else None,'real_key_store_attested':False,
            'owner_grant_issued':False,'provider_calls':0,'release':'BLOCKED'}
