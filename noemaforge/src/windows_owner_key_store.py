"""Read-only Windows trust-anchor loader for the trusted owner broker.

No provisioning, signing, grant issuance, launch or network access. The
operator must separately provision the protected directory and pin its
ciphertext SHA256 in trusted broker configuration. DPAPI does not isolate
unrestricted processes running as the same user. The ACL/MIC boundary and
absence of delegated handles require independent Windows qualification.
"""
from contextlib import contextmanager, ExitStack
import ctypes as C
import hashlib
import hmac
import ntpath
from pathlib import PureWindowsPath
import re
import sys

from windows_toolproxy_role_boundary import (
    _NativeRolePipe, _sid, decode_acl, require,
)

KEY_FILE = 'owner-grant-v1.dpapi'
KEY_MAGIC = b'NF_OWNER_GRANT_KEY_V1\0'
KEY_BYTES = 32
MAX_BLOB = 65536
_FULL = 0x001F01FF
_OWNER_SYSTEM = 'S-1-5-18'
_MEDIUM = 'S-1-16-8192'
_RESERVED = re.compile(r'(?:con|conin\$|conout\$|clock\$|prn|aux|nul|com[1-9\u00b9\u00b2\u00b3]|lpt[1-9\u00b9\u00b2\u00b3])(?:\..*)?', re.I)


def _root(value):
    require(type(value) is str and 4 <= len(value) <= 240 and
            re.fullmatch(r'[A-Za-z]:\\[^\\]+(?:\\[^\\]+)*', value), 'H6_STORE_PATH')
    for component in value[3:].split('\\'):
        require(component not in ('.', '..') and not component.endswith(('.', ' ')) and
                not _RESERVED.fullmatch(component) and
                not any(ord(ch) < 32 or ch in '<>:"/|?*' for ch in component), 'H6_STORE_PATH')
    return PureWindowsPath(value)


def verify_key_descriptor(owner, *, observed_owner, control, dacl, label):
    """Owner and SYSTEM only, explicit protected DACL, no read/write up."""
    _sid(owner, 'S-1-5-21', 4)
    require(observed_owner == owner, 'H6_STORE_OWNER_DRIFT')
    require(type(control) is int and control & 0x1014 == 0x1014, 'H6_STORE_DESCRIPTOR_CONTROL')
    expected = ((0, _FULL, _OWNER_SYSTEM), (0, _FULL, owner))
    require(type(dacl) is tuple and len(dacl) == 2 and sorted(dacl) == sorted(expected), 'H6_STORE_DACL_DRIFT')
    require(label == ((0x11, 3, _MEDIUM),), 'H6_STORE_MIC_DRIFT')


def _decode_key(plaintext):
    require(type(plaintext) is bytes and len(plaintext) == len(KEY_MAGIC) + KEY_BYTES and
            plaintext.startswith(KEY_MAGIC), 'H6_STORE_KEY_FORMAT')
    key = plaintext[len(KEY_MAGIC):]
    require(any(key), 'H6_STORE_KEY_INVALID')
    return key


