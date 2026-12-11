"""Independent, read-only Windows root/Job observations for a trusted broker.

Retains noninheritable duplicates in the broker, never in the worker. No
process creation, resumption, termination, authorization or network checks.
A pre-resume observation is NOT independent proof of thread suspension,
provider-only egress, image bytes, or handle nondelegation. The engine must
keep its explicit termination/drain logic when a witness holds a Job handle.
"""
from dataclasses import dataclass
import ctypes as C
import ntpath
import re
import sys

_D = C.c_uint32
_B = C.c_int32
_H = C.c_void_p
_P = C.c_void_p
_Z = C.c_size_t
JOB_FLAGS = 0x2000 | 0x8 | 0x200  # kill on close, active process limit, job memory
INTERNET = (('S-1-15-3-1', 4),)


def require(ok, code):
    if not ok:
        raise ValueError(code)


class _FileTime(C.Structure):
    _fields_ = [('low', _D), ('high', _D)]


class _Basic(C.Structure):
    _fields_ = [('process_time', C.c_int64), ('job_time', C.c_int64),
                ('flags', _D), ('min_ws', _Z), ('max_ws', _Z),
                ('active_limit', _D), ('affinity', _Z),
                ('priority', _D), ('scheduling', _D)]


class _Extended(C.Structure):
    _fields_ = [('basic', _Basic), ('io', C.c_uint64 * 6),
                ('process_memory', _Z), ('job_memory', _Z),
                ('peak_process', _Z), ('peak_job', _Z)]


class _Accounting(C.Structure):
    _fields_ = [('user', C.c_int64), ('kernel', C.c_int64),
                ('period_user', C.c_int64), ('period_kernel', C.c_int64),
                ('faults', _D), ('total', _D), ('active', _D), ('limit_terminated', _D)]


class _ProcessList(C.Structure):
    _fields_ = [('assigned', _D), ('listed', _D), ('pids', _Z * 8)]


class _SidAttr(C.Structure):
    _fields_ = [('sid', _P), ('attrs', _D)]


def _sid(text, prefix, count):
    require(type(text) is str and re.fullmatch(re.escape(prefix) +
            r'(?:-[0-9]{1,10}){' + str(count) + '}', text), 'JOB_WITNESS_SID')
    parts = text[len(prefix)+1:].split('-')
    require(all(str(int(x)) == x and int(x) <= 0xffffffff for x in parts),
            'JOB_WITNESS_SID')
    return text


def _image(path):
    require(type(path) is str and 4 <= len(path) <= 1024 and
            re.fullmatch(r'[A-Za-z]:\\[^\\]+(?:\\[^\\]+)*', path),
            'JOB_WITNESS_IMAGE_PATH')
    for p in path[3:].split('\\'):
        require(p not in ('.', '..') and not p.endswith((' ', '.')) and
                not any(ord(ch) < 32 or ch in '<>:"/|?*' for ch in p),
                'JOB_WITNESS_IMAGE_PATH')
    return ntpath.normcase(path)


@dataclass(frozen=True)
class ExpectedRoot:
    pid: int
    owner_sid: str
    package_sid: str
    image: str
    capabilities: tuple
    process_limit: int = 8
    job_memory: int = 2 * 1024**3

    def __post_init__(self):
        require(type(self.pid) is int and 0 < self.pid <= 0xffffffff,
                'JOB_WITNESS_PID')
        _sid(self.owner_sid, 'S-1-5-21', 4)
        _sid(self.package_sid, 'S-1-15-2', 7)
        _image(self.image)
        require(type(self.capabilities) is tuple and self.capabilities in ((), INTERNET),
                'JOB_WITNESS_CAPABILITY_POLICY')
        require(type(self.process_limit) is int and 1 <= self.process_limit <= 8 and
                type(self.job_memory) is int and 0 < self.job_memory <= 2 * 1024**3,
                'JOB_WITNESS_LIMIT_POLICY')


@dataclass(frozen=True)
class RootObservation:
    pid: int
    creation_ticks: int
    owner_sid: str
    package_sid: str
    image: str
    capabilities: tuple
    low_integrity: bool
    appcontainer: bool
    elevated: bool
    in_job: bool
    alive: bool


