"""Disposable cross-role pipe canary. Uses the qualified H5 binary policy and
adapts the suspended AppContainer/one-process Job pattern from H3 #369.
No provider, network capability, arbitrary command, real grant or dispatch.
"""
import base64
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid
from nw_h5_message_fixture import (CLIENT_MASK, OPEN_MODE, PIPE_MODE, SECURITY_INFO,
    descriptor_plan, verify_descriptor, decode_sid, decode_acl, require)

ROLES = ('implementer', 'reviewer')
EXIT_CODES = {0: 'CONNECTED', 41: 'ACCESS_DENIED', 42: 'NAMESPACE_OR_TIMEOUT',
              43: 'CONNECT_OTHER', 44: 'CLIENT_SETUP_OR_EXCHANGE_FAILED'}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def make_plan(run_id):
    require(type(run_id) is str and re.fullmatch('[0-9a-f]{32}', run_id), 'H54_RUN_ID')
    return {role: {'moniker': 'NoemaForge.NW.H54.' + role + '.' + run_id,
                   'pipe': 'NoemaForge_ToolProxyIpc_' + run_id + '_' + role}
            for role in ROLES}


def validate_plan(plan, run_id):
    require(type(plan) is dict and plan == make_plan(run_id), 'H54_PLAN_DRIFT')


def encoded_client(pipe):
    # A fixed local .NET Framework client; no arbitrary script, path, command,
    # network address, provider, or external dependency is accepted.
    require(type(pipe) is str and re.fullmatch(r'NoemaForge_ToolProxyIpc_[0-9a-f]{32}_(implementer|reviewer)', pipe), 'H54_PIPE_NAME')
    require(CLIENT_MASK == 1180043, 'H54_CLIENT_MASK_DRIFT')
    script = r"""
$ErrorActionPreference = 'Stop'
$c = $null
$result = 44
try {
    $c = [System.IO.Pipes.NamedPipeClientStream]::new('.', '__PIPE__',
      [System.IO.Pipes.PipeAccessRights]1180043, [System.IO.Pipes.PipeOptions]::Asynchronous,
      [System.Security.Principal.TokenImpersonationLevel]::Identification,
      [System.IO.HandleInheritability]::None)
    try { $c.Connect(2500); $result = 0 }
    catch {
        $e = $_.Exception
        while ($null -ne $e.InnerException) { $e = $e.InnerException }
        if (($e -is [System.UnauthorizedAccessException]) -or ($e.HResult -eq -2147024891)) { $result = 41 }
        elseif (($e -is [System.TimeoutException]) -or ($e.HResult -eq -2147024894) -or ($e.HResult -eq -2147024893)) { $result = 42 }
        else { $result = 43 }
    }
    if ($result -eq 0) {
        $result = 44
        $c.ReadMode = [System.IO.Pipes.PipeTransmissionMode]::Message
        if ($c.ReadByte() -eq 78) { $result = 0 }
    }
} catch { $result = 44 }
finally { if ($null -ne $c) { try { $c.Dispose() } catch { $result = 44 } } }
exit $result
""".replace('__PIPE__', pipe)
    return base64.b64encode(script.encode('utf-16-le')).decode('ascii')


def decide_case(role, target, *, connected, exit_code, peer_verified):
    require(role in ROLES and target in ROLES, 'H54_ROLE_SCOPE')
    require(type(connected) is bool and type(peer_verified) is bool and type(exit_code) is int, 'H54_CASE_SCHEMA')
    observed = EXIT_CODES.get(exit_code, 'UNEXPECTED_EXIT')
    expected = 'CONNECTED' if role == target else 'ACCESS_DENIED'
    ok = ((role == target and connected and peer_verified and exit_code == 0) or
          (role != target and not connected and not peer_verified and exit_code == 41))
    return {'role': role, 'target': target, 'observed': observed,
            'expected': expected, 'connected': connected, 'peer_verified': peer_verified,
            'exit_code': exit_code, 'pass': ok}


