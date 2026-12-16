"""Bounded witness RPC candidate; transport must authenticate both peers.

No listener, credentials, service installation, grant, provisioning or recovery.
Trusted service-side collection runs under the separately enforced all-writer
barrier. This interface cannot establish that barrier or OS identity itself.
"""
from dataclasses import asdict, dataclass
import json
import re
import secrets
import sqlite3
import threading

import nw_rollback_witness as witness

MAX_MESSAGE = 8192
VERSION = 'nw-witness-rpc/1'
_HEX = re.compile(r'[0-9a-f]{64}')
_REQUEST = re.compile(r'[0-9a-f]{32}')
_PRINCIPAL = re.compile(r'[A-Za-z0-9:_.-]{1,160}')
_OPERATION = re.compile(r'[a-z0-9][a-z0-9_-]{0,79}')
_FIELDS = {
    'inspect': set(), 'verify_current': {'current', 'generation'},
    'prepare': {'current', 'generation', 'operation_id'},
    'commit': {'ticket', 'after'},
}
# Do not transmit arbitrary exception strings, paths or sensitive material.
_ERRORS = frozenset('''WITNESS_PENDING_RECOVERY_REQUIRED WITNESS_STATE_DRIFT
WITNESS_OPERATION_REPLAY WITNESS_CAPACITY WITNESS_TICKET_MISMATCH
WITNESS_NO_STATE_CHANGE WITNESS_HISTORICAL_STATE_REPLAY
RPC_COLLECTOR_MISMATCH RPC_COLLECTOR_UNAVAILABLE RPC_SERVICE_FAULTED
RPC_BAD_REQUEST RPC_PEER_MISMATCH RPC_SCOPE_MISMATCH RPC_SERVICE_UNAVAILABLE'''.split())


def need(ok, code='RPC_BAD_REQUEST'):
    if not ok:
        raise ValueError(code)


def _match(value, regex):
    return type(value) is str and regex.fullmatch(value) is not None


def _encode(value):
    raw = json.dumps(value, sort_keys=True, separators=(',', ':'),
                     ensure_ascii=True, allow_nan=False).encode('ascii')
    need(0 < len(raw) <= MAX_MESSAGE)
    return raw


def _decode(raw):
    need(type(raw) is bytes and 0 < len(raw) <= MAX_MESSAGE)

    def pairs(items):
        obj = {}
        for k, v in items:
            need(k not in obj)
            obj[k] = v
        return obj

    def bad_number(_):
        raise ValueError('RPC_BAD_REQUEST')

    try:
        obj = json.loads(raw.decode('ascii'), object_pairs_hook=pairs,
                         parse_float=bad_number, parse_constant=bad_number)
        need(type(obj) is dict and _encode(obj) == raw)
        return obj
    except (ValueError, UnicodeError, RecursionError, OverflowError, TypeError) as exc:
        raise ValueError('RPC_BAD_REQUEST') from exc


@dataclass(frozen=True)
class PeerIdentity:
    """Identity supplied by authenticated transport, never decoded from RPC."""
    principal: str
    session: str

    def __post_init__(self):
        need(_match(self.principal, _PRINCIPAL) and _match(self.session, _PRINCIPAL),
             'RPC_PEER_MISMATCH')


def _state(obj):
    need(type(obj) is dict and set(obj) == {'database_sha256', 'ledger_sha256', 'claims_sha256'})
    need(all(_match(v, _HEX) for v in obj.values()))
    return witness.StateDigest(**obj)


