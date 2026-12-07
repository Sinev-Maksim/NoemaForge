#!/usr/bin/env python3
"""H3/H4 read-only Windows readiness: fixed CLI help in fresh role homes.
No login, prompt, auth-file inspection, firewall modification or model dispatch.
Help availability is not proof of actual authentication or network isolation.
"""
import base64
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


def build_child_env(system, allowed, role):
    """Fresh synthetic paths, never the owner's USERPROFILE or APPDATA."""
    require(role in ('claude','codex'), 'ROLE_INVALID')
    home=allowed/'home'
    config=allowed/'config'
    env={'SystemRoot':str(system.parent),'WINDIR':str(system.parent),
         'SystemDrive':ntpath.splitdrive(str(system))[0], 'PATH':str(system),
         'TEMP':str(allowed/'temp'),'TMP':str(allowed/'temp'),
         'HOME':str(home),'USERPROFILE':str(home),
         'LOCALAPPDATA':str(home/'AppData'/'Local'),
         'APPDATA':str(home/'AppData'/'Roaming')}
    env['CLAUDE_CONFIG_DIR' if role=='claude' else 'CODEX_HOME']=str(config)
    return env


MAX_EXE = 512 * 1024 * 1024
MAX_OUTPUT = 262144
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


HELP_COMMANDS={
    'claude': {'main':('--help',),'auth':('auth','--help')},
    'codex': {'main':('--help',),'exec':('exec','--help'),'login':('login','--help')},
}
# The targeted follow-up never repeats the five completed help cases.
TURN_CAP_COMMANDS={
    'turn-cap-help':('-p','--max-turns','1','--help'),
    'unknown-control':('-p','--noemaforge-nw-invalid-option-6e9c2a','--help'),
}
EXPECTED={
    ('claude','main'):('--model','--input-format','--output-format','--max-turns','--max-budget-usd',
                      '--permission-mode','--tools','--allowedTools','--strict-mcp-config','--mcp-config',
                      '--setting-sources','--no-session-persistence'),
    ('claude','auth'):('login','status'),
    ('codex','main'):('--ask-for-approval','--config','login','exec'),
    ('codex','exec'):('--json','--sandbox','--model'),
    ('codex','login'):('--device-auth',),
}


def classify_help(raw,role,kind):
    require(type(raw) is bytes and 0<len(raw)<=MAX_OUTPUT,'HELP_OUTPUT_SIZE')
    text=raw.decode('utf-8',errors='strict')
    text=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',text)
    observed={flag:bool(re.search(r'(?<![A-Za-z0-9_-])'+re.escape(flag)+r'(?![A-Za-z0-9_-])',text))
              for flag in EXPECTED[(role,kind)]}
    require('usage' in text.lower() or 'options' in text.lower(),'HELP_OUTPUT_NOT_RECOGNIZED')
    return {'observed':observed,'not_observed':[f for f,v in observed.items() if not v],
            'output_bytes':len(raw),'output_sha256':hashlib.sha256(raw).hexdigest()}


def classify_turn_cap_case(raw, kind, exit_code):
    require(kind in TURN_CAP_COMMANDS and type(exit_code) is int, 'TURN_CAP_CASE_SCHEMA')
    require(type(raw) is bytes and 0 < len(raw) <= MAX_OUTPUT, 'TURN_CAP_OUTPUT_SIZE')
    text=raw.decode('utf-8',errors='strict')
    text=re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]','',text)
    help_seen='usage' in text.lower() or 'options' in text.lower()
    unknown=bool(re.search(r'unknown (?:option|argument)|unrecognized (?:option|argument)|unexpected argument',text,re.I))
    return {'case':kind,'exit_code':exit_code,'help_seen':help_seen,
            'target_flag_rejected':exit_code!=0 and unknown and '--max-turns' in text,
            'unknown_control_rejected':exit_code!=0 and unknown and '--noemaforge-nw-invalid-option-6e9c2a' in text,
            'output_bytes':len(raw),'output_sha256':hashlib.sha256(raw).hexdigest()}


