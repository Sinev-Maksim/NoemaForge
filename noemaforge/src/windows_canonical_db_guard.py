"""Read-only Windows candidate for the canonical SQLite filesystem boundary.

No provisioning, SQL, repair, launch permit, or live authorization. A trusted
broker must keep the guard alive around its actual SQLite connection, and call
verify_active() after WAL initialization and at each security boundary. This
is not proof of SQLite handle identity, same-SID writer exclusion, historical
rollback protection, or network/host attestation. Native qualification pending.
"""
from contextlib import contextmanager, ExitStack
import ctypes as C
from dataclasses import dataclass
import ntpath
from pathlib import PureWindowsPath
import re
import struct
import sys

DB = 'pipeline_registry.sqlite'
WAL = DB + '-wal'
SHM = DB + '-shm'
JOURNAL = DB + '-journal'
FULL = 0x001F01FF
SYSTEM = 'S-1-5-18'
MEDIUM = 'S-1-16-8192'
RESERVED = re.compile(r'(?:con|prn|aux|nul|conin\$|conout\$|clock\$|com[1-9\u00b9\u00b2\u00b3]|lpt[1-9\u00b9\u00b2\u00b3])(?:\..*)?', re.I)


def need(ok, code):
    if not ok:
        raise ValueError(code)


def owner_sid(value):
    need(type(value) is str and re.fullmatch(r'S-1-5-21(?:-[0-9]{1,10}){4}', value), 'DB_GUARD_OWNER_SID')
    need(all(str(int(x)) == x and int(x) <= 0xffffffff for x in value.split('-')[4:]), 'DB_GUARD_OWNER_SID')
    return value


def directory_path(value):
    need(type(value) is str and 4 <= len(value) <= 210 and re.fullmatch(r'[A-Za-z]:\\[^\\]+(?:\\[^\\]+)*', value), 'DB_GUARD_PATH')
    for x in value[3:].split('\\'):
        need(x not in ('.', '..') and not x.endswith((' ', '.')) and not RESERVED.fullmatch(x) and
             not any(ord(ch) < 32 or ch in '<>:"/|?*' for ch in x), 'DB_GUARD_PATH')
    return PureWindowsPath(value)


def decode_sid(raw):
    need(type(raw) is bytes and len(raw) >= 8 and raw[0] == 1 and raw[1] <= 15 and len(raw) == 8+4*raw[1], 'DB_GUARD_SID_LAYOUT')
    return 'S-1-'+str(int.from_bytes(raw[2:8], 'big'))+''.join('-'+str(x) for x in struct.unpack_from('<'+'I'*raw[1],raw,8))


def decode_acl(raw):
    # Preserve inheritance flags; never silently strip unknown/conditional ACEs.
    need(type(raw) is bytes and 8 <= len(raw) <= 65535, 'DB_GUARD_ACL_SIZE')
    rev, r1, size, count, r2 = struct.unpack_from('<BBHHH',raw)
    need(rev in (2,4) and r1 == r2 == 0 and size == len(raw) and count <= 16, 'DB_GUARD_ACL_LAYOUT')
    rows=[]; pos=8
    for _ in range(count):
        need(pos+8 <= size, 'DB_GUARD_ACE_LAYOUT')
        kind, flags, length, mask=struct.unpack_from('<BBHI',raw,pos)
        need(kind in (0,0x11) and flags in (0,3,0x10) and length >= 16 and length%4==0 and pos+length<=size,'DB_GUARD_ACE_LAYOUT')
        rows.append((kind,flags,mask,decode_sid(raw[pos+8:pos+length])));pos+=length
    return tuple(rows)


@dataclass(frozen=True)
class Descriptor:
    owner: str
    control: int
    dacl: tuple
    label: tuple


