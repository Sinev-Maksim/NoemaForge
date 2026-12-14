"""Trusted broker bridge to the canonical physical fence.

The optional explicit DB guard is a metadata boundary, not a full attestor.
The actual OsAttestor must still establish protected canonical state, exclude
legacy/direct writers and provide rollback protection. This
module refuses missing/changed paths, opens only an existing DB, does not
provision storage, and never reconstructs a lost in-memory ticket.
"""
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import os
import stat
import uuid

from pipeline_lease_physical import (FenceScope, reserve, bind_root, verify,
                                     complete, require)


@dataclass(frozen=True)
class PhysicalLeasePin:
    database: str
    lease_id: str
    owner: str
    task_id: str

    def __post_init__(self):
        require(type(self.database) is str and 0 < len(self.database) <= 1024,
                'physical_fence_database_pin_required')
        # Scope fields are validated by the exact FenceScope constructor.
        FenceScope(self.lease_id, self.owner, self.task_id, 'validation',
                   'implementer', '0'*64, '0'*64, '0'*64)


def _identity(path):
    require(path.is_absolute() and '..' not in path.parts and path.name == 'pipeline_registry.sqlite',
            'physical_fence_database_path')
    if os.name == 'nt':
        require(len(path.drive) == 2 and path.drive[1] == ':' and
                all(':' not in part for part in path.parts[1:]),
                'physical_fence_database_local_path')
    for q in (path, *path.parents):
        st = q.lstat()
        require(not stat.S_ISLNK(st.st_mode) and not getattr(st, 'st_file_attributes', 0) & 0x400,
                'physical_fence_database_reparse')
        require(stat.S_ISREG(st.st_mode) if q == path else stat.S_ISDIR(st.st_mode),
                'physical_fence_database_type')
    st = path.stat()
    require(st.st_nlink == 1 and st.st_ino > 0, 'physical_fence_database_identity')
    return st.st_dev, st.st_ino


def _guard_matches(pin, path):
    from windows_canonical_db_guard import DbPin, DB
    return type(pin) is DbPin and Path(pin.directory)/DB == path


class BrokerPhysicalFence:
    """Retained SQLite connection, optional strict metadata guard and one-use ticket.

    Legacy unguarded mode is for existing diagnostic callers only. No fallback
    from strict mode. A precommit metadata check is not atomic with the OS or
    protection against same-SID writers. No recovery of a lost ticket.
    """
    def __init__(self, *, pin, scope, guard_pin=None, transition_client=None):
        require(type(pin) is PhysicalLeasePin and type(scope) is FenceScope and
                (pin.lease_id, pin.owner, pin.task_id) == (scope.lease_id, scope.owner, scope.task_id),
                'physical_fence_pin_scope')
        self._path = Path(pin.database); self._identity = _identity(self._path)
        self._conn = self._ticket = self._guard = None
        self._strict = guard_pin is not None; self._faulted = False
        self._transitions = transition_client
        if transition_client is not None:
            from nw_witnessed_transitions import WitnessedTransitions
            require(self._strict and type(transition_client) is WitnessedTransitions,
                    'physical_fence_witness_guard_required')
        try:
            if self._strict:
                from windows_canonical_db_guard import retain_db_guard
                require(_guard_matches(guard_pin, self._path), 'physical_fence_guard_path_mismatch')
                # Verify directory/DB and any existing sidecars before opening SQL.
                self._guard = retain_db_guard(guard_pin)
            self._conn = sqlite3.connect(self._path.as_uri()+'?mode=rw', uri=True, timeout=5)
            self._conn.execute('PRAGMA synchronous=FULL')
            if self._strict:
                require(self._conn.execute('PRAGMA journal_mode').fetchone()==('wal',),
                        'physical_fence_guard_wal_required')
                # Materialize the WAL/SHM pair via a read, not a lease mutation.
                self._conn.execute('SELECT name FROM sqlite_master LIMIT 1').fetchall()
                rows=self._conn.execute('PRAGMA database_list').fetchall()
                require(len(rows)==1 and rows[0][1]=='main' and Path(rows[0][2])==self._path,
                        'physical_fence_guard_sqlite_path')
            self._run(reserve, scope=scope)
        except BaseException:
            self.close(); raise

    def _check_path(self):
        require(self._conn is not None and not self._faulted and _identity(self._path) == self._identity,
                'physical_fence_database_drift')
        if self._strict:
            require(self._guard is not None,'physical_fence_guard_required')
            self._guard.verify_active()
            require(self._conn.execute('PRAGMA journal_mode').fetchone()==('wal',) and
                    self._conn.execute('PRAGMA synchronous').fetchone()[0]>=2,
                    'physical_fence_guard_wal_required')

    def _run(self, operation, *, closing=False, **kwargs):
        try:
            self._check_path()
            if self._transitions is not None:
                # Explicit candidate mode only. No fallback to a legacy write
                # if the witness is unavailable or has an uncertain PREPARE.
                if operation is verify:
                    result=self._transitions.verify_fence(self._conn,checkpoint=self._check_path,**kwargs)
                else:
                    dispatch={reserve:self._transitions.reserve,bind_root:self._transitions.bind_root,
                              complete:self._transitions.complete}
                    result=dispatch[operation](self._conn,operation_id='fence-'+uuid.uuid4().hex,
                                               checkpoint=self._check_path,**kwargs)
            elif self._strict:
                result=operation(self._conn, checkpoint=self._check_path, **kwargs)
            else:
                result=operation(self._conn, **kwargs)
            # In strict completion the final check was inside the transaction;
            # never report a post-COMMIT observation as a rolled-back release.
            if not (closing and self._strict):self._check_path()
            if operation is reserve:self._ticket=result
            return result
        except BaseException:
            if self._strict:self._faulted=True
            raise

    def verify(self, *, bound):
        self._run(verify, ticket=self._ticket, bound=bound)

    def bind_root(self, root):
        from nw_windows_job_witness import RootObservation
        require(type(root) is RootObservation, 'physical_fence_root_observation_required')
        self._run(bind_root, ticket=self._ticket, pid=root.pid, creation_ticks=root.creation_ticks)

    def complete(self, drain):
        from nw_windows_job_witness import DrainObservation
        require(type(drain) is DrainObservation and drain.status == 'ROOT_AND_JOB_DRAIN_OBSERVED_NO_DISPATCH',
                'physical_fence_drain_observation_required')
        self._run(complete, closing=True, ticket=self._ticket, pid=drain.pid, creation_ticks=drain.creation_ticks,
                  exit_code=drain.exit_code, total=drain.total, terminated=drain.terminated)
        self._ticket = None

    def close(self):
        # Close SQLite before releasing the guard. Never clears a reservation.
        self._ticket = None
        try:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
            if self._guard is not None:
                self._guard.close()
                self._guard = None
        except BaseException:
            # Keep the guard if SQLite close failed; do not make a new session.
            self._faulted = True
            raise