def turn_cap_verdict(results):
    a=results.get('turn-cap-help',{});b=results.get('unknown-control',{})
    if a.get('target_flag_rejected') is True:
        return 'CLAUDE_TURN_CAP_FLAG_REJECTED'
    if a.get('exit_code')==0 and a.get('help_seen') is True and b.get('unknown_control_rejected') is True:
        return 'CLAUDE_TURN_CAP_FLAG_PARSE_OBSERVED'
    return 'CLAUDE_TURN_CAP_HELP_INCONCLUSIVE'


def host_firewall_summary():
    """Query metadata only. Not WFP enforcement, no address or rule export."""
    from ctypes import wintypes as W
    sysdir=C.WinDLL('kernel32',use_last_error=True).GetSystemDirectoryW
    sysdir.argtypes=[W.LPWSTR,W.UINT]; sysdir.restype=W.UINT
    buf=C.create_unicode_buffer(32768); n=sysdir(buf,len(buf))
    require(0<n<len(buf),'SYSTEM_DIRECTORY_UNAVAILABLE')
    system=Path(buf.value)
    ps=system/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    require_plain(ps)
    script=r"""
$ErrorActionPreference='Stop'
$profiles=@(Get-NetFirewallProfile -PolicyStore ActiveStore | ForEach-Object {
    @{name=$_.Name;enabled=[string]$_.Enabled;defaultOutbound=[string]$_.DefaultOutboundAction}
})
$services=@(Get-Service -Name BFE,MpsSvc | ForEach-Object {@{name=$_.Name;status=[string]$_.Status}})
@{profiles=$profiles;services=$services;packageParameter=(Get-Command New-NetFirewallRule).Parameters.ContainsKey('Package')} | ConvertTo-Json -Compress -Depth 4
"""
    encoded=base64.b64encode(script.encode('utf-16-le')).decode('ascii')
    env={k:os.environ[k] for k in ('SystemRoot','WINDIR','SystemDrive','TEMP','TMP','LOCALAPPDATA','APPDATA','USERPROFILE') if k in os.environ}
    env['PATH']=str(system)
    env['PSModulePath']=str(system/'WindowsPowerShell'/'v1.0'/'Modules')
    try:
        cp=subprocess.run([str(ps),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded],
                          env=env,cwd=str(system),capture_output=True,timeout=25,shell=False,check=False)
        require(cp.returncode==0 and 0<len(cp.stdout)<=65536,'FIREWALL_QUERY_UNAVAILABLE')
        x=json.loads(cp.stdout.decode('utf-8-sig'))
        require(type(x) is dict and set(x)=={'profiles','services','packageParameter'} and
                type(x['profiles']) is list and type(x['services']) is list and type(x['packageParameter']) is bool,
                'FIREWALL_QUERY_SCHEMA')
        require(len(x['profiles'])==3 and {p['name'] for p in x['profiles']}=={'Domain','Private','Public'},'FIREWALL_PROFILE_SCHEMA')
        require(len(x['services'])==2 and {p['name'] for p in x['services']}=={'BFE','MpsSvc'},'FIREWALL_SERVICE_SCHEMA')
        require(all(set(p)=={'name','enabled','defaultOutbound'} and p['enabled'] in ('True','False','NotConfigured') and
                    p['defaultOutbound'] in ('Allow','Block','NotConfigured') for p in x['profiles']),'FIREWALL_PROFILE_VALUE')
        require(all(set(p)=={'name','status'} and p['status'] in ('Running','Stopped','Paused','StartPending','StopPending','ContinuePending','PausePending') for p in x['services']),'FIREWALL_SERVICE_VALUE')
        return {'status':'READ_ONLY_METADATA_OBSERVED',**x,'effective_egress_attested':False}
    except (OSError,ValueError,TypeError,KeyError,ProbeError,subprocess.TimeoutExpired):
        return {'status':'FIREWALL_METADATA_UNAVAILABLE','effective_egress_attested':False}


