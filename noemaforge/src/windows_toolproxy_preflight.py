"""Broker-side canonical evidence check for the Windows deny-only transport.

This is not a permission, an OS attestation, a lease acquisition or a tool
executor. Only a trusted broker may supply these paths and bound credentials.
Do not pass worker-provided tokens, paths, or metadata to this function.
Existing ToolProxy registry, stream, argument and policy checks still apply.
"""
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
import stat

from caps import verify_token
from epoch import current_epoch_id, current_epoch_dir

MATCH = 'CANONICAL_PREFLIGHT_MATCH_NO_DISPATCH'
READ_ONLY_ACTIONS = frozenset({'fs.read', 'roadmap.list'})
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
_DEVICE = re.compile(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?', re.I)
_TOKEN = re.compile(r'([0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12})\.[A-Za-z0-9_-]{32}')


@dataclass(frozen=True)
class BoundScope:
    role: str
    run_id: str
    project_id: str
    task_id: str
    stream_id: str
    epoch_id: str
    lease_id: str
    lease_owner: str
    action: str


def _plain(path, *, directory=False):
    p = Path(path)
    if not p.is_absolute() or '..' in p.parts:
        raise ValueError('PATH_NOT_ABSOLUTE')
    for q in (p, *p.parents):
        st = q.lstat()
        if stat.S_ISLNK(st.st_mode) or getattr(st, 'st_file_attributes', 0) & 0x400:
            raise ValueError('PATH_REPARSE')
    st = p.lstat()
    if not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)):
        raise ValueError('PATH_TYPE')
    return p


def _utc(raw):
    if type(raw) is not str or len(raw) > 64:
        raise ValueError('TIME_FORMAT')
    dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('TIME_ZONE')
    return dt.astimezone(timezone.utc)


def _epoch_matches(root, expected):
    # The canonical best-effort default must never be treated as fresh evidence.
    if expected == '00000' or current_epoch_id(str(root)) != expected:
        return False
    actual = current_epoch_dir(str(root))
    return (actual is not None and Path(actual).resolve(strict=True) ==
            _plain(root / 'epochs' / expected, directory=True).resolve(strict=True))


def check_bound_state(*, scope, token, tokens_dir, contracts_root, lease_db):
    """Return a fixed diagnostic string. A match does NOT authorize anything.

    Read the existing canonical capability record and the canonical llm_leases
    table. Reject ambiguity rather than choosing an active row or expiring it.
    This snapshot cannot establish exclusive ownership over a later dispatch.
    """
    if type(scope) is not BoundScope or type(scope.role) is not str or scope.role not in ('implementer', 'reviewer'):
        return 'SCOPE_INVALID'
    values = (scope.run_id, scope.project_id, scope.task_id, scope.stream_id,
              scope.epoch_id, scope.lease_id, scope.lease_owner)
    if not all(type(v) is str and _ID.fullmatch(v) and not v.endswith('.') and not _DEVICE.fullmatch(v) for v in values) or scope.stream_id == 'present':
        return 'SCOPE_INVALID'
    if type(scope.action) is not str or scope.action not in READ_ONLY_ACTIONS:
        return 'ACTION_OUTSIDE_PREFLIGHT'
    match = _TOKEN.fullmatch(token) if type(token) is str and len(token) == 69 else None
    if not match:
        return 'TOKEN_FORMAT_REJECTED'
    try:
        root = _plain(contracts_root, directory=True)
        records = _plain(tokens_dir, directory=True)
        record = _plain(records / (match.group(1) + '.json'))
        db = _plain(lease_db)
        if record.stat().st_size > 65536:
            return 'TOKEN_RECORD_TOO_LARGE'
        if not _epoch_matches(root, scope.epoch_id):
            return 'EPOCH_NOT_CURRENT'
        ok, rec, _ = verify_token(str(records), token)
        if ok is not True or type(rec) is not dict or rec.get('token_id') != match.group(1):
            return 'CAPABILITY_REJECTED'
        if rec.get('epoch_id') != scope.epoch_id:
            return 'TOKEN_EPOCH_MISMATCH'
        actor = rec.get('issued_to')
        if type(actor) is not dict or any(actor.get(k) != getattr(scope, k) for k in ('role', 'run_id', 'project_id')):
            return 'TOKEN_SCOPE_MISMATCH'
        entries = rec.get('caps')
        if type(entries) is not list or not any(type(c) is dict and c.get('action') == scope.action for c in entries):
            return 'CAPABILITY_ACTION_MISSING'
        expiry = _utc(rec.get('expires_at'))
        # Do not call pipeline_runtime.db_connect or _active_unexpired_lease:
        # both may write. Use its exact existing table in read-only mode.
        with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True, timeout=1.0)) as conn:
            conn.execute('PRAGMA query_only=ON')
            rows = conn.execute("SELECT lease_id,owner,task_id,acquired_at,expires_at FROM llm_leases WHERE state='active' LIMIT 2").fetchall()
        if len(rows) != 1:
            return 'LEASE_NOT_EXCLUSIVE_SNAPSHOT'
        lid, owner, task, acquired, expires = rows[0]
        if (lid, owner, task) != (scope.lease_id, scope.lease_owner, scope.task_id):
            return 'LEASE_SCOPE_MISMATCH'
        now = datetime.now(timezone.utc)
        if not (_utc(acquired) <= now < _utc(expires) and now < expiry):
            return 'LEASE_OR_TOKEN_TIME_INVALID'
        if not _epoch_matches(root, scope.epoch_id):
            return 'EPOCH_CHANGED'
        return MATCH
    except (OSError, ValueError, TypeError, sqlite3.Error, OverflowError):
        return 'CANONICAL_STATE_UNAVAILABLE'
