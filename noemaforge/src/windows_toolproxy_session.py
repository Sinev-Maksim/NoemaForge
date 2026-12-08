"""Broker-only, one-shot diagnostic claim for a qualified deny-only connection.

The caller must own the accepted connection, retain process/job handles, and
invoke this only after the actual mutual HMAC handshake. A diagnostic match
is NOT a permission or a dispatch. The wire stays redacted and unchanged.
The lease DB, token records, epoch and code must be broker-protected; legacy
writers and handle delegation are not covered by this candidate.
"""
from contextlib import closing
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
import math
import re
import sqlite3
import threading
import time

import pipeline_lease_atomic as lease
import windows_toolproxy_ipc as ipc
import windows_toolproxy_preflight as preflight
from windows_toolproxy_role_boundary import RolePipeBoundary

MATCH = 'SESSION_CLAIMED_NO_DISPATCH'
CLAIM_KEY = 'nw_h5_diagnostic_claim_v1'
EVENT = 'llm_lease_diagnostic_claimed'
_MAX_FRAME = 4096


class _Reject(ValueError):
    pass


def _need(value, code):
    if not value:
        raise _Reject(code)


def _peer_snapshot(boundary):
    # These are host-owned fields of the exact qualified H55 boundary. Do not
    # construct a boundary or any of these values from a request/report.
    identity = boundary._identity
    _need(type(identity) is tuple and len(identity) == 2 and
          all(type(v) is int and v > 0 for v in identity), 'SESSION_PEER_INVALID')
    _need(type(boundary._digest) is str and
          re.fullmatch(r'[0-9a-f]{64}', boundary._digest), 'SESSION_PIPE_UNBOUND')
    ipc.validate_pipe_address(boundary._address)
    return (boundary._role, boundary._sid, identity, boundary._address, boundary._digest,
            boundary._process, boundary._job)


class BoundDenySession:
    """One accepted connection, one broker-bound scope, one diagnostic attempt.

    Successful claims survive a new session object/reconnection through the
    existing lease metadata and audit event. There is deliberately no general
    request sequence protocol: the qualified IPC handles one request per
    connection. A fresh diagnostic requires a fresh canonical lease ID.
    This class does not own or close the connection or OS handles.
    """
    def __init__(self, *, boundary, connection, scope, token, tokens_dir,
                 contracts_root, lease_db, ttl_seconds=10):
        if type(boundary) is not RolePipeBoundary or type(scope) is not preflight.BoundScope:
            raise ValueError('SESSION_TRUSTED_BINDING_REQUIRED')
        if (type(ttl_seconds) not in (int, float) or not 0 < ttl_seconds <= 30
                or not math.isfinite(ttl_seconds)):
            raise ValueError('SESSION_TTL_INVALID')
        self._deadline = time.monotonic() + ttl_seconds
        self._boundary, self._connection, self._scope = boundary, connection, scope
        self._peer = _peer_snapshot(boundary)
        self._handle = connection.fileno()
        _need(type(self._handle) is int and self._handle > 0, 'SESSION_HANDLE_INVALID')
        _need(self._peer[0] == scope.role, 'SESSION_ROLE_MISMATCH')
        self._state = dict(scope=scope, token=token, tokens_dir=tokens_dir,
                           contracts_root=contracts_root, lease_db=lease_db)
        self._used = False
        self._lock = threading.Lock()

    def _time(self):
        _need(time.monotonic() < self._deadline, 'SESSION_EXPIRED')

    def _verify_peer(self):
        self._time()
        _need(self._connection.fileno() == self._handle and
              _peer_snapshot(self._boundary) == self._peer, 'SESSION_PEER_DRIFT')
        _need(self._boundary.verify_connected(self._handle) is True, 'SESSION_PEER_REJECTED')
        _need(self._connection.fileno() == self._handle and
              _peer_snapshot(self._boundary) == self._peer, 'SESSION_PEER_DRIFT')
        self._time()

    def _check_state(self):
        self._time()
        _need(preflight.check_bound_state(**self._state) == preflight.MATCH,
              'SESSION_CANONICAL_STATE_REJECTED')
        self._time()

    def _claim(self):
        # Use the same writer transaction and canonical table as the tested
        # atomic lease candidate; never create a new database or lease here.
        db = preflight._plain(self._state['lease_db'])
        scope = self._scope
        with closing(sqlite3.connect(db.as_uri() + '?mode=rw', uri=True,
                                     timeout=1.0, isolation_level=None)) as conn:
            with lease._transaction(conn):
                self._verify_peer()
                self._check_state()
                now = datetime.now(timezone.utc)
                active, expired = lease._active_row(conn, now)
                _need(active is not None and not expired and
                      (active['lease_id'], active['owner'], active['task_id']) ==
                      (scope.lease_id, scope.lease_owner, scope.task_id), 'SESSION_LEASE_CHANGED')
                metadata = active['metadata']
                # Either surviving copy is enough to deny a repeat. Malformed
                # JSON in a matching event fails closed via SQLite error.
                prior = conn.execute(
                    "SELECT 1 FROM events WHERE run_id='_runtime' AND event_type=? "
                    "AND json_extract(payload,'$.lease_id')=? LIMIT 1",
                    (EVENT, scope.lease_id)).fetchone()
                _need(CLAIM_KEY not in metadata and prior is None, 'SESSION_LEASE_REPLAY')
                # No bearer token, raw args, SID or handle values are persisted.
                digest = hashlib.sha256(json.dumps(
                    {'scope': asdict(scope), 'peer': self._peer[:5]},
                    sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
                metadata[CLAIM_KEY] = {'scope_peer_sha256': digest, 'role': scope.role,
                                       'action': scope.action}
                result = conn.execute(
                    "UPDATE llm_leases SET metadata=?,updated_at=? WHERE lease_id=? AND state='active'",
                    (json.dumps(metadata, sort_keys=True, allow_nan=False), lease._stamp(now), scope.lease_id))
                _need(result.rowcount == 1, 'SESSION_LEASE_CHANGED')
                lease._event(conn, now, EVENT, {'lease_id': scope.lease_id, **metadata[CLAIM_KEY]})
                self._verify_peer()
                self._check_state()
                self._time()
        # If anything changes after commit, deny but never undo the claim.
        self._verify_peer()
        self._check_state()

    def consume_after_handshake(self, frame):
        """Return a fixed diagnostic status; never call an executor or allow.

        The trusted server must invoke this after HMAC, while holding the
        original accepted handle. This method does not attest HMAC itself.
        """
        with self._lock:
            if self._used:
                return 'SESSION_ALREADY_CONSUMED'
            self._used = True
            try:
                self._time()
                _need(type(frame) is bytes and len(frame) <= _MAX_FRAME, 'SESSION_FRAME_REJECTED')
                try:
                    req = ipc.decode_frame(frame, max_payload_bytes=_MAX_FRAME)
                except ipc.FrameError:
                    raise _Reject('SESSION_FRAME_REJECTED') from None
                _need(self._scope.action in preflight.READ_ONLY_ACTIONS and
                      req == {'action': self._scope.action, 'meta': {'stream_id': 'present'}},
                      'SESSION_WIRE_SCOPE_REJECTED')
                self._verify_peer()
                self._claim()
                return MATCH
            except _Reject as exc:
                return str(exc)
            except Exception:
                # Do not expose paths, token values or native exception text.
                return 'SESSION_STATE_UNAVAILABLE'
