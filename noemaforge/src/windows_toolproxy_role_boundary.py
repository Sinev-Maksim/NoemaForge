"""Role-bound, still-deny-only Windows IPC transport candidate.

Uses the H5.4 qualified exact binary policy. This is NOT a ToolProxy permit,
credential broker, epoch or resource lease verifier. Caller is the trusted host
and must hold the original process/job handles until clean server stop. No
provider or request can supply the boundary. All responses remain denied.
"""
import ctypes as C
import hashlib
import json
import re
import struct
import sys

import windows_toolproxy_ipc as ipc

CLIENT_MASK = 0x0012018B
BROKER_MASK = 0x001F01FF
LABEL_INFO = 0x10
SECURITY_INFO = 0x1 | 0x4 | LABEL_INFO


def require(ok, code):
    if not ok:
        raise ValueError(code)


def _sid(text, prefix, count):
    require(type(text) is str and re.fullmatch(prefix + r'(?:-[0-9]{1,10}){' + str(count) + '}', text), 'H5_SID_FORMAT')
    fields = text.split('-')[len(prefix.split('-')):]
    require(all(str(int(x)) == x and int(x) <= 0xffffffff for x in fields), 'H5_SID_RANGE')
    return text


def descriptor_plan(owner_sid, role_sid):
    """One exact role; no generic write or ALL APPLICATION PACKAGES ACE."""
    owner = _sid(owner_sid, 'S-1-5-21', 4)
    role = _sid(role_sid, 'S-1-15-2', 7)
    return (f'O:{owner}D:P(A;;0x{BROKER_MASK:08x};;;SY)(A;;0x{BROKER_MASK:08x};;;{owner})'
            f'(A;;0x{CLIENT_MASK:08x};;;{role})S:(ML;;NW;;;LW)')


def decode_sid(raw):
    require(type(raw) is bytes and len(raw) >= 8, 'H5_BINARY_SID_SIZE')
    revision, count = raw[:2]
    require(revision == 1 and count <= 15 and len(raw) == 8 + 4*count, 'H5_BINARY_SID_LAYOUT')
    authority = int.from_bytes(raw[2:8], 'big')
    parts = struct.unpack_from('<'+'I'*count, raw, 8)
    return 'S-1-' + str(authority) + ''.join('-'+str(p) for p in parts)


def decode_acl(raw):
    """Strict simple ACEs only. No object/callback/conditional/inherited ACEs."""
    require(type(raw) is bytes and 8 <= len(raw) <= 65535, 'H5_BINARY_ACL_SIZE')
    rev, reserved, size, count, reserved2 = struct.unpack_from('<BBHHH', raw)
    require(rev in (2, 4) and reserved == reserved2 == 0 and size == len(raw)
            and count <= 16, 'H5_BINARY_ACL_LAYOUT')
    pos = 8; entries = []
    for _ in range(count):
        require(pos+8 <= size, 'H5_BINARY_ACE_HEADER')
        kind, flags, length, mask = struct.unpack_from('<BBHI', raw, pos)
        require(kind in (0, 0x11) and flags == 0 and length >= 16
                and length % 4 == 0 and pos+length <= size, 'H5_BINARY_ACE_LAYOUT')
        entries.append((kind, mask, decode_sid(raw[pos+8:pos+length])))
        pos += length
    # ACL capacity may exceed bytes in use; no ACE is ignored.
    return tuple(entries)


def verify_descriptor(owner, role, *, observed_owner, control, dacl, label, stage):
    require(stage in ('expected', 'created', 'connected'), 'H5_DESCRIPTOR_STAGE')
    prefix = 'H5_' + stage.upper() + '_'
    require(observed_owner == owner, prefix+'OWNER_DRIFT')
    require(type(control) is int and control & 0x1004 == 0x1004, prefix+'DACL_NOT_PROTECTED_OR_MISSING')
    require(control & 0x10, prefix+'LABEL_SACL_NOT_PRESENT')
    required = ((0, BROKER_MASK, 'S-1-5-18'), (0, BROKER_MASK, owner), (0, CLIENT_MASK, role))
    require(type(dacl) is tuple and len(dacl) == len(required) and sorted(dacl) == sorted(required), prefix+'DACL_ACE_DRIFT')
    require(label == ((0x11, 1, 'S-1-16-4096'),), prefix+'MANDATORY_LABEL_DRIFT')
    # Compare canonical policy, not Windows-dependent SDDL formatting/ACE ordering.
    return hashlib.sha256(json.dumps([owner, sorted(dacl), label], separators=(',', ':')).encode()).hexdigest()