def probe(role,kind):
    if role=='claude' and kind in TURN_CAP_COMMANDS:
        argv=TURN_CAP_COMMANDS[kind]
    else:
        require(role in HELP_COMMANDS and kind in HELP_COMMANDS[role], 'FIXED_HELP_COMMAND_REQUIRED')
        argv=HELP_COMMANDS[role][kind]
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

    class JobAccounting(C.Structure):
        _fields_ = [('TotalUserTime', C.c_int64), ('TotalKernelTime', C.c_int64),
                    ('ThisPeriodTotalUserTime', C.c_int64), ('ThisPeriodTotalKernelTime', C.c_int64),
                    ('TotalPageFaultCount', D), ('TotalProcesses', D),
                    ('ActiveProcesses', D), ('TotalTerminatedProcesses', D)]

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
    terminate_job = api('TerminateJobObject', B, H, W.UINT)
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
        for d in ('home/AppData/Local','home/AppData/Roaming','config','temp'):
            (allowed/d).mkdir(parents=True,exist_ok=True)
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
        def drain_job():
            nonlocal job
            if not job: return
            acc=JobAccounting()
            checked(query_job,job,1,R(acc),S(acc),None)
            if acc.ActiveProcesses: checked(terminate_job,job,1)
            if pi.hProcess: require(wait(pi.hProcess,5000)==0,'HELP_ROOT_EXIT_UNVERIFIED')
            deadline=time.monotonic()+5
            while True:
                checked(query_job,job,1,R(acc),S(acc),None)
                if acc.ActiveProcesses==0: break
                require(time.monotonic()<deadline,'HELP_JOB_DRAIN_TIMEOUT')
                time.sleep(0.02)
            checked(close,job);job=None
        def make_pipe():
            rd=H(); wr=H(); checked(create_pipe,R(rd),R(wr),None,0)
            owned.update((rd.value,wr.value))
            return rd.value,wr.value
        def close_pipe(handle):
            checked(close,handle); owned.remove(handle)
        try:
            hresult(profile_create,profile,profile,'NoemaForge native help-only probe',None,0,R(sid))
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
            command=C.create_unicode_buffer(subprocess.list2cmdline([str(exe),*argv]))
            env=build_child_env(system,allowed,role)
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
                require(time.monotonic()<deadline,'HELP_PROBE_TIMEOUT')
                status=wait(pi.hProcess,0)
                require(status in (0,258),'WAIT_FOR_ROOT_FAILED')
                if status==0 and not ended:
                    ended=True
                    drain_job()
                if not eof:
                    available=D()
                    C.set_last_error(0)
                    if not peek(out_rd,None,0,None,R(available),None):
                        require(C.get_last_error() in (109,233),'OUTPUT_PIPE_PEEK_FAILED')
                        eof=True
                    elif available.value:
                        count=min(available.value,4096,MAX_OUTPUT+1-len(data))
                        require(count>0,'HELP_OUTPUT_LIMIT')
                        buf=C.create_string_buffer(count); received=D()
                        checked(read_file,out_rd,buf,count,R(received),None)
                        require(0<received.value<=count,'OUTPUT_PIPE_READ_SIZE')
                        data.extend(buf.raw[:received.value]); require(len(data)<=MAX_OUTPUT,'HELP_OUTPUT_LIMIT')
                        continue
                if not (ended and eof): time.sleep(0.02)
            ec=D(); checked(exit_code,pi.hProcess,R(ec))
            if kind in TURN_CAP_COMMANDS:
                help_report=classify_turn_cap_case(bytes(data),kind,int(ec.value))
            else:
                require(ec.value==0,'CLI_HELP_EXIT_'+str(ec.value))
                help_report=classify_help(bytes(data),role,kind)
            require(fingerprint(exe,expected_size)==expected_hash,'STAGED_EXE_CHANGED')
        finally:
            cleanup_failed=False
            cleanup_reason=None
            if job:
                try: drain_job()
                except ProbeError as exc:
                    cleanup_reason=str(exc); cleanup_failed=True
                    if job: close(job)
            if tok and not close(tok): cleanup_failed=True
            if pi.hProcess:
                if wait(pi.hProcess,5000)!=0: cleanup_failed=True
                if not close(pi.hProcess): cleanup_failed=True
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
            require(not cleanup_failed,'HELP_PROCESS_CLEANUP_UNVERIFIED'+(':'+cleanup_reason if cleanup_reason else ''))
    require(cleaned,'NEW_PROFILE_CLEANUP_NOT_VERIFIED')
    return {'status':'HELP_OBSERVED','exe_sha256':expected_hash,'exe_bytes':expected_size,
            'root_appcontainer_before_resume':True,'root_job_before_resume':True,
            'token_capabilities_count':0,'profile_deleted':True,'scratch_cleaned':True,
            'empty_stdin':True,'synthetic_home_supplied':True,'job_drain_observed':True,**help_report}