def verify_descriptor(expected_owner, observed, *, directory):
    owner_sid(expected_owner)
    need(type(observed) is Descriptor and observed.owner == expected_owner, 'DB_GUARD_OWNER_DRIFT')
    need(type(observed.control) is int and observed.control & 0x14 == 0x14, 'DB_GUARD_DESCRIPTOR_CONTROL')
    need(type(observed.dacl) is tuple and len(observed.dacl)==2, 'DB_GUARD_DACL_DRIFT')
    if directory:
        need(observed.control & 0x1000 and set(observed.dacl)=={(0,3,FULL,SYSTEM),(0,3,FULL,expected_owner)},'DB_GUARD_DIRECTORY_DACL')
        need(observed.label==((0x11,3,3,MEDIUM),),'DB_GUARD_DIRECTORY_MIC')
    else:
        # Protected explicit file policy OR exact inherited owner/SYSTEM policy.
        explicit={(0,0,FULL,SYSTEM),(0,0,FULL,expected_owner)}
        inherited={(0,0x10,FULL,SYSTEM),(0,0x10,FULL,expected_owner)}
        # Actual NTFS/SQLite qualification also returned 0x8814: a
        # self-relative descriptor with SACL auto-inherited, DACL present,
        # SACL present, but neither DACL_PROTECTED nor DACL_AUTO_INHERITED.
        # Accept ONLY this observed exact effective file policy, with its
        # inherited mandatory label; never infer where the ACEs originated.
        # The guard independently verifies the protected parent each time.
        observed_explicit = (observed.control == 0x8814 and
                             observed.label == ((0x11,0x10,3,MEDIUM),) and
                             set(observed.dacl) == explicit)
        need((bool(observed.control&0x1000) and set(observed.dacl)==explicit) or
             (not observed.control&0x1000 and set(observed.dacl)==inherited) or
             observed_explicit,'DB_GUARD_FILE_DACL')
        need(observed.label in (((0x11,0,3,MEDIUM),),((0x11,0x10,3,MEDIUM),)),'DB_GUARD_FILE_MIC')


@dataclass(frozen=True)
class Identity:
    volume: int
    index: int
    directory: bool


@dataclass(frozen=True)
class DbPin:
    directory: str
    owner: str
    volume: int
    file_index: int

    def __post_init__(self):
        directory_path(self.directory);owner_sid(self.owner)
        need(type(self.volume) is int and 0 <= self.volume <= 0xffffffff and
             type(self.file_index) is int and 0 < self.file_index <= 0xffffffffffffffff,'DB_GUARD_IDENTITY_PIN')