class _NativeRolePipe:
    def __init__(self):
        require(sys.platform == 'win32' and C.sizeof(C.c_void_p) == 8,
                'H55_NATIVE_WINDOWS64_REQUIRED')
        from ctypes import wintypes as W
        self.W = W
        H, D, B, P = W.HANDLE, W.DWORD, W.BOOL, C.c_void_p
        self.H, self.D, self.B, self.P = H, D, B, P
        K = C.WinDLL('kernel32', use_last_error=True)
        A = C.WinDLL('advapi32', use_last_error=True)
        def bind(dll, name, result, *args):
            fn = getattr(dll, name); fn.restype = result; fn.argtypes = args
            setattr(self, name, fn)
        def k(name, result, *args): bind(K, name, result, *args)
        def a(name, result, *args): bind(A, name, result, *args)
        class SA(C.Structure):
            _fields_ = [('nLength', D), ('lpSecurityDescriptor', P), ('bInheritHandle', B)]
        self.SA = SA
        k('GetCurrentProcess', H); k('GetCurrentProcessId', D); k('GetProcessId', D, H)
        k('GetProcessTimes', B, H, *([C.POINTER(W.FILETIME)] * 4))
        k('GetHandleInformation', B, H, C.POINTER(D)); k('CloseHandle', B, H); k('LocalFree', H, H)
        k('IsProcessInJob', B, H, H, C.POINTER(B)); k('WaitForSingleObject', D, H, D)
        k('CreateNamedPipeW', H, W.LPCWSTR, D, D, D, D, D, D, C.POINTER(SA))
        k('GetNamedPipeClientProcessId', B, H, C.POINTER(D)); k('GetNamedPipeServerProcessId', B, H, C.POINTER(D)); k('GetNamedPipeInfo', B, H, C.POINTER(D), P, P, P)
        a('OpenProcessToken', B, H, D, C.POINTER(H)); a('GetTokenInformation', B, H, C.c_int, P, D, C.POINTER(D))
        a('IsValidSid', B, P); a('GetLengthSid', D, P); a('IsValidAcl', B, P)
        a('ConvertStringSecurityDescriptorToSecurityDescriptorW', B, W.LPCWSTR, D, C.POINTER(P), C.POINTER(D))
        a('GetSecurityDescriptorControl', B, P, C.POINTER(W.WORD), C.POINTER(D))
        a('GetSecurityDescriptorOwner', B, P, C.POINTER(P), C.POINTER(B))
        a('GetSecurityDescriptorDacl', B, P, C.POINTER(B), C.POINTER(P), C.POINTER(B))
        a('GetSecurityDescriptorSacl', B, P, C.POINTER(B), C.POINTER(P), C.POINTER(B))
        a('GetSecurityInfo', D, H, C.c_int, D, C.POINTER(P), C.POINTER(P), C.POINTER(P), C.POINTER(P), C.POINTER(P))
        self.owner = self.token_facts(self.GetCurrentProcess(), owner_only=True)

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

    def create_pipe(self, address, role_sid, *, first, buffer_bytes):
        ipc.validate_pipe_address(address)
        require(type(first) is bool and type(buffer_bytes) is int and
                256 <= buffer_bytes <= 1048576, 'H55_PIPE_CREATION_SCOPE')
        sd = self.P(); handle = None
        invalid = C.c_void_p(-1).value
        try:
            self.check(self.ConvertStringSecurityDescriptorToSecurityDescriptorW,
                       descriptor_plan(self.owner, role_sid), 1, C.byref(sd), None)
            digest = self.inspect(sd, role_sid, 'expected')
            sa = self.SA(C.sizeof(self.SA), sd, False)
            # Product listener owns one active instance and one spare.
            flags = 0x40000003 | (0x00080000 if first else 0)
            handle = self.CreateNamedPipeW(address, flags, 0xE, 2,
                                          buffer_bytes, buffer_bytes, 1000, C.byref(sa))
            require(handle not in (None, invalid), 'H55_CREATE_PIPE_FAILED')
            self.not_inheritable(handle)
            require(self.readback(handle, role_sid, 'created') == digest, 'H55_CREATED_SD_DRIFT')
            # Free the expected descriptor before transferring the handle.
            ptr = sd; sd = self.P()
            require(not bool(self.LocalFree(ptr)), 'H55_SD_FREE')
            result = handle; handle = None
            return result, digest
        finally:
            try:
                if handle not in (None, invalid): self.check(self.CloseHandle, handle)
            finally:
                if sd: require(not bool(self.LocalFree(sd)), 'H55_SD_FREE')

    def process_identity(self, process, job, role_sid):
        require(self.WaitForSingleObject(process, 0) == 258, 'H55_PEER_NOT_ALIVE')
        self.not_inheritable(process); self.not_inheritable(job)
        member = self.B(); self.check(self.IsProcessInJob, process, job, C.byref(member))
        require(bool(member.value), 'H55_PEER_NOT_IN_JOB')
        require(self.token_facts(process) == (self.owner, role_sid), 'H55_PEER_TOKEN_DRIFT')
        pid = self.GetProcessId(process); ticks = self.ticks(process)
        require(pid > 0 and ticks > 0, 'H55_PROCESS_IDENTITY')
        return pid, ticks

    def peer_identity(self, pipe):
        self.not_inheritable(pipe)
        client, server, flags = self.D(), self.D(), self.D()
        self.check(self.GetNamedPipeInfo, pipe, C.byref(flags), None, None, None)
        require(flags.value & 1, 'H55_SERVER_END_REQUIRED')
        self.check(self.GetNamedPipeClientProcessId, pipe, C.byref(client))
        self.check(self.GetNamedPipeServerProcessId, pipe, C.byref(server))
        require(server.value == self.GetCurrentProcessId(), 'H55_BROKER_PID_DRIFT')
        return client.value, server.value


