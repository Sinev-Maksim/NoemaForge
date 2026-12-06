#!/usr/bin/env python3
"""Bounded native Windows process-tree probe; no models, ledger or repo writes.
Only starts two inert Python test processes in a private unnamed Job Object.
Not a filesystem/network/credential sandbox or production provider permit.
"""
import ctypes as C
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

class ProbeError(Exception):
    pass


def require(ok, code):
    if not ok:
        raise ProbeError(code)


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
    job = None; attrs = None; initialized = False; pi = ProcessInfo(); grand = None

    def member(handle):
        flag = B()
        checked(is_in_job, handle, job, R(flag))
        return bool(flag.value)

    # The only child payload is inert and bounded even on failure. No CLI,
    # network requests, repo paths, external code or credentials are passed.
    child_code = ('import os,sys,time,subprocess,pathlib; '
                  'p=subprocess.Popen([sys.executable,"-I","-S","-B","-c","import time; time.sleep(30)"],close_fds=True); '
                  'm=pathlib.Path(sys.argv[1]); t=m.with_suffix(".tmp"); '
                  't.write_text(str(p.pid),encoding="ascii"); os.replace(t,m); time.sleep(30)')
    try:
        with tempfile.TemporaryDirectory(prefix='nw-job-probe-') as td:
            marker = Path(td)/'ready.txt'
            job = checked(create_job, None, None)
            flags = D(); checked(get_flags, job, R(flags))
            require(not (flags.value & 1), 'JOB_HANDLE_INHERITABLE')
            limit = Extended(); limit.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
            checked(set_job, job, 9, R(limit), S(limit))
            observed = Extended(); checked(query_job, job, 9, R(observed), S(observed), None)
            require(observed.BasicLimitInformation.LimitFlags == 0x2000, 'JOB_LIMIT_FLAGS_DRIFT')
            size = Z(); init_attr(None, 1, 0, R(size))
            require(0 < size.value <= 65536, 'ATTRIBUTE_LIST_SIZE_INVALID')
            attrs = C.create_string_buffer(size.value)
            checked(init_attr, attrs, 1, 0, R(size)); initialized = True
            jobs = (H * 1)(job)
            # PROC_THREAD_ATTRIBUTE_JOB_LIST: creation-time assignment; no
            # post-create AssignProcessToJobObject race and no fallback.
            checked(update_attr, attrs, 0, 0x2000D, jobs, S(jobs), None, None)
            si = StartupEx(); si.StartupInfo.cb = S(si); si.lpAttributeList = C.cast(attrs,P)
            exe = str(Path(sys.executable).resolve(strict=True))
            cmd = C.create_unicode_buffer(subprocess.list2cmdline([exe,'-I','-S','-B','-c',child_code,str(marker)]))
            # Extended startup info + suspended + no window; handles not inherited.
            checked(create, exe, cmd, None, None, False, 0x00080000|0x4|0x08000000,
                    None, td, R(si), R(pi))
            require(member(pi.hProcess), 'ROOT_NOT_IN_JOB_BEFORE_RESUME')
            require(resume(pi.hThread) == 1, 'ROOT_RESUME_FAILED')
            deadline = time.monotonic() + 8
            while not marker.is_file() and time.monotonic() < deadline:
                require(wait(pi.hProcess, 0) == 258, 'ROOT_EXITED_BEFORE_READY')
                time.sleep(0.05)
            require(marker.is_file(), 'CHILD_READY_TIMEOUT')
            text = marker.read_text(encoding='ascii').strip()
            require(text.isdigit() and 0 < int(text) < 2**32 and int(text) != pi.dwProcessId, 'CHILD_PID_INVALID')
            grand = checked(open_process, 0x100000|0x1000, False, int(text))
            require(member(grand), 'DESCENDANT_NOT_IN_JOB')
            require(wait(pi.hProcess, 0) == 258 and wait(grand, 0) == 258, 'TEST_PROCESS_NOT_ALIVE_BEFORE_CLOSE')
            checked(close, job); job = None
            require(wait(pi.hProcess, 4000) == 0 and wait(grand, 4000) == 0, 'KILL_ON_CLOSE_NOT_VERIFIED')
            return {'status':'WINDOWS_JOB_PROCESS_TREE_PROBE_PASS',
                    'creation_time_job_assignment':True,'root_membership_before_resume':True,
                    'descendant_membership':True,'noninheritable_job_handle':True,
                    'root_and_descendant_terminated_on_close':True,
                    'provider_calls':0,'ledger_modified':False,'sandbox_attested':False,
                    'toolproxy_epoch_lease_attested':False,'release':'BLOCKED'}
    finally:
        if job:
            close(job)
        if pi.hProcess:
            if wait(pi.hProcess,0) == 258:
                # Only the process created by this probe, via its own handle.
                terminate(pi.hProcess,1); wait(pi.hProcess,4000)
            close(pi.hProcess)
        if grand:
            close(grand)
        if pi.hThread:
            close(pi.hThread)
        if initialized:
            delete_attr(attrs)


def main():
    if os.name != 'nt':
        print('FAIL_CLOSED=NATIVE_WINDOWS_REQUIRED', file=sys.stderr); return 2
    try:
        print(json.dumps(probe(), sort_keys=True)); return 0
    except ProbeError as e:
        print('FAIL_CLOSED='+str(e), file=sys.stderr); return 2
    except (OSError,ValueError,TypeError,AttributeError) as e:
        print('FAIL_CLOSED=JOB_PROBE_'+type(e).__name__.upper(), file=sys.stderr); return 2


if __name__ == '__main__':
    raise SystemExit(main())
