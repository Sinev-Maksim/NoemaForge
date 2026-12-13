"""Local witness-side rollback protocol; NOT an installed trust boundary.

The witness database must be independently protected from the broker, roles,
legacy writers and rollback of their state. The broker must not receive the
SQLite connection or write access to this store. No transport, filesystem
provisioning, state collector, grant, launch, or automatic recovery here.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
import hashlib
import hmac
import json
import re
import secrets
import sqlite3


MAX_EVENTS = 8193  # genesis plus at most 4096 prepare/commit pairs
MAX_RECORD = 2048
_SHA = re.compile(r'[0-9a-f]{64}')
_ID = re.compile(r'[a-z0-9][a-z0-9_-]{0,79}')
_DDL = ('CREATE TABLE nw_rollback_events (seq INTEGER PRIMARY KEY, '
        'payload TEXT NOT NULL, digest TEXT NOT NULL)')
_DOMAIN = b'NoemaForge.NW.rollback-witness.v1\0'


def need(ok, code):
    if not ok:
        raise ValueError(code)


def _sha(value):
    need(type(value) is str and _SHA.fullmatch(value) is not None, 'WITNESS_DIGEST')
    return value


def _id(value):
    need(type(value) is str and _ID.fullmatch(value) is not None, 'WITNESS_OPERATION_ID')
    return value


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True, allow_nan=False)


def _hash(kind, payload):
    return hashlib.sha256(_DOMAIN + kind.encode('ascii') + b'\0' + payload).hexdigest()


@dataclass(frozen=True)
class StateDigest:
    """Digests from an independently specified, complete state collector.

    Hashes alone cannot prove that a collector examined all canonical state.
    No SQLite page hashing or acceptance of worker-supplied digest reports.
    """
    database_sha256: str
    ledger_sha256: str
    claims_sha256: str

    def __post_init__(self):
        for value in (self.database_sha256, self.ledger_sha256, self.claims_sha256):
            _sha(value)

    def digest(self):
        return _hash('state', _json({'database': self.database_sha256,
                                    'ledger': self.ledger_sha256,
                                    'claims': self.claims_sha256}).encode('ascii'))


@dataclass(frozen=True)
class WitnessPin:
    """Configured outside the broker and never inferred from its live state."""
    witness_id: str
    scope_sha256: str
    genesis: StateDigest

    def __post_init__(self):
        _sha(self.witness_id); _sha(self.scope_sha256)
        need(type(self.genesis) is StateDigest, 'WITNESS_GENESIS_PIN')


@dataclass(frozen=True)
class Ticket:
    witness_id: str
    scope_sha256: str
    generation: int
    operation_id: str
    before_sha256: str
    nonce: bytes = field(repr=False)

    def __post_init__(self):
        _sha(self.witness_id); _sha(self.scope_sha256); _sha(self.before_sha256)
        _id(self.operation_id)
        need(type(self.generation) is int and 0 <= self.generation < MAX_EVENTS // 2,
             'WITNESS_GENERATION')
        need(type(self.nonce) is bytes and len(self.nonce) == 32,
             'WITNESS_TICKET')

    def digest(self):
        body = _json({'witness_id': self.witness_id, 'scope': self.scope_sha256,
                      'generation': self.generation, 'operation': self.operation_id,
                      'before': self.before_sha256, 'nonce': self.nonce.hex()})
        return _hash('ticket', body.encode('ascii'))


@dataclass(frozen=True)
class Head:
    generation: int
    state_sha256: str
    pending_operation: str | None
    chain_sha256: str


@dataclass(frozen=True)
class _Replay:
    head: Head
    pending_ticket_sha256: str | None
    used: frozenset
    seen_states: frozenset
    events: int


def _durable(conn):
    need(type(conn) is sqlite3.Connection and not conn.in_transaction, 'WITNESS_CONNECTION')
    dbs = conn.execute('PRAGMA database_list').fetchall()
    need(len(dbs) == 1 and tuple(dbs[0])[1] == 'main' and bool(tuple(dbs[0])[2]),
         'WITNESS_FILE_DATABASE_REQUIRED')
    need(conn.execute('PRAGMA main.synchronous').fetchone()[0] in (2, 3) and
         conn.execute('PRAGMA main.journal_mode').fetchone()[0].lower() in
         ('wal', 'delete', 'truncate', 'persist'), 'WITNESS_DURABILITY_REQUIRED')


@contextmanager
def _transaction(conn):
    _durable(conn)
    conn.execute('BEGIN IMMEDIATE')
    try:
        yield
        # Explicit SQL is required even with sqlite3 autocommit=True.
        conn.execute('COMMIT')
        need(not conn.in_transaction, 'WITNESS_COMMIT_UNCERTAIN')
    except BaseException:
        # A failed/ambiguous commit never grants permission to mutate broker
        # state. A subsequent call must independently inspect the durable head.
        if conn.in_transaction:
            conn.execute('ROLLBACK')
        raise


def _schema(conn):
    return [tuple(row) for row in conn.execute(
        'SELECT type,name,tbl_name,sql FROM main.sqlite_master LIMIT 2').fetchall()]


def _record(kind, pin, generation, before, after, operation, ticket, prev):
    return {'kind': kind, 'witness_id': pin.witness_id, 'scope': pin.scope_sha256,
            'generation': generation, 'before': before, 'after': after,
            'operation': operation, 'ticket': ticket, 'prev': prev}


def _append(conn, seq, record):
    need(1 <= seq <= MAX_EVENTS, 'WITNESS_CAPACITY')
    payload = _json(record)
    need(len(payload) <= MAX_RECORD, 'WITNESS_RECORD_SIZE')
    digest = _hash('event', payload.encode('ascii'))
    conn.execute('INSERT INTO main.nw_rollback_events(seq,payload,digest) VALUES(?,?,?)',
                 (seq, payload, digest))
    return digest


def _decode(payload):
    def pairs(items):
        result = {}
        for k, v in items:
            need(k not in result, 'WITNESS_DUPLICATE_KEY'); result[k] = v
        return result
    try:
        need(type(payload) is str and 0 < len(payload) <= MAX_RECORD, 'WITNESS_RECORD_SIZE')
        value = json.loads(payload, object_pairs_hook=pairs)
        need(type(value) is dict and _json(value) == payload, 'WITNESS_RECORD_CANONICAL')
        return value
    except (TypeError, UnicodeError, RecursionError, OverflowError, ValueError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith('WITNESS_'):
            raise
        raise ValueError('WITNESS_RECORD_INVALID') from exc


def _replay(conn, pin):
    need(type(pin) is WitnessPin, 'WITNESS_PIN_REQUIRED')
    need(_schema(conn) == [('table', 'nw_rollback_events', 'nw_rollback_events', _DDL)],
         'WITNESS_SCHEMA')
    sizes = conn.execute('SELECT seq,length(CAST(payload AS BLOB)),length(CAST(digest AS BLOB)) '
                         'FROM main.nw_rollback_events ORDER BY seq LIMIT ?', (MAX_EVENTS + 1,)).fetchall()
    need(1 <= len(sizes) <= MAX_EVENTS, 'WITNESS_HISTORY_SIZE')
    need(all(tuple(row)[0] == i and type(row[1]) is int and 0 < row[1] <= MAX_RECORD and row[2] == 64
             for i, row in enumerate(sizes, 1)), 'WITNESS_HISTORY_LAYOUT')
    generation = 0; state = pin.genesis.digest(); pending = None; ticket = None
    used = set(); seen_states = {state}; prev = '0' * 64
    for seq, payload, digest in conn.execute(
            'SELECT seq,payload,digest FROM main.nw_rollback_events ORDER BY seq'):
        value = _decode(payload)
        need(hmac.compare_digest(_sha(digest), _hash('event', payload.encode('ascii'))),
             'WITNESS_EVENT_HASH')
        if seq == 1:
            expected = _record('GENESIS', pin, 0, None, state, None, None, prev)
        elif pending is None:
            operation = _id(value.get('operation')); t = _sha(value.get('ticket'))
            need(operation not in used, 'WITNESS_OPERATION_REPLAY')
            expected = _record('PREPARE', pin, generation, state, None, operation, t, prev)
            pending = operation; ticket = t; used.add(operation)
        else:
            after = _sha(value.get('after'))
            need(after != state, 'WITNESS_NO_STATE_CHANGE')
            need(after not in seen_states, 'WITNESS_HISTORICAL_STATE_REPLAY')
            seen_states.add(after)
            expected = _record('COMMIT', pin, generation + 1, state, after, pending, ticket, prev)
            generation += 1; state = after; pending = None; ticket = None
        # Compare serialized forms so booleans cannot alias integers.
        need(payload == _json(expected), 'WITNESS_HISTORY_DRIFT')
        prev = digest
    return _Replay(Head(generation, state, pending, prev), ticket, frozenset(used), frozenset(seen_states), len(sizes))


def provision(conn, pin):
    """Explicit witness-side initialization of a fresh empty file DB only.

    Never invoked by inspect, verify, prepare, commit or recovery. A trusted
    installer must separately prevent replacement/reprovision of the file.
    """
    need(type(pin) is WitnessPin, 'WITNESS_PIN_REQUIRED')
    with _transaction(conn):
        need(_schema(conn) == [], 'WITNESS_ALREADY_PROVISIONED')
        conn.execute(_DDL)
        _append(conn, 1, _record('GENESIS', pin, 0, None, pin.genesis.digest(), None, None, '0' * 64))
        return _replay(conn, pin).head


def inspect(conn, pin):
    """Read-only protocol inspection; not authorization or recovery."""
    with _transaction(conn):
        return _replay(conn, pin).head


def _current(replay, current, generation):
    need(type(current) is StateDigest and type(generation) is int and generation >= 0,
         'WITNESS_CURRENT_REQUIRED')
    need(replay.head.pending_operation is None, 'WITNESS_PENDING_RECOVERY_REQUIRED')
    need(replay.head.generation == generation and
         hmac.compare_digest(replay.head.state_sha256, current.digest()), 'WITNESS_STATE_DRIFT')


def verify_current(conn, pin, *, current, generation):
    with _transaction(conn):
        replay = _replay(conn, pin); _current(replay, current, generation)
        return replay.head


def prepare(conn, pin, *, current, generation, operation_id):
    """Durably record PREPARE before *any* canonical state mutation.

    The returned nonce is only in the live holder's memory. Missing response,
    crash, or loss of the nonce requires independent recovery, never retry.
    """
    _id(operation_id)
    with _transaction(conn):
        replay = _replay(conn, pin); _current(replay, current, generation)
        need(operation_id not in replay.used, 'WITNESS_OPERATION_REPLAY')
        need(replay.events + 2 <= MAX_EVENTS, 'WITNESS_CAPACITY')
        ticket = Ticket(pin.witness_id, pin.scope_sha256, generation, operation_id,
                        current.digest(), secrets.token_bytes(32))
        _append(conn, replay.events + 1, _record('PREPARE', pin, generation,
                current.digest(), None, operation_id, ticket.digest(), replay.head.chain_sha256))
        return ticket


def commit(conn, pin, *, ticket, after):
    """Commit the independently observed durable post-state; no abort/reset.

    The future authenticated service must obtain the post-state via a trusted
    collector and enforce single-writer access. This prototype cannot attest
    that supplied digests reflect actual broker state or that a mutation ran.
    """
    need(type(ticket) is Ticket and type(after) is StateDigest, 'WITNESS_COMMIT_INPUT')
    with _transaction(conn):
        replay = _replay(conn, pin); head = replay.head
        need(ticket.witness_id == pin.witness_id and ticket.scope_sha256 == pin.scope_sha256 and
             ticket.generation == head.generation and ticket.operation_id == head.pending_operation and
             ticket.before_sha256 == head.state_sha256 and replay.pending_ticket_sha256 is not None and
             hmac.compare_digest(ticket.digest(), replay.pending_ticket_sha256), 'WITNESS_TICKET_MISMATCH')
        need(after.digest() != head.state_sha256, 'WITNESS_NO_STATE_CHANGE')
        need(after.digest() not in replay.seen_states, 'WITNESS_HISTORICAL_STATE_REPLAY')
        _append(conn, replay.events + 1, _record('COMMIT', pin, head.generation + 1,
                head.state_sha256, after.digest(), ticket.operation_id, ticket.digest(), head.chain_sha256))
        return _replay(conn, pin).head