class _Native:
    def __init__(self):
        need(sys.platform=='win32' and C.sizeof(C.c_void_p)==8,'DB_GUARD_WINDOWS64_REQUIRED')
        from ctypes import wintypes as W
        self.W=W;self.H=W.HANDLE;self.D=W.DWORD;self.B=W.BOOL;self.P=C.c_void_p
        H,D,B,P=self.H,self.D,self.B,self.P
        k=C.WinDLL('kernel32',use_last_error=True);a=C.WinDLL('advapi32',use_last_error=True)
        def bind(dll,name,result,*args):
            fn=getattr(dll,name);fn.restype=result;fn.argtypes=args;setattr(self,name,fn)
        class Info(C.Structure):
            _fields_=[('attrs',D),('created',W.FILETIME),('access',W.FILETIME),('written',W.FILETIME),('volume',D),('size_high',D),('size_low',D),('links',D),('index_high',D),('index_low',D)]
        self.Info=Info
        need(C.sizeof(Info)==52,'DB_GUARD_ABI')
        for name,result,args in (
            ('CreateFileW',H,(W.LPCWSTR,D,D,P,D,D,H)),('CloseHandle',B,(H,)),('LocalFree',H,(H,)),
            ('GetCurrentProcess',H,()),('GetCurrentThread',H,()),('GetHandleInformation',B,(H,C.POINTER(D))),('GetFileType',D,(H,)),
            ('GetDriveTypeW',D,(W.LPCWSTR,)),('GetFileInformationByHandle',B,(H,C.POINTER(Info))),
            ('GetFinalPathNameByHandleW',D,(H,W.LPWSTR,D,D)),
            ('GetVolumeInformationW',B,(W.LPCWSTR,W.LPWSTR,D,C.POINTER(D),C.POINTER(D),C.POINTER(D),W.LPWSTR,D)),
        ):bind(k,name,result,*args)
        for name,result,args in (
            ('OpenProcessToken',B,(H,D,C.POINTER(H))),('OpenThreadToken',B,(H,D,B,C.POINTER(H))),('GetTokenInformation',B,(H,C.c_int,P,D,C.POINTER(D))),
            ('GetSecurityInfo',D,(H,C.c_int,D,C.POINTER(P),C.POINTER(P),C.POINTER(P),C.POINTER(P),C.POINTER(P))),
            ('GetSecurityDescriptorControl',B,(P,C.POINTER(W.WORD),C.POINTER(D))),
            ('GetSecurityDescriptorOwner',B,(P,C.POINTER(P),C.POINTER(B))),
            ('GetSecurityDescriptorDacl',B,(P,C.POINTER(B),C.POINTER(P),C.POINTER(B))),
            ('GetSecurityDescriptorSacl',B,(P,C.POINTER(B),C.POINTER(P),C.POINTER(B))),
            ('IsValidSid',B,(P,)),('GetLengthSid',D,(P,)),('IsValidAcl',B,(P,)),
        ):bind(a,name,result,*args)

    def check(self,fn,*args):
        C.set_last_error(0);v=fn(*args);need(bool(v),'DB_GUARD_WIN32_'+fn.__name__+'_'+str(C.get_last_error()));return v

    def sid(self,p):
        need(bool(p) and bool(self.IsValidSid(p)),'DB_GUARD_SID_INVALID');n=self.GetLengthSid(p)
        need(8<=n<=68,'DB_GUARD_SID_LAYOUT');return decode_sid(C.string_at(p,n))

    def broker(self,owner):
        # Process-token checks alone cannot prove the effective caller identity.
        thread=self.H();C.set_last_error(0)
        if self.OpenThreadToken(self.GetCurrentThread(),8,True,C.byref(thread)):
            self.check(self.CloseHandle,thread);raise ValueError('DB_GUARD_THREAD_IMPERSONATION')
        need(C.get_last_error()==1008,'DB_GUARD_THREAD_TOKEN_UNVERIFIED')  # ERROR_NO_TOKEN
        h=self.H();self.check(self.OpenProcessToken,self.GetCurrentProcess(),8,C.byref(h))
        try:
            def read(kind):
                n=self.D();self.GetTokenInformation(h,kind,None,0,C.byref(n));need(0<n.value<=65536,'DB_GUARD_TOKEN_SIZE')
                b=C.create_string_buffer(n.value);self.check(self.GetTokenInformation,h,kind,b,n,C.byref(n));return b
            def sid(kind):
                b=read(kind);need(C.sizeof(b)>=C.sizeof(self.P),'DB_GUARD_TOKEN_SIZE');return self.sid(self.P.from_buffer(b).value)
            def num(kind):
                b=read(kind);need(C.sizeof(b)==4,'DB_GUARD_TOKEN_SIZE');return self.D.from_buffer(b).value
            need(sid(1)==owner and sid(25)==MEDIUM and num(20)==0 and num(29)==0,'DB_GUARD_BROKER_TOKEN')
        finally:self.check(self.CloseHandle,h)

    def volume(self,path):
        root=str(path.anchor);need(self.GetDriveTypeW(root)==3,'DB_GUARD_FIXED_DISK')
        fs=C.create_unicode_buffer(32);serial=self.D();flags=self.D()
        self.check(self.GetVolumeInformationW,root,None,0,C.byref(serial),None,C.byref(flags),fs,len(fs))
        need(fs.value.upper()=='NTFS' and flags.value&8,'DB_GUARD_NTFS_REQUIRED')
        return serial.value

    @contextmanager
    def open(self,path,*,directory,optional=False,sidecar=False):
        # Metadata only; main DB and ancestors deny share-delete, sidecar
        # inspections allow deletion so SQLite can clean up after last close.
        C.set_last_error(0)
        h=self.CreateFileW(str(path),0x20080,7 if sidecar else 3,None,3,0x00200000|(0x02000000 if directory else 0),None)
        if h in (None,0,C.c_void_p(-1).value):
            err=C.get_last_error()
            if optional and err==2:
                yield None;return
            raise ValueError('DB_GUARD_OPEN_'+str(err))
        try:
            self.identity(h,path,directory=directory);yield h
        finally:self.check(self.CloseHandle,h)

    def identity(self,h,path,*,directory):
        flags=self.D();self.check(self.GetHandleInformation,h,C.byref(flags));need(not flags.value&1,'DB_GUARD_HANDLE_INHERITANCE')
        need(self.GetFileType(h)==1,'DB_GUARD_DISK_TYPE')
        b=C.create_unicode_buffer(32768);n=self.GetFinalPathNameByHandleW(h,b,len(b),0)
        need(0<n<len(b) and b.value.startswith('\\\\?\\') and ntpath.normcase(b.value[4:])==ntpath.normcase(str(path)),'DB_GUARD_FINAL_PATH')
        info=self.Info();self.check(self.GetFileInformationByHandle,h,C.byref(info))
        need(not info.attrs&0x400 and bool(info.attrs&0x10)==directory and (directory or info.links==1),'DB_GUARD_REPARSE_LINK_TYPE')
        idx=(info.index_high<<32)|info.index_low;need(idx>0,'DB_GUARD_FILE_ID')
        return Identity(info.volume,idx,directory)

    def descriptor(self,h):
        sd=self.P()
        try:
            rc=self.GetSecurityInfo(h,1,0x15,None,None,None,None,C.byref(sd))
            need(rc==0 and bool(sd),'DB_GUARD_SECURITY_INFO')
            control=self.W.WORD();rev=self.D();owner=self.P();default=self.B()
            self.check(self.GetSecurityDescriptorControl,sd,C.byref(control),C.byref(rev));need(rev.value==1,'DB_GUARD_SD_REVISION')
            self.check(self.GetSecurityDescriptorOwner,sd,C.byref(owner),C.byref(default))
            def acl(getter):
                present=self.B();ptr=self.P();default=self.B();self.check(getter,sd,C.byref(present),C.byref(ptr),C.byref(default))
                need(present.value and bool(ptr) and self.IsValidAcl(ptr),'DB_GUARD_ACL_INVALID')
                n=int.from_bytes(C.string_at(ptr,8)[2:4],'little');need(8<=n<=65535,'DB_GUARD_ACL_SIZE');return decode_acl(C.string_at(ptr,n))
            return Descriptor(self.sid(owner),control.value,acl(self.GetSecurityDescriptorDacl),acl(self.GetSecurityDescriptorSacl))
        finally:
            if sd:need(not bool(self.LocalFree(sd)),'DB_GUARD_SD_FREE')


