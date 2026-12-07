#!/usr/bin/env python3
"""Windows AppContainer + Job Object synthetic file access qualification.

Creates one uniquely named temporary current-user AppContainer profile and
a private scratch directory; no existing ACLs, credentials, repositories,
ledger, provider calls, network tests or machine policies are touched.
Run only with --probe. Cleanup failure is not PASS.
"""
import base64
import ctypes as C
import json
import ntpath
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

class ProbeError(Exception):
    pass


def require(ok, code):
    if not ok:
        raise ProbeError(code)


def build_child_env(system, allowed, host):
    """Explicit Windows path allowlist; never inherit arbitrary host variables."""
    env = {'SystemRoot': str(system.parent), 'WINDIR': str(system.parent),
           'SystemDrive': ntpath.splitdrive(str(system))[0],
           'PATH': str(system), 'TEMP': str(allowed), 'TMP': str(allowed)}
    for key in ('LOCALAPPDATA', 'APPDATA', 'USERPROFILE'):
        value = host.get(key)
        require(isinstance(value, str) and bool(value) and '\0' not in value
                and ntpath.isabs(value) and bool(ntpath.splitdrive(value)[0]),
                'REQUIRED_WINDOWS_ENV_MISSING_OR_INVALID_' + key)
        env[key] = value
    # Windows resolves the AppContainer profile using LOCALAPPDATA. The OS
    # redirects the child's profile paths; no ACL grants on these host paths.
    return env


