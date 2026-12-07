"""Read-only host evidence primitives for H5/H6; never dispatch or grant.

The caller must retain the actual process/job/pipe handles under an exclusive
host lease. A connecting PID and DACL hash are not a full ToolProxy attestation:
actual role namespace, MIC, ACL semantics, handle nondelegation and negative
access tests remain required. Do not construct a production permit from this
module's output or from user-supplied reports.
"""
import ctypes as C
from dataclasses import dataclass, asdict
import hashlib
import json
import os
import re
import threading
import time
from nw_native_cli_accounting import require, sha, ident, PINS


@dataclass(frozen=True)
class PeerEvidence:
    pid: int
    creation_ticks: int
    package_sid: str
    server_pid: int
    pipe_acl_sha256: str


def verify_peer(evidence, *, expected_pid, expected_creation_ticks, expected_sid,
                expected_server_pid, expected_acl_sha256):
    require(type(evidence) is PeerEvidence, 'HOST_PEER_EVIDENCE_SCHEMA')
    require(all(type(x) is int and x > 0 for x in (expected_pid, expected_creation_ticks, expected_server_pid)),
            'HOST_EXPECTED_PROCESS_IDENTITY')
    require(isinstance(expected_sid,str) and re.fullmatch(r'S-1-15-2(?:-\d{1,10}){7}',expected_sid), 'HOST_EXPECTED_PACKAGE_SID')
    require(evidence == PeerEvidence(expected_pid,expected_creation_ticks,expected_sid,
                                     expected_server_pid,sha(expected_acl_sha256)), 'HOST_PEER_IDENTITY_DRIFT')
    return hashlib.sha256(json.dumps(asdict(evidence),sort_keys=True,separators=(',',':')).encode()).hexdigest()


def observe_pipe_peer(pipe_handle, process_handle, job_handle):
    """Query actual kernel handles; no impersonation, opening a pipe, or RPC.

    This is a read-only observation of the original connecting process, not
    authentication of every possible subsequent holder of the client handle.
    Caller must independently prohibit handle delegation and verify the ACL.
    """
    require(os.name=='nt' and C.sizeof(C.c_void_p)==8,'HOST_NATIVE_WINDOWS_REQUIRED')
    require(all(bool(h) for h in (pipe_handle,process_handle,job_handle)), 'HOST_HANDLES_REQUIRED')
    from ctypes import wintypes as W
    H,D,B,P=W.HANDLE,W.DWORD,W.BOOL,C.c_void_p
    K=C.WinDLL('kernel32',use_last_error=True); A=C.WinDLL('advapi32',use_last_error=True)
    def bind(dll,name,result,*args):
        f=getattr(dll,name);f.restype=result;f.argtypes=args;return f
    def check(f,*args):
        C.set_last_error(0);r=f(*args)
        require(bool(r),f.__name__+'_WIN32_'+str(C.get_last_error()));return r
    pid=bind(K,'GetProcessId',D,H); current_pid=bind(K,'GetCurrentProcessId',D)
    wait=bind(K,'WaitForSingleObject',D,H,D)
    pipe_client=bind(K,'GetNamedPipeClientProcessId',B,H,C.POINTER(D))
    pipe_server=bind(K,'GetNamedPipeServerProcessId',B,H,C.POINTER(D))
    pipe_info=bind(K,'GetNamedPipeInfo',B,H,C.POINTER(D),P,P,P)
    in_job=bind(K,'IsProcessInJob',B,H,H,C.POINTER(B))
    times=bind(K,'GetProcessTimes',B,H,*([C.POINTER(W.FILETIME)]*4))
    open_token=bind(A,'OpenProcessToken',B,H,D,C.POINTER(H))
    token_info=bind(A,'GetTokenInformation',B,H,C.c_int,P,D,C.POINTER(D))
    sid_string=bind(A,'ConvertSidToStringSidW',B,P,C.POINTER(W.LPWSTR))
    get_security=bind(A,'GetSecurityInfo',D,H,C.c_int,D,C.POINTER(P),P,C.POINTER(P),P,C.POINTER(P))
    to_sddl=bind(A,'ConvertSecurityDescriptorToStringSecurityDescriptorW',B,P,D,D,C.POINTER(W.LPWSTR),C.POINTER(D))
    free=bind(K,'LocalFree',H,H);close=bind(K,'CloseHandle',B,H)
    def alive(): require(wait(process_handle,0)==258,'HOST_PEER_PROCESS_NOT_ALIVE')
    def peer_ids():
        c=D();s=D();f=D()
        check(pipe_info,pipe_handle,C.byref(f),None,None,None)
        require(f.value & 1,'HOST_PIPE_SERVER_END_REQUIRED')
        check(pipe_client,pipe_handle,C.byref(c));check(pipe_server,pipe_handle,C.byref(s))
        require(c.value==check(pid,process_handle) and s.value==current_pid(),'HOST_PIPE_PROCESS_MISMATCH')
        return c.value,s.value
    alive();client,server=peer_ids()
    member=B();check(in_job,process_handle,job_handle,C.byref(member));require(member.value,'HOST_PEER_NOT_IN_JOB')
    start,end,kernel,user=[W.FILETIME() for _ in range(4)]
    check(times,process_handle,*map(C.byref,(start,end,kernel,user)))
    ticks=(start.dwHighDateTime<<32)|start.dwLowDateTime
    tok=H();text=W.LPWSTR();sddl=W.LPWSTR();sd=P();owner=P();dacl=P()
    try:
        check(open_token,process_handle,0x0008,C.byref(tok))
        def token_buffer(kind):
            needed=D();token_info(tok,kind,None,0,C.byref(needed))
            require(0<needed.value<=65536,'HOST_TOKEN_INFO_SIZE')
            raw=C.create_string_buffer(needed.value)
            check(token_info,tok,kind,raw,needed.value,C.byref(needed));return raw
        ac=token_buffer(29); require(C.cast(ac,C.POINTER(D)).contents.value==1,'HOST_PEER_NOT_APPCONTAINER')
        buf=token_buffer(31);sid=C.cast(buf,C.POINTER(P)).contents.value
        require(bool(sid),'HOST_PEER_SID_MISSING');check(sid_string,sid,C.byref(text))
        package=text.value
        # Query only owner/DACL; do not request SACL privilege or mutate ACLs.
        status=get_security(pipe_handle,6,0x5,C.byref(owner),None,C.byref(dacl),None,C.byref(sd))
        require(status==0,'HOST_PIPE_SECURITY_WIN32_'+str(status))
        require(bool(sd) and bool(owner) and bool(dacl),'HOST_PIPE_OWNER_OR_DACL_MISSING')
        length=D();check(to_sddl,sd,1,0x5,C.byref(sddl),C.byref(length))
        require(0<length.value<=65536 and bool(sddl),'HOST_PIPE_SDDL_SIZE')
        acl=hashlib.sha256(sddl.value.encode('utf-8')).hexdigest()
        alive();require(peer_ids()==(client,server),'HOST_PIPE_PEER_CHANGED')
        return PeerEvidence(client,ticks,package,server,acl)
    finally:
        if sddl: free(C.cast(sddl,H))
        if sd: free(sd)
        if text: free(C.cast(text,H))
        if tok: check(close,tok)


