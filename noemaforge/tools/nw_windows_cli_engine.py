"""Prepared Win32 native CLI process engine, deliberately disabled for live use.

Uses the already host-proven AppContainer/Job Object creation primitives.
This source does not install ACLs/firewall rules, create auth profiles, read
credentials, issue owner grants, or prove that a host authority exists.
Activation requires separate review and real OS evidence. No CLI entrypoint.
"""
import ctypes as C
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time
from nw_native_cli_accounting import sha, require
from nw_native_cli_launch import (CLI_NAMES, RoleProfile, build_environment, validate_profiles,
                                  build_isolated_environment, isolated_role_directories,
                                  windows_path, disjoint, LaunchPlan)
from nw_native_cli_round_driver import TransportResult, _plain
from nw_native_cli_streams import collect_streams
from nw_provider_usage_evidence import MAX_LOG_BYTES
from nw_windows_pinned_cli_version_probe import fingerprint

WINDOWS_ENGINE_LIVE_ENABLED = False
MAX_JOB_MEMORY = 2 * 1024**3
MAX_JOB_PROCESSES = 8


def wait_root_exit(wait_root, *, timeout_ms=5000):
    """The job accounting count alone is not a process-handle exit witness."""
    status = wait_root(timeout_ms)
    require(status == 0, 'LAB_ROOT_EXIT_WAIT_STATUS_' + str(status))


def unlink_stdin_after_exit(path, *, now=time.monotonic, sleep=time.sleep):
    """Retry only transient Windows sharing violations, never ignore failure."""
    deadline = now() + 2
    while True:
        try:
            path.unlink()
            return
        except OSError as exc:
            code = getattr(exc, 'winerror', None)
            if code not in (32, 33) or now() >= deadline:
                raise ValueError('LAB_STDIN_UNLINK_WIN32_' + str(code)) from exc
            sleep(0.05)


@dataclass(frozen=True)
class PreparedWindowsBinding:
    profiles: tuple
    staged_exe: str
    scratch_dir: str
    ledger_root: str
    acl_policy_sha256: str
    egress_policy_sha256: str
    auth_evidence_sha256: str
    toolproxy_epoch_sha256: str
    cli_flags_evidence_sha256: str


def validate_binding(binding, plan, lease, *, cwd, output_dir, owner_home):
    require(type(binding) is PreparedWindowsBinding and type(plan) is LaunchPlan, 'LAB_PREPARED_BINDING_REQUIRED')
    profiles = validate_profiles(binding.profiles, workspace=str(cwd), ledger=binding.ledger_root,
                                 output=str(output_dir), owner_home=str(owner_home))
    profile = next(p for p in profiles if p.role == plan.role)
    require(type(profile) is RoleProfile and profile.sid == lease.profile_sid, 'LAB_ENGINE_PROFILE_SCOPE')
    for key in ('acl_policy_sha256', 'egress_policy_sha256', 'auth_evidence_sha256',
                'toolproxy_epoch_sha256', 'cli_flags_evidence_sha256'):
        sha(getattr(binding, key))
    # These hashes identify the evidence that the trusted host must independently
    # verify, not authorization or proof of the contents of an ACL/firewall.
    exe = windows_path(binding.staged_exe); scratch = windows_path(binding.scratch_dir)
    require(exe.name.lower() == CLI_NAMES[plan.role], 'LAB_ENGINE_EXE_NAME')
    protected = [windows_path(str(x)) for x in (cwd, output_dir, binding.ledger_root, owner_home)]
    protected += [windows_path(p.config_dir) for p in profiles]
    require(all(disjoint(scratch, x) for x in protected if x != windows_path(str(owner_home))) and
            all(disjoint(exe.parent, x) for x in protected if x != windows_path(str(owner_home))) and
            disjoint(scratch, exe.parent), 'LAB_ENGINE_PATH_OVERLAP')
    home = windows_path(str(owner_home))
    for path in (scratch, exe.parent):
        require(path != home and path not in home.parents, 'LAB_ENGINE_OWNER_HOME_OVERLAP')
        for original in (home / '.claude', home / '.codex'):
            require(disjoint(path, original), 'LAB_ENGINE_OWNER_AUTH_OVERLAP')
    return profile


