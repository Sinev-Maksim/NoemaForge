"""Local NEC diagnostic storage over existing NW ledger evidence.

One SQLite row atomically retains a block, its capture/cursor and exact headers.
The capture commitment is an artifact reference in the existing block, not a
second security ledger. External pins/checkpoints and classified source evidence
are mandatory. This is not a Witness, source authority or live admission path.
"""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import sqlite3

from nec_blocks import EvidenceChain, MAX_BLOCKS, validate_pin
from nec_canonical import canonical_bytes, digest, parse_canonical, require
from nec_events import ID, SHA, fields, integer, matches, summarize, validate_source
from nec_nw_lab_adapter import capture_verified_rows, MAX_LEDGER_ROWS

MAX_STORE_BYTES = 128 * 1024 * 1024
MAX_RETAINED_BYTES = 64 * 1024 * 1024
APP_ID = 0x4e454331
VERSION = 1
ZERO = '0' * 64
_PIN = 'CREATE TABLE nec_pin (singleton INTEGER PRIMARY KEY CHECK(singleton=1), body BLOB NOT NULL) STRICT'
_FRAMES = ('CREATE TABLE nec_frames (seq INTEGER PRIMARY KEY CHECK(seq>=1), block BLOB NOT NULL, '
           'capture BLOB NOT NULL, domain_header BLOB NOT NULL, task_header BLOB NOT NULL) STRICT')
_SOURCE_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}')
_ROW_ID = re.compile(r'nw:ledger-([1-9][0-9]{0,4})')
_CAPTURE_KEYS = ('status source_task_id grant_id stream_id after_seq after_sha256 through_seq ledger_head_sha256 '
                 'source_chain_status events inventory supporting_source_records accounting reserved_attempts '
                 'receipt_attempts pending_reservations round_commit_pending unresolved billing_authoritative '
                 'dispatch_authorized release_authorized').split()


class CommitUncertain(RuntimeError):
    """Do not retry; independently reconcile durable state and external pins."""


def _frozen(value):
    return parse_canonical(canonical_bytes(value))


def validate_store_pin(pin):
    fields(pin, ('chain', 'stream_id', 'source_task_id', 'grant_id', 'domain_header_sha256',
                 'task_header_sha256'), code='NEC_STORE_PIN')
    validate_pin(pin['chain'])
    require(pin['chain']['context']['visibility'] == 'local' and matches(pin['stream_id'], ID) and
            matches(pin['source_task_id'], _SOURCE_ID) and matches(pin['grant_id'], _SOURCE_ID) and
            matches(pin['domain_header_sha256'], SHA) and matches(pin['task_header_sha256'], SHA), 'NEC_STORE_PIN')


def initial_checkpoint(pin):
    validate_store_pin(pin)
    return {'sequence': 0, 'head_sha256': pin['chain']['genesis_sha256'],
            'source_seq': 0, 'source_head_sha256': ZERO}


def _validate_checkpoint(value):
    fields(value, ('sequence', 'head_sha256', 'source_seq', 'source_head_sha256'), code='NEC_STORE_CHECKPOINT')
    require(integer(value['sequence']) and integer(value['source_seq']) and
            matches(value['head_sha256'], SHA) and matches(value['source_head_sha256'], SHA), 'NEC_STORE_CHECKPOINT')


def capture_commitment(capture):
    """Bind cursor, complete normalized capture and supporting references to block."""
    return digest('block', {'kind': 'NECNWCaptureManifest',
                            'capture_sha256': hashlib.sha256(canonical_bytes(capture)).hexdigest()})


def _path(path):
    path = Path(path).absolute()
    require(path.is_file() and not path.is_symlink() and path.resolve(strict=True) == path and
            path.stat().st_size <= MAX_STORE_BYTES, 'NEC_STORE_PATH')
    return path


@contextmanager
def _connection(path):
    # Caller must own an isolated trusted root; this lexical/path check is not an
    # OS handle retention/ACL or hostile filesystem defense.
    path = _path(path)
    conn = sqlite3.connect(path.as_uri() + '?mode=rw', uri=True, isolation_level=None, timeout=1.0)
    try:
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 5 * 1024 * 1024)
        conn.execute('PRAGMA trusted_schema=OFF')
        require(conn.execute('PRAGMA journal_mode').fetchone()[0] == 'delete', 'NEC_STORE_JOURNAL')
        conn.execute('PRAGMA synchronous=EXTRA')
        require(conn.execute('PRAGMA synchronous').fetchone()[0] == 3, 'NEC_STORE_SYNC')
        yield conn
    finally:
        try:
            if conn.in_transaction:
                conn.execute('ROLLBACK')
        finally:
            conn.close()


