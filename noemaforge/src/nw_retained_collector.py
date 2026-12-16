"""Broker-local Windows retained snapshot candidate for NEC Integrity Core.

Reuses the existing OWNER/SYSTEM guard policy. This is intentionally NOT an
independent-witness access policy: it neither grants a different SID access
nor proves the all-writer barrier or SQLite's internal handle identity.
No provisioning, repair, dispatch, ACL changes or remote transport.
"""
from contextlib import contextmanager, ExitStack, closing
import ctypes as C
from dataclasses import dataclass
import os
from pathlib import PureWindowsPath
import re
import sqlite3
import threading

import nw_rollback_snapshot as snapshot
import windows_canonical_db_guard as dbguard
import windows_claim_guard as claimguard

LEDGER = 'events.jsonl'
_CLAIM = re.compile(r'[a-z0-9][a-z0-9_-]{0,79}\.claim\.json')
_CHUNK = 64 * 1024


def need(ok, code):
    if not ok:
        raise ValueError(code)


@dataclass(frozen=True)
class LedgerPin:
    directory: str
    owner: str
    volume: int
    directory_index: int
    file_index: int

    def __post_init__(self):
        # Reuse the exact existing directory identity policy.
        claimguard.ClaimPin(self.directory, self.owner, self.volume, self.directory_index)
        need(type(self.file_index) is int and 0 < self.file_index <= 0xffffffffffffffff
             and self.file_index != self.directory_index, 'COLLECTOR_LEDGER_PIN')


@dataclass(frozen=True)
class CollectorPins:
    database: dbguard.DbPin
    ledger: LedgerPin
    claims: claimguard.ClaimPin

    def __post_init__(self):
        need(type(self.database) is dbguard.DbPin and type(self.ledger) is LedgerPin
             and type(self.claims) is claimguard.ClaimPin, 'COLLECTOR_PINS')
        need(self.database.owner == self.ledger.owner == self.claims.owner, 'COLLECTOR_OWNER_SCOPE')
        roots = [dbguard.directory_path(x.directory) for x in (self.database, self.ledger, self.claims)]
        need(all(a != b and a not in b.parents and b not in a.parents
                 for i, a in enumerate(roots) for b in roots[i+1:]), 'COLLECTOR_ROOT_OVERLAP')
        identities = [(self.database.volume, self.database.file_index),
                      (self.ledger.volume, self.ledger.directory_index),
                      (self.ledger.volume, self.ledger.file_index),
                      (self.claims.volume, self.claims.directory_index)]
        need(len(set(identities)) == len(identities), 'COLLECTOR_PIN_ALIAS')


class _NativeCollector(claimguard._NativeClaim):
    """Existing read-only share policy; exact bounded byte reads on retained handles."""
    def size(self, handle):
        info = self.Info()
        self.check(self.GetFileInformationByHandle, handle, C.byref(info))
        return (info.size_high << 32) | info.size_low

    def read_exact(self, handle, expected, limit):
        need(type(expected) is int and 0 <= expected <= limit, 'COLLECTOR_FILE_SIZE')
        need(self.size(handle) == expected, 'COLLECTOR_SIZE_DRIFT')
        pos = C.c_int64()
        self.check(self.SetFilePointerEx, handle, 0, C.byref(pos), 0)
        need(pos.value == 0, 'COLLECTOR_SEEK')
        data = bytearray()
        while len(data) < expected:
            count = min(_CHUNK, expected-len(data))
            buf = C.create_string_buffer(count); received = self.D()
            self.check(self.ReadFile, handle, buf, count, C.byref(received), None)
            need(0 < received.value <= count, 'COLLECTOR_READ_SIZE')
            data.extend(buf.raw[:received.value])
        need(self.size(handle) == expected, 'COLLECTOR_SIZE_DRIFT')
        return bytes(data)

    def names(self, root):
        # Retained root handles and repeated name/identity checks surround
        # this bounded enumeration. The caller must enforce writer exclusion;
        # scandir alone is not a trusted handle-relative inventory primitive.
        names = []
        with os.scandir(str(root)) as entries:
            for entry in entries:
                need(len(names) < snapshot.MAX_CLAIMS, 'COLLECTOR_CLAIM_COUNT')
                names.append(entry.name)
        return tuple(names)