class _NativeOwnerStore(_NativeRolePipe):
    """Reuse binary descriptor ABI, not the role-pipe ACL policy."""
    def __init__(self):
        super().__init__()
        W, H, D, B, P = self.W, self.H, self.D, self.B, self.P
        K = C.WinDLL('kernel32', use_last_error=True)
        crypt = C.WinDLL('crypt32', use_last_error=True)

        def bind(dll, name, result, *args):
            fn = getattr(dll, name); fn.restype = result; fn.argtypes = args
            setattr(self, name, fn)

        class Info(C.Structure):
            _fields_ = [('attrs', D), ('created', W.FILETIME), ('access', W.FILETIME),
                        ('written', W.FILETIME), ('volume', D), ('size_high', D),
                        ('size_low', D), ('links', D), ('index_high', D), ('index_low', D)]

        class Blob(C.Structure):
            _fields_ = [('cbData', D), ('pbData', C.POINTER(C.c_ubyte))]

        self.Info, self.Blob = Info, Blob
        bind(K, 'CreateFileW', H, W.LPCWSTR, D, D, P, D, D, H)
        bind(K, 'GetDriveTypeW', D, W.LPCWSTR)
        bind(K, 'GetFileType', D, H)
        bind(K, 'GetFileInformationByHandle', B, H, C.POINTER(Info))
        bind(K, 'GetFinalPathNameByHandleW', D, H, W.LPWSTR, D, D)
        bind(K, 'ReadFile', B, H, P, D, C.POINTER(D), P)
        bind(crypt, 'CryptUnprotectData', B, C.POINTER(Blob), P, P, P, P, D, C.POINTER(Blob))

    def verify_broker(self, expected_owner):
        require(self.owner == expected_owner, 'H6_STORE_BROKER_OWNER_DRIFT')
        token = self.H()
        self.check(self.OpenProcessToken, self.GetCurrentProcess(), 8, C.byref(token))
        try:
            def read(kind):
                n = self.D()
                self.GetTokenInformation(token, kind, None, 0, C.byref(n))
                require(0 < n.value <= 65536, 'H6_STORE_TOKEN_SIZE')
                buf = C.create_string_buffer(n.value)
                self.check(self.GetTokenInformation, token, kind, buf, n, C.byref(n))
                return buf
            user = read(1)
            require(self.sid(C.cast(user, C.POINTER(self.P)).contents.value) == expected_owner,
                    'H6_STORE_BROKER_OWNER_DRIFT')
            require(C.cast(read(29), C.POINTER(self.D)).contents.value == 0 and
                    C.cast(read(20), C.POINTER(self.D)).contents.value == 0,
                    'H6_STORE_BROKER_NOT_UNELEVATED_DESKTOP')
            integrity = read(25)
            require(self.sid(C.cast(integrity, C.POINTER(self.P)).contents.value) == _MEDIUM,
                    'H6_STORE_BROKER_INTEGRITY')
        finally:
            self.check(self.CloseHandle, token)

    def verify_drive(self, root):
        require(self.GetDriveTypeW(str(root.anchor)) == 3, 'H6_STORE_NOT_FIXED_DISK')

    def verify_path(self, handle, path):
        buf = C.create_unicode_buffer(32768)
        n = self.GetFinalPathNameByHandleW(handle, buf, len(buf), 0)
        require(0 < n < len(buf) and buf.value.startswith('\\\\?\\'), 'H6_STORE_FINAL_PATH')
        require(ntpath.normcase(buf.value[4:]) == ntpath.normcase(str(path)), 'H6_STORE_FINAL_PATH_DRIFT')

    @contextmanager
    def open(self, path, *, directory):
        # OPEN_EXISTING; read only; no share-delete, no file share-write.
        # Reject reparse points themselves, never resolve them implicitly.
        handle = self.CreateFileW(str(path), 0x00020080 if directory else 0x00120089,
                    3 if directory else 1, None, 3,
                    0x00200000 | (0x02000000 if directory else 0), None)
        require(handle not in (None, 0, C.c_void_p(-1).value), 'H6_STORE_OPEN_FAILED')
        try:
            self.not_inheritable(handle)
            self.verify_path(handle, path)
            self.snapshot(handle, directory=directory)
            yield handle
        finally:
            self.check(self.CloseHandle, handle)

    def snapshot(self, handle, *, directory):
        self.not_inheritable(handle)
        require(self.GetFileType(handle) == 1, 'H6_STORE_NOT_DISK')
        info = self.Info(); self.check(self.GetFileInformationByHandle, handle, C.byref(info))
        require(not info.attrs & 0x400 and bool(info.attrs & 0x10) == directory,
                'H6_STORE_REPARSE_OR_TYPE')
        size = (info.size_high << 32) | info.size_low
        if not directory:
            require(info.links == 1 and 0 < size <= MAX_BLOB, 'H6_STORE_LINK_OR_SIZE')
        return (info.volume, info.index_high, info.index_low, info.attrs, info.links,
                size, info.written.dwHighDateTime, info.written.dwLowDateTime)

    def verify_policy(self, handle, owner):
        sd = self.P(); W, D, B, P = self.W, self.D, self.B, self.P
        try:
            # SE_FILE_OBJECT=1, OWNER | DACL | LABEL. No full SACL privilege.
            rc = self.GetSecurityInfo(handle, 1, 0x15, None, None, None, None, C.byref(sd))
            require(rc == 0 and bool(sd), 'H6_STORE_DESCRIPTOR_UNAVAILABLE')
            control = W.WORD(); rev = D(); observed = P(); defaulted = B()
            self.check(self.GetSecurityDescriptorControl, sd, C.byref(control), C.byref(rev))
            require(rev.value == 1, 'H6_STORE_DESCRIPTOR_REVISION')
            self.check(self.GetSecurityDescriptorOwner, sd, C.byref(observed), C.byref(defaulted))
            def acl(getter):
                present = B(); ptr = P(); default = B()
                self.check(getter, sd, C.byref(present), C.byref(ptr), C.byref(default))
                require(present.value and bool(ptr) and self.IsValidAcl(ptr), 'H6_STORE_ACL_INVALID')
                size = int.from_bytes(C.string_at(ptr, 8)[2:4], 'little')
                require(8 <= size <= 65535, 'H6_STORE_ACL_SIZE')
                return decode_acl(C.string_at(ptr, size))
            verify_key_descriptor(owner, observed_owner=self.sid(observed), control=control.value,
                    dacl=acl(self.GetSecurityDescriptorDacl), label=acl(self.GetSecurityDescriptorSacl))
        finally:
            if sd:
                require(not bool(self.LocalFree(sd)), 'H6_STORE_DESCRIPTOR_FREE')

    def read(self, handle, size):
        require(0 < size <= MAX_BLOB, 'H6_STORE_LINK_OR_SIZE')
        buf = C.create_string_buffer(size + 1); received = self.D()
        self.check(self.ReadFile, handle, buf, size + 1, C.byref(received), None)
        require(received.value == size, 'H6_STORE_READ_DRIFT')
        return buf.raw[:size]

    def unprotect(self, ciphertext):
        raw = (C.c_ubyte * len(ciphertext)).from_buffer_copy(ciphertext)
        src = self.Blob(len(ciphertext), raw); dst = self.Blob()
        try:
            self.check(self.CryptUnprotectData, C.byref(src), None, None, None, None, 1, C.byref(dst))
            require(bool(dst.pbData) and dst.cbData == len(KEY_MAGIC) + KEY_BYTES, 'H6_STORE_DPAPI_SIZE')
            return C.string_at(dst.pbData, dst.cbData)
        finally:
            C.memset(raw, 0, len(raw))
            if dst.pbData:
                if 0 < dst.cbData <= MAX_BLOB:
                    C.memset(dst.pbData, 0, dst.cbData)
                require(not bool(self.LocalFree(C.cast(dst.pbData, self.H))), 'H6_STORE_DPAPI_FREE')