def initialize(path, *, pin):
    """Explicit exclusive provisioning only. Never initialize on open or retry.

    If interrupted, retain the incomplete file for operator inspection.
    """
    pin = _frozen(pin)
    validate_store_pin(pin)
    path = Path(path).absolute()
    require(path.parent.is_dir() and path.parent.resolve(strict=True) == path.parent, 'NEC_STORE_PATH')
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    with _connection(path) as conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute(_PIN)
        conn.execute(_FRAMES)
        conn.execute(f'PRAGMA application_id={APP_ID}')
        conn.execute(f'PRAGMA user_version={VERSION}')
        conn.execute('INSERT INTO nec_pin VALUES(1,?)', (canonical_bytes(pin),))
        conn.execute('COMMIT')
    return read_verified(path, pin=pin, expected_checkpoint=initial_checkpoint(pin))['checkpoint']


def _schema(conn, pin):
    require(conn.execute('PRAGMA application_id').fetchone()[0] == APP_ID and
            conn.execute('PRAGMA user_version').fetchone()[0] == VERSION, 'NEC_STORE_VERSION')
    rows = conn.execute('SELECT type,name,sql FROM sqlite_schema ORDER BY name').fetchall()
    require(rows == [('table', 'nec_frames', _FRAMES), ('table', 'nec_pin', _PIN)], 'NEC_STORE_SCHEMA')
    require(conn.execute('SELECT singleton,body FROM nec_pin').fetchall() == [(1, canonical_bytes(pin))], 'NEC_STORE_PIN_DRIFT')


def _ref_seq(ref, stream):
    validate_source(ref)
    match = _ROW_ID.fullmatch(ref['record_id'])
    require(match is not None and ref['stream_id'] == stream, 'NEC_STORE_SOURCE_REF')
    return int(match.group(1))


def _validate_capture(capture, pin, before):
    fields(capture, _CAPTURE_KEYS, code='NEC_STORE_CAPTURE')
    require(capture['status'] == 'CLOSED_WINDOW_CAPTURED' and capture['pending_reservations'] == 0 and
            type(capture['pending_reservations']) is int and capture['round_commit_pending'] is False,
            'NEC_STORE_PENDING_NO_SEAL')
    require(capture['source_chain_status'] == 'local_replay_not_independent' and
            type(capture['unresolved']) is bool and all(capture[k] is False for k in
                ('billing_authoritative', 'dispatch_authorized', 'release_authorized')), 'NEC_STORE_CAPTURE_AUTHORITY')
    require(all(capture[k] == pin[k] for k in ('stream_id', 'source_task_id', 'grant_id')), 'NEC_STORE_SOURCE_SCOPE')
    require(type(capture['after_seq']) is int and capture['after_seq'] == before['source_seq'] and
            capture['after_sha256'] == before['source_head_sha256'] and integer(capture['through_seq']) and
            capture['after_seq'] < capture['through_seq'] <= MAX_LEDGER_ROWS and
            matches(capture['ledger_head_sha256'], SHA), 'NEC_STORE_CURSOR')
    context = pin['chain']['context']
    events = capture['events']
    out = summarize(events, context, capture['inventory'])
    require(capture['inventory']['status'] == 'incomplete' and out['coverage']['missing_records'] == 0 and
            canonical_bytes(out) == canonical_bytes(capture['accounting']), 'NEC_STORE_ACCOUNTING')
    require(type(capture['reserved_attempts']) is int and type(capture['receipt_attempts']) is int and
            capture['reserved_attempts'] == capture['receipt_attempts'] == out['attempts'] and
            out['phase_counts']['reserved'] == out['attempts'] and
            out['phase_counts']['receipt_complete'] + out['phase_counts']['unknown'] == out['attempts'], 'NEC_STORE_ACCOUNTING')
    last = before['source_seq']
    positions = set()
    for event in events:
        seq = _ref_seq(event['source'], pin['stream_id'])
        require(event['capture_profile'] == 'nw_lab_receipt' and last < seq <= capture['through_seq'], 'NEC_STORE_SOURCE_ORDER')
        positions.add(seq)
        last = seq
        # All observed receipt metrics in this adapter use the exact receipt row.
        require(all(m['source'] is None or m['source'] == event['source'] for m in event['metrics'].values()), 'NEC_STORE_SOURCE_REF')
    refs = capture['supporting_source_records']
    require(type(refs) is list and 0 < len(refs) <= MAX_LEDGER_ROWS, 'NEC_STORE_SUPPORTING_REFS')
    last = 0
    for ref in refs:
        seq = _ref_seq(ref, pin['stream_id'])
        require(last < seq <= capture['through_seq'] and seq not in positions, 'NEC_STORE_SUPPORTING_REFS')
        last = seq