@dataclass(frozen=True)
class JobObservation:
    flags: int
    process_limit: int
    job_memory: int
    total: int
    active: int
    limit_terminated: int  # Win32: terminated because of a limit violation
    pids: tuple


@dataclass(frozen=True)
class DrainObservation:
    """Derived drained count, not Win32 TotalTerminatedProcesses."""
    pid: int
    creation_ticks: int
    exit_code: int
    total: int
    terminated: int
    status: str = 'ROOT_AND_JOB_DRAIN_OBSERVED_NO_DISPATCH'


def _limits(expected, job):
    require(type(job) is JobObservation and
            (job.flags, job.process_limit, job.job_memory) ==
            (JOB_FLAGS, expected.process_limit, expected.job_memory),
            'JOB_WITNESS_LIMIT_DRIFT')
    require(all(type(x) is int and 0 <= x <= 0xffffffff for x in
                (job.total, job.active, job.limit_terminated)) and
            job.active <= job.total and job.limit_terminated <= job.total and
            job.active <= expected.process_limit and type(job.pids) is tuple and
            len(job.pids) == job.active and len(set(job.pids)) == job.active and
            all(type(p) is int and 0 < p <= 0xffffffff for p in job.pids),
            'JOB_WITNESS_ACCOUNTING_DRIFT')


def _validate_root(expected, root, job):
    require(type(root) is RootObservation and root.pid == expected.pid and
            type(root.creation_ticks) is int and root.creation_ticks > 0 and
            root.owner_sid == expected.owner_sid and root.package_sid == expected.package_sid and
            _image(root.image) == _image(expected.image) and
            root.capabilities == expected.capabilities and root.low_integrity is True and
            root.appcontainer is True and root.elevated is False and
            root.in_job is True and root.alive is True, 'JOB_WITNESS_ROOT_DRIFT')
    _limits(expected, job)
    require((job.total, job.active, job.limit_terminated, job.pids) ==
            (1, 1, 0, (expected.pid,)), 'JOB_WITNESS_NOT_FRESH_SINGLE_ROOT')


