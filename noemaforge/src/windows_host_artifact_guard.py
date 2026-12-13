"""Independent read-only H1 witness for immutable staged executable/test files.

This component neither provisions policy nor authorizes a launch. Trusted pins
must be provided from outside the worker. ACL checks describe the exact objects,
not effective AppContainer access or isolation from unrestricted same-SID code.
The caller must hold the guard through the actual process/Job lifetime and
verify at critical boundaries. Native loader compatibility is not yet attested.
"""
from contextlib import ExitStack
import ctypes as C
from dataclasses import dataclass
import hashlib
import re

from windows_canonical_db_guard import (Descriptor, Identity, FULL, SYSTEM, MEDIUM,
                                         directory_path, owner_sid)
from windows_claim_guard import _NativeClaim

RX = 0x001200A9  # FILE_GENERIC_READ | FILE_GENERIC_EXECUTE, no write/delete
MAX_BYTES = 512 * 1024 * 1024
CHUNK = 65536


def need(ok, code):
    if not ok:
        raise ValueError(code)


def role_sid(value):
    need(type(value) is str and re.fullmatch(r'S-1-15-2(?:-[0-9]{1,10}){7}', value),
         'ARTIFACT_ROLE_SID')
    need(all(str(int(x)) == x and int(x) <= 0xffffffff for x in value.split('-')[4:]),
         'ARTIFACT_ROLE_SID')
    return value


@dataclass(frozen=True)
class ArtifactPin:
    path: str
    owner: str
    volume: int
    parent_index: int
    file_index: int
    size: int
    sha256: str
    readers: tuple

    def __post_init__(self):
        path = directory_path(self.path)
        directory_path(str(path.parent)); owner_sid(self.owner)
        need(type(self.volume) is int and 0 <= self.volume <= 0xffffffff and
             all(type(n) is int and 0 < n <= 0xffffffffffffffff
                 for n in (self.parent_index, self.file_index)) and
             self.parent_index != self.file_index, 'ARTIFACT_IDENTITY_PIN')
        need(type(self.size) is int and 0 < self.size <= MAX_BYTES and
             type(self.sha256) is str and re.fullmatch(r'[0-9a-f]{64}', self.sha256),
             'ARTIFACT_CONTENT_PIN')
        need(type(self.readers) is tuple and 1 <= len(self.readers) <= 2 and
             all(role_sid(s) == s for s in self.readers) and
             len(set(self.readers)) == len(self.readers), 'ARTIFACT_READERS_PIN')


def verify_artifact_descriptor(pin, observed, *, directory):
    need(type(pin) is ArtifactPin and type(observed) is Descriptor and
         observed.owner == pin.owner, 'ARTIFACT_OWNER_DRIFT')
    need(type(observed.control) is int and observed.control & 0x14 == 0x14,
         'ARTIFACT_DESCRIPTOR_CONTROL')
    need(type(observed.dacl) is tuple and len(observed.dacl) == 2 + len(pin.readers),
         'ARTIFACT_DACL_DRIFT')
    def aces(flags):
        return {(0, flags, FULL, SYSTEM), (0, flags, FULL, pin.owner)} | {
            (0, flags, RX, sid) for sid in pin.readers}
    if directory:
        need(observed.control & 0x1000 and set(observed.dacl) == aces(3),
             'ARTIFACT_DIRECTORY_DACL')
        # Unlike private claim/DB roots, these objects must permit low-integrity
        # readers: medium NO_WRITE_UP, no NO_READ_UP or NO_EXECUTE_UP.
        need(observed.label == ((17, 3, 1, MEDIUM),), 'ARTIFACT_DIRECTORY_MIC')
    else:
        explicit = set(observed.dacl) == aces(0)
        inherited = set(observed.dacl) == aces(16)
        observed_variant = (observed.control == 0x8814 and explicit and
                            observed.label == ((17, 16, 1, MEDIUM),))
        need((bool(observed.control & 0x1000) and explicit) or
             (not observed.control & 0x1000 and inherited) or observed_variant,
             'ARTIFACT_FILE_DACL')
        need(observed.label in (((17, 0, 1, MEDIUM),), ((17, 16, 1, MEDIUM),)),
             'ARTIFACT_FILE_MIC')


def hash_exact(read, expected_size):
    """Hash exactly one bounded object; short reads, extra bytes fail closed."""
    need(type(expected_size) is int and 0 < expected_size <= MAX_BYTES,
         'ARTIFACT_CONTENT_PIN')
    h = hashlib.sha256(); remaining = expected_size
    while remaining:
        n = min(remaining, CHUNK); data = read(n)
        need(type(data) is bytes and 0 < len(data) <= n, 'ARTIFACT_READ_SIZE')
        h.update(data); remaining -= len(data)
    tail = read(1)
    need(type(tail) is bytes and tail == b'', 'ARTIFACT_SIZE_DRIFT')
    return h.hexdigest()