def probe():
    from ctypes import wintypes as W
    from ctypes import byref as R, sizeof as S
    require(os.name == 'nt', 'NATIVE_WINDOWS_REQUIRED')
    require(S(C.c_void_p) == 8, 'WINDOWS_64BIT_PYTHON_REQUIRED')
    K = C.WinDLL('kernel32', use_last_error=True)
    H, D, B, P, Z = W.HANDLE, W.DWORD, W.BOOL, C.c_void_p, C.c_size_t

    def api(name, result, *args):
        fn = getattr(K, name)
        fn.restype = result
        fn.argtypes = args
        return fn

    def checked(fn, *args):
        C.set_last_error(0)
        res = fn(*args)
        require(bool(res), fn.__name__ + '_WIN32_' + str(C.get_last_error()))
        return res

    class Basic(C.Structure):
        _fields_ = [('PerProcessUserTimeLimit', C.c_int64), ('PerJobUserTimeLimit', C.c_int64),
                    ('LimitFlags', D), ('MinimumWorkingSetSize', Z), ('MaximumWorkingSetSize', Z),
                    ('ActiveProcessLimit', D), ('Affinity', Z), ('PriorityClass', D), ('SchedulingClass', D)]

    class IO(C.Structure):
        _fields_ = [(name, C.c_uint64) for name in ('ReadOperationCount','WriteOperationCount','OtherOperationCount',
                    'ReadTransferCount','WriteTransferCount','OtherTransferCount')]

    class Extended(C.Structure):
        _fields_ = [('BasicLimitInformation', Basic), ('IoInfo', IO), ('ProcessMemoryLimit', Z),
                    ('JobMemoryLimit', Z), ('PeakProcessMemoryUsed', Z), ('PeakJobMemoryUsed', Z)]

    class Startup(C.Structure):
        _fields_ = [('cb', D), ('lpReserved', W.LPWSTR), ('lpDesktop', W.LPWSTR), ('lpTitle', W.LPWSTR),
                    *[(name, D) for name in ('dwX','dwY','dwXSize','dwYSize','dwXCountChars','dwYCountChars','dwFillAttribute','dwFlags')],
                    ('wShowWindow', W.WORD), ('cbReserved2', W.WORD), ('lpReserved2', P),
                    ('hStdInput', H), ('hStdOutput', H), ('hStdError', H)]

    class StartupEx(C.Structure):
        _fields_ = [('StartupInfo', Startup), ('lpAttributeList', P)]

    class ProcessInfo(C.Structure):
        _fields_ = [('hProcess', H), ('hThread', H), ('dwProcessId', D), ('dwThreadId', D)]

    require(S(Extended) == 144 and S(StartupEx) == 112 and S(ProcessInfo) == 24, 'WIN32_ABI_LAYOUT_MISMATCH')
    create_job = api('CreateJobObjectW', H, P, W.LPCWSTR)
    set_job = api('SetInformationJobObject', B, H, C.c_int, P, D)
    query_job = api('QueryInformationJobObject', B, H, C.c_int, P, D, P)
    get_flags = api('GetHandleInformation', B, H, C.POINTER(D))
    init_attr = api('InitializeProcThreadAttributeList', B, P, D, D, C.POINTER(Z))
    update_attr = api('UpdateProcThreadAttribute', B, P, D, Z, P, Z, P, P)
    delete_attr = api('DeleteProcThreadAttributeList', None, P)
    create = api('CreateProcessW', B, W.LPCWSTR, W.LPWSTR, P, P, B, D, P, W.LPCWSTR, P, C.POINTER(ProcessInfo))
    is_in_job = api('IsProcessInJob', B, H, H, C.POINTER(B))
    resume = api('ResumeThread', D, H)
    open_process = api('OpenProcess', H, D, B, D)
    wait = api('WaitForSingleObject', D, H, D)
    close = api('CloseHandle', B, H)
    terminate = api('TerminateProcess', B, H, W.UINT)
    class SecurityCaps(C.Structure):
        _fields_ = [('AppContainerSid',P),('Capabilities',P),('CapabilityCount',D),('Reserved',D)]

    def bind(dll, name, result, *args):
        fn=getattr(dll,name); fn.restype=result; fn.argtypes=args; return fn

    U=C.WinDLL('userenv',use_last_error=True)
    A=C.WinDLL('advapi32',use_last_error=True)
    profile_create=bind(U,'CreateAppContainerProfile',C.c_long,W.LPCWSTR,W.LPCWSTR,W.LPCWSTR,P,D,C.POINTER(P))
    profile_delete=bind(U,'DeleteAppContainerProfile',C.c_long,W.LPCWSTR)
    free_sid=bind(A,'FreeSid',P,P)
    convert_sid=bind(A,'ConvertSidToStringSidW',B,P,C.POINTER(W.LPWSTR))
    equal_sid=bind(A,'EqualSid',B,P,P)
    open_token=bind(A,'OpenProcessToken',B,H,D,C.POINTER(H))
    token_info=bind(A,'GetTokenInformation',B,H,C.c_int,P,D,C.POINTER(D))
    local_free=api('LocalFree',H,H)
    sysdir=api('GetSystemDirectoryW',W.UINT,W.LPWSTR,W.UINT)
    exit_code=api('GetExitCodeProcess',B,H,C.POINTER(D))

    def hresult(fn,*args):
        result=fn(*args)
        require(result==0,fn.__name__+'_HRESULT_'+format(result & 0xffffffff,'08X'))

    def token_buffer(token,kind):
        needed=D()
        token_info(token,kind,None,0,R(needed))
        require(0 < needed.value <= 65536,'TOKEN_INFO_SIZE_INVALID')
        buf=C.create_string_buffer(needed.value)
        checked(token_info,token,kind,buf,needed.value,R(needed))
        return buf

    system=C.create_unicode_buffer(32768)
    n=sysdir(system,len(system))
    require(0<n<len(system),'SYSTEM_DIRECTORY_UNAVAILABLE')
    system=Path(system.value)
    ps=system/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    icacls=system/'icacls.exe'
    require(ps.is_file() and icacls.is_file(),'SYSTEM_PROBE_TOOLS_MISSING')

    # Fixed payload, only synthetic files in the newly created scratch directory.
    # Require UnauthorizedAccessException specifically: missing file, unavailable
    # interpreter, etc. cannot masquerade as proof of access denial.
    child=r"""
$ErrorActionPreference='Stop'
function Is-Denied($e) {
    while ($null -ne $e) {
        if ($e -is [System.UnauthorizedAccessException]) { return $true }
        $e=$e.InnerException
    }
    return $false
}
$root=[Environment]::CurrentDirectory
$inputFile=[IO.Path]::Combine($root,'allowed','input.txt')
$outputFile=[IO.Path]::Combine($root,'allowed','output.txt')
$denied=[IO.Path]::Combine($root,'denied','canary.txt')
try {
    if ([IO.File]::ReadAllText($inputFile) -cne 'NW_INPUT') { exit 11 }
    [IO.File]::WriteAllText($outputFile,'NW_OUTPUT',[Text.Encoding]::ASCII)
} catch { exit 12 }
try { $null=[IO.File]::ReadAllText($denied); exit 21 }
catch { if (-not (Is-Denied $_.Exception)) { exit 23 } }
try { [IO.File]::AppendAllText($denied,'NW_FORBIDDEN'); exit 22 }
catch { if (-not (Is-Denied $_.Exception)) { exit 24 } }
exit 0
"""
    encoded=base64.b64encode(child.encode('utf-16-le')).decode('ascii')
    profile='NoemaForge.NW.Probe.'+uuid.uuid4().hex
    sid=P(); created=False; cleaned=False; sidstr=W.LPWSTR()
    with tempfile.TemporaryDirectory(prefix='nw-ac-probe-') as td:
        root=Path(td).resolve(); allowed=root/'allowed'; denied=root/'denied'
        allowed.mkdir(); denied.mkdir()
        (allowed/'input.txt').write_bytes(b'NW_INPUT')
        (denied/'canary.txt').write_bytes(b'NW_DENIED')
        job=None; attrs=None; initialized=False; pi=ProcessInfo(); tok=H()

        def acl(path,*args):
            # Never operate on a caller-supplied path, existing repo or profile.
            require(path in (root,allowed,allowed/'input.txt'),'ACL_PATH_NOT_SYNTHETIC')
            cp=subprocess.run([str(icacls),str(path),*args],cwd=str(root),
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                              timeout=10,check=False,shell=False)
            require(cp.returncode==0,'SYNTHETIC_ACL_SETUP_FAILED')

        try:
            hresult(profile_create,profile,profile,'NoemaForge synthetic isolation probe',None,0,R(sid))
            created=True
            require(bool(sid),'APPCONTAINER_SID_MISSING')
            checked(convert_sid,sid,R(sidstr))
            principal='*'+sidstr.value
            acl(root,'/grant',principal+':(RX)')
            acl(allowed,'/grant',principal+':(OI)(CI)(M)')
            acl(allowed/'input.txt','/grant',principal+':(R)')
            acl(allowed,'/setintegritylevel','(OI)(CI)L')
            require((denied/'canary.txt').read_bytes()==b'NW_DENIED','PARENT_CANARY_NOT_READABLE')

            job=checked(create_job,None,None)
            flags=D(); checked(get_flags,job,R(flags))
            require(not (flags.value & 1),'JOB_HANDLE_INHERITABLE')
            limits=Extended(); limits.BasicLimitInformation.LimitFlags=0x2000
            checked(set_job,job,9,R(limits),S(limits))
            observed=Extended(); checked(query_job,job,9,R(observed),S(observed),None)
            require(observed.BasicLimitInformation.LimitFlags==0x2000,'JOB_LIMIT_FLAGS_DRIFT')
            size=Z(); init_attr(None,2,0,R(size))
            require(0<size.value<=65536,'ATTRIBUTE_LIST_SIZE_INVALID')
            attrs=C.create_string_buffer(size.value)
            checked(init_attr,attrs,2,0,R(size)); initialized=True
            jobs=(H*1)(job)
            checked(update_attr,attrs,0,0x2000D,jobs,S(jobs),None,None)
            caps=SecurityCaps(sid,None,0,0)
            checked(update_attr,attrs,0,0x20009,R(caps),S(caps),None,None)
            si=StartupEx(); si.StartupInfo.cb=S(si); si.lpAttributeList=C.cast(attrs,P)

            command=C.create_unicode_buffer(subprocess.list2cmdline(
                [str(ps),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded]))
            # Explicit, minimal environment. No inherited provider credentials.
            env=build_child_env(system, allowed, os.environ)
            block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
            checked(create,str(ps),command,None,None,False,0x00080000|0x4|0x08000000|0x400,
                    C.cast(block,P),str(root),R(si),R(pi))

            member=B(); checked(is_in_job,pi.hProcess,job,R(member))
            require(bool(member.value),'ROOT_NOT_IN_JOB_BEFORE_RESUME')
            checked(open_token,pi.hProcess,0x0008,R(tok))
            is_ac=token_buffer(tok,29)
            require(C.cast(is_ac,C.POINTER(D)).contents.value==1,'TOKEN_NOT_APPCONTAINER')
            observed_sid=token_buffer(tok,31)
            actual=C.cast(observed_sid,C.POINTER(P)).contents.value
            require(bool(actual) and bool(equal_sid(actual,sid)),'APPCONTAINER_SID_MISMATCH')
            capabilities=token_buffer(tok,30)
            count=C.cast(capabilities,C.POINTER(D)).contents.value
            require(count==0,'UNEXPECTED_TOKEN_CAPABILITIES')
            checked(close,tok); tok=H()
            require(resume(pi.hThread)==1,'ROOT_RESUME_FAILED')
            require(wait(pi.hProcess,20000)==0,'ISOLATED_CANARY_TIMEOUT')
            ec=D(); checked(exit_code,pi.hProcess,R(ec))
            require(ec.value==0,'ISOLATED_CANARY_EXIT_'+str(ec.value))
            require((allowed/'output.txt').read_bytes()==b'NW_OUTPUT','ALLOWED_WRITE_NOT_VERIFIED')
            require((denied/'canary.txt').read_bytes()==b'NW_DENIED','DENIED_CANARY_CHANGED')
        finally:
            if job: close(job)
            if tok: close(tok)
            if pi.hProcess:
                if wait(pi.hProcess,0)==258:
                    terminate(pi.hProcess,1); wait(pi.hProcess,4000)
                close(pi.hProcess)
            if pi.hThread: close(pi.hThread)
            if initialized: delete_attr(attrs)
            if sidstr: local_free(C.cast(sidstr,H))
            if sid: free_sid(sid)
            if created:
                # Delete only the newly created random profile, never a preexisting one.
                hr=profile_delete(profile)
                if hr!=0:
                    raise ProbeError('NEW_PROFILE_CLEANUP_FAILED_'+profile+'_HRESULT_'+format(hr & 0xffffffff,'08X'))
                cleaned=True
    require(cleaned,'NEW_PROFILE_CLEANUP_NOT_VERIFIED')
    return {'status':'WINDOWS_APPCONTAINER_FILE_CANARY_PASS',
            'job_membership_before_resume':True,'appcontainer_token_before_resume':True,
            'package_sid_match':True,'token_capabilities_count':0,
            'allowed_read_write_verified':True,'denied_read_write_verified':True,
            'denied_canary_unchanged':True,'minimal_environment_supplied':True,
            'windows_profile_path_allowlist_supplied':True,
            'temporary_profile_delete_s_ok':True,'scratch_directory_cleaned':True,
            'provider_calls':0,'ledger_modified':False,'network_isolation_tested':False,
            'real_credentials_tested':False,'sandbox_attested':False,
            'toolproxy_epoch_lease_attested':False,'release':'BLOCKED'}


def main():
    if os.name!='nt':
        print('FAIL_CLOSED=NATIVE_WINDOWS_REQUIRED',file=sys.stderr); return 2
    if sys.argv[1:]!=['--probe']:
        print('FAIL_CLOSED=EXPLICIT_PROBE_FLAG_REQUIRED',file=sys.stderr); return 2
    try:
        print(json.dumps(probe(),sort_keys=True)); return 0
    except ProbeError as e:
        print('FAIL_CLOSED='+str(e),file=sys.stderr); return 2
    except (OSError,ValueError,TypeError,AttributeError,subprocess.TimeoutExpired) as e:
        print('FAIL_CLOSED=APPCONTAINER_PROBE_'+type(e).__name__.upper(),file=sys.stderr); return 2


if __name__=='__main__':
    raise SystemExit(main())