class _Native:
    def __init__(self):
        require(sys.platform == 'win32' and C.sizeof(_P) == 8,
                'JOB_WITNESS_WINDOWS64_REQUIRED')
        require(C.sizeof(_Extended) == 144 and C.sizeof(_Accounting) == 48 and
                C.sizeof(_SidAttr) == 16 and _ProcessList.pids.offset == 8,
                'JOB_WITNESS_ABI')
        k = C.WinDLL('kernel32', use_last_error=True)
        a = C.WinDLL('advapi32', use_last_error=True)
        def bind(dll, name, result, *args):
            fn = getattr(dll, name); fn.restype = result; fn.argtypes = args
            setattr(self, name, fn)
        for name, result, args in (
            ('GetCurrentProcess', _H, ()),
            ('DuplicateHandle', _B, (_H, _H, _H, C.POINTER(_H), _D, _B, _D)),
            ('CloseHandle', _B, (_H,)),
            ('GetHandleInformation', _B, (_H, C.POINTER(_D))),
            ('GetProcessId', _D, (_H,)),
            ('GetProcessTimes', _B, (_H, *([C.POINTER(_FileTime)] * 4))),
            ('WaitForSingleObject', _D, (_H, _D)),
            ('GetExitCodeProcess', _B, (_H, C.POINTER(_D))),
            ('IsProcessInJob', _B, (_H, _H, C.POINTER(_B))),
            ('QueryInformationJobObject', _B, (_H, C.c_int, _P, _D, C.POINTER(_D))),
            ('QueryFullProcessImageNameW', _B, (_H, _D, C.c_wchar_p, C.POINTER(_D))),
        ): bind(k, name, result, *args)
        bind(a, 'OpenProcessToken', _B, _H, _D, C.POINTER(_H))
        bind(a, 'GetTokenInformation', _B, _H, C.c_int, _P, _D, C.POINTER(_D))

    @staticmethod
    def check(fn, *args):
        C.set_last_error(0)
        result = fn(*args)
        require(bool(result), 'JOB_WITNESS_' + fn.__name__ + '_' + str(C.get_last_error()))
        return result

    def noninheritable(self, handle):
        flags = _D(); self.check(self.GetHandleInformation, handle, C.byref(flags))
        require(not flags.value & 1, 'JOB_WITNESS_INHERITABLE_HANDLE')

    def duplicate(self, handle):
        self.noninheritable(handle)
        current = self.GetCurrentProcess(); out = _H()
        self.check(self.DuplicateHandle, current, handle, current, C.byref(out), 0, 0, 2)
        try:
            require(out.value not in (None, 0, C.c_void_p(-1).value), 'JOB_WITNESS_DUPLICATE')
            self.noninheritable(out.value)
            return out.value
        except BaseException:
            if out.value: self.close(out.value)
            raise

    def close(self, handle):
        self.check(self.CloseHandle, handle)

    def identity(self, handle):
        self.noninheritable(handle)
        pid = self.check(self.GetProcessId, handle)
        times = [_FileTime() for _ in range(4)]
        self.check(self.GetProcessTimes, handle, *map(C.byref, times))
        ticks = (times[0].high << 32) | times[0].low
        require(pid > 0 and ticks > 0, 'JOB_WITNESS_IDENTITY')
        return pid, ticks

    def alive(self, handle):
        status = self.WaitForSingleObject(handle, 0)
        require(status in (0, 258), 'JOB_WITNESS_WAIT')
        return status == 258

    def exit_code(self, handle):
        require(not self.alive(handle), 'JOB_WITNESS_ROOT_ALIVE')
        result = _D(); self.check(self.GetExitCodeProcess, handle, C.byref(result))
        return result.value

    @staticmethod
    def _sid_from(buf, ptr):
        start = C.addressof(buf); end = start + C.sizeof(buf)
        require(type(ptr) is int and start <= ptr <= end-8, 'JOB_WITNESS_TOKEN_SID_BOUNDS')
        raw = C.string_at(ptr, 8); n = raw[1]
        require(raw[0] == 1 and n <= 15 and ptr + 8 + n*4 <= end,
                'JOB_WITNESS_TOKEN_SID_LAYOUT')
        parts = C.string_at(ptr+8, n*4)
        return 'S-1-' + str(int.from_bytes(raw[2:8], 'big')) + ''.join(
            '-' + str(int.from_bytes(parts[i:i+4], 'little')) for i in range(0, len(parts), 4))

    def token(self, process):
        token = _H(); self.check(self.OpenProcessToken, process, 8, C.byref(token))
        try:
            self.noninheritable(token)
            def read(kind):
                n = _D(); self.GetTokenInformation(token, kind, None, 0, C.byref(n))
                require(0 < n.value <= 65536, 'JOB_WITNESS_TOKEN_SIZE')
                b = C.create_string_buffer(n.value)
                self.check(self.GetTokenInformation, token, kind, b, n, C.byref(n))
                require(n.value == C.sizeof(b), 'JOB_WITNESS_TOKEN_LENGTH')
                return b
            def sid(kind):
                b = read(kind); require(C.sizeof(b) >= 8, 'JOB_WITNESS_TOKEN_SIZE')
                return self._sid_from(b, _P.from_buffer(b).value)
            def number(kind):
                b = read(kind); require(C.sizeof(b) == 4, 'JOB_WITNESS_TOKEN_SIZE')
                value = _D.from_buffer(b).value
                require(value in (0, 1), 'JOB_WITNESS_TOKEN_BOOL')
                return bool(value)
            owner, package, integrity = sid(1), sid(31), sid(25)
            ac, elevation = number(29), number(20)
            caps = read(30); require(C.sizeof(caps) >= 4, 'JOB_WITNESS_CAP_SIZE')
            count = _D.from_buffer(caps).value
            require(count <= 1 and (count == 0 or C.sizeof(caps) >= 8+16*count),
                    'JOB_WITNESS_CAP_SIZE')
            entries = tuple((self._sid_from(caps, e.sid), e.attrs)
                            for e in (_SidAttr.from_buffer(caps, 8+16*i) for i in range(count)))
            return owner, package, integrity == 'S-1-16-4096', ac, elevation, entries
        finally:
            self.close(token)

    def root(self, process, job):
        require(self.alive(process), 'JOB_WITNESS_ROOT_NOT_ALIVE')
        pid, ticks = self.identity(process)
        self.noninheritable(job)
        member = _B(); self.check(self.IsProcessInJob, process, job, C.byref(member))
        owner, package, low, ac, elevation, caps = self.token(process)
        image = C.create_unicode_buffer(32768); n = _D(len(image))
        self.check(self.QueryFullProcessImageNameW, process, 0, image, C.byref(n))
        require(0 < n.value < len(image) and n.value == len(image.value), 'JOB_WITNESS_IMAGE_SIZE')
        require(self.alive(process) and self.identity(process) == (pid, ticks),
                'JOB_WITNESS_ROOT_CHANGED')
        return RootObservation(pid, ticks, owner, package, image.value, caps, low, ac,
                               elevation, bool(member.value), True)

    def job(self, job):
        self.noninheritable(job)
        ext, acc, pids = _Extended(), _Accounting(), _ProcessList()
        for kind, buf in ((9, ext), (1, acc), (3, pids)):
            self.check(self.QueryInformationJobObject, job, kind, C.byref(buf), C.sizeof(buf), None)
        require(pids.assigned == pids.listed == acc.active and pids.listed <= 8,
                'JOB_WITNESS_JOB_LIST_DRIFT')
        return JobObservation(ext.basic.flags, ext.basic.active_limit, ext.job_memory,
                              acc.total, acc.active, acc.limit_terminated, tuple(pids.pids[:pids.listed]))


