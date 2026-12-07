#!/usr/bin/env python3
"""Direct native CLI --version in temporary AppContainer + Job Object.
No prompt, auth file read by broker, model dispatch, repo or ledger access.
Only pinned staged EXEs, no npm wrappers. No network-isolation assertion.
"""
import hashlib
import re
import stat
import time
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


MAX_EXE = 512 * 1024 * 1024
MAX_OUTPUT = 65536
PROVIDERS = {
    'claude': ('.local/bin/claude.exe', 346496160,
               '345996b4bdbae21d817f750fae2f34cbf8d81224a5444c78136091d121beb298'),
    'codex': ('AppData/Roaming/npm/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe', 333479728,
              'dd13bdb162a184fa04039488b234a8258ef9b76f84e926c505d5742b19249a6a'),
}


def require_plain(path):
    for p in (path, *path.parents):
        st = p.lstat()
        require(not stat.S_ISLNK(st.st_mode) and not
                (getattr(st, 'st_file_attributes', 0) & 0x400), 'REPARSE_PATH_BLOCKED')


def fingerprint(path, expected_size, target=None):
    require_plain(path)
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_size == expected_size
            and 0 < expected_size <= MAX_EXE, 'PINNED_EXE_SIZE_DRIFT')
    h = hashlib.sha256(); size = 0
    def identity(st):
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    with path.open('rb') as src:
        require(identity(os.fstat(src.fileno())) == identity(before), 'EXE_CHANGED_ON_OPEN')
        for chunk in iter(lambda: src.read(65536), b''):
            size += len(chunk)
            require(size <= expected_size, 'EXE_SIZE_DRIFT')
            h.update(chunk)
            if target is not None:
                target.write(chunk)
        require(identity(os.fstat(src.fileno())) == identity(before), 'EXE_CHANGED_DURING_READ')
    require(size == expected_size and identity(path.lstat()) == identity(before), 'EXE_CHANGED_DURING_READ')
    return h.hexdigest()


def stage_binary(source, dest, expected_size, expected_hash):
    with dest.open('xb') as f:
        actual = fingerprint(source, expected_size, f)
    require(actual == expected_hash, 'PINNED_SOURCE_SHA256_DRIFT')
    require(fingerprint(dest, expected_size) == expected_hash, 'STAGED_EXE_SHA256_DRIFT')


def parse_version(raw, role):
    require(0 < len(raw) <= MAX_OUTPUT, 'VERSION_OUTPUT_SIZE')
    text = raw.decode('utf-8', errors='strict')
    ver = r'([0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}(?:[-+][A-Za-z0-9.-]{1,40})?)'
    pattern = (r'(?im)^\s*' + ver + r'\s+\(Claude Code\)\s*$' if role == 'claude'
               else r'(?im)^\s*codex(?:-cli)?\s+' + ver + r'\s*$')
    versions = re.findall(pattern, text)
    require(len(versions) == 1, 'VERSION_OUTPUT_NOT_RECOGNIZED')
    return versions[0]