class _NativeArtifact(_NativeClaim):
    # Reuse the qualified noninheritable, OPEN_EXISTING, read-only handle
    # with FILE_SHARE_READ only. No path-based read or writable mapping.
    def hash_artifact(self, handle, expected_size):
        def size():
            info = self.Info(); self.check(self.GetFileInformationByHandle, handle, C.byref(info))
            return (info.size_high << 32) | info.size_low
        need(size() == expected_size, 'ARTIFACT_SIZE_DRIFT')
        pos = C.c_int64(); self.check(self.SetFilePointerEx, handle, 0, C.byref(pos), 0)
        need(pos.value == 0, 'ARTIFACT_SEEK')
        def read(n):
            buf = C.create_string_buffer(n); received = self.D()
            self.check(self.ReadFile, handle, buf, n, C.byref(received), None)
            need(received.value <= n, 'ARTIFACT_READ_SIZE')
            return buf.raw[:received.value]
        digest = hash_exact(read, expected_size)
        need(size() == expected_size, 'ARTIFACT_SIZE_DRIFT')
        return digest


class _ArtifactGuard:
    def __init__(self, pin, native):
        need(type(pin) is ArtifactPin, 'ARTIFACT_PIN_REQUIRED')
        self.pin = pin; self.n = native; self.path = directory_path(pin.path)
        self._stack = ExitStack(); self._ancestors = []; self._file = None
        self.closed = False; self.faulted = False
        try:
            self._check_broker()
            for path in reversed(self.path.parents):
                handle = self._stack.enter_context(native.open(path, directory=True))
                identity = native.identity(handle, path, directory=True)
                need(identity.volume == pin.volume, 'ARTIFACT_VOLUME_DRIFT')
                self._ancestors.append((path, handle, identity))
            need(self._ancestors[-1][2] == Identity(pin.volume, pin.parent_index, True),
                 'ARTIFACT_PARENT_PIN_DRIFT')
            self._file = self._stack.enter_context(native.open_claim(self.path))
            self.verify()
        except BaseException:
            self.close(); raise

    def _check_broker(self):
        self.n.broker(self.pin.owner)
        need(self.n.volume(self.path) == self.pin.volume, 'ARTIFACT_VOLUME_DRIFT')

    def _check_file(self, handle):
        need(self.n.identity(handle, self.path, directory=False) ==
             Identity(self.pin.volume, self.pin.file_index, False), 'ARTIFACT_FILE_PIN_DRIFT')
        verify_artifact_descriptor(self.pin, self.n.descriptor(handle), directory=False)

    def verify(self):
        need(not self.closed and not self.faulted, 'ARTIFACT_GUARD_UNAVAILABLE')
        try:
            self._check_broker()
            for path, handle, identity in self._ancestors:
                need(self.n.identity(handle, path, directory=True) == identity,
                     'ARTIFACT_ANCESTOR_DRIFT')
                with self.n.open(path, directory=True) as again:
                    need(self.n.identity(again, path, directory=True) == identity,
                         'ARTIFACT_NAME_DRIFT')
                    if path == self.path.parent:
                        verify_artifact_descriptor(self.pin, self.n.descriptor(handle), directory=True)
                        verify_artifact_descriptor(self.pin, self.n.descriptor(again), directory=True)
            self._check_file(self._file)
            with self.n.open_claim(self.path) as again:
                self._check_file(again)
                need(self.n.hash_artifact(self._file, self.pin.size) == self.pin.sha256,
                     'ARTIFACT_CONTENT_DRIFT')
                # Revalidate identities and policy after reading the bytes.
                self._check_file(again); self._check_file(self._file)
            path, handle, identity = self._ancestors[-1]
            need(self.n.identity(handle, path, directory=True) == identity, 'ARTIFACT_ANCESTOR_DRIFT')
            verify_artifact_descriptor(self.pin, self.n.descriptor(handle), directory=True)
            self._check_broker()
        except BaseException:
            self.faulted = True; raise

    def close(self):
        self.closed = True; self._stack.close()

    def __enter__(self):
        need(not self.closed and not self.faulted, 'ARTIFACT_GUARD_UNAVAILABLE'); return self

    def __exit__(self, *_):
        self.close()


def retain_artifact_guard(pin):
    """Native read-only observation, never a provisioning or permission API."""
    need(type(pin) is ArtifactPin, 'ARTIFACT_PIN_REQUIRED')
    return _ArtifactGuard(pin, _NativeArtifact())


BASELINE_REL = ('noemaforge', 'tests', 'test_windows_native_toolproxy_ipc.py')


def _separate(a, b):
    return a != b and a not in b.parents and b not in a.parents


