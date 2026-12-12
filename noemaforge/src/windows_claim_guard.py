"""Read-only retained Windows launch-claim boundary, not a launch authority.

The caller provisions a separate protected directory and pins its identity in
trusted configuration. The existing exclusive claim writer creates the claim;
this module independently verifies and retains it. No deletion, provisioning,
recovery, same-SID isolation or historical rollback attestation.
"""
from contextlib import contextmanager, ExitStack
import ctypes as C
from dataclasses import dataclass
import json
from pathlib import PureWindowsPath
import re

from windows_canonical_db_guard import (_Native, Identity, directory_path,
                                         owner_sid, verify_descriptor)


def need(ok, code):
    if not ok:
        raise ValueError(code)


@dataclass(frozen=True)
class ClaimPin:
    directory: str
    owner: str
    volume: int
    directory_index: int

    def __post_init__(self):
        directory_path(self.directory); owner_sid(self.owner)
        need(type(self.volume) is int and 0 <= self.volume <= 0xffffffff and
             type(self.directory_index) is int and 0 < self.directory_index <= 0xffffffffffffffff,
             'CLAIM_GUARD_PIN')


def disjoint_claim_root(pin, *roots):
    """Reject overlaps with separately protected or role-accessible roots."""
    need(type(pin) is ClaimPin,'CLAIM_GUARD_PIN')
    path=directory_path(pin.directory)
    for value in roots:
        other=directory_path(value)
        if path==other or path in other.parents or other in path.parents:return False
    return True


def claim_record(*, call_id, launch_sha256, owner_grant_sha256, host_epoch):
    need(type(call_id) is str and re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,79}', call_id) and
         not re.fullmatch(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])', call_id), 'CLAIM_GUARD_CALL_ID')
    need(all(type(v) is str and re.fullmatch(r'[0-9a-f]{64}',v) for v in
             (launch_sha256,owner_grant_sha256,host_epoch)), 'CLAIM_GUARD_DIGEST')
    record=dict(call_id=call_id,launch_sha256=launch_sha256,
                owner_grant_sha256=owner_grant_sha256,host_epoch=host_epoch)
    return json.dumps(record,sort_keys=True,ensure_ascii=True,separators=(',',':'),allow_nan=False).encode('ascii')+b'\n'


class _NativeClaim(_Native):
    def __init__(self):
        super().__init__()
        k=C.WinDLL('kernel32',use_last_error=True)
        self.ReadFile=k.ReadFile;self.ReadFile.restype=self.B
        self.ReadFile.argtypes=[self.H,self.P,self.D,C.POINTER(self.D),self.P]
        self.SetFilePointerEx=k.SetFilePointerEx;self.SetFilePointerEx.restype=self.B
        self.SetFilePointerEx.argtypes=[self.H,C.c_int64,C.POINTER(C.c_int64),self.D]

    @contextmanager
    def open_claim(self,path):
        # Read-only, no share-write or share-delete; fail if an incompatible
        # writer is already open. Never follow a final reparse point.
        C.set_last_error(0)
        h=self.CreateFileW(str(path),0x00120081,1,None,3,0x00200000,None)
        need(h not in (None,0,C.c_void_p(-1).value),'CLAIM_GUARD_OPEN_'+str(C.get_last_error()))
        try:
            self.identity(h,path,directory=False);yield h
        finally:self.check(self.CloseHandle,h)

    def read_claim(self,h,expected_size):
        need(0<expected_size<=4096,'CLAIM_GUARD_SIZE')
        def size():
            info=self.Info();self.check(self.GetFileInformationByHandle,h,C.byref(info))
            return (info.size_high<<32)|info.size_low
        need(size()==expected_size,'CLAIM_GUARD_SIZE_DRIFT')
        pos=C.c_int64();self.check(self.SetFilePointerEx,h,0,C.byref(pos),0)
        need(pos.value==0,'CLAIM_GUARD_SEEK')
        data=C.create_string_buffer(expected_size+1);received=self.D()
        self.check(self.ReadFile,h,data,expected_size+1,C.byref(received),None)
        need(received.value==expected_size and size()==expected_size,'CLAIM_GUARD_SIZE_DRIFT')
        return data.raw[:expected_size]


class _ClaimGuard:
    def __init__(self,pin,native):
        need(type(pin) is ClaimPin,'CLAIM_GUARD_PIN')
        self.pin=pin;self.n=native;self.path=directory_path(pin.directory)
        self.stack=ExitStack();self.handles=[];self.claim=None;self.closed=False;self.faulted=False
        try:
            native.broker(pin.owner);need(native.volume(self.path)==pin.volume,'CLAIM_GUARD_VOLUME')
            for path in (*reversed(self.path.parents),self.path):
                h=self.stack.enter_context(native.open(path,directory=True))
                identity=native.identity(h,path,directory=True)
                need(identity.volume==pin.volume,'CLAIM_GUARD_VOLUME')
                self.handles.append((path,h,identity))
            need(self.handles[-1][2]==Identity(pin.volume,pin.directory_index,True),'CLAIM_GUARD_ROOT_PIN_DRIFT')
            self.verify()
        except BaseException:
            self.close();raise

    def _root(self):
        self.n.broker(self.pin.owner);need(self.n.volume(self.path)==self.pin.volume,'CLAIM_GUARD_VOLUME')
        for path,h,identity in self.handles:
            need(self.n.identity(h,path,directory=True)==identity,'CLAIM_GUARD_IDENTITY_DRIFT')
            with self.n.open(path,directory=True) as again:
                need(self.n.identity(again,path,directory=True)==identity,'CLAIM_GUARD_NAME_DRIFT')
                if path==self.path:
                    verify_descriptor(self.pin.owner,self.n.descriptor(h),directory=True)
                    verify_descriptor(self.pin.owner,self.n.descriptor(again),directory=True)

    def _check_claim(self,h,path,identity,expected):
        need(self.n.identity(h,path,directory=False)==identity,'CLAIM_GUARD_CLAIM_IDENTITY_DRIFT')
        verify_descriptor(self.pin.owner,self.n.descriptor(h),directory=False)
        need(self.n.read_claim(h,len(expected))==expected,'CLAIM_GUARD_CONTENT_DRIFT')

    def verify(self):
        need(not self.closed and not self.faulted,'CLAIM_GUARD_UNAVAILABLE')
        try:
            self._root()
            if self.claim is not None:
                path,h,identity,expected=self.claim
                self._check_claim(h,path,identity,expected)
                with self.n.open_claim(path) as again:self._check_claim(again,path,identity,expected)
        except BaseException:
            self.faulted=True;raise

    def retain_claim(self,*,call_id,launch_sha256,owner_grant_sha256,host_epoch):
        # Call only after the exclusive writer returned successfully. No
        # recovery/creation of existing claims, no raw path or data argument.
        need(not self.closed and not self.faulted and self.claim is None,'CLAIM_GUARD_UNAVAILABLE')
        try:
            expected=claim_record(call_id=call_id,launch_sha256=launch_sha256,
                                  owner_grant_sha256=owner_grant_sha256,host_epoch=host_epoch)
            self.verify();path=self.path/(call_id+'.claim.json')
            h=self.stack.enter_context(self.n.open_claim(path));identity=self.n.identity(h,path,directory=False)
            need(identity.volume==self.pin.volume,'CLAIM_GUARD_VOLUME')
            self.claim=(path,h,identity,expected);self.verify()
        except BaseException:
            self.faulted=True;raise

    def close(self):
        self.closed=True;self.stack.close()


def retain_claim_guard(pin):
    return _ClaimGuard(pin,_NativeClaim())
