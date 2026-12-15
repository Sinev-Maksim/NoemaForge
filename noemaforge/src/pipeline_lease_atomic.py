"""Atomic mutations of the existing NF llm_leases and events tables.

The caller is the trusted pipeline controller, not an AppContainer worker.
These records express logical resource ownership, not OS process containment.
No live dispatch is authorized here. Mixed-version writers using REPLACE and
process lifetime/preemption still require separate qualification.
"""
from contextlib import contextmanager, ExitStack
from pathlib import Path
from datetime import datetime, timedelta, timezone
import json
import re
import sqlite3
import uuid


class LeaseError(ValueError):
    """Fixed failure code, optionally with the current active lease."""
    def __init__(self, code, active=None):
        super().__init__(code)
        self.active = active


_FIELDS = ('lease_id', 'owner', 'task_id', 'priority', 'state', 'acquired_at',
           'expires_at', 'updated_at', 'metadata')
_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')


def _id(value):
    if type(value) is not str or not _ID.fullmatch(value) or value.endswith('.'):
        raise LeaseError('lease_invalid_id')
    return value


def _utc(value):
    try:
        if type(value) is not str or len(value) > 64:
            raise ValueError()
        result = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if result.tzinfo is None:
            raise ValueError()
        return result.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise LeaseError('lease_invalid_timestamp') from None


def _stamp(now):
    return now.isoformat().replace('+00:00', 'Z')


@contextmanager
def _transaction(conn):
    # Never commit or roll back an unrelated caller transaction.
    if conn.in_transaction:
        raise LeaseError('lease_transaction_already_open')
    try:
        conn.execute('BEGIN IMMEDIATE')
    except sqlite3.Error:
        raise LeaseError('lease_lock_unavailable') from None
    try:
        yield
        conn.execute('COMMIT')
    except BaseException:
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise


def _active_row(conn, now):
    rows = conn.execute("SELECT lease_id,owner,task_id,priority,state,acquired_at,expires_at,updated_at,metadata FROM llm_leases WHERE state='active' LIMIT 2").fetchall()
    if len(rows) > 1:
        raise LeaseError('lease_ambiguous')
    if not rows:
        return None, False
    rec = dict(zip(_FIELDS, rows[0]))
    acquired, expires = _utc(rec['acquired_at']), _utc(rec['expires_at'])
    if acquired > now or acquired >= expires:
        raise LeaseError('lease_invalid_interval')
    try:
        rec['metadata'] = json.loads(rec['metadata'])
    except (TypeError, ValueError):
        raise LeaseError('lease_invalid_metadata') from None
    if type(rec['metadata']) is not dict:
        raise LeaseError('lease_invalid_metadata')
    return rec, expires <= now


def active_snapshot(conn):
    """Read only; ambiguity is an error, not an available resource."""
    # Read a consistent snapshot; an expired logical lease must not report
    # an available resource while its physical fence is outstanding.
    from pipeline_lease_physical import assert_available
    owned = not conn.in_transaction
    if owned:
        conn.execute('BEGIN')
    try:
        assert_available(conn)
        rec, expired = _active_row(conn, datetime.now(timezone.utc))
        return None if expired else rec
    finally:
        if owned:
            conn.execute('ROLLBACK')


def _event(conn, now, kind, payload):
    # pipeline_runtime.emit commits; use the same schema inside our transaction.
    conn.execute('INSERT INTO events(run_id,ts,event_type,payload) VALUES(?,?,?,?)',
                 ('_runtime', _stamp(now), kind, json.dumps(payload, sort_keys=True)))


def _transition(conn, now, lease_id, state, payload):
    cur = conn.execute("UPDATE llm_leases SET state=?, updated_at=? WHERE lease_id=? AND state='active'",
                       (state, _stamp(now), lease_id))
    if cur.rowcount != 1:
        raise LeaseError('lease_transition_conflict')
    _event(conn, now, 'llm_lease_' + state, {'lease_id': lease_id, **payload})