def load_owner_key(*, root, expected_owner_sid, expected_blob_sha256):
    """Return 32 bytes ONLY to the trusted broker; never log or serialize them.

    Requires an existing separately provisioned protected store. All path,
    handle, descriptor and ciphertext checks precede returning a key. This
    candidate never creates files or falls back to environment/default keys.
    """
    require(sys.platform == 'win32' and C.sizeof(C.c_void_p) == 8, 'H6_STORE_WINDOWS64_REQUIRED')
    path = _root(root)
    owner = _sid(expected_owner_sid, 'S-1-5-21', 4)
    require(type(expected_blob_sha256) is str and
            re.fullmatch(r'[0-9a-f]{64}', expected_blob_sha256), 'H6_STORE_PIN_REQUIRED')
    native = _NativeOwnerStore()
    native.verify_broker(owner); native.verify_drive(path)
    with ExitStack() as stack:
        directories = [(p, stack.enter_context(native.open(p, directory=True)))
                       for p in (*reversed(path.parents), path)]
        root_handle = directories[-1][1]
        native.verify_policy(root_handle, owner)
        key_path = path / KEY_FILE
        key_handle = stack.enter_context(native.open(key_path, directory=False))
        native.verify_policy(key_handle, owner)
        before = native.snapshot(key_handle, directory=False)
        ciphertext = native.read(key_handle, before[5])
        require(type(ciphertext) is bytes and len(ciphertext) == before[5] and
                hmac.compare_digest(hashlib.sha256(ciphertext).hexdigest(), expected_blob_sha256),
                'H6_STORE_CIPHERTEXT_PIN_MISMATCH')
        key = _decode_key(native.unprotect(ciphertext))
        native.verify_broker(owner)
        for p, handle in directories:
            native.verify_path(handle, p); native.snapshot(handle, directory=True)
        native.verify_path(key_handle, key_path)
        native.verify_policy(root_handle, owner); native.verify_policy(key_handle, owner)
        require(native.snapshot(key_handle, directory=False) == before, 'H6_STORE_FILE_DRIFT')
    return key