class _Guard:
    def __init__(self,pin,native):
        need(type(pin) is DbPin,'DB_GUARD_PIN_REQUIRED')
        self.pin=pin;self.n=native;self.path=directory_path(pin.directory);self.stack=ExitStack();self.handles=[];self.sidecars=None;self.closed=False;self.faulted=False
        try:
            native.broker(pin.owner);need(native.volume(self.path)==pin.volume,'DB_GUARD_VOLUME_DRIFT')
            for path in (*reversed(self.path.parents),self.path,self.path/DB):
                directory=path!=self.path/DB
                h=self.stack.enter_context(native.open(path,directory=directory))
                identity=native.identity(h,path,directory=directory)
                need(identity.volume==pin.volume,'DB_GUARD_VOLUME_DRIFT')
                self.handles.append((path,h,identity))
            need(self.handles[-1][2]==Identity(pin.volume,pin.file_index,False),'DB_GUARD_PIN_DRIFT')
            self._verify(active=False)
        except BaseException:
            self.close();raise

    def _verify(self,*,active):
        need(not self.closed and not self.faulted,'DB_GUARD_UNAVAILABLE')
        try:
            self.n.broker(self.pin.owner);need(self.n.volume(self.path)==self.pin.volume,'DB_GUARD_VOLUME_DRIFT')
            for path,h,identity in self.handles:
                need(self.n.identity(h,path,directory=identity.directory)==identity,'DB_GUARD_IDENTITY_DRIFT')
                # Independently reopen names to catch name-to-handle drift.
                with self.n.open(path,directory=identity.directory) as again:
                    need(self.n.identity(again,path,directory=identity.directory)==identity,'DB_GUARD_NAME_DRIFT')
                    if path in (self.path,self.path/DB):
                        verify_descriptor(self.pin.owner,self.n.descriptor(h),directory=identity.directory)
                        verify_descriptor(self.pin.owner,self.n.descriptor(again),directory=identity.directory)
            with ExitStack() as stack:
                journal=stack.enter_context(self.n.open(self.path/JOURNAL,directory=False,optional=True,sidecar=True))
                need(journal is None,'DB_GUARD_ROLLBACK_JOURNAL_PRESENT')
                observed=[]
                for name in (WAL,SHM):
                    path=self.path/name;h=stack.enter_context(self.n.open(path,directory=False,optional=not active,sidecar=True))
                    if h is None:observed.append(None);continue
                    identity=self.n.identity(h,path,directory=False);need(identity.volume==self.pin.volume,'DB_GUARD_VOLUME_DRIFT')
                    verify_descriptor(self.pin.owner,self.n.descriptor(h),directory=False)
                    with self.n.open(path,directory=False,sidecar=True) as again:
                        need(self.n.identity(again,path,directory=False)==identity,'DB_GUARD_SIDECAR_NAME_DRIFT')
                        verify_descriptor(self.pin.owner,self.n.descriptor(again),directory=False)
                    observed.append(identity)
                need(all(x is None for x in observed) or all(x is not None for x in observed),'DB_GUARD_SIDECAR_PAIR')
                present=[x for x in observed if x is not None]
                need(len(set(present+[self.handles[-1][2]]))==len(present)+1,'DB_GUARD_SIDECAR_ALIAS')
                if active:need(len(present)==2,'DB_GUARD_WAL_REQUIRED')
                need(self.sidecars is None or tuple(observed)==self.sidecars,'DB_GUARD_SIDECAR_DRIFT')
                if present:self.sidecars=tuple(observed)
        except BaseException:
            self.faulted=True;raise

    def verify_active(self):
        """Require both WAL sidecars and retained DB/dir identities. No SQL."""
        self._verify(active=True)

    def close(self):
        self.closed=True;self.stack.close()

    def __enter__(self):
        need(not self.closed and not self.faulted,'DB_GUARD_UNAVAILABLE');return self

    def __exit__(self,*_):self.close()


def retain_db_guard(pin):
    """Metadata verification only; exact pin from separately trusted config."""
    return _Guard(pin,_Native())