@dataclass(frozen=True)
class RuntimeArtifactPins:
    """Broker configuration for the existing IPC task's two CLIs and test.

    This is a scope validator, not a way to infer trusted pins from workers.
    Exact pinned CLI hashes/sizes are checked against the fixed launch plan
    when selecting the current role. The round independently binds the test
    hash before reservation. All three are independently provisioned pins.
    """
    implementer: ArtifactPin
    reviewer: ArtifactPin
    baseline: ArtifactPin

    def __post_init__(self):
        pins = (self.implementer, self.reviewer, self.baseline)
        need(all(type(p) is ArtifactPin for p in pins), 'ARTIFACT_RUNTIME_PINS_REQUIRED')
        need(len({p.owner for p in pins}) == 1, 'ARTIFACT_RUNTIME_OWNER')
        need(len(self.implementer.readers) == len(self.reviewer.readers) == 1 and
             self.implementer.readers != self.reviewer.readers and
             set(self.baseline.readers) == set(self.implementer.readers + self.reviewer.readers),
             'ARTIFACT_RUNTIME_READERS')
        paths = tuple(directory_path(p.path) for p in pins)
        need(paths[0].name.lower() == 'claude.exe' and paths[1].name.lower() == 'codex.exe' and
             paths[2].name.lower() == BASELINE_REL[-1], 'ARTIFACT_RUNTIME_NAMES')
        need(all(_separate(p.parent, q.parent) for i,p in enumerate(paths) for q in paths[i+1:]) and
             len({(p.volume,p.file_index) for p in pins}) == 3 and
             len({(p.volume,p.parent_index) for p in pins}) == 3,
             'ARTIFACT_RUNTIME_ALIAS')

    @property
    def owner(self):
        return self.baseline.owner

    def check_protected_roots(self, *roots):
        paths = tuple(directory_path(root) for root in roots)
        need(all(_separate(directory_path(p.path).parent, root)
                 for p in (self.implementer,self.reviewer,self.baseline) for root in paths),
             'ARTIFACT_PROTECTED_ROOT_OVERLAP')

    def check_baseline(self, *, workspace, baseline_sha256):
        root = directory_path(str(workspace))
        need(directory_path(self.baseline.path) == root.joinpath(*BASELINE_REL) and
             self.baseline.sha256 == baseline_sha256, 'ARTIFACT_BASELINE_SCOPE')

    def select(self, *, role, exe_path, exe_size, exe_sha256, profiles, workspace,
               output_dir, ledger_root, scratch_dir, owner_home):
        """Match attestor binding to independently configured artifact pins."""
        need(role in ('implementer','reviewer'), 'ARTIFACT_RUNTIME_ROLE')
        need(type(profiles) is tuple and len(profiles)==2 and
             all(type(p) is tuple and len(p)==3 for p in profiles) and
             {p[0] for p in profiles}=={'implementer','reviewer'}, 'ARTIFACT_RUNTIME_PROFILES')
        by_role = {p[0]:(p[1], directory_path(p[2])) for p in profiles}
        need(by_role['implementer'][0] == self.implementer.readers[0] and
             by_role['reviewer'][0] == self.reviewer.readers[0], 'ARTIFACT_RUNTIME_READERS')
        active = self.implementer if role=='implementer' else self.reviewer
        need(directory_path(exe_path)==directory_path(active.path) and
             type(exe_size) is int and exe_size==active.size and exe_sha256==active.sha256,
             'ARTIFACT_EXECUTABLE_SCOPE')
        self.check_baseline(workspace=workspace,baseline_sha256=self.baseline.sha256)
        home = directory_path(owner_home)
        forbidden = tuple(directory_path(str(x)) for x in (output_dir,ledger_root,scratch_dir)) + (
            by_role['implementer'][1],by_role['reviewer'][1],home/'.claude',home/'.codex',home/'.claude.json')
        for p in (self.implementer,self.reviewer,self.baseline):
            parent=directory_path(p.path).parent
            need(parent!=home and parent not in home.parents and
                 all(_separate(parent,x) for x in forbidden), 'ARTIFACT_RUNTIME_ROOT_OVERLAP')
        root = directory_path(str(workspace))
        need(all(_separate(directory_path(p.path).parent,root) for p in (self.implementer,self.reviewer)),
             'ARTIFACT_RUNTIME_ROOT_OVERLAP')
        return (active,self.baseline)


class _RuntimeArtifactGuard:
    def __init__(self, pins):
        self._guards=[]; self.closed=False; self.faulted=False
        try:
            for pin in pins:
                self._guards.append(retain_artifact_guard(pin))
        except BaseException:
            self.close(); raise

    def verify(self):
        need(not self.closed and not self.faulted,'ARTIFACT_GUARD_UNAVAILABLE')
        try:
            for guard in self._guards: guard.verify()
        except BaseException:
            self.faulted=True;raise

    def close(self):
        # Attempt both independent closes even on one failure; keep failed
        # references for diagnosis; no implicit recovery or retry.
        if self.closed:return
        self.closed=True
        first=None
        for guard in reversed(self._guards):
            try:guard.close()
            except BaseException as exc:
                self.faulted=True
                if first is None:first=exc
        if first is not None:raise first


def retain_runtime_artifacts(pins, **scope):
    need(type(pins) is RuntimeArtifactPins,'ARTIFACT_RUNTIME_PINS_REQUIRED')
    return _RuntimeArtifactGuard(pins.select(**scope))
