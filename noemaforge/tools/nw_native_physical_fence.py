"""Trusted broker bridge to the canonical physical fence.

The path pin is configuration, not ACL or rollback attestation. The actual
OsAttestor must establish and preserve protected local canonical state. This
module refuses missing/changed paths, opens only an existing DB, does not
provision storage, and never reconstructs a lost in-memory ticket.
"""
from dataclasses import dataclass
from pathlib import Path
import sqlite3
import os
import stat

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


class BrokerPhysicalFence:
    """One retained DB connection and unexported one-use fence ticket."""
    def __init__(self, *, pin, scope):
        require(type(pin) is PhysicalLeasePin and type(scope) is FenceScope and
                (pin.lease_id, pin.owner, pin.task_id) == (scope.lease_id, scope.owner, scope.task_id),
                'physical_fence_pin_scope')
        self._path = Path(pin.database); self._identity = _identity(self._path)
        self._conn = sqlite3.connect(self._path.as_uri()+'?mode=rw', uri=True, timeout=5)
        self._ticket = None
        try:
            self._conn.execute('PRAGMA synchronous=FULL')
            self._check_path()
            self._ticket = reserve(self._conn, scope=scope)
            self._check_path()
        except BaseException:
            self.close(); raise

    def _check_path(self):
        require(self._conn is not None and _identity(self._path) == self._identity,
                'physical_fence_database_drift')

    def verify(self, *, bound):
        self._check_path()
        verify(self._conn, ticket=self._ticket, bound=bound)
        self._check_path()

    def bind_root(self, root):
        from nw_windows_job_witness import RootObservation
        require(type(root) is RootObservation, 'physical_fence_root_observation_required')
        self._check_path()
        bind_root(self._conn, ticket=self._ticket, pid=root.pid, creation_ticks=root.creation_ticks)
        self._check_path()

    def complete(self, drain):
        from nw_windows_job_witness import DrainObservation
        require(type(drain) is DrainObservation and drain.status == 'ROOT_AND_JOB_DRAIN_OBSERVED_NO_DISPATCH',
                'physical_fence_drain_observation_required')
        self._check_path()
        complete(self._conn, ticket=self._ticket, pid=drain.pid, creation_ticks=drain.creation_ticks,
                 exit_code=drain.exit_code, total=drain.total, terminated=drain.terminated)
        self._check_path()
        self._ticket = None

    def close(self):
        # Closing/restarting never clears the durable reservation.
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        self._ticket = None