def probe(role):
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
    icacls=system/'icacls.exe'
    require(icacls.is_file(),'SYSTEM_PROBE_TOOLS_MISSING')
    create_pipe=api('CreatePipe',B,C.POINTER(H),C.POINTER(H),P,D)
    set_flags=api('SetHandleInformation',B,H,D,D)
    peek=api('PeekNamedPipe',B,H,P,D,C.POINTER(D),C.POINTER(D),C.POINTER(D))
    read_file=api('ReadFile',B,H,P,D,C.POINTER(D),P)
    profile='NoemaForge.NW.Version.'+uuid.uuid4().hex
    sid=P(); created=False; cleaned=False; sidstr=W.LPWSTR()
    relative,expected_size,expected_hash=PROVIDERS[role]
    source=Path.home()/relative
    with tempfile.TemporaryDirectory(prefix='nw-cli-version-') as td:
        root=Path(td).absolute(); require_plain(root)
        allowed=root/'allowed'; allowed.mkdir()
        bin_dir=root/'bin'; bin_dir.mkdir()
        exe=bin_dir/(role+'.exe')
        stage_binary(source,exe,expected_size,expected_hash)
        job=None; attrs=None; initialized=False; pi=ProcessInfo(); tok=H()
        owned=set()
        def acl(path,*args):
            require(path in (root,allowed,bin_dir,exe),'ACL_PATH_NOT_SYNTHETIC')
            cp=subprocess.run([str(icacls),str(path),*args],cwd=str(root),
                              stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                              timeout=10,check=False,shell=False)
            require(cp.returncode==0,'SYNTHETIC_ACL_SETUP_FAILED')
        def make_pipe():
            rd=H(); wr=H(); checked(create_pipe,R(rd),R(wr),None,0)
            owned.update((rd.value,wr.value))
            return rd.value,wr.value
        def close_pipe(handle):
            checked(close,handle); owned.remove(handle)
        try:
            hresult(profile_create,profile,profile,'NoemaForge version-only probe',None,0,R(sid))
            created=True; require(bool(sid),'APPCONTAINER_SID_MISSING')
            checked(convert_sid,sid,R(sidstr)); principal='*'+sidstr.value
            acl(root,'/grant',principal+':(RX)')
            acl(bin_dir,'/grant',principal+':(RX)')
            acl(exe,'/grant',principal+':(RX)')
            acl(allowed,'/grant',principal+':(OI)(CI)(M)')
            acl(allowed,'/setintegritylevel','(OI)(CI)L')
            job=checked(create_job,None,None)
            flags=D(); checked(get_flags,job,R(flags))
            require(not (flags.value & 1),'JOB_HANDLE_INHERITABLE')
            limits=Extended(); limits.BasicLimitInformation.LimitFlags=0x2000
            checked(set_job,job,9,R(limits),S(limits))
            observed=Extended(); checked(query_job,job,9,R(observed),S(observed),None)
            require(observed.BasicLimitInformation.LimitFlags==0x2000,'JOB_LIMIT_FLAGS_DRIFT')
            # Empty stdin and bounded combined output. No host files, sockets,
            # token handles or arbitrary inheritable handles passed to child.
            stdin_rd,stdin_wr=make_pipe(); out_rd,out_wr=make_pipe()
            close_pipe(stdin_wr)
            for handle in (stdin_rd,out_wr):
                checked(set_flags,handle,1,1)
            size=Z(); init_attr(None,3,0,R(size))
            require(0<size.value<=65536,'ATTRIBUTE_LIST_SIZE_INVALID')
            attrs=C.create_string_buffer(size.value)
            checked(init_attr,attrs,3,0,R(size)); initialized=True
            jobs=(H*1)(job)
            checked(update_attr,attrs,0,0x2000D,jobs,S(jobs),None,None)
            caps=SecurityCaps(sid,None,0,0)
            checked(update_attr,attrs,0,0x20009,R(caps),S(caps),None,None)
            inherited=(H*2)(stdin_rd,out_wr)
            checked(update_attr,attrs,0,0x20002,inherited,S(inherited),None,None)
            si=StartupEx(); si.StartupInfo.cb=S(si); si.lpAttributeList=C.cast(attrs,P)
            si.StartupInfo.dwFlags=0x100
            si.StartupInfo.hStdInput=stdin_rd
            si.StartupInfo.hStdOutput=out_wr; si.StartupInfo.hStdError=out_wr
            command=C.create_unicode_buffer(subprocess.list2cmdline([str(exe),'--version']))
            env=build_child_env(system,allowed,os.environ)
            block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
            checked(create,str(exe),command,None,None,True,0x00080000|0x4|0x08000000|0x400,
                    C.cast(block,P),str(allowed),R(si),R(pi))
            close_pipe(stdin_rd); close_pipe(out_wr)
            member=B(); checked(is_in_job,pi.hProcess,job,R(member))
            require(bool(member.value),'ROOT_NOT_IN_JOB_BEFORE_RESUME')
            checked(open_token,pi.hProcess,0x0008,R(tok))
            is_ac=token_buffer(tok,29)
            require(C.cast(is_ac,C.POINTER(D)).contents.value==1,'TOKEN_NOT_APPCONTAINER')
            observed_sid=token_buffer(tok,31)
            actual=C.cast(observed_sid,C.POINTER(P)).contents.value
            require(bool(actual) and bool(equal_sid(actual,sid)),'APPCONTAINER_SID_MISMATCH')
            capabilities=token_buffer(tok,30)
            require(C.cast(capabilities,C.POINTER(D)).contents.value==0,'UNEXPECTED_TOKEN_CAPABILITIES')
            checked(close,tok); tok=H()
            require(fingerprint(exe,expected_size)==expected_hash,'STAGED_EXE_SHA256_DRIFT_BEFORE_RESUME')
            require(resume(pi.hThread)==1,'ROOT_RESUME_FAILED')
            data=bytearray(); deadline=time.monotonic()+45; ended=False; eof=False
            while not (ended and eof):
                require(time.monotonic()<deadline,'VERSION_PROBE_TIMEOUT')
                status=wait(pi.hProcess,0)
                require(status in (0,258),'WAIT_FOR_ROOT_FAILED')
                if status==0 and not ended:
                    ended=True
                    checked(close,job); job=None
                if not eof:
                    available=D()
                    C.set_last_error(0)
                    if not peek(out_rd,None,0,None,R(available),None):
                        require(C.get_last_error() in (109,233),'OUTPUT_PIPE_PEEK_FAILED')
                        eof=True
                    elif available.value:
                        count=min(available.value,4096,MAX_OUTPUT+1-len(data))
                        require(count>0,'VERSION_OUTPUT_LIMIT')
                        buf=C.create_string_buffer(count); received=D()
                        checked(read_file,out_rd,buf,count,R(received),None)
                        require(0<received.value<=count,'OUTPUT_PIPE_READ_SIZE')
                        data.extend(buf.raw[:received.value]); require(len(data)<=MAX_OUTPUT,'VERSION_OUTPUT_LIMIT')
                        continue
                if not (ended and eof): time.sleep(0.02)
            ec=D(); checked(exit_code,pi.hProcess,R(ec))
            require(ec.value==0,'CLI_VERSION_EXIT_'+str(ec.value))
            version=parse_version(bytes(data),role)
            require(fingerprint(exe,expected_size)==expected_hash,'STAGED_EXE_CHANGED')
        finally:
            if job: close(job)
            if tok: close(tok)
            if pi.hProcess:
                if wait(pi.hProcess,0)==258:
                    terminate(pi.hProcess,1); wait(pi.hProcess,4000)
                close(pi.hProcess)
            if pi.hThread: close(pi.hThread)
            for handle in owned: close(handle)
            if initialized: delete_attr(attrs)
            if sidstr: local_free(C.cast(sidstr,H))
            if sid: free_sid(sid)
            if created:
                hr=profile_delete(profile)
                if hr!=0:
                    raise ProbeError('NEW_PROFILE_CLEANUP_FAILED_'+profile+'_HRESULT_'+format(hr & 0xffffffff,'08X'))
                cleaned=True
    require(cleaned,'NEW_PROFILE_CLEANUP_NOT_VERIFIED')
    return {'version':version,'exe_sha256':expected_hash,'exe_bytes':expected_size,
            'root_appcontainer_before_resume':True,'root_job_before_resume':True,
            'token_capabilities_count':0,'profile_deleted':True,'scratch_cleaned':True,
            'empty_stdin':True,'output_bytes':len(data),'output_sha256':hashlib.sha256(data).hexdigest()}


