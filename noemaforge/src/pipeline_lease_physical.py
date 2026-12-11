"""Durable broker-side physical fence on the canonical lease/event tables.

A logical TTL is not evidence that a native process has stopped. A protected
single canonical DB and exclusion of legacy/direct writers are prerequisites.
No process launch, recovery override, or authorization is implemented here.
Only trusted broker code may supply scope, root identity or drain observations.
"""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
import secrets

# Deliberate separate audit stream within the existing events table.
RUN = '_native_physical_fence'
KEY = 'native_physical_fence_v1'
OPEN = 'llm_physical_fence_open'
BOUND = 'llm_physical_fence_bound'
CLOSED = 'llm_physical_fence_drained'
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
_SHA = re.compile(r'[0-9a-f]{64}')


def require(ok, code):
    if not ok:
        from pipeline_lease_atomic import LeaseError
        raise LeaseError(code)


@dataclass(frozen=True)
class FenceScope:
    lease_id: str
    owner: str
    task_id: str
    call_id: str
    role: str
    host_epoch: str
    scope_sha256: str
    launch_sha256: str

    def __post_init__(self):
        require(all(type(x) is str and _ID.fullmatch(x) and not x.endswith('.')
                    for x in (self.lease_id, self.owner, self.task_id, self.call_id)),
                'physical_fence_scope_invalid')
        require(type(self.role) is str and self.role in ('implementer', 'reviewer') and
                all(type(x) is str and _SHA.fullmatch(x) for x in
                    (self.host_epoch, self.scope_sha256, self.launch_sha256)),
                'physical_fence_scope_invalid')


@dataclass(frozen=True, repr=False)
class FenceTicket:
    scope: FenceScope
    nonce: bytes


def _digest(ticket):
    require(type(ticket) is FenceTicket and type(ticket.scope) is FenceScope and
            type(ticket.nonce) is bytes and len(ticket.nonce) == 32,
            'physical_fence_ticket_invalid')
    return hashlib.sha256(ticket.nonce).hexdigest()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _parse(raw):
    require(type(raw) is str and len(raw) <= 65536, 'physical_fence_record_invalid')
    def pairs(items):
        out = {}
        for k, v in items:
            require(k not in out, 'physical_fence_record_invalid')
            out[k] = v
        return out
    try:
        value = json.loads(raw, object_pairs_hook=pairs)
        require(type(value) is dict, 'physical_fence_record_invalid')
        return value
    except (ValueError, RecursionError):
        require(False, 'physical_fence_record_invalid')


def _root(pid, ticks):
    require(type(pid) is int and 0 < pid <= 0xffffffff and
            type(ticks) is int and 0 < ticks <= 0xffffffffffffffff,
            'physical_fence_root_invalid')
    return {'pid': pid, 'creation_ticks': ticks}


def _record(rec, kind):
    fields = {'scope', 'ticket_sha256', 'root'} | ({'drain'} if kind == CLOSED else set())
    require(type(rec) is dict and set(rec) == fields and type(rec['scope']) is dict,
            'physical_fence_record_invalid')
    try:
        scope = FenceScope(**rec['scope'])
    except (TypeError, ValueError):
        require(False, 'physical_fence_record_invalid')
    require(type(rec['ticket_sha256']) is str and _SHA.fullmatch(rec['ticket_sha256']),
            'physical_fence_record_invalid')
    root = rec['root']
    if kind == OPEN:
        require(root is None, 'physical_fence_record_invalid')
    else:
        require(type(root) is dict and set(root) == {'pid', 'creation_ticks'},
                'physical_fence_record_invalid')
        _root(root['pid'], root['creation_ticks'])
    if kind == CLOSED:
        d = rec['drain']
        require(type(d) is dict and set(d) == {'exit_code', 'total', 'terminated'} and
                all(type(v) is int for v in d.values()) and
                0 <= d['exit_code'] <= 0xffffffff and
                1 <= d['total'] == d['terminated'] <= 0xffffffff,
                'physical_fence_drain_invalid')
    return scope


def _head(conn):
    """Use the canonical audit stream and marker; neither alone frees a fence.

    Call under one transaction (read or BEGIN IMMEDIATE). A missing or malformed
    single copy fails closed. Deleting/rewinding BOTH copies is outside this
    protection model and is why trusted DB/rollback protection is mandatory.
    """
    head = conn.execute('SELECT event_type,payload FROM events WHERE run_id=? ORDER BY id DESC LIMIT 1', (RUN,)).fetchone()
    rows = conn.execute("SELECT lease_id,owner,task_id,state,metadata FROM llm_leases WHERE json_type(metadata,'$.native_physical_fence_v1') IS NOT NULL LIMIT 2").fetchall()
    if head is None:
        require(not rows, 'physical_fence_audit_missing')
        return None
    kind, raw = head
    require(kind in (OPEN, BOUND, CLOSED), 'physical_fence_audit_invalid')
    rec = _parse(raw); scope = _record(rec, kind)
    if kind == CLOSED:
        require(not rows, 'physical_fence_marker_conflict')
        return None
    require(len(rows) == 1, 'physical_fence_marker_missing_or_ambiguous')
    lid, owner, task, state, meta = rows[0]
    require((lid, owner, task, state) == (scope.lease_id, scope.owner, scope.task_id, 'active') and
            _json(_parse(meta).get(KEY)) == _json(rec), 'physical_fence_marker_drift')
    return kind, rec


def assert_available(conn):
    """For canonical acquire/release/preempt INSIDE their write transaction."""
    require(conn.in_transaction, 'physical_fence_transaction_required')
    require(_head(conn) is None, 'lease_physical_fence_pending')