def acquire(conn, *, owner, task_id, priority=50, ttl_seconds=600,
            lease_id=None, reason='', preempt=False):
    owner, task_id = _id(owner), _id(task_id)
    if type(priority) is not int or not -(2**63) <= priority < 2**63:
        raise LeaseError('lease_invalid_priority')
    if type(ttl_seconds) is not int or ttl_seconds <= 0:
        raise LeaseError('lease_invalid_ttl')
    if type(reason) is not str or len(reason) > 4096 or type(preempt) is not bool:
        raise LeaseError('lease_invalid_request')
    # UUID avoids same-second reuse; explicit IDs are permanently single-use.
    lid = _id(lease_id if lease_id is not None else 'lease_' + uuid.uuid4().hex)
    with _transaction(conn):
        now = datetime.now(timezone.utc)
        from pipeline_lease_physical import assert_available
        assert_available(conn)
        if conn.execute('SELECT 1 FROM llm_leases WHERE lease_id=?', (lid,)).fetchone():
            raise LeaseError('lease_id_reused')
        active, expired = _active_row(conn, now)
        if active and not expired and not preempt:
            raise LeaseError('lease_busy', active)
        if active:
            _transition(conn, now, active['lease_id'], 'expired' if expired else 'preempted', {'by': owner})
        try:
            expires = _stamp(now + timedelta(seconds=ttl_seconds))
        except OverflowError:
            raise LeaseError('lease_invalid_ttl') from None
        metadata = {'reason': reason, 'mode': 'switchable', 'max_active_llms': 1}
        conn.execute('INSERT INTO llm_leases(lease_id,owner,task_id,priority,state,acquired_at,expires_at,updated_at,metadata) VALUES(?,?,?,?,?,?,?,?,?)',
                     (lid, owner, task_id, priority, 'active', _stamp(now), expires, _stamp(now), json.dumps(metadata, sort_keys=True)))
        result = {'lease_id': lid, 'owner': owner, 'task_id': task_id, 'priority': priority, 'expires_at': expires}
        _event(conn, now, 'llm_lease_acquired', result)
    return result


def finish(conn, *, lease_id=None, preempt=False, reason=''):
    if type(preempt) is not bool or type(reason) is not str or len(reason) > 4096:
        raise LeaseError('lease_invalid_request')
    if lease_id is not None:
        _id(lease_id)
    if lease_id is None and not preempt:
        raise LeaseError('lease_invalid_id')
    with _transaction(conn):
        now = datetime.now(timezone.utc)
        from pipeline_lease_physical import assert_available
        assert_available(conn)
        active, expired = _active_row(conn, now)
        if active is None or (lease_id is not None and active['lease_id'] != lease_id):
            if lease_id is None:
                return {'changed': False, 'reason': 'no_active_lease'}
            raise LeaseError('lease_not_active')
        state = 'expired' if expired else ('preempted' if preempt else 'released')
        _transition(conn, now, active['lease_id'], state, {'reason': reason} if preempt else {})
        return {'lease_id': active['lease_id'], 'state': state}


# Only the trusted in-process controller may select the protected route.
# Neither an argparse Namespace nor environment/config data can supply a client.
LEGACY_LEASE_ACCESS = object()


def _witness_error(exc):
    return LeaseError({
        'WITNESS_PENDING_RECOVERY_REQUIRED': 'lease_witness_pending',
        'WITNESS_STATE_DRIFT': 'lease_witness_state_drift',
        'WRITERS_SCOPE_DRIFT': 'lease_witness_scope_drift',
        'WRITERS_SUPERVISOR_LEASE_REQUIRED': 'lease_witness_lease_required',
    }.get(str(exc), 'lease_witness_unavailable'))


def witnessed_call(conn, transition_client, method, **kwargs):
    from nw_witnessed_transitions import WitnessedTransitions
    if type(transition_client) is not WitnessedTransitions:
        raise LeaseError('lease_witness_client_required')
    try:
        return getattr(transition_client, method)(conn, **kwargs)
    except LeaseError:
        raise
    except Exception as exc:
        raise _witness_error(exc) from None


