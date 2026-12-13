"""Deterministic v1 rollback checkpoint for the NW lease/audit scope.

This is the serialization layer, not a filesystem collector or a grant.
The future trusted witness must obtain an actual quiescent SQLite snapshot,
verified retained ledger bytes and the complete protected claim inventory.
Do not call this on worker reports. Other pipeline tables are outside v1;
semantic Supervisor replay and transition authorization remain mandatory.
"""
import hashlib
import io
import json
import re
import sqlite3
from nw_rollback_witness import StateDigest, need

MAX_ROWS = 100_000
MAX_FIELD = 1_000_000
MAX_STATE_BYTES = 64 * 1024 * 1024
MAX_LEDGER_LINE = 99_999
MAX_CLAIMS = 4096
MAX_CLAIM_BYTES = 4096
_SHA = re.compile(r'[0-9a-f]{64}')
_CALL = re.compile(r'[a-z0-9][a-z0-9_-]{0,79}')
_KINDS = frozenset('REGISTER GRANT RESERVE SETTLE ROUND PAUSE RESUME NATIVE_BIND IPC_BIND IPC_HANDOFF LAB_GRANT LAB_RESERVE LAB_RECEIPT LAB_ROUND'.split())
_LEASE = ('lease_id','owner','task_id','priority','state','acquired_at','expires_at','updated_at','metadata')
_EVENT = ('id','run_id','ts','event_type','payload')
# Exact existing audit routes, not unrelated pipeline event streams.
_AUDIT = "(run_id='_native_physical_fence' OR (run_id='_runtime' AND substr(event_type,1,10)='llm_lease_'))"
_DOMAIN = b'NoemaForge.NW.rollback-snapshot.v1\0'


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def _decode(raw, code):
    def pairs(items):
        value = {}
        for k, v in items:
            need(k not in value, code); value[k] = v
        return value
    def constant(_): raise ValueError(code)
    try:
        value = json.loads(raw.decode('ascii'), object_pairs_hook=pairs, parse_constant=constant)
        need(type(value) is dict and _canonical(value) == raw, code)
        return value
    except (UnicodeError, RecursionError, OverflowError, TypeError, ValueError) as exc:
        raise ValueError(code) from exc


class _Stream:
    def __init__(self, domain):
        self.h = hashlib.sha256(_DOMAIN + domain + b'\0'); self.size = 0
    def add(self, raw):
        need(type(raw) is bytes and self.size + len(raw) <= MAX_STATE_BYTES, 'SNAPSHOT_SIZE')
        self.size += len(raw); self.h.update(len(raw).to_bytes(8, 'big')); self.h.update(raw)
    def digest(self): return self.h.hexdigest()


def _table(conn, name, columns, key, integer_fields, stream):
    # All identifiers here come from immutable internal constants.
    row = conn.execute('SELECT type,sql FROM main.sqlite_master WHERE name=?',(name,)).fetchone()
    need(row is not None and row[0]=='table' and type(row[1]) is str and 0<len(row[1])<=4096,
         'SNAPSHOT_SCHEMA')
    info = [tuple(r) for r in conn.execute('PRAGMA main.table_xinfo('+name+')')]
    need(tuple(r[1] for r in info)==columns and all(r[6]==0 and r[2].upper()==
         ('INTEGER' if r[1] in integer_fields else 'TEXT') and r[5]==int(r[1]==key) for r in info),
         'SNAPSHOT_SCHEMA')
    # The canonical source must provide this exact scoped schema; include its
    # DDL as part of the digest so schema changes require a new trusted state.
    stream.add(_canonical([name, row[1], info]))
    scope = _AUDIT if name=='events' else '1'
    stream.add(scope.encode('ascii'))
    count=conn.execute('SELECT count(*) FROM main.'+name+' WHERE '+scope).fetchone()[0]
    need(type(count) is int and 0<=count<=MAX_ROWS,'SNAPSHOT_ROW_COUNT')
    texts=[col for col in columns if col not in integer_fields]
    check=' OR '.join(f'typeof({col})<>\'text\' OR length(CAST({col} AS BLOB))>{MAX_FIELD}' for col in texts)
    check+=' OR '+' OR '.join(f'typeof({col})<>\'integer\'' for col in integer_fields)
    need(conn.execute('SELECT 1 FROM main.'+name+' WHERE '+scope+' AND ('+check+') LIMIT 1').fetchone() is None,'SNAPSHOT_ROW_TYPE_SIZE')
    stream.add(_canonical(count)); seen=0; last=None
    for raw in conn.execute('SELECT '+','.join(columns)+' FROM main.'+name+' WHERE '+scope+' ORDER BY '+key+' COLLATE BINARY'):
        values=tuple(raw)
        need(all(type(v) is (int if col in integer_fields else str) for col,v in zip(columns,values)),
             'SNAPSHOT_ROW_TYPE_SIZE')
        if name=='events':
            need(values[0]>0 and (last is None or values[0]>last),'SNAPSHOT_EVENT_ID');last=values[0]
        stream.add(_canonical(values));seen+=1
    need(seen==count,'SNAPSHOT_ROW_COUNT')
    return last