class ReadOnlyLeaseGate:
    """In-process lease sequencing for a synthetic read-only ToolProxy channel.

    No endpoint or action dispatch. It consumes only two diagnostic actions;
    it is not the product ToolProxy and cannot authorize provider execution.
    The trusted host must run verify_peer on fresh kernel observations first.
    """
    def __init__(self, *, epoch_sha256, peer_sha256, role, call_id, expires_monotonic,
                 clock=time.monotonic):
        self.epoch=sha(epoch_sha256);self.peer=sha(peer_sha256);self.call=ident(call_id)
        require(role in PINS,'HOST_LEASE_ROLE');self.role=role
        require(type(expires_monotonic) in (int,float) and clock()<expires_monotonic<=clock()+3600,
                'HOST_LEASE_EXPIRY')
        self.expires=expires_monotonic;self.clock=clock;self.seq=0;self.lock=threading.Lock();self.closed=False

    def consume(self, *, epoch_sha256, peer_sha256, role, call_id, sequence, action):
        with self.lock:
            require(not self.closed and self.clock()<self.expires,'HOST_LEASE_EXPIRED_OR_CLOSED')
            require((epoch_sha256,peer_sha256,role,call_id)==(self.epoch,self.peer,self.role,self.call),'HOST_LEASE_SCOPE_DRIFT')
            require(type(sequence) is int and sequence==self.seq+1,'HOST_LEASE_SEQUENCE_REPLAY_OR_GAP')
            require(action in ('ping','status'),'HOST_LEASE_ACTION_DENIED')
            self.seq=sequence
            return 'READ_ONLY_DIAGNOSTIC_VALIDATED_NO_DISPATCH'

    def close(self):
        with self.lock:self.closed=True


def scope_fingerprint(*, task_id, git_head_sha1, candidate_sha256, baseline_test_sha256,
                      role_sid, auth_sha256, acl_sha256, egress_sha256, toolproxy_epoch_sha256):
    """Canonical per-role scope digest for an eventual signed owner grant.

    No evidence is authenticated here. Never infer authorization from a digest.
    """
    ident(task_id)
    require(isinstance(git_head_sha1,str) and re.fullmatch(r'[0-9a-f]{40}',git_head_sha1),'HOST_GIT_HEAD')
    require(isinstance(role_sid,dict) and set(role_sid)==set(PINS) and
            len(set(role_sid.values()))==2 and all(isinstance(s,str) and re.fullmatch(r'S-1-15-2(?:-\d{1,10}){7}',s) for s in role_sid.values()),'HOST_ROLE_SCOPE')
    require(type(auth_sha256) is dict and set(auth_sha256)==set(PINS),'HOST_AUTH_ROLE_SCOPE')
    for value in (candidate_sha256,baseline_test_sha256,acl_sha256,egress_sha256,toolproxy_epoch_sha256,*auth_sha256.values()): sha(value)
    data={'task_id':task_id,'git_head_sha1':git_head_sha1,'candidate_sha256':candidate_sha256,
          'baseline_test_sha256':baseline_test_sha256,'role_sid':role_sid,'auth_sha256':auth_sha256,
          'acl_sha256':acl_sha256,'egress_sha256':egress_sha256,'toolproxy_epoch_sha256':toolproxy_epoch_sha256,
          'exe_sha256':PINS}
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()