def _durable(conn):
    # Refuse OFF/NORMAL and ephemeral journals for the physical commit boundary.
    sync = conn.execute('PRAGMA synchronous').fetchone()[0]
    mode = conn.execute('PRAGMA journal_mode').fetchone()[0]
    require(type(sync) is int and sync >= 2 and mode in ('wal', 'delete', 'truncate', 'persist'),
            'physical_fence_durability_required')


def _event(conn, now, kind, rec):
    from pipeline_lease_atomic import _stamp
    conn.execute('INSERT INTO events(run_id,ts,event_type,payload) VALUES(?,?,?,?)',
                 (RUN, _stamp(now), kind, _json(rec)))


def _write(conn, active, now, rec):
    from pipeline_lease_atomic import _stamp
    meta = dict(active['metadata'])
    if rec is None:
        del meta[KEY]
    else:
        meta[KEY] = rec
    cur = conn.execute("UPDATE llm_leases SET metadata=?,updated_at=? WHERE lease_id=? AND state='active'",
                       (_json(meta), _stamp(now), active['lease_id']))
    require(cur.rowcount == 1, 'physical_fence_lease_conflict')


def _matching_active(conn, scope, now, *, fresh):
    from pipeline_lease_atomic import _active_row
    active, expired = _active_row(conn, now)
    require(active is not None and (not fresh or not expired) and
            (active['lease_id'], active['owner'], active['task_id']) ==
            (scope.lease_id, scope.owner, scope.task_id), 'physical_fence_lease_scope')
    return active


def _checkpoint(callback):
    """Trusted broker-only metadata check, inside the SQLite transaction."""
    if callback is not None:
        callback()


def reserve(conn, *, scope, checkpoint=None):
    """Durably reserve before a process can be created. No TTL/auto-recovery."""
    from pipeline_lease_atomic import _transaction
    require(type(scope) is FenceScope, 'physical_fence_scope_invalid')
    ticket = FenceTicket(scope, secrets.token_bytes(32))
    rec = {'scope': asdict(scope), 'ticket_sha256': _digest(ticket), 'root': None}
    with _transaction(conn):
        _checkpoint(checkpoint)
        now = datetime.now(timezone.utc)
        _durable(conn)
        assert_available(conn)
        active = _matching_active(conn, scope, now, fresh=True)
        # Call IDs remain single-use after clean drain; don't resuscitate a grant.
        found = conn.execute("SELECT 1 FROM events WHERE run_id=? AND json_extract(payload,'$.scope.call_id')=? LIMIT 1", (RUN, scope.call_id)).fetchone()
        require(found is None, 'physical_fence_call_reused')
        _write(conn, active, now, rec); _event(conn, now, OPEN, rec)
        _checkpoint(checkpoint)
    return ticket


def _owned(conn, ticket, now, *, fresh):
    digest = _digest(ticket)
    head = _head(conn)
    require(head is not None, 'physical_fence_not_pending')
    kind, rec = head
    require(rec['scope'] == asdict(ticket.scope) and secrets.compare_digest(rec['ticket_sha256'], digest),
            'physical_fence_ticket_mismatch')
    return kind, rec, _matching_active(conn, ticket.scope, now, fresh=fresh)


def bind_root(conn, *, ticket, pid, creation_ticks, checkpoint=None):
    """Bind exactly one independently observed original root before resume."""
    from pipeline_lease_atomic import _transaction
    root = _root(pid, creation_ticks)
    with _transaction(conn):
        _checkpoint(checkpoint)
        now = datetime.now(timezone.utc)
        _durable(conn)
        kind, rec, active = _owned(conn, ticket, now, fresh=True)
        require(kind == OPEN, 'physical_fence_root_already_bound')
        rec = {**rec, 'root': root}
        _write(conn, active, now, rec); _event(conn, now, BOUND, rec)
        _checkpoint(checkpoint)


def verify(conn, *, ticket, bound, checkpoint=None):
    """Re-read fresh scope before create/resume. Not an authorization."""
    from pipeline_lease_atomic import _transaction
    require(type(bound) is bool, 'physical_fence_record_invalid')
    with _transaction(conn):
        _checkpoint(checkpoint)
        kind, _, _ = _owned(conn, ticket, datetime.now(timezone.utc), fresh=True)
        require(kind == (BOUND if bound else OPEN), 'physical_fence_phase_drift')
        _checkpoint(checkpoint)


def complete(conn, *, ticket, pid, creation_ticks, exit_code, total, terminated, checkpoint=None):
    """Record trusted same-root drain after teardown. No release on uncertainty.

    Values alone do not prove OS drain. Only the broker's retained witness
    integration may call this, after actual observations and clean teardown.
    No CLI, timeout, force-clear or restart reconstruction of tickets exists.
    """
    from pipeline_lease_atomic import _transaction
    with _transaction(conn):
        _checkpoint(checkpoint)
        now = datetime.now(timezone.utc)
        _durable(conn)
        kind, rec, active = _owned(conn, ticket, now, fresh=False)
        require(kind == BOUND and rec['root'] == _root(pid, creation_ticks),
                'physical_fence_root_mismatch')
        rec = {**rec, 'drain': {'exit_code': exit_code, 'total': total, 'terminated': terminated}}
        _record(rec, CLOSED)
        _write(conn, active, now, None); _event(conn, now, CLOSED, rec)
        # Failure here rolls back marker removal and CLOSED together.
        _checkpoint(checkpoint)