def database_digest(conn):
    """Use a caller-held consistent transaction and exclusive writer barrier.

    in_transaction alone cannot prove BEGIN IMMEDIATE or global quiescence.
    No PRAGMA mutation, connection creation or raw SQLite/WAL page hashing.
    """
    need(type(conn) is sqlite3.Connection and conn.in_transaction,'SNAPSHOT_TRANSACTION_REQUIRED')
    dbs=conn.execute('PRAGMA database_list').fetchall()
    need(len(dbs)==1 and dbs[0][1]=='main' and bool(dbs[0][2]),'SNAPSHOT_DATABASE_REQUIRED')
    stream=_Stream(b'database')
    _table(conn,'llm_leases',_LEASE,'lease_id',{'priority'},stream)
    last=_table(conn,'events',_EVENT,'id',{'id'},stream)
    # Sanity-check AUTOINCREMENT relative to the scoped audit. Do not bind the
    # global high-water number: unrelated pipeline events can advance it.
    need(conn.execute("SELECT 1 FROM main.sqlite_master WHERE type='table' AND name='sqlite_sequence'").fetchone() is not None,
         'SNAPSHOT_SEQUENCE_SCHEMA')
    seq=conn.execute("SELECT seq FROM main.sqlite_sequence WHERE name='events' LIMIT 2").fetchall()
    need(len(seq)<=1 and (not seq or type(seq[0][0]) is int and seq[0][0]>=0) and
         (last is None or bool(seq) and seq[0][0]>=last),'SNAPSHOT_SEQUENCE_DRIFT')
    return stream.digest()


def ledger_digest(raw):
    """Exact canonical event chain; caller also runs actual Supervisor replay."""
    need(type(raw) is bytes and len(raw)<=MAX_STATE_BYTES and (not raw or raw.endswith(b'\n')),
         'SNAPSHOT_LEDGER_SIZE_OR_TORN')
    stream=_Stream(b'ledger');prev='0'*64
    # Split only on the writer's actual LF; no Unicode/newline normalization.
    for i,full_line in enumerate(io.BytesIO(raw),1):
        need(i<=MAX_ROWS,'SNAPSHOT_ROW_COUNT')
        need(full_line.endswith(b'\n') and 1<len(full_line)<=MAX_LEDGER_LINE+1,'SNAPSHOT_LEDGER_LINE')
        line=full_line[:-1]
        row=_decode(line,'SNAPSHOT_LEDGER_RECORD')
        need(set(row)=={'seq','prev','time','kind','payload','hash'} and type(row['seq']) is int and row['seq']==i and
             row['prev']==prev and type(row['time']) is str and type(row['kind']) is str and row['kind'] in _KINDS and
             type(row['payload']) is dict and type(row['hash']) is str and _SHA.fullmatch(row['hash']) is not None,
             'SNAPSHOT_LEDGER_CHAIN')
        need(hashlib.sha256(_canonical({k:v for k,v in row.items() if k!='hash'})).hexdigest()==row['hash'],
             'SNAPSHOT_LEDGER_HASH')
        prev=row['hash'];stream.add(line)
    return stream.digest()


def claims_digest(entries):
    """Hash the full sorted inventory, not merely the most recent claim."""
    need(type(entries) is tuple and len(entries)<=MAX_CLAIMS,'SNAPSHOT_CLAIM_INVENTORY')
    seen=set(); validated=[]
    for entry in entries:
        need(type(entry) is tuple and len(entry)==2,'SNAPSHOT_CLAIM_INVENTORY')
        name, raw=entry
        need(type(name) is str and name.endswith('.claim.json') and type(raw) is bytes and
             0<len(raw)<=MAX_CLAIM_BYTES and raw.endswith(b'\n'),'SNAPSHOT_CLAIM_FORMAT')
        cid=name[:-len('.claim.json')]
        need(_CALL.fullmatch(cid) is not None and not re.fullmatch(r'(?:con|prn|aux|nul|com[1-9]|lpt[1-9])',cid) and
             name not in seen,'SNAPSHOT_CLAIM_NAME')
        row=_decode(raw[:-1],'SNAPSHOT_CLAIM_FORMAT')
        need(set(row)=={'call_id','launch_sha256','owner_grant_sha256','host_epoch'} and row['call_id']==cid and
             all(type(row[k]) is str and _SHA.fullmatch(row[k]) is not None for k in ('launch_sha256','owner_grant_sha256','host_epoch')),
             'SNAPSHOT_CLAIM_RECORD')
        seen.add(name);validated.append((name,raw))
    stream=_Stream(b'claims')
    for name,raw in sorted(validated):stream.add(name.encode('ascii'));stream.add(raw)
    return stream.digest()


def collect(conn, *, ledger_bytes, claims):
    return StateDigest(database_digest(conn), ledger_digest(ledger_bytes), claims_digest(claims))