class WindowsContainedEngine:
    def execute(self, *, plan, lease, authority, cwd, stdout, stderr):
        require(WINDOWS_ENGINE_LIVE_ENABLED is True, 'LAB_WINDOWS_ENGINE_LIVE_DISABLED')
        from nw_continuous_supervisor import POLICY
        require(POLICY['provider_execution_enabled'] is True and POLICY['trusted_native_adapter_attested'] is True and
                POLICY['native_nf_model_calls_authorized'] == 0, 'PROVIDER_DISPATCH_POLICY_DISABLED')
        from nw_production_composition import require_live_authority
        require_live_authority(authority)
        require(os.name == 'nt', 'NATIVE_WINDOWS_REQUIRED')
        authority.check(lease, plan=plan, phase='before_prepare')
        binding = authority.windows_binding(lease, plan=plan, cwd=cwd, output_dir=stdout.parent)
        profile = validate_binding(binding, plan, lease, cwd=cwd, output_dir=stdout.parent, owner_home=Path.home())
        return _run_prepared(plan, lease, authority, binding, profile, cwd, stdout, stderr)


def _run_prepared(plan, lease, authority, binding, profile, cwd, stdout, stderr):
    # Private internal path, independently guarded even if called directly.
    require(WINDOWS_ENGINE_LIVE_ENABLED is True, 'LAB_WINDOWS_ENGINE_LIVE_DISABLED')
    from nw_continuous_supervisor import POLICY
    require(POLICY['provider_execution_enabled'] is True and POLICY['trusted_native_adapter_attested'] is True and
            POLICY['native_nf_model_calls_authorized'] == 0, 'PROVIDER_DISPATCH_POLICY_DISABLED')
    from nw_production_composition import require_live_authority
    require_live_authority(authority)
    return _run_contained(plan, lease, authority, binding, profile, cwd, stdout, stderr)