class RolePipeBoundary:
    """One role, one process identity, one pipe name, borrowed host handles.

    It refuses non-Windows, invalid/changed identities, wrong pipe endpoints,
    missing first instance, ACL drift and peer mismatch. Never authorizes tools.
    Caller must retain both original handles and prevent handle delegation;
    their lifetime and nondelegation are not established by this module.
    """
    def __init__(self, *, role, role_sid, process_handle, job_handle):
        require(type(role) is str and role in ('implementer', 'reviewer'), 'H55_ROLE')
        _sid(role_sid, 'S-1-15-2', 7)
        require(all(type(h) is int and 0 < h < (1 << 64) - 1 for h in
                    (process_handle, job_handle)) and process_handle != job_handle,
                'H55_HOST_HANDLES')
        self._native = _NativeRolePipe()
        self._role, self._sid = role, role_sid
        self._process, self._job = process_handle, job_handle
        self._identity = self._native.process_identity(process_handle, job_handle, role_sid)
        self._address = None
        self._digest = None

    def _check_process(self):
        require(self._native.process_identity(self._process, self._job, self._sid) == self._identity,
                'H55_PROCESS_IDENTITY_DRIFT')

    def create_instance(self, address, *, first, buffer_bytes):
        ipc.validate_pipe_address(address)
        require(type(first) is bool and ((first and self._address is None) or
                (not first and address == self._address and self._digest is not None)),
                'H55_PIPE_INSTANCE_SCOPE')
        self._check_process()
        handle, digest = self._native.create_pipe(address, self._sid, first=first, buffer_bytes=buffer_bytes)
        try:
            require(first or digest == self._digest, 'H55_INSTANCE_POLICY_DRIFT')
            if first: self._address, self._digest = address, digest
            return handle
        except BaseException:
            self._native.check(self._native.CloseHandle, handle)
            raise

    def verify_connected(self, handle):
        require(self._address is not None and self._digest is not None, 'H55_PIPE_UNBOUND')
        self._check_process()
        peer = self._native.peer_identity(handle)
        require(peer[0] == self._identity[0], 'H55_CLIENT_PID_DRIFT')
        require(self._native.readback(handle, self._sid, 'connected') == self._digest,
                'H55_CONNECTED_POLICY_DRIFT')
        self._check_process()
        require(self._native.peer_identity(handle) == peer, 'H55_PEER_CHANGED')
        return True


class RoleBoundDenyServer(ipc.WindowsToolProxyIpcServer):
    """Product deny-only transport with role-specific native pipe boundary.

    No runtime dispatch, capability verification or owner grant. It is not a
    replacement ToolProxy and is not wired to the native provider launcher.
    """
    def __init__(self, *, boundary, **kwargs):
        require(type(boundary) is RolePipeBoundary, 'H55_TRUSTED_BOUNDARY_REQUIRED')
        require(CLIENT_MASK == ipc._PIPE_CLIENT_ACCESS, 'H55_CLIENT_MASK_DRIFT')
        super().__init__(**kwargs)
        self._boundary = boundary

    def _open_listener(self):
        return ipc._make_pipe_listener(self.address, boundary=self._boundary)
