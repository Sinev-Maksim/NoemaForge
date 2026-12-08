"""Disposable H5.4 minimal-rights message-mode fixture, derived from the
qualified binary-descriptor fixture. No AppContainer profile, grant or dispatch.
Only fixed inert bytes over a new local pipe; parent bounds worker duration.
"""
import ctypes as C
import hashlib
import json
import struct
import os
import re
import sys
import uuid

# File generic read bits plus WRITE_DATA and WRITE_ATTRIBUTES.
# Intentionally exclude FILE_CREATE_PIPE_INSTANCE (FILE_APPEND_DATA, 0x4).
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


def verify_fixture(expected, observed, *, client_pid, server_pid, local_pid,
                   process_creation_ticks, server_end, client_end, inheritable):
    require(type(expected) is str and type(observed) is str and expected == observed,
            'H5_PIPE_SECURITY_DESCRIPTOR_DRIFT')
    require(all(type(x) is int and x > 0 for x in (client_pid, server_pid, local_pid, process_creation_ticks)) and
            client_pid == server_pid == local_pid, 'H5_FIXTURE_PEER_IDENTITY_DRIFT')
    require(server_end is True and client_end is False and inheritable is False,
            'H5_PIPE_HANDLE_BOUNDARY_DRIFT')
    return hashlib.sha256(observed.encode('utf-8')).hexdigest()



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

PIPE_MODE = 0xE  # message type, message read, reject remote; wait mode
OPEN_MODE = 0x40080003  # overlapped, first instance, duplex
CLIENT_FLAGS = 0x40110000  # overlapped, SQOS present, identification
REQUESTS = (b"NW_H5_MESSAGE_ONE", b"NW_H5_MESSAGE_TWO")
REPLY = b"NW_H5_MESSAGE_REPLY"

def validate_exchange(observed, reply):
    require(type(observed) is tuple and observed == REQUESTS and type(reply) is bytes and reply == REPLY,
            'H5_MESSAGE_EXCHANGE_DRIFT')