def _run_contained(plan, lease, authority, binding, profile, cwd, stdout, stderr, *, fixture_case=None):
    # Only the fixed, zero-capability synthetic qualification path can execute
    # while production remains disabled. No arbitrary command/prompt is accepted.
    if fixture_case is None:
        require(WINDOWS_ENGINE_LIVE_ENABLED is True, 'LAB_WINDOWS_ENGINE_LIVE_DISABLED')
        from nw_continuous_supervisor import POLICY
        require(POLICY['provider_execution_enabled'] is True and POLICY['trusted_native_adapter_attested'] is True and
                POLICY['native_nf_model_calls_authorized'] == 0, 'PROVIDER_DISPATCH_POLICY_DISABLED')
        from nw_production_composition import require_live_authority
        require_live_authority(authority)
    else:
        require(lease is None and authority is None, 'LAB_FIXTURE_AUTHORITY_FORBIDDEN')
        from nw_windows_engine_qualification import validate_fixture
        validate_fixture(fixture_case, plan, binding, profile, cwd, stdout, stderr)
    import msvcrt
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
    terminate = api('TerminateProcess', B, H, W.UINT)
    terminate_job = api('TerminateJobObject', B, H, W.UINT)
    class SecurityCaps(C.Structure):
        _fields_ = [('AppContainerSid',P),('Capabilities',P),('CapabilityCount',D),('Reserved',D)]

    def bind(dll, name, result, *args):
        fn=getattr(dll,name); fn.restype=result; fn.argtypes=args; return fn

    U=C.WinDLL('userenv',use_last_error=True)
    A=C.WinDLL('advapi32',use_last_error=True)
    derive_sid=bind(U,'DeriveAppContainerSidFromAppContainerName',C.c_long,W.LPCWSTR,C.POINTER(P))
    free_sid=bind(A,'FreeSid',P,P)
    convert_sid=bind(A,'ConvertStringSidToSidW',B,W.LPCWSTR,C.POINTER(P))
    equal_sid=bind(A,'EqualSid',B,P,P)
    open_token=bind(A,'OpenProcessToken',B,H,D,C.POINTER(H))
    token_info=bind(A,'GetTokenInformation',B,H,C.c_int,P,D,C.POINTER(D))
    local_free=api('LocalFree',H,H)
    sysdir=api('GetSystemDirectoryW',W.UINT,W.LPWSTR,W.UINT)
    exit_code=api('GetExitCodeProcess',B,H,C.POINTER(D))
    create_pipe=api('CreatePipe',B,C.POINTER(H),C.POINTER(H),P,D)
    set_flags=api('SetHandleInformation',B,H,D,D)
    peek=api('PeekNamedPipe',B,H,P,D,C.POINTER(D),C.POINTER(D),C.POINTER(D))
    read_file=api('ReadFile',B,H,P,D,C.POINTER(D),P)

    class SidAndAttributes(C.Structure):
        _fields_ = [('Sid',P),('Attributes',D)]

    class TokenGroupsOne(C.Structure):
        _fields_ = [('GroupCount',D),('Groups',SidAndAttributes * 1)]

    def token_buffer(token,kind):
        needed=D(); token_info(token,kind,None,0,R(needed))
        require(0 < needed.value <= 65536,'LAB_TOKEN_INFO_SIZE')
        buf=C.create_string_buffer(needed.value)
        checked(token_info,token,kind,buf,needed.value,R(needed))
        return buf

    system=C.create_unicode_buffer(32768); n=sysdir(system,len(system))
    require(0<n<len(system),'SYSTEM_DIRECTORY_UNAVAILABLE')
    system=Path(system.value); exe=Path(binding.staged_exe); scratch=Path(binding.scratch_dir)
    cwd=Path(cwd); stdout=Path(stdout); stderr=Path(stderr)
    _plain(exe); _plain(scratch,directory=True); _plain(cwd,directory=True)
    _plain(Path(binding.ledger_root),directory=True); _plain(stdout.parent,directory=True)
    for p in binding.profiles: _plain(Path(p.config_dir),directory=True)
    require(stdout.parent==stderr.parent and stdout!=stderr and not os.path.lexists(stdout) and not os.path.lexists(stderr),'LAB_ENGINE_OUTPUT_NOT_FRESH')
    require(fingerprint(exe,plan.exe_bytes)==plan.exe_sha256,'LAB_ENGINE_EXE_DRIFT')
    if fixture_case is None:
        for p in binding.profiles:
            for directory in isolated_role_directories(p):
                _plain(Path(directory),directory=True)
        env=build_isolated_environment(plan.role,profile,system_dir=str(system),scratch_dir=str(scratch))
    else:
        # Preserve the already-qualified inert fixture's exact environment.
        env=build_environment(plan.role,profile,system_dir=str(system),scratch_dir=str(scratch),host_paths=os.environ)
    env_block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
    sid=P(); expected_sid=P(); internet_sid=P(); tok=H(); pi=ProcessInfo()
    job=None; attrs=None; initialized=False; owned=set(); input_created=False
    stdin_path=stdout.parent/(plan.call_id+'.stdin.tmp')

    def make_pipe():
        rd=H(); wr=H(); checked(create_pipe,R(rd),R(wr),None,0)
        owned.update((rd.value,wr.value)); return rd.value,wr.value

    def close_pipe(handle):
        checked(close,handle); owned.remove(handle)

    def wait_root(ms):
        C.set_last_error(0)
        status=wait(pi.hProcess,ms)
        require(status!=0xffffffff,'LAB_ROOT_WAIT_WIN32_'+str(C.get_last_error()))
        return status

    def close_job():
        nonlocal job
        if job:
            # Keep the job handle until all associated processes are gone.
            # This is needed before a future attestor can remove egress policy.
            acc=JobAccounting()
            checked(query_job,job,1,R(acc),S(acc),None)
            if acc.ActiveProcesses:
                checked(terminate_job,job,1)
            # Termination is asynchronous. Wait on the root process handle
            # before disposing of the job or the inherited stdin file.
            if pi.hProcess:
                wait_root_exit(wait_root)
            deadline=time.monotonic()+5
            while True:
                checked(query_job,job,1,R(acc),S(acc),None)
                if acc.ActiveProcesses==0: break
                require(time.monotonic()<deadline,'LAB_JOB_DRAIN_TIMEOUT')
                time.sleep(0.02)
            checked(close,job); job=None

    def write_private(path,data):
        with path.open('xb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())

    try:
        require(derive_sid(profile.moniker,R(sid))==0 and bool(sid),'LAB_APPCONTAINER_PROFILE_NOT_DERIVED')
        checked(convert_sid,profile.sid,R(expected_sid))
        require(bool(equal_sid(sid,expected_sid)),'LAB_APPCONTAINER_PROFILE_SID_DRIFT')
        # internetClient is NOT a provider-only policy. The installed host
        # authority must independently enforce egress before allowing resume.
        if fixture_case is None:
            checked(convert_sid,'S-1-15-3-1',R(internet_sid))
            capability=SidAndAttributes(internet_sid,4)
            caps=SecurityCaps(sid,C.cast(R(capability),P),1,0)
        else:
            caps=SecurityCaps(sid,None,0,0)
        job=checked(create_job,None,None)
        flags=D(); checked(get_flags,job,R(flags)); require(not flags.value & 1,'JOB_HANDLE_INHERITABLE')
        limits=Extended(); limits.BasicLimitInformation.LimitFlags=0x2000|0x8|0x200
        limits.BasicLimitInformation.ActiveProcessLimit=MAX_JOB_PROCESSES; limits.JobMemoryLimit=MAX_JOB_MEMORY
        checked(set_job,job,9,R(limits),S(limits))
        observed=Extended(); checked(query_job,job,9,R(observed),S(observed),None)
        require(observed.BasicLimitInformation.LimitFlags==limits.BasicLimitInformation.LimitFlags and
                observed.BasicLimitInformation.ActiveProcessLimit==MAX_JOB_PROCESSES and
                observed.JobMemoryLimit==MAX_JOB_MEMORY,'LAB_JOB_LIMIT_DRIFT')
        out_rd,out_wr=make_pipe(); err_rd,err_wr=make_pipe()
        for handle in (out_wr,err_wr): checked(set_flags,handle,1,1)
        with stdin_path.open('xb') as f:
            input_created=True; f.write(plan.stdin); f.flush(); os.fsync(f.fileno())
        # A read-only file handle avoids blocked synchronous prompt writes and
        # gives the child no write handle into the private broker log directory.
        with stdin_path.open('rb') as f:
            stdin_handle=msvcrt.get_osfhandle(f.fileno()); checked(set_flags,stdin_handle,1,1)
            size=Z(); init_attr(None,3,0,R(size)); require(0<size.value<=65536,'ATTRIBUTE_LIST_SIZE_INVALID')
            attrs=C.create_string_buffer(size.value); checked(init_attr,attrs,3,0,R(size)); initialized=True
            jobs=(H*1)(job); checked(update_attr,attrs,0,0x2000D,jobs,S(jobs),None,None)
            checked(update_attr,attrs,0,0x20009,R(caps),S(caps),None,None)
            inherited=(H*3)(stdin_handle,out_wr,err_wr)
            checked(update_attr,attrs,0,0x20002,inherited,S(inherited),None,None)
            si=StartupEx(); si.StartupInfo.cb=S(si); si.lpAttributeList=C.cast(attrs,P)
            si.StartupInfo.dwFlags=0x100; si.StartupInfo.hStdInput=stdin_handle
            si.StartupInfo.hStdOutput=out_wr; si.StartupInfo.hStdError=err_wr
            command=C.create_unicode_buffer(subprocess.list2cmdline([str(exe),*plan.argv]))
            if fixture_case is None: authority.check(lease,plan=plan,phase='before_create')
            checked(create,str(exe),command,None,None,True,0x00080000|0x4|0x08000000|0x400,
                    C.cast(env_block,P),str(cwd),R(si),R(pi))
        close_pipe(out_wr); close_pipe(err_wr)
        member=B(); checked(is_in_job,pi.hProcess,job,R(member)); require(bool(member.value),'ROOT_NOT_IN_JOB_BEFORE_RESUME')
        checked(open_token,pi.hProcess,0x0008,R(tok))
        is_ac=token_buffer(tok,29); require(C.cast(is_ac,C.POINTER(D)).contents.value==1,'TOKEN_NOT_APPCONTAINER')
        sid_buf=token_buffer(tok,31); actual=C.cast(sid_buf,C.POINTER(P)).contents.value
        require(bool(actual) and bool(equal_sid(actual,sid)),'LAB_ENGINE_TOKEN_SID_DRIFT')
        capability_buf=token_buffer(tok,30)
        if fixture_case is None:
            require(S(capability_buf)>=S(TokenGroupsOne),'LAB_ENGINE_CAPABILITIES_MISSING')
            groups=C.cast(capability_buf,C.POINTER(TokenGroupsOne)).contents
            require(groups.GroupCount==1 and bool(equal_sid(groups.Groups[0].Sid,internet_sid)) and
                    bool(groups.Groups[0].Attributes & 4),'LAB_ENGINE_CAPABILITIES_DRIFT')
        else:
            require(C.cast(capability_buf,C.POINTER(D)).contents.value==0,'LAB_FIXTURE_UNEXPECTED_CAPABILITIES')
        checked(close,tok); tok=H()
        require(fingerprint(exe,plan.exe_bytes)==plan.exe_sha256,'LAB_ENGINE_EXE_DRIFT_BEFORE_RESUME')
        # The authority must inspect this actual suspended process and current
        # OS policy; a self-reported JSON receipt is insufficient.
        if fixture_case is None:
            authority.verify_suspended_process(lease,plan=plan,pid=int(pi.dwProcessId),process_handle=pi.hProcess,
                                               job_handle=job,binding=binding)
            authority.check(lease,plan=plan,phase='before_resume')
        require(resume(pi.hThread)==1,'ROOT_RESUME_FAILED')

        def poll_exit():
            status=wait(pi.hProcess,0); require(status in (0,258),'WAIT_FOR_ROOT_FAILED')
            if status==258: return None
            ec=D(); checked(exit_code,pi.hProcess,R(ec)); return int(ec.value)

        def read_chunk(name,count):
            rd=out_rd if name=='stdout' else err_rd; available=D(); C.set_last_error(0)
            if not peek(rd,None,0,None,R(available),None):
                require(C.get_last_error() in (109,233),'LAB_OUTPUT_PIPE_PEEK_FAILED'); return b''
            if not available.value: return None
            n=min(count,available.value); buf=C.create_string_buffer(n); received=D()
            checked(read_file,rd,buf,n,R(received),None)
            require(0<received.value<=n,'LAB_OUTPUT_PIPE_READ_SIZE'); return buf.raw[:received.value]

        stream_limit=MAX_LOG_BYTES if fixture_case is None else 131072
        ec,out,err=collect_streams(read_chunk=read_chunk,poll_exit=poll_exit,close_job=close_job,
                                   timeout_sec=plan.timeout_sec,per_stream_limit=stream_limit)
        require(fingerprint(exe,plan.exe_bytes)==plan.exe_sha256,'LAB_ENGINE_EXE_DRIFT_AFTER_EXIT')
        write_private(stdout,out); write_private(stderr,err)
        return TransportResult(plan.role,plan.call_id,plan.exe_sha256,hashlib.sha256(out).hexdigest(),ec,False)
    finally:
        primary=sys.exc_info()[1]
        cleanup_errors=[]

        def cleanup_close(handle, label):
            C.set_last_error(0)
            if not close(handle):
                cleanup_errors.append(label+'_WIN32_'+str(C.get_last_error()))

        if job:
            try:
                close_job()
            except (OSError, ValueError) as exc:
                cleanup_errors.append('JOB_DRAIN_'+str(exc) if isinstance(exc,ValueError) else 'JOB_DRAIN_OSERROR_'+str(getattr(exc,'winerror',None)))
                if job:
                    cleanup_close(job,'JOB_FALLBACK_CLOSE')
                    job=None  # kill-on-close fallback never proves successful drain
        if tok: cleanup_close(tok,'TOKEN_CLOSE')
        root_exited=not bool(pi.hProcess)
        if pi.hProcess:
            # Do not issue a second TerminateProcess against an asynchronously
            # exiting root after the job termination. Wait for its signal.
            try:
                wait_root_exit(wait_root)
                root_exited=True
            except ValueError as exc:
                cleanup_errors.append(str(exc))
                # Emergency fallback only after a failed bounded wait. A root
                # not assigned to the job must not be left suspended/alive.
                C.set_last_error(0)
                if not terminate(pi.hProcess,1):
                    cleanup_errors.append('ROOT_FALLBACK_TERMINATE_WIN32_'+str(C.get_last_error()))
                try:
                    wait_root_exit(wait_root)
                    root_exited=True
                except ValueError as final_exc:
                    cleanup_errors.append('ROOT_FALLBACK_'+str(final_exc))
            cleanup_close(pi.hProcess,'ROOT_CLOSE')
        if pi.hThread: cleanup_close(pi.hThread,'THREAD_CLOSE')
        for handle in owned: cleanup_close(handle,'PIPE_CLOSE')
        if initialized: delete_attr(attrs)
        if sid: free_sid(sid)
        if expected_sid: local_free(expected_sid)
        if internet_sid: local_free(internet_sid)
        if input_created:
            if root_exited:
                try: unlink_stdin_after_exit(stdin_path)
                except ValueError as exc: cleanup_errors.append(str(exc))
            else:
                cleanup_errors.append('LAB_STDIN_ROOT_EXIT_UNVERIFIED')
        if cleanup_errors:
            primary_code=(str(primary) if isinstance(primary,ValueError) else type(primary).__name__) if primary else 'NONE'
            raise ValueError('LAB_ENGINE_CLEANUP_FAILED:PRIMARY='+primary_code+';'+ ';'.join(cleanup_errors)) from primary