def _names(native, root):
    values = native.names(root)
    need(type(values) is tuple and len(values) <= snapshot.MAX_CLAIMS and
         all(type(x) is str and _CLAIM.fullmatch(x) for x in values), 'COLLECTOR_CLAIM_NAMES')
    need(len(set(values)) == len(values), 'COLLECTOR_CLAIM_NAMES')
    return tuple(sorted(values))


@dataclass(frozen=True)
class _RetainedFile:
    path: PureWindowsPath
    handle: object
    identity: dbguard.Identity
    raw: bytes
    limit: int


def _retain_file(stack, native, *, path, owner, volume, limit, expected_identity=None, nonempty=False):
    # open_claim uses OPEN_EXISTING, no final reparse, FILE_SHARE_READ only.
    handle = stack.enter_context(native.open_claim(path))
    identity = native.identity(handle, path, directory=False)
    need(type(identity) is dbguard.Identity and identity.volume == volume and not identity.directory,
         'COLLECTOR_FILE_IDENTITY')
    need(expected_identity is None or identity == expected_identity, 'COLLECTOR_FILE_PIN_DRIFT')
    dbguard.verify_descriptor(owner, native.descriptor(handle), directory=False)
    size = native.size(handle)
    need(type(size) is int and int(nonempty) <= size <= limit, 'COLLECTOR_FILE_SIZE')
    raw = native.read_exact(handle, size, limit)
    need(type(raw) is bytes and len(raw) == size, 'COLLECTOR_READ_SIZE')
    return _RetainedFile(path, handle, identity, raw, limit)


def _recheck_file(native, owner, entry):
    def check(handle):
        need(native.identity(handle, entry.path, directory=False) == entry.identity,
             'COLLECTOR_FILE_IDENTITY_DRIFT')
        dbguard.verify_descriptor(owner, native.descriptor(handle), directory=False)
        need(native.read_exact(handle, len(entry.raw), entry.limit) == entry.raw,
             'COLLECTOR_CONTENT_DRIFT')
    check(entry.handle)
    checked = False
    with native.open_claim(entry.path) as again:
        check(again)
        checked = True
    need(checked, 'COLLECTOR_SCOPE_SUPPRESSED')


@contextmanager
def _read_only_db(path):
    # Existing file only. Do not initialize schema, journal, or create a DB.
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True,
                                isolation_level=None, timeout=5)) as conn:
        dbs = conn.execute('PRAGMA database_list').fetchall()
        need(len(dbs) == 1 and dbs[0][1] == 'main' and PureWindowsPath(dbs[0][2]) == path,
             'COLLECTOR_DATABASE_PATH')
        conn.execute('PRAGMA query_only=ON')
        need(conn.execute('PRAGMA query_only').fetchone() == (1,) and
             conn.execute('PRAGMA journal_mode').fetchone() == ('wal',), 'COLLECTOR_DATABASE_READ_ONLY')
        yield conn