def main():
    if os.name!='nt':
        print('FAIL_CLOSED=NATIVE_WINDOWS_REQUIRED',file=sys.stderr); return 2
    if sys.argv[1:]==['--check-turn-cap']:
        results={}
        try:
            for kind in TURN_CAP_COMMANDS:
                results[kind]=probe('claude',kind)
            status=turn_cap_verdict(results)
        except (ProbeError,OSError,ValueError,TypeError,AttributeError) as e:
            status='CLAUDE_TURN_CAP_PROBE_BLOCKED'
            results['error']=str(e) if isinstance(e,ProbeError) else type(e).__name__
        print(json.dumps({'status':status,'cases':results,'model_dispatch_attempted':False,
                          'turn_limit_enforcement_attested':False,'native_login_attempted':False,
                          'provider_calls':0,'ledger_modified':False,'sandbox_attested':False,
                          'release':'BLOCKED'},sort_keys=True))
        return 0 if status=='CLAUDE_TURN_CAP_FLAG_PARSE_OBSERVED' else 2
    if sys.argv[1:]!=['--preflight']:
        print('FAIL_CLOSED=EXPLICIT_PREFLIGHT_FLAG_REQUIRED',file=sys.stderr); return 2
    results={}; stop=False
    try: firewall=host_firewall_summary()
    except (OSError,ProbeError,ValueError): firewall={'status':'FIREWALL_METADATA_UNAVAILABLE','effective_egress_attested':False}
    for role,commands in HELP_COMMANDS.items():
        results[role]={}
        for kind in commands:
            try:
                results[role][kind]=probe(role,kind)
            except ProbeError as e:
                results[role][kind]={'status':'BLOCKED','reason':str(e)}
                stop=True; break
            except (OSError,ValueError,TypeError,AttributeError,subprocess.TimeoutExpired) as e:
                results[role][kind]={'status':'BLOCKED','reason':type(e).__name__.upper()}
                stop=True; break
        if stop: break
    ok=not stop and sum(len(r) for r in results.values())==5
    print(json.dumps({'status':'WINDOWS_NATIVE_AUTH_HELP_OBSERVED' if ok else 'WINDOWS_NATIVE_AUTH_HELP_BLOCKED',
                      'roles':results,'firewall':firewall,'native_login_attempted':False,
                      'provider_calls':0,'real_credentials_tested':False,'network_isolation_tested':False,
                      'toolproxy_epoch_lease_attested':False,'ledger_modified':False,
                      'sandbox_attested':False,'release':'BLOCKED'},sort_keys=True))
    return 0 if ok else 2


if __name__=='__main__':
    raise SystemExit(main())