def qualify_fixture():
    require(sys.platform == 'win32' and C.sizeof(C.c_void_p) == 8, 'H5_NATIVE_WINDOWS_64_REQUIRED')
    from ctypes import wintypes as W
    import _winapi
    from multiprocessing.connection import PipeConnection
    H, D, B, P = W.HANDLE, W.DWORD, W.BOOL, C.c_void_p
    K = C.WinDLL('kernel32', use_last_error=True)
    A = C.WinDLL('advapi32', use_last_error=True)
    def bind(dll, name, result, *args):
        fn = getattr(dll, name); fn.restype = result; fn.argtypes = args; return fn
    def check(fn, *args):
        C.set_last_error(0); result = fn(*args)
        require(bool(result), 'H5_' + fn.__name__ + '_WIN32_' + str(C.get_last_error()))
        return result
    class SA(C.Structure):
        _fields_ = [('nLength', D), ('lpSecurityDescriptor', P), ('bInheritHandle', B)]
    current = bind(K, 'GetCurrentProcess', H)
    pid = bind(K, 'GetCurrentProcessId', D)
    times = bind(K, 'GetProcessTimes', B, H, *([C.POINTER(W.FILETIME)] * 4))
    open_token = bind(A, 'OpenProcessToken', B, H, D, C.POINTER(H))
    token_info = bind(A, 'GetTokenInformation', B, H, C.c_int, P, D, C.POINTER(D))
    sid_string = bind(A, 'ConvertSidToStringSidW', B, P, C.POINTER(W.LPWSTR))
    parse_sd = bind(A, 'ConvertStringSecurityDescriptorToSecurityDescriptorW', B, W.LPCWSTR, D, C.POINTER(P), C.POINTER(D))
    sd_control = bind(A, 'GetSecurityDescriptorControl', B, P, C.POINTER(W.WORD), C.POINTER(D))
    sd_owner = bind(A, 'GetSecurityDescriptorOwner', B, P, C.POINTER(P), C.POINTER(B))
    sd_dacl = bind(A, 'GetSecurityDescriptorDacl', B, P, C.POINTER(B), C.POINTER(P), C.POINTER(B))
    sd_sacl = bind(A, 'GetSecurityDescriptorSacl', B, P, C.POINTER(B), C.POINTER(P), C.POINTER(B))
    valid_acl = bind(A, 'IsValidAcl', B, P)
    valid_sid = bind(A, 'IsValidSid', B, P)
    sid_len = bind(A, 'GetLengthSid', D, P)
    get_security = bind(A, 'GetSecurityInfo', D, H, C.c_int, D, C.POINTER(P), C.POINTER(P), C.POINTER(P), C.POINTER(P), C.POINTER(P))
    create_pipe = bind(K, 'CreateNamedPipeW', H, W.LPCWSTR, D, D, D, D, D, D, C.POINTER(SA))
    pipe_state = bind(K, 'GetNamedPipeHandleStateW', B, H, C.POINTER(D), P, P, P, P, D)
    pipe_client = bind(K, 'GetNamedPipeClientProcessId', B, H, C.POINTER(D))
    pipe_server = bind(K, 'GetNamedPipeServerProcessId', B, H, C.POINTER(D))
    pipe_info = bind(K, 'GetNamedPipeInfo', B, H, C.POINTER(D), P, P, P)
    handle_info = bind(K, 'GetHandleInformation', B, H, C.POINTER(D))
    free = bind(K, 'LocalFree', H, H); close = bind(K, 'CloseHandle', B, H)
    invalid = C.c_void_p(-1).value
    def inspect(sd, owner_text, role, stage):
        control = W.WORD(); revision = D(); own = P(); defaulted = B()
        check(sd_control, sd, C.byref(control), C.byref(revision))
        require(revision.value == 1, 'H5_DESCRIPTOR_REVISION')
        check(sd_owner, sd, C.byref(own), C.byref(defaulted))
        require(bool(own) and bool(valid_sid(own)), 'H5_'+stage.upper()+'_OWNER_INVALID')
        n = sid_len(own); require(8 <= n <= 68, 'H5_OWNER_SID_SIZE')
        def acl(getter, name):
            present = B(); ptr = P(); defaulted = B()
            check(getter, sd, C.byref(present), C.byref(ptr), C.byref(defaulted))
            require(present.value and bool(ptr), 'H5_'+stage.upper()+'_'+name+'_MISSING')
            require(bool(valid_acl(ptr)), 'H5_'+stage.upper()+'_'+name+'_INVALID')
            size = struct.unpack_from('<H', C.string_at(ptr, 8), 2)[0]
            require(8 <= size <= 65535, 'H5_ACL_READ_SIZE')
            return decode_acl(C.string_at(ptr, size))
        return verify_descriptor(owner_text, role, observed_owner=decode_sid(C.string_at(own,n)),
            control=control.value, dacl=acl(sd_dacl,'DACL'), label=acl(sd_sacl,'LABEL'), stage=stage)
    def readback(handle, owner_text, role, stage):
        result_sd = P()
        try:
            # LABEL_SECURITY_INFORMATION needs READ_CONTROL, not ACCESS_SYSTEM_SECURITY.
            # Query the descriptor, then inspect its SACL label via descriptor getter.
            rc = get_security(handle, 6, SECURITY_INFO, None, None, None, None, C.byref(result_sd))
            require(rc == 0 and bool(result_sd), 'H5_'+stage.upper()+'_GET_SECURITY_WIN32_'+str(rc))
            return inspect(result_sd, owner_text, role, stage)
        finally:
            if result_sd: require(not bool(free(C.cast(result_sd,H))), 'H5_READBACK_FREE_FAILED')
    token = H(); sid_text = W.LPWSTR(); expected_sd = P()
    server = client = None
    server_conn = client_conn = accept = None
    connected = False
    try:
        check(open_token, current(), 8, C.byref(token))
        needed = D(); token_info(token, 1, None, 0, C.byref(needed))
        require(0 < needed.value <= 65536, 'H5_TOKEN_SIZE')
        raw = C.create_string_buffer(needed.value)
        check(token_info, token, 1, raw, needed, C.byref(needed))
        owner = C.cast(raw, C.POINTER(P)).contents.value
        require(bool(owner), 'H5_OWNER_SID_REQUIRED'); check(sid_string, owner, C.byref(sid_text))
        # Random, unprovisioned package SID. No actual AppContainer is created.
        synthetic = 'S-1-15-2-' + '-'.join(str(int.from_bytes(os.urandom(4), 'little')) for _ in range(7))
        plan = descriptor_plan(sid_text.value, synthetic)
        check(parse_sd, plan, 1, C.byref(expected_sd), None)
        expected = inspect(expected_sd, sid_text.value, synthetic, 'expected')
        name = r'\\.\pipe\NoemaForge_ToolProxyIpc_' + uuid.uuid4().hex
        sa = SA(C.sizeof(SA), expected_sd, False)
        # Same message type/read mode as product; one disposable instance.
        server = create_pipe(name, OPEN_MODE, PIPE_MODE, 1, 4096, 4096, 1000, C.byref(sa))
        require(server not in (None, invalid), 'H5_CREATE_PIPE_WIN32_' + str(C.get_last_error()))
        created = readback(server, sid_text.value, synthetic, 'created')
        require(created == expected, 'H5_CREATED_POLICY_DRIFT')
        # Same client API and mode switch as product, with only specific rights.
        accept = _winapi.ConnectNamedPipe(server, overlapped=True)
        client = _winapi.CreateFile(name, CLIENT_MASK, 0, _winapi.NULL,
                    _winapi.OPEN_EXISTING, CLIENT_FLAGS, _winapi.NULL)
        require(client not in (None, invalid), 'H5_OPEN_PIPE_FAILED')
        require(_winapi.WaitForSingleObject(accept.event, 3000) == _winapi.WAIT_OBJECT_0,
                'H5_MESSAGE_ACCEPT_TIMEOUT')
        _, err = accept.GetOverlappedResult(True)
        require(err == 0, 'H5_MESSAGE_ACCEPT_WIN32_'+str(err))
        connected = True
        _winapi.SetNamedPipeHandleState(client, _winapi.PIPE_READMODE_MESSAGE, None, None)
        sm = D(); cm = D()
        check(pipe_state, server, C.byref(sm), None, None, None, None, 0)
        check(pipe_state, client, C.byref(cm), None, None, None, None, 0)
        require(sm.value & 3 == 2 and cm.value & 3 == 2, 'H5_MESSAGE_READ_MODE_DRIFT')
        observed = readback(server, sid_text.value, synthetic, 'connected')
        require(observed == expected, 'H5_CONNECTED_POLICY_DRIFT')
        cp = D(); sp = D(); sf = D(); cf = D(); sh = D(); ch = D()
        check(pipe_client, server, C.byref(cp)); check(pipe_server, client, C.byref(sp))
        check(pipe_info, server, C.byref(sf), None, None, None); check(pipe_info, client, C.byref(cf), None, None, None)
        check(handle_info, server, C.byref(sh)); check(handle_info, client, C.byref(ch))
        ft = [W.FILETIME() for _ in range(4)]; check(times, current(), *map(C.byref, ft))
        ticks = (ft[0].dwHighDateTime << 32) | ft[0].dwLowDateTime
        verify_fixture(expected, observed, client_pid=cp.value, server_pid=sp.value, local_pid=pid(),
                                process_creation_ticks=ticks, server_end=bool(sf.value & 1), client_end=bool(cf.value & 1),
                                inheritable=bool((sh.value | ch.value) & 1))
        # Transfer ownership once; no raw-handle close after transfer.
        server_conn = PipeConnection(server); server = None
        client_conn = PipeConnection(client); client = None
        for payload in REQUESTS: client_conn.send_bytes(payload)
        received = tuple(server_conn.recv_bytes(64) for _ in REQUESTS)
        server_conn.send_bytes(REPLY)
        validate_exchange(received, client_conn.recv_bytes(64))
    finally:
        # Do not publish a success until owned handles are closed.
        cleanup_ok = True
        if accept is not None and not connected:
            try:
                accept.cancel(); accept.GetOverlappedResult(True)
            except OSError:
                cleanup_ok = False
        for conn in (client_conn, server_conn):
            if conn is not None:
                try: conn.close()
                except OSError: cleanup_ok = False
        for handle in (client, server, token):
            if handle not in (None, invalid) and bool(handle): cleanup_ok = bool(close(handle)) and cleanup_ok
        for pointer in (expected_sd, sid_text):
            if pointer: cleanup_ok = not bool(free(C.cast(pointer, H))) and cleanup_ok
        require(cleanup_ok, 'H5_FIXTURE_CLEANUP_FAILED')
    return {'status': 'H5_MINIMAL_MESSAGE_FIXTURE_PASS', 'descriptor_sha256': observed, 'binary_policy_verified_before_create': True,
            'binary_policy_verified_after_create': True, 'binary_policy_verified_after_connect': True,
            'same_process_peer_verified': True, 'minimal_client_open_observed': True, 'message_mode_compatibility_tested': True, 'message_boundaries_verified': True, 'client_mask': CLIENT_MASK,
            'real_role_peer_verified': False, 'cross_role_negative_tested': False,
            'product_pipe_integrated': False, 'toolproxy_attested': False,
            'owner_grant_issued': False, 'provider_calls': 0, 'release': 'BLOCKED'}