def _capture(pins, native, verify_barrier, open_db):
    """Private composition seam for native policy tests; no request inputs."""
    def barrier():
        need(verify_barrier() is True, 'COLLECTOR_BARRIER_REQUIRED')
    barrier()
    owner = pins.database.owner
    ledger_root = dbguard.directory_path(pins.ledger.directory)
    claim_root = dbguard.directory_path(pins.claims.directory)
    db_path = dbguard.directory_path(pins.database.directory)/dbguard.DB
    completed = False
    with ExitStack() as stack:
        # Reuse existing root/ancestor and DB/WAL metadata checks without
        # changing the owner-only ACL policy. ClaimGuard here retains roots
        # only; the complete inventory is retained below, not one claim.
        db = stack.enter_context(dbguard._Guard(pins.database, native))
        ledger_dir = claimguard._ClaimGuard(claimguard.ClaimPin(
            pins.ledger.directory, owner, pins.ledger.volume, pins.ledger.directory_index), native)
        stack.callback(ledger_dir.close)
        claim_dir = claimguard._ClaimGuard(pins.claims, native)
        stack.callback(claim_dir.close)
        ledger = _retain_file(stack, native, path=ledger_root/LEDGER, owner=owner,
                              volume=pins.ledger.volume, limit=snapshot.MAX_STATE_BYTES,
                              expected_identity=dbguard.Identity(pins.ledger.volume, pins.ledger.file_index, False))
        names = _names(native, claim_root)
        claims = [_retain_file(stack, native, path=claim_root/name, owner=owner,
                              volume=pins.claims.volume, limit=snapshot.MAX_CLAIM_BYTES,
                              nonempty=True) for name in names]
        # No aliases to the ledger or canonical DB, nor to another claim.
        identities = [x.identity for x in [ledger, *claims]]
        identities.append(dbguard.Identity(pins.database.volume, pins.database.file_index, False))
        need(len(set(identities)) == len(identities), 'COLLECTOR_FILE_ALIAS')
        # Do not let opening a reader create missing WAL/SHM sidecars.
        db.verify_active()
        db_completed = False
        with open_db(db_path) as conn:
            need(type(conn) is sqlite3.Connection and not conn.in_transaction and
                 conn.execute('PRAGMA query_only').fetchone() == (1,) and
                 conn.execute('PRAGMA journal_mode').fetchone() == ('wal',), 'COLLECTOR_DATABASE_READ_ONLY')
            db.verify_active()
            conn.execute('BEGIN')
            try:
                result = snapshot.collect(conn, ledger_bytes=ledger.raw,
                                          claims=tuple((x.path.name, x.raw) for x in claims))
                barrier()
                db.verify_active(); ledger_dir.verify(); claim_dir.verify()
                need(_names(native, claim_root) == names, 'COLLECTOR_INVENTORY_DRIFT')
                for entry in [ledger, *claims]:
                    _recheck_file(native, owner, entry)
                need(_names(native, claim_root) == names, 'COLLECTOR_INVENTORY_DRIFT')
                # Compare the same consistent SQLite observation again while
                # retaining all source handles. This does not detect other
                # writers outside the promised all-writer barrier.
                need(snapshot.database_digest(conn) == result.database_sha256,
                     'COLLECTOR_DATABASE_DRIFT')
                db.verify_active(); ledger_dir.verify(); claim_dir.verify()
                barrier()
            finally:
                conn.execute('ROLLBACK')
            db_completed = True
        need(db_completed, 'COLLECTOR_SCOPE_SUPPRESSED')
        completed = True
    need(completed, 'COLLECTOR_SCOPE_SUPPRESSED')
    barrier()
    return result


class WindowsRetainedCollector:
    """Fixed owner-local pins and barrier verifier; callable by trusted code only.

    Cannot be used as evidence of independent witness access: current guards
    require the broker/owner token and OWNER/SYSTEM-only descriptors. Any
    separate reader principal and WAL/SHM access policy need separate review.
    """
    def __init__(self, *, pins, verify_barrier):
        need(type(pins) is CollectorPins and callable(verify_barrier), 'COLLECTOR_PINS')
        self._pins, self._verify_barrier = pins, verify_barrier
        self._lock = threading.Lock(); self._faulted = False

    def __call__(self):
        with self._lock:
            need(not self._faulted, 'COLLECTOR_UNAVAILABLE')
            try:
                return _capture(self._pins, _NativeCollector(), self._verify_barrier, _read_only_db)
            except BaseException:
                self._faulted = True
                raise