def _evidence(block, capture, domain_header, task_header, pin):
    require(digest('discovery-header', domain_header) == pin['domain_header_sha256'] and
            digest('discovery-header', task_header) == pin['task_header_sha256'], 'NEC_STORE_HEADER_DRIFT')
    delta = block['payload']['context_delta']
    require(capture_commitment(capture) in delta['artifact_sha256'], 'NEC_STORE_CAPTURE_COMMITMENT')
    return dict(author_ref=block['author_ref'], sealed_at=block['sealed_at'], domain_header=domain_header,
                task_header=task_header, events=capture['events'], inventory=capture['inventory'],
                context_delta=delta['items'], artifact_refs=delta['artifact_sha256'],
                integrity_links=block['payload']['integrity']['links'])


def _next_checkpoint(block, capture):
    return {'sequence': block['sequence'], 'head_sha256': block['block_sha256'],
            'source_seq': capture['through_seq'], 'source_head_sha256': capture['ledger_head_sha256']}


def _replay(conn, pin):
    _schema(conn, pin)
    chain = EvidenceChain(pin['chain'])
    checkpoint = initial_checkpoint(pin)
    total = 0
    for seq, raw, capture_raw, domain_raw, task_raw in conn.execute(
            'SELECT seq,block,capture,domain_header,task_header FROM nec_frames ORDER BY seq LIMIT ?', (MAX_BLOCKS + 1,)):
        require(seq == chain.sequence + 1 and seq <= MAX_BLOCKS, 'NEC_STORE_SEQUENCE')
        parts = (raw, capture_raw, domain_raw, task_raw)
        require(all(type(part) is bytes for part in parts), 'NEC_STORE_RECORD_TYPE')
        total += sum(len(part) for part in parts)
        require(total <= MAX_RETAINED_BYTES, 'NEC_STORE_CAPACITY')
        block, capture, domain_header, task_header = map(parse_canonical, parts)
        _validate_capture(capture, pin, checkpoint)
        chain.append(block, **_evidence(block, capture, domain_header, task_header, pin))
        checkpoint = _next_checkpoint(block, capture)
    return chain, checkpoint, total


def read_verified(path, *, pin, expected_checkpoint):
    """Verify against an externally retained checkpoint, never a self-read pin."""
    pin, expected = _frozen(pin), _frozen(expected_checkpoint)
    validate_store_pin(pin)
    _validate_checkpoint(expected)
    with _connection(path) as conn:
        conn.execute('BEGIN')
        chain, checkpoint, _ = _replay(conn, pin)
        require(checkpoint == expected, 'NEC_STORE_CHECKPOINT_DRIFT')
        return {'checkpoint': checkpoint, 'blocks': chain.blocks(),
                'status': 'MATCHES_SUPPLIED_CHECKPOINT_NOT_INDEPENDENT_ATTESTATION'}


def read_frame_verified(path, *, pin, expected_checkpoint, sequence):
    """Return one retained normalized proof only after full checkpoint replay.

    This is a local authorized-caller API, not a discovery/share endpoint.
    Raw original ledger/provider artifacts remain independently retained sources.
    """
    pin, expected = _frozen(pin), _frozen(expected_checkpoint)
    validate_store_pin(pin)
    _validate_checkpoint(expected)
    require(integer(sequence) and sequence >= 1, 'NEC_STORE_SEQUENCE')
    with _connection(path) as conn:
        conn.execute('BEGIN')
        chain, checkpoint, _ = _replay(conn, pin)
        require(checkpoint == expected, 'NEC_STORE_CHECKPOINT_DRIFT')
        require(sequence <= chain.sequence, 'NEC_STORE_SEQUENCE')
        row = conn.execute('SELECT block,capture,domain_header,task_header FROM nec_frames WHERE seq=?',
                           (sequence,)).fetchone()
        require(row is not None, 'NEC_STORE_SEQUENCE')
        block, capture, domain_header, task_header = map(parse_canonical, row)
        return {'checkpoint': checkpoint, 'block': block, 'capture': capture,
                'domain_header': domain_header, 'task_header': task_header,
                'status': 'MATCHES_SUPPLIED_CHECKPOINT_NOT_INDEPENDENT_ATTESTATION'}


def inspect_untrusted(path, *, pin):
    """Diagnostic only, e.g. after ambiguous commit; cannot establish freshness."""
    pin = _frozen(pin)
    validate_store_pin(pin)
    with _connection(path) as conn:
        conn.execute('BEGIN')
        chain, checkpoint, _ = _replay(conn, pin)
        return {'checkpoint': checkpoint, 'blocks': chain.blocks(), 'status': 'UNANCHORED_DIAGNOSTIC_ONLY'}