def matrix_pass(rows):
    if type(rows) is not list or len(rows) != 4:
        return False
    try:
        expected = {(a,b) for a in ROLES for b in ROLES}
        return ({(r['role'],r['target']) for r in rows} == expected and
                all(r == decide_case(r['role'],r['target'],connected=r['connected'],
                         exit_code=r['exit_code'],peer_verified=r['peer_verified']) and r['pass'] is True for r in rows))
    except (KeyError, TypeError, ValueError):
        return False


class Native:
    def __init__(self):
        require(sys.platform == 'win32' and C.sizeof(C.c_void_p)==8,'H54_NATIVE_WINDOWS64_REQUIRED')
        require(not C.windll.shell32.IsUserAnAdmin(), 'H54_NON_ELEVATED_REQUIRED')
        from ctypes import wintypes as W
        import _winapi
        self.W=W;self.w=_winapi
        H,D,B,P,Z=W.HANDLE,W.DWORD,W.BOOL,C.c_void_p,C.c_size_t
        self.H,self.D,self.B,self.P,self.Z=H,D,B,P,Z
        K=C.WinDLL('kernel32',use_last_error=True);A=C.WinDLL('advapi32',use_last_error=True);U=C.WinDLL('userenv',use_last_error=True)
        def bind(dll,name,result,*args):
            f=getattr(dll,name);f.restype=result;f.argtypes=args;setattr(self,name,f)
        def k(name,result,*args):bind(K,name,result,*args)
        def a(name,result,*args):bind(A,name,result,*args)
        def u(name,result,*args):bind(U,name,result,*args)
        class Basic(C.Structure):
            _fields_=[('UserTime',C.c_int64),('JobTime',C.c_int64),('LimitFlags',D),('MinWS',Z),('MaxWS',Z),('ActiveProcessLimit',D),('Affinity',Z),('PriorityClass',D),('SchedulingClass',D)]
        class Extended(C.Structure):
            _fields_=[('Basic',Basic),('IO',C.c_uint64*6),('ProcessMemoryLimit',Z),('JobMemoryLimit',Z),('PeakProcessMemoryUsed',Z),('PeakJobMemoryUsed',Z)]
        class Accounting(C.Structure):
            _fields_=[('Times',C.c_int64*4),('Faults',D),('TotalProcesses',D),('ActiveProcesses',D),('Terminated',D)]
        class Startup(C.Structure):
            _fields_=[('cb',D),('Reserved',W.LPWSTR),('Desktop',W.LPWSTR),('Title',W.LPWSTR),('Numbers',D*8),('Show',W.WORD),('Reserved2',W.WORD),('ReservedPtr',P),('Input',H),('Output',H),('Error',H)]
        class StartupEx(C.Structure):_fields_=[('StartupInfo',Startup),('Attributes',P)]
        class ProcessInfo(C.Structure):_fields_=[('hProcess',H),('hThread',H),('Pid',D),('Tid',D)]
        class SidAttr(C.Structure):_fields_=[('Sid',P),('Attributes',D)]
        class Caps(C.Structure):_fields_=[('Sid',P),('Capabilities',P),('Count',D),('Reserved',D)]
        class SA(C.Structure):_fields_=[('nLength',D),('lpSecurityDescriptor',P),('bInheritHandle',B)]
        require(C.sizeof(Extended)==144 and C.sizeof(StartupEx)==112 and C.sizeof(ProcessInfo)==24 and C.sizeof(SidAttr)==16,'H54_WIN32_ABI')
        self.Extended,self.Accounting,self.StartupEx,self.ProcessInfo,self.Caps,self.SA=Extended,Accounting,StartupEx,ProcessInfo,Caps,SA
        k('GetCurrentProcess',H);k('GetCurrentProcessId',D);k('GetProcessId',D,H)
        k('GetSystemDirectoryW',W.UINT,W.LPWSTR,W.UINT)
        k('GetProcessTimes',B,H,*([C.POINTER(W.FILETIME)]*4))
        k('GetHandleInformation',B,H,C.POINTER(D));k('CloseHandle',B,H);k('LocalFree',H,H)
        k('CreateJobObjectW',H,P,W.LPCWSTR);k('SetInformationJobObject',B,H,C.c_int,P,D);k('QueryInformationJobObject',B,H,C.c_int,P,D,P)
        k('TerminateJobObject',B,H,W.UINT);k('TerminateProcess',B,H,W.UINT)
        k('InitializeProcThreadAttributeList',B,P,D,D,C.POINTER(Z));k('UpdateProcThreadAttribute',B,P,D,Z,P,Z,P,P);k('DeleteProcThreadAttributeList',None,P)
        k('CreateProcessW',B,W.LPCWSTR,W.LPWSTR,P,P,B,D,P,W.LPCWSTR,P,C.POINTER(ProcessInfo))
        k('IsProcessInJob',B,H,H,C.POINTER(B));k('ResumeThread',D,H);k('WaitForSingleObject',D,H,D);k('GetExitCodeProcess',B,H,C.POINTER(D))
        k('CreateNamedPipeW',H,W.LPCWSTR,D,D,D,D,D,D,C.POINTER(SA));k('DisconnectNamedPipe',B,H)
        k('GetNamedPipeClientProcessId',B,H,C.POINTER(D));k('GetNamedPipeServerProcessId',B,H,C.POINTER(D));k('GetNamedPipeInfo',B,H,C.POINTER(D),P,P,P)
        a('OpenProcessToken',B,H,D,C.POINTER(H));a('GetTokenInformation',B,H,C.c_int,P,D,C.POINTER(D))
        a('ConvertStringSidToSidW',B,W.LPCWSTR,C.POINTER(P));a('FreeSid',P,P)
        a('IsValidSid',B,P);a('GetLengthSid',D,P);a('IsValidAcl',B,P)
        a('ConvertStringSecurityDescriptorToSecurityDescriptorW',B,W.LPCWSTR,D,C.POINTER(P),C.POINTER(D))
        a('GetSecurityDescriptorControl',B,P,C.POINTER(W.WORD),C.POINTER(D))
        a('GetSecurityDescriptorOwner',B,P,C.POINTER(P),C.POINTER(B))
        a('GetSecurityDescriptorDacl',B,P,C.POINTER(B),C.POINTER(P),C.POINTER(B))
        a('GetSecurityDescriptorSacl',B,P,C.POINTER(B),C.POINTER(P),C.POINTER(B))
        a('GetSecurityInfo',D,H,C.c_int,D,C.POINTER(P),C.POINTER(P),C.POINTER(P),C.POINTER(P),C.POINTER(P))
        u('DeriveAppContainerSidFromAppContainerName',C.c_long,W.LPCWSTR,C.POINTER(P))
        u('CreateAppContainerProfile',C.c_long,W.LPCWSTR,W.LPCWSTR,W.LPCWSTR,P,D,C.POINTER(P))
        u('DeleteAppContainerProfile',C.c_long,W.LPCWSTR)
        buf=C.create_unicode_buffer(32768);n=self.GetSystemDirectoryW(buf,len(buf));require(0<n<len(buf),'H54_SYSTEM_PATH')
        self.system=Path(buf.value);self.ps=self.system/'WindowsPowerShell'/'v1.0'/'powershell.exe';self.icacls=self.system/'icacls.exe'
        require(self.ps.is_file() and self.icacls.is_file(),'H54_SYSTEM_TOOLS')
        self.owner=self.token_facts(self.GetCurrentProcess(),owner_only=True)

    def check(self,fn,*args):
        C.set_last_error(0);v=fn(*args);require(bool(v),fn.__name__+'_WIN32_'+str(C.get_last_error()));return v

    def sid(self,p):
        require(bool(p) and bool(self.IsValidSid(p)),'H54_INVALID_SID')
        n=self.GetLengthSid(p);require(8<=n<=68,'H54_SID_SIZE');return decode_sid(C.string_at(p,n))

    def token_facts(self,process,*,owner_only=False):
        token=self.H();self.check(self.OpenProcessToken,process,8,C.byref(token))
        try:
            def read(kind):
                n=self.D();self.GetTokenInformation(token,kind,None,0,C.byref(n));require(0<n.value<=65536,'H54_TOKEN_SIZE')
                buf=C.create_string_buffer(n.value);self.check(self.GetTokenInformation,token,kind,buf,n,C.byref(n));return buf
            user=read(1);user_sid=self.sid(C.cast(user,C.POINTER(self.P)).contents.value)
            if owner_only:return user_sid
            ac=read(29);package=read(31);caps=read(30);integrity=read(25)
            require(C.cast(ac,C.POINTER(self.D)).contents.value==1,'H54_NOT_APPCONTAINER')
            require(C.cast(caps,C.POINTER(self.D)).contents.value==0,'H54_CAPABILITIES_PRESENT')
            require(self.sid(C.cast(integrity,C.POINTER(self.P)).contents.value)=='S-1-16-4096','H54_LOW_INTEGRITY_REQUIRED')
            return user_sid,self.sid(C.cast(package,C.POINTER(self.P)).contents.value)
        finally:self.check(self.CloseHandle,token)

    def ticks(self,process):
        ft=[self.W.FILETIME() for _ in range(4)];self.check(self.GetProcessTimes,process,*map(C.byref,ft))
        return (ft[0].dwHighDateTime<<32)|ft[0].dwLowDateTime

    def not_inheritable(self,h):
        flags=self.D();self.check(self.GetHandleInformation,h,C.byref(flags));require(not flags.value&1,'H54_INHERITABLE_HANDLE')

    def create_profile(self,name,owned):
        expected=self.P();actual=self.P()
        try:
            hr=self.DeriveAppContainerSidFromAppContainerName(name,C.byref(expected));require(hr==0,'H54_DERIVE_PROFILE_'+format(hr&0xffffffff,'08X'))
            sid=self.sid(expected)
            hr=self.CreateAppContainerProfile(name,name,'Disposable NoemaForge H5 role qualification',None,0,C.byref(actual))
            require(hr==0,'H54_CREATE_PROFILE_'+format(hr&0xffffffff,'08X'))
            owned.append(name) # only exact successful creations may be retired
            require(self.sid(actual)==sid,'H54_PROFILE_SID_DRIFT');return sid
        finally:
            for p in (expected,actual):
                if p:self.FreeSid(p)

    def inspect(self,sd,role,stage):
        W,D,B,P=self.W,self.D,self.B,self.P
        control=W.WORD();rev=D();owner=P();defaulted=B()
        self.check(self.GetSecurityDescriptorControl,sd,C.byref(control),C.byref(rev));require(rev.value==1,'H54_SD_REVISION')
        self.check(self.GetSecurityDescriptorOwner,sd,C.byref(owner),C.byref(defaulted))
        def acl(getter):
            present=B();ptr=P();default=B();self.check(getter,sd,C.byref(present),C.byref(ptr),C.byref(default))
            require(present.value and bool(ptr) and bool(self.IsValidAcl(ptr)),'H54_'+stage.upper()+'_ACL_INVALID')
            size=int.from_bytes(C.string_at(ptr,8)[2:4],'little');require(8<=size<=65535,'H54_ACL_SIZE')
            return decode_acl(C.string_at(ptr,size))
        return verify_descriptor(self.owner,role,observed_owner=self.sid(owner),control=control.value,
                    dacl=acl(self.GetSecurityDescriptorDacl),label=acl(self.GetSecurityDescriptorSacl),stage=stage)

    def readback(self,h,role,stage):
        sd=self.P()
        try:
            rc=self.GetSecurityInfo(h,6,SECURITY_INFO,None,None,None,None,C.byref(sd))
            require(rc==0 and bool(sd),'H54_GET_SECURITY_'+str(rc));return self.inspect(sd,role,stage)
        finally:
            if sd:require(not bool(self.LocalFree(sd)),'H54_SD_FREE')

    def pipe(self,name,role):
        encoded_client(name) # same exact bounded name validation
        sd=self.P();h=None
        try:
            self.check(self.ConvertStringSecurityDescriptorToSecurityDescriptorW,descriptor_plan(self.owner,role),1,C.byref(sd),None)
            digest=self.inspect(sd,role,'expected');sa=self.SA(C.sizeof(self.SA),sd,False)
            h=self.CreateNamedPipeW('\\\\.\\pipe\\'+name,OPEN_MODE,PIPE_MODE,1,4096,4096,1000,C.byref(sa))
            require(h not in (None,C.c_void_p(-1).value),'H54_CREATE_PIPE_'+str(C.get_last_error()))
            self.not_inheritable(h);require(self.readback(h,role,'created')==digest,'H54_CREATED_SD_DRIFT');return h,digest
        except BaseException:
            if h not in (None,C.c_void_p(-1).value):self.check(self.CloseHandle,h)
            raise
        finally:
            if sd:require(not bool(self.LocalFree(sd)),'H54_SD_FREE')

    def acl(self,p,*args):
        cp=subprocess.run([str(self.icacls),str(p),*args],cwd=str(p),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,shell=False,
            env={'SystemRoot':str(self.system.parent),'WINDIR':str(self.system.parent),'PATH':str(self.system)})
        require(cp.returncode==0,'H54_SCRATCH_ACL')

    def run_case(self,root,role,target,profile,pipe_name,pipe,digest,target_sid):
        # H3 suspended launcher shape, not the existing production engine.
        # Exact fixed system PowerShell client and no inherited environment.
        R,S=C.byref,C.sizeof;H,D,B,P,Z=self.H,self.D,self.B,self.P,self.Z
        pi=self.ProcessInfo();job=None;sid=P();attrs=None;initialized=False;accept=None;connected=False;peer=False;out=None
        cleanup=[];primary=None
        try:
            require(self.readback(pipe,target_sid,'created')==digest,'H54_PRE_CASE_SD_DRIFT')
            accept=self.w.ConnectNamedPipe(pipe,overlapped=True)
            self.check(self.ConvertStringSidToSidW,profile,R(sid))
            job=self.check(self.CreateJobObjectW,None,None);self.not_inheritable(job)
            limits=self.Extended();limits.Basic.LimitFlags=0x2008;limits.Basic.ActiveProcessLimit=1
            self.check(self.SetInformationJobObject,job,9,R(limits),S(limits));actual=self.Extended()
            self.check(self.QueryInformationJobObject,job,9,R(actual),S(actual),None)
            require(actual.Basic.LimitFlags==0x2008 and actual.Basic.ActiveProcessLimit==1,'H54_JOB_LIMIT_DRIFT')
            size=Z();self.InitializeProcThreadAttributeList(None,2,0,R(size));require(0<size.value<=65536,'H54_ATTR_SIZE')
            attrs=C.create_string_buffer(size.value);self.check(self.InitializeProcThreadAttributeList,attrs,2,0,R(size));initialized=True
            jobs=(H*1)(job);caps=self.Caps(sid,None,0,0)
            self.check(self.UpdateProcThreadAttribute,attrs,0,0x2000D,jobs,S(jobs),None,None)
            self.check(self.UpdateProcThreadAttribute,attrs,0,0x20009,R(caps),S(caps),None,None)
            si=self.StartupEx();si.StartupInfo.cb=S(si);si.Attributes=C.cast(attrs,P)
            command=C.create_unicode_buffer(subprocess.list2cmdline([str(self.ps),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded_client(pipe_name)]))
            home=root/'home';scratch=root/'temp';app=home/'AppData'
            env={'SystemRoot':str(self.system.parent),'WINDIR':str(self.system.parent),'SystemDrive':self.system.drive,'PATH':str(self.system),
                 'HOME':str(home),'USERPROFILE':str(home),'APPDATA':str(app/'Roaming'),'LOCALAPPDATA':str(app/'Local'),'TEMP':str(scratch),'TMP':str(scratch)}
            block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
            self.check(self.CreateProcessW,str(self.ps),command,None,None,False,0x00080000|0x4|0x08000000|0x400,C.cast(block,P),str(root),R(si),R(pi))
            member=B();self.check(self.IsProcessInJob,pi.hProcess,job,R(member));require(member.value,'H54_CHILD_NOT_IN_JOB')
            require(self.token_facts(pi.hProcess)==(self.owner,profile),'H54_CHILD_TOKEN_DRIFT')
            ticks=self.ticks(pi.hProcess);require(ticks>0,'H54_CREATION_TIME')
            require(self.ResumeThread(pi.hThread)==1,'H54_RESUME_FAILED')
            deadline=time.monotonic()+15
            # If child exits before a connection, report its exact result. Do not
            # infer access-denied from timeout, absent namespace, or generic error.
            while True:
                state=self.w.WaitForSingleObject(accept.event,25)
                if state==self.w.WAIT_OBJECT_0:
                    _,err=accept.GetOverlappedResult(False);require(err==0,'H54_ACCEPT_WIN32_'+str(err));connected=True;break
                require(state==self.w.WAIT_TIMEOUT,'H54_ACCEPT_WAIT')
                if self.WaitForSingleObject(pi.hProcess,0)==0:break
                require(time.monotonic()<deadline,'H54_CHILD_ACCEPT_TIMEOUT')
            if connected:
                c=D();s=D();flags=D();self.check(self.GetNamedPipeClientProcessId,pipe,R(c));self.check(self.GetNamedPipeServerProcessId,pipe,R(s));self.check(self.GetNamedPipeInfo,pipe,R(flags),None,None,None)
                # A cross-role connection is always failure, no data is sent.
                if role != target:
                    out={'role':role,'target':target,'observed':'UNEXPECTED_CONNECTION',
                         'expected':'ACCESS_DENIED','connected':True,'peer_verified':False,
                         'exit_code':None,'pass':False}
                else:
                    require(self.WaitForSingleObject(pi.hProcess,0)==258 and c.value==pi.Pid==self.GetProcessId(pi.hProcess) and s.value==self.GetCurrentProcessId() and flags.value&1,'H54_PEER_PID_OR_END_DRIFT')
                    self.check(self.IsProcessInJob,pi.hProcess,job,R(member));require(member.value and self.ticks(pi.hProcess)==ticks and self.token_facts(pi.hProcess)==(self.owner,profile),'H54_PEER_TOKEN_JOB_DRIFT')
                    require(self.readback(pipe,target_sid,'connected')==digest,'H54_PEER_SD_DRIFT')
                    again=D();self.check(self.GetNamedPipeClientProcessId,pipe,R(again))
                    require(again.value==c.value and self.WaitForSingleObject(pi.hProcess,0)==258,'H54_PEER_CHANGED')
                    peer=True
                    self.peer_observations[role]={'client_pid':c.value,'broker_pid':s.value,
                        'creation_ticks':ticks,'package_sid_sha256':hashlib.sha256(profile.encode('ascii')).hexdigest(),
                        'descriptor_sha256':digest,'job_member':True,'low_integrity':True,'capabilities_count':0}
                    # Fixed one-byte response only after actual peer evidence.
                    write,err=self.w.WriteFile(pipe,b'N',overlapped=True)
                    try:
                        require(err in (0,997) and self.w.WaitForSingleObject(write.event,3000)==self.w.WAIT_OBJECT_0,'H54_FIXED_REPLY_TIMEOUT')
                        n,err=write.GetOverlappedResult(False);require(err==0 and n==1,'H54_FIXED_REPLY_FAILED')
                    finally:
                        write.cancel()
                        require(self.w.WaitForSingleObject(write.event,3000)==self.w.WAIT_OBJECT_0,'H54_WRITE_CANCEL_TIMEOUT')
                        write.GetOverlappedResult(False)
            if out is None:
                require(self.WaitForSingleObject(pi.hProcess,5000)==0,'H54_CHILD_EXIT_TIMEOUT')
                ec=D();self.check(self.GetExitCodeProcess,pi.hProcess,R(ec))
                # A connection completing simultaneously with process exit is
                # never a valid negative result.
                if not connected and self.w.WaitForSingleObject(accept.event,0)==self.w.WAIT_OBJECT_0:
                    _,err=accept.GetOverlappedResult(False);require(err==0,'H54_LATE_ACCEPT_ERROR');connected=True
                out=decide_case(role,target,connected=connected,exit_code=int(ec.value),peer_verified=peer)
        except BaseException as e:primary=e
        finally:
            # Never retire a profile or remove scratch until actual job drain.
            if job:
                try:
                    acc=self.Accounting();self.check(self.QueryInformationJobObject,job,1,R(acc),S(acc),None)
                    if acc.ActiveProcesses:self.check(self.TerminateJobObject,job,1)
                    if pi.hProcess:require(self.WaitForSingleObject(pi.hProcess,5000)==0,'H54_ROOT_EXIT_UNVERIFIED')
                    end=time.monotonic()+5
                    while True:
                        self.check(self.QueryInformationJobObject,job,1,R(acc),S(acc),None)
                        if acc.ActiveProcesses==0:break
                        require(time.monotonic()<end,'H54_JOB_DRAIN_TIMEOUT');time.sleep(.02)
                except Exception as e:cleanup.append(str(e));self.quiescent=False
                if not self.CloseHandle(job):cleanup.append('H54_JOB_CLOSE_FAILED');self.quiescent=False
            if pi.hProcess:
                if self.WaitForSingleObject(pi.hProcess,0)!=0:
                    cleanup.append('H54_ROOT_EXIT_UNVERIFIED');self.quiescent=False
                    self.TerminateProcess(pi.hProcess,1);self.WaitForSingleObject(pi.hProcess,5000)
                if not self.CloseHandle(pi.hProcess):cleanup.append('H54_PROCESS_CLOSE_FAILED')
            if pi.hThread and not self.CloseHandle(pi.hThread):cleanup.append('H54_THREAD_CLOSE_FAILED')
            if initialized:self.DeleteProcThreadAttributeList(attrs)
            if sid and self.LocalFree(sid):cleanup.append('H54_SID_FREE_FAILED')
            if accept is not None:
                try:
                    if not connected:
                        accept.cancel()
                        require(self.w.WaitForSingleObject(accept.event,3000)==self.w.WAIT_OBJECT_0,'H54_ACCEPT_CANCEL_TIMEOUT')
                        _,err=accept.GetOverlappedResult(False)
                        if err==0:
                            connected=True
                            cleanup.append('H54_LATE_CONNECTION_DURING_CANCEL')
                        elif err!=995:cleanup.append('H54_ACCEPT_CANCEL_WIN32_'+str(err))
                except (OSError,ValueError) as e:
                    if getattr(e,'winerror',None)!=995:cleanup.append('H54_ACCEPT_CLEANUP_FAILED:'+str(e)[:80])
            if connected and not self.DisconnectNamedPipe(pipe):
                # Peer may already be gone; tolerate only documented no-data/not-connected.
                if C.get_last_error() not in (232,233):cleanup.append('H54_DISCONNECT_FAILED')
            if not cleanup:
                try:require(self.readback(pipe,target_sid,'created')==digest,'H54_POST_CASE_SD_DRIFT')
                except Exception as e:cleanup.append(str(e))
            require(not cleanup,'H54_CASE_CLEANUP:'+','.join(cleanup))
        if primary:raise primary
        return out