def _generation(value):
    need(type(value) is int and 0 <= value <= witness.MAX_EVENTS // 2)
    return value


def _ticket(obj):
    need(type(obj) is dict and set(obj) == {'witness_id', 'scope_sha256', 'generation',
                                           'operation_id', 'before_sha256', 'nonce'})
    need(_match(obj['nonce'], _HEX))
    return witness.Ticket(**{**obj, 'nonce': bytes.fromhex(obj['nonce'])})


def _ticket_wire(ticket):
    need(type(ticket) is witness.Ticket)
    return {**asdict(ticket), 'nonce': ticket.nonce.hex()}


def _head(obj):
    need(type(obj) is dict and set(obj) == {'generation', 'state_sha256', 'pending_operation', 'chain_sha256'})
    _generation(obj['generation'])
    need(_match(obj['state_sha256'], _HEX) and _match(obj['chain_sha256'], _HEX))
    need(obj['pending_operation'] is None or _match(obj['pending_operation'], _OPERATION))
    return witness.Head(**obj)


def _params(op, params):
    need(type(op) is str and op in _FIELDS and type(params) is dict and set(params) == _FIELDS[op])
    if op == 'inspect':
        return {}
    if op == 'commit':
        return {'ticket': _ticket(params['ticket']), 'after': _state(params['after'])}
    parsed = {'current': _state(params['current']), 'generation': _generation(params['generation'])}
    if op == 'prepare':
        need(_match(params['operation_id'], _OPERATION))
        parsed['operation_id'] = params['operation_id']
    return parsed


class WitnessService:
    """One pinned witness connection, one authorized peer, serial RPC handling.

    Instantiate in the witness process with an existing independently owned DB.
    Caller must authenticate transport peer and guarantee sole writer exclusion
    spanning both broker mutation and independent collection. A collector
    returns actual state, not the digest supplied by a broker request.
    """
    def __init__(self, *, connection, pin, broker_peer, collect_state):
        need(type(connection) is sqlite3.Connection and type(pin) is witness.WitnessPin
             and type(broker_peer) is PeerIdentity and callable(collect_state))
        # Never provision, create, or infer a new genesis here.
        witness.inspect(connection, pin)
        self._conn, self._pin = connection, pin
        self._broker_peer, self._collect = broker_peer, collect_state
        self._guard = threading.Lock()
        self._faulted = False

    def handle(self, raw, *, authenticated_peer):
        """Transport supplies the peer outside the message. Malformed input raises."""
        need(type(authenticated_peer) is PeerIdentity and authenticated_peer == self._broker_peer,
             'RPC_PEER_MISMATCH')
        req = _decode(raw)
        need(set(req) == {'version', 'request_id', 'witness_id', 'scope_sha256', 'operation', 'params'}
             and req['version'] == VERSION and _match(req['request_id'], _REQUEST))
        need(req['witness_id'] == self._pin.witness_id and req['scope_sha256'] == self._pin.scope_sha256,
             'RPC_SCOPE_MISMATCH')
        op = req['operation']
        params = _params(op, req['params'])
        if op == 'commit':
            ticket = params['ticket']
            need(ticket.witness_id == self._pin.witness_id and ticket.scope_sha256 == self._pin.scope_sha256,
                 'RPC_SCOPE_MISMATCH')
        response = {k: req[k] for k in ('version', 'request_id', 'witness_id', 'scope_sha256', 'operation')}
        with self._guard:
            try:
                if op != 'inspect':
                    need(not self._faulted, 'RPC_SERVICE_FAULTED')
                    try:
                        observed = self._collect()
                        need(type(observed) is witness.StateDigest, 'RPC_COLLECTOR_UNAVAILABLE')
                    except Exception:
                        raise ValueError('RPC_COLLECTOR_UNAVAILABLE') from None
                    key = 'after' if op == 'commit' else 'current'
                    need(observed == params[key], 'RPC_COLLECTOR_MISMATCH')
                    params[key] = observed
                try:
                    result = getattr(witness, op)(self._conn, self._pin, **params)
                except BaseException:
                    # Even a failed acknowledgement may correspond to a durable
                    # mutation. No automatic retry on this service instance.
                    if op in ('prepare', 'commit'):
                        self._faulted = True
                    raise
                return _encode({**response, 'ok': True, 'result':
                                _ticket_wire(result) if op == 'prepare' else asdict(result)})
            except Exception as exc:
                code = str(exc) if type(exc) is ValueError and str(exc) in _ERRORS else 'RPC_SERVICE_UNAVAILABLE'
                # Failed collection is not evidence that the underlying state is
                # safe. Stop mutation until separately restarted/inspected.
                if op != 'inspect':
                    self._faulted = True
                return _encode({**response, 'ok': False, 'error': code})


class WitnessEndpoint:
    """Client implementing the existing WitnessedTransitions endpoint interface.

    connect() returns a context manager yielding (authenticated service peer,
    exchange). The peer is checked before any request bytes (including a ticket)
    are sent. exchange(raw) returns response bytes on that same channel. Both
    operations must be bounded and must not retry, cache responses, or derive
    identities from message fields. The endpoint never receives the witness DB.
    """
    def __init__(self, *, pin, witness_peer, connect):
        need(type(pin) is witness.WitnessPin and type(witness_peer) is PeerIdentity and callable(connect))
        self._pin, self._peer, self._connect = pin, witness_peer, connect
        self._faulted = False
        self._guard = threading.Lock()

    def _call(self, op, params):
        with self._guard:
            need(op == 'inspect' or not self._faulted, 'RPC_CLIENT_FAULTED')
            try:
                _params(op, params)
                request = {'version': VERSION, 'request_id': secrets.token_hex(16),
                           'witness_id': self._pin.witness_id, 'scope_sha256': self._pin.scope_sha256,
                           'operation': op, 'params': params}
                # Verify transport identity before disclosing the ticket.
                completed = False
                with self._connect() as (peer, exchange):
                    need(type(peer) is PeerIdentity and peer == self._peer and callable(exchange),
                         'RPC_PEER_MISMATCH')
                    raw = exchange(_encode(request))
                    completed = True
                need(completed, 'RPC_CHANNEL_SUPPRESSED')
                response = _decode(raw)
                common = set(request) - {'params'}
                need(all(response.get(k) == request[k] for k in common), 'RPC_RESPONSE_MISMATCH')
                if response.get('ok') is False:
                    need(set(response) == common | {'ok', 'error'} and type(response['error']) is str
                         and response['error'] in _ERRORS, 'RPC_RESPONSE_MISMATCH')
                    raise ValueError(response['error'])
                need(response.get('ok') is True and set(response) == common | {'ok', 'result'},
                     'RPC_RESPONSE_MISMATCH')
                if op == 'prepare':
                    ticket = _ticket(response['result'])
                    need(ticket.witness_id == self._pin.witness_id and ticket.scope_sha256 == self._pin.scope_sha256
                         and ticket.generation == params['generation'] and ticket.operation_id == params['operation_id']
                         and ticket.before_sha256 == _state(params['current']).digest(), 'RPC_RESPONSE_MISMATCH')
                    return ticket
                head = _head(response['result'])
                if op == 'verify_current':
                    need(head.generation == params['generation'] and head.pending_operation is None
                         and head.state_sha256 == _state(params['current']).digest(), 'RPC_RESPONSE_MISMATCH')
                if op == 'commit':
                    need(head.generation == params['ticket']['generation'] + 1 and head.pending_operation is None
                         and head.state_sha256 == _state(params['after']).digest(), 'RPC_RESPONSE_MISMATCH')
                return head
            except BaseException:
                self._faulted = True
                raise

    def inspect(self):
        return self._call('inspect', {})

    def verify_current(self, *, current, generation):
        need(type(current) is witness.StateDigest)
        return self._call('verify_current', {'current': asdict(current), 'generation': generation})

    def prepare(self, *, current, generation, operation_id):
        need(type(current) is witness.StateDigest)
        return self._call('prepare', {'current': asdict(current), 'generation': generation, 'operation_id': operation_id})

    def commit(self, *, ticket, after):
        need(type(after) is witness.StateDigest)
        return self._call('commit', {'ticket': _ticket_wire(ticket), 'after': asdict(after)})