def main():
    if os.name!='nt':
        print('FAIL_CLOSED=NATIVE_WINDOWS_REQUIRED',file=sys.stderr); return 2
    if sys.argv[1:]!=['--probe']:
        print('FAIL_CLOSED=EXPLICIT_PROBE_FLAG_REQUIRED',file=sys.stderr); return 2
    results={}
    for role in PROVIDERS:
        try:
            results[role]={'status':'VERSION_ONLY_PASS',**probe(role)}
        except ProbeError as e:
            results[role]={'status':'BLOCKED','reason':str(e)}
        except (OSError,ValueError,TypeError,AttributeError,subprocess.TimeoutExpired) as e:
            results[role]={'status':'BLOCKED','reason':type(e).__name__.upper()}
        # Do not continue after an incomplete temporary-profile cleanup.
        if results[role].get('reason','').startswith('NEW_PROFILE_CLEANUP_FAILED'):
            break
    ok=len(results)==2 and all(r['status']=='VERSION_ONLY_PASS' for r in results.values())
    print(json.dumps({'status':'WINDOWS_PINNED_CLI_VERSION_PROBE_PASS' if ok else 'WINDOWS_PINNED_CLI_VERSION_PROBE_BLOCKED',
                      'roles':results,'model_dispatch_attempted':False,'provider_calls':0,
                      'network_isolation_tested':False,'real_credentials_tested':False,'sandbox_attested':False,
                      'ledger_modified':False,'release':'BLOCKED'},sort_keys=True))
    return 0 if ok else 2


if __name__=='__main__':
    raise SystemExit(main())