def qualify_roles(*, run_id, approval):
    """Explicit approval for two fresh disposable profiles, no existing profile reuse."""
    native=Native();plan=make_plan(run_id);validate_plan(plan,run_id)
    require(approval==hashlib.sha256(canonical(plan)).hexdigest(),'H54_APPROVAL_DRIFT')
    owned=[];pipes={};profiles={};rows=[];native.quiescent=True;native.peer_observations={}
    root=Path(tempfile.mkdtemp(prefix='nw-h54-roles-')).resolve()
    journal=root/'cleanup.jsonl'
    def record(event,**fields):
        with journal.open('a',encoding='utf-8') as f:
            f.write(json.dumps({'event':event,**fields},sort_keys=True)+'\n');f.flush();os.fsync(f.fileno())
    primary=None;cleanup=[]
    try:
        record('approved',plan=plan)
        for role in ROLES:
            profiles[role]=native.create_profile(plan[role]['moniker'],owned);record('created',role=role,moniker=owned[-1])
            path=root/role;home=path/'home';app=home/'AppData';scratch=path/'temp'
            for p in (app/'Local',app/'Roaming',scratch):p.mkdir(parents=True,exist_ok=True)
            principal='*'+profiles[role]
            native.acl(root,'/grant',principal+':(RX)');native.acl(path,'/grant',principal+':(RX)')
            for p in (home,scratch):native.acl(p,'/grant',principal+':(OI)(CI)(M)');native.acl(p,'/setintegritylevel','(OI)(CI)L')
        require(len(set(profiles.values()))==2,'H54_ROLE_SID_COLLISION')
        for role in ROLES:pipes[role]=native.pipe(plan[role]['pipe'],profiles[role])
        for role,target in ((ROLES[0],ROLES[0]),(ROLES[1],ROLES[1]),(ROLES[0],ROLES[1]),(ROLES[1],ROLES[0])):
            pipe,digest=pipes[target]
            row=native.run_case(root/role,role,target,profiles[role],plan[target]['pipe'],pipe,digest,profiles[target]);rows.append(row);record('case',result=row)
    except BaseException as e:primary=e
    finally:
        for h,_ in pipes.values():
            if not native.CloseHandle(h):cleanup.append('H54_PIPE_CLOSE_FAILED')
        if native.quiescent:
            for name in reversed(owned):
                hr=native.DeleteAppContainerProfile(name)
                if hr!=0:cleanup.append('H54_PROFILE_RETIRE_'+format(hr&0xffffffff,'08X'))
                else:
                    try:record('retired',moniker=name)
                    except OSError:cleanup.append('H54_RETIRE_JOURNAL_WRITE_FAILED')
        else:cleanup.append('H54_PROFILE_RETIRE_WITHHELD_JOB_UNVERIFIED')
        if not cleanup:
            import shutil
            try:shutil.rmtree(root)
            except OSError:cleanup.append('H54_SCRATCH_REMOVE_FAILED')
    ok=primary is None and not cleanup and matrix_pass(rows) and set(native.peer_observations)==set(ROLES)
    return {'status':'H54_ACTUAL_ROLE_FIXTURE_PASS' if ok else 'H54_ACTUAL_ROLE_FIXTURE_BLOCKED',
            'cases':rows,'peer_observations':native.peer_observations,
            'role_descriptor_sha256':{role:value[1] for role,value in pipes.items()},
            'real_role_peer_verified':bool(ok),'cross_role_negative_tested':bool(ok),
            'profiles_retired':len(owned)==2 and not cleanup,'cleanup_verified':not cleanup,
            'error':str(primary)[:200] if primary else None,'cleanup_errors':cleanup,
            'retained_journal':str(journal) if cleanup else None,
            'product_pipe_integrated':False,'toolproxy_attested':False,'owner_grant_issued':False,'provider_calls':0,'release':'BLOCKED'}