def _insert(conn, block, capture, domain_header, task_header, total):
    parts = tuple(map(canonical_bytes, (block, capture, domain_header, task_header)))
    require(total + sum(map(len, parts)) <= MAX_RETAINED_BYTES, 'NEC_STORE_CAPACITY')
    conn.execute('INSERT INTO nec_frames VALUES(?,?,?,?,?)', (block['sequence'], *parts))


def _commit(conn):
    conn.execute('COMMIT')


def append_from_rows(path, *, pin, expected_checkpoint, expected_source_head, rows, supervisor_state,
                     ledger_digest, author_ref, sealed_at, domain_header, task_header,
                     context_delta=(), artifact_refs=(), integrity_links=()):
    """Atomically commit a closed source window, without advancing on failure.

    Caller must retain the actual source ledger lease and independent source
    head/checkpoint. The adapter verifies its supplied rows, not their origin.
    Source evidence stays in the original Ledger; normalized bytes are retained
    here for exact block replay. Never retry an uncertain commit automatically.
    """
    pin, expected = _frozen(pin), _frozen(expected_checkpoint)
    validate_store_pin(pin)
    _validate_checkpoint(expected)
    domain_header, task_header = _frozen(domain_header), _frozen(task_header)
    commit_attempted = False
    try:
        with _connection(path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            chain, before, total = _replay(conn, pin)
            require(before == expected, 'NEC_STORE_CHECKPOINT_DRIFT')
            capture = capture_verified_rows(rows=rows, supervisor_state=supervisor_state, ledger_digest=ledger_digest,
                expected_head=expected_source_head, stream_id=pin['stream_id'], source_task_id=pin['source_task_id'],
                grant_id=pin['grant_id'], context=pin['chain']['context'], after_seq=before['source_seq'],
                after_sha256=before['source_head_sha256'])
            _validate_capture(capture, pin, before)
            commitment = capture_commitment(capture)
            refs = list(artifact_refs)
            require(commitment not in refs, 'NEC_STORE_DUPLICATE_CAPTURE_COMMITMENT')
            data = dict(author_ref=author_ref, sealed_at=sealed_at, domain_header=domain_header, task_header=task_header,
                        events=capture['events'], inventory=capture['inventory'], context_delta=list(context_delta),
                        artifact_refs=refs + [commitment], integrity_links=list(integrity_links))
            block = chain.preview(**data)
            _evidence(block, capture, domain_header, task_header, pin)
            chain.append(block, **data)
            after = _next_checkpoint(block, capture)
            _insert(conn, block, capture, domain_header, task_header, total)
            commit_attempted = True
            _commit(conn)
    except Exception as exc:
        if commit_attempted:
            raise CommitUncertain('NEC_STORE_COMMIT_UNCERTAIN_NO_RETRY') from exc
        raise
    try:
        read_verified(path, pin=pin, expected_checkpoint=after)
    except Exception as exc:
        raise CommitUncertain('NEC_STORE_READBACK_UNCERTAIN_NO_RETRY') from exc
    return {'checkpoint': after, 'block': block, 'status': 'PERSISTED_READBACK_MATCH_NOT_INDEPENDENT_ATTESTATION'}


def append_from_supervisor(path, *, supervisor, **inputs):
    """Explicit diagnostic wrapper; lock order Supervisor lease -> NEC SQLite.

    Never call from an already-held Supervisor lease. No dispatch or source write.
    Actual wrapper requires exact Supervisor source/host qualification separately.
    """
    from nw_continuous_supervisor import Supervisor, digest as ledger_digest
    require(type(supervisor) is Supervisor, 'NEC_NW_SUPERVISOR_TYPE')
    # Keep the new evidence store separate from the authoritative ledger root.
    # This is lexical separation only; actual host protection is still pending.
    path = _path(path)
    ledger_root = Path(supervisor.ledger.root).resolve(strict=True)
    store_root = path.parent
    require(store_root != ledger_root and store_root not in ledger_root.parents and
            ledger_root not in store_root.parents, 'NEC_STORE_LEDGER_ROOT_OVERLAP')
    result = None
    try:
        with supervisor.ledger.lease():
            rows = supervisor.ledger.read()
            result = append_from_rows(path, rows=rows, supervisor_state=supervisor._replay(rows),
                                      ledger_digest=ledger_digest, **inputs)
    except Exception as exc:
        if result is not None:
            raise CommitUncertain('NEC_STORE_SOURCE_LEASE_EXIT_UNCERTAIN_NO_RETRY') from exc
        raise
    require(result is not None, 'NEC_STORE_SOURCE_LEASE_SUPPRESSED_FAILURE')
    return result