@contextmanager
def lease_access(state, *, connect_legacy, protected_writers=LEGACY_LEASE_ACCESS):
    """Use the already-bound broker client or the ordinary, unprotected CLI.

    Explicit None is NOT legacy. Protected access must not create/repair the
    registry or run schema migrations. The caller holds the actual Supervisor
    lease throughout. OS exclusion of separately invoked legacy clients is
    still required; this adapter alone cannot establish that boundary.
    """
    if protected_writers is LEGACY_LEASE_ACCESS:
        yield connect_legacy(state), None
        return
    from nw_witnessed_writers import WitnessedWriters
    from nw_witnessed_transitions import WitnessedTransitions
    writers = protected_writers
    if type(writers) is not WitnessedWriters:
        raise LeaseError('lease_witness_client_required')
    client = getattr(writers, '_client', None)
    if type(client) is not WitnessedTransitions:
        raise LeaseError('lease_witness_client_required')
    with ExitStack() as stack:
        try:
            writers.require_bound(database=Path(state) / 'pipeline_registry.sqlite')
            writers.require_lease()
            # Reuse actual Ledger/claim observation and semantic replay before
            # entering the canonical logical lease transition API.
            writers.read()
            if writers._client is not client:
                raise LeaseError('lease_witness_client_drift')
            conn = stack.enter_context(writers._connection())
            writers.require_bound(database=Path(state) / 'pipeline_registry.sqlite')
            writers.require_lease()
            if writers._client is not client:
                raise LeaseError('lease_witness_client_drift')
        except LeaseError:
            raise
        except Exception as exc:
            raise _witness_error(exc) from None
        yield conn, client


def _status_snapshot(conn, limit):
    """Active and historical rows from one SQLite read snapshot."""
    if type(limit) is not int or limit < 0 or limit > 10000:
        raise LeaseError('lease_invalid_limit')
    owned = not conn.in_transaction
    if owned:
        conn.execute('BEGIN')
    try:
        active = active_snapshot(conn)
        rows = conn.execute('SELECT lease_id,owner,task_id,priority,state,acquired_at,expires_at,updated_at,metadata FROM llm_leases ORDER BY updated_at DESC LIMIT ?', (limit,)).fetchall()
        items = []
        for row in rows:
            rec = dict(zip(_FIELDS, row))
            try:
                rec['metadata'] = json.loads(rec['metadata'])
            except (TypeError, ValueError):
                rec['metadata'] = {}
            items.append(rec)
        return active, items
    finally:
        if owned:
            conn.execute('ROLLBACK')


def command(conn, args, *, safe_id, runtime_snapshot, transition_client=None):
    """Canonical CLI adapter; explicit witnessed mode never falls back.

    The broker must supply the independently configured transition client and
    exclude legacy/direct writers. Status is informational, not admission.
    """
    def witnessed(method, **kwargs):
        return witnessed_call(conn, transition_client, method, **kwargs)
    try:
        if args.lease_action == 'status':
            limit = int(args.limit)
            active, items = (_status_snapshot(conn, limit) if transition_client is None else
                             witnessed('status_snapshot', limit=limit))
            return {'ok': True, 'active': active, 'items': items, 'runtime': runtime_snapshot()}
        if args.lease_action == 'acquire':
            owner = safe_id(args.owner or 'operator')
            request = dict(owner=owner, task_id=safe_id(args.task_id or owner),
                           priority=args.priority, ttl_seconds=args.ttl_seconds,
                           lease_id=args.lease_id, reason=args.reason or '', preempt=args.preempt)
            result = (acquire(conn, **request) if transition_client is None else
                      witnessed('acquire', operation_id='lease-'+uuid.uuid4().hex, **request))
        elif args.lease_action in ('release','preempt'):
            preempt = args.lease_action == 'preempt'
            request = dict(lease_id=args.lease_id, preempt=preempt,
                           reason=(args.reason or 'operator preemption') if preempt else '')
            result = (finish(conn, **request) if transition_client is None else
                      witnessed('finish', operation_id='lease-'+uuid.uuid4().hex, **request))
        else:
            raise LeaseError('unknown_lease_action')
        return {'ok': True, **result}
    except LeaseError as exc:
        result = {'ok': False, 'error': str(exc)}
        if exc.active is not None:
            result.update(active=exc.active, hint='use --preempt for reviewed urgent takeover')
        return result
    except sqlite3.Error:
        return {'ok': False, 'error': 'lease_database_error'}