class _Witness:
    def __init__(self, native, expected, process_handle, job_handle):
        require(type(expected) is ExpectedRoot and all(type(h) is int and
                0 < h < (1 << 64)-1 for h in (process_handle, job_handle)) and
                process_handle != job_handle, 'JOB_WITNESS_HANDLES_REQUIRED')
        self._native = native; self._expected = expected
        self._process = self._job = None; self._start = None; self._drained = False
        try:
            self._process = native.duplicate(process_handle)
            self._job = native.duplicate(job_handle)
            self._start = self.observe_before_resume()
        except BaseException:
            self.close(); raise

    def _open(self):
        require(self._process is not None and self._job is not None, 'JOB_WITNESS_CLOSED')

    def observe_before_resume(self):
        self._open(); require(not self._drained, 'JOB_WITNESS_DRAINED')
        n = self._native
        root = n.root(self._process, self._job); job = n.job(self._job)
        _validate_root(self._expected, root, job)
        require(n.alive(self._process) and n.identity(self._process) ==
                (root.pid, root.creation_ticks), 'JOB_WITNESS_ROOT_CHANGED')
        if self._start is not None:
            require(root == self._start, 'JOB_WITNESS_ROOT_CHANGED')
        return root

    def observe_drained(self):
        self._open(); require(not self._drained, 'JOB_WITNESS_DRAINED')
        n = self._native; root = self._start
        require(not n.alive(self._process) and n.identity(self._process) ==
                (root.pid, root.creation_ticks), 'JOB_WITNESS_ROOT_EXIT_UNPROVEN')
        code = n.exit_code(self._process); first = n.job(self._job); second = n.job(self._job)
        _limits(self._expected, first); _limits(self._expected, second)
        require(first == second and first.active == 0 and first.total >= 1 and
                first.limit_terminated == 0 and first.pids == () and
                type(code) is int and 0 <= code <= 0xffffffff,
                'JOB_WITNESS_DRAIN_UNPROVEN')
        self._drained = True
        return DrainObservation(root.pid, root.creation_ticks, code, first.total, first.total)

    def close(self):
        # No implicit success, termination or lease release, even on failure.
        first = None
        for name in ('_job', '_process'):
            handle = getattr(self, name)
            if handle is not None:
                try:
                    self._native.close(handle); setattr(self, name, None)
                except Exception as exc:
                    if first is None: first = exc
        if first is not None: raise first

    def __enter__(self):
        self._open(); return self

    def __exit__(self, *_):
        self.close()


def retain_root_job(*, expected, process_handle, job_handle):
    """Trusted broker only. Returns observations, never a launch permit.

    Handles must be supplied by the actual engine before it resumes the root.
    Caller must explicitly drain the Job, not rely on closing its own handle
    while our duplicate is open. Do not use a worker-provided handle or PID.
    """
    return _Witness(_Native(), expected, process_handle, job_handle)
