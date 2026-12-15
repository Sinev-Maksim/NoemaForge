"""Trusted transition adapter candidate for the independent rollback witness.

This is not an authenticated IPC endpoint, host attestor or a replacement for
OS writer exclusion. All callers must share the same independently enforced
writer barrier. The endpoint and file collector are trusted host dependencies,
not request/worker inputs. Legacy APIs are not made safe merely by this module.
The adapter never provisions, repairs, reconstructs tickets or retries writes.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import uuid

import nw_rollback_snapshot as snapshot
import nw_rollback_witness as witness
import pipeline_lease_atomic as atomic
import pipeline_lease_physical as physical


def need(ok, code):
    if not ok:
        raise ValueError(code)


@dataclass(frozen=True)
class Observation:
    digest: witness.StateDigest
    schema: tuple
    leases: tuple
    events: tuple
    ledger: bytes
    claims: tuple


def observe(conn, *, read_files):
    """Under the caller's sole writer barrier, use one actual DB transaction.

    read_files must read a retained verified complete inventory; a supplied
    digest or report is not sufficient. No claim of OS protection here.
    """
    need(type(conn) is sqlite3.Connection and not conn.in_transaction,
         'TRANSITION_CONNECTION')
    need(conn.execute('PRAGMA main.synchronous').fetchone()[0] in (2,3) and
         conn.execute('PRAGMA main.journal_mode').fetchone()[0].lower() in
         ('wal','delete','truncate','persist'), 'TRANSITION_DURABILITY')
    conn.execute('BEGIN IMMEDIATE')
    try:
        ledger, claims = read_files()
        digest = snapshot.collect(conn, ledger_bytes=ledger, claims=claims)
        schema = tuple(tuple(r) for r in conn.execute(
            "SELECT name,sql FROM main.sqlite_master WHERE name IN ('llm_leases','events') ORDER BY name"))
        leases = tuple(tuple(r) for r in conn.execute('SELECT '+','.join(snapshot._LEASE)+
            ' FROM main.llm_leases ORDER BY lease_id COLLATE BINARY'))
        events = tuple(tuple(r) for r in conn.execute('SELECT '+','.join(snapshot._EVENT)+
            ' FROM main.events WHERE '+snapshot._AUDIT+' ORDER BY id'))
        return Observation(digest,schema,leases,events,ledger,tuple(sorted(claims)))
    finally:
        conn.execute('ROLLBACK')


def _unchanged(before, after, *, part):
    need(before.schema == after.schema,'TRANSITION_SCHEMA_DRIFT')
    if part != 'database':
        need((before.leases,before.events,before.digest.database_sha256)==
             (after.leases,after.events,after.digest.database_sha256),'TRANSITION_DATABASE_DRIFT')
    if part != 'ledger':
        need(before.ledger == after.ledger,'TRANSITION_LEDGER_DRIFT')
    if part != 'claims':
        need(before.claims == after.claims,'TRANSITION_CLAIMS_DRIFT')


def _event_delta(before, after, *, count, run):
    _unchanged(before,after,part='database')
    need(after.events[:len(before.events)] == before.events,'TRANSITION_AUDIT_HISTORY')
    rows=after.events[len(before.events):]
    need(len(rows)==count and all(r[1]==run for r in rows),'TRANSITION_AUDIT_DELTA')
    return rows


def _lease_map(obs):
    return {r[0]:dict(zip(snapshot._LEASE,r)) for r in obs.leases}


def _check_rows(expected, after):
    need(expected == _lease_map(after),'TRANSITION_LEASE_DELTA')


def _active(rows):
    active=[r for r in rows.values() if r['state']=='active']
    need(len(active)<=1,'TRANSITION_AMBIGUOUS_LEASE')
    return active[0] if active else None


def _payload(row):
    return physical._parse(row[4])


def _timestamp(value):
    return atomic._utc(value)


def _logical_acquire(before, after, result, args):
    rows=_lease_map(before); active=_active(rows)
    ev=_event_delta(before,after,count=1+int(active is not None),run='_runtime')
    lid=args['lease_id'];now=ev[-1][2]
    need(lid not in rows and ev[-1][3]=='llm_lease_acquired' and
         result=={'lease_id':lid,'owner':args['owner'],'task_id':args['task_id'],
                  'priority':args['priority'],'expires_at':atomic._stamp(_timestamp(now)+timedelta(seconds=args['ttl_seconds']))}
         and _payload(ev[-1])==result,'TRANSITION_ACQUIRE_EVENT')
    if active is not None:
        expired=_timestamp(active['expires_at'])<=_timestamp(now)
        state='expired' if expired else 'preempted'
        need((expired or args['preempt']) and ev[0][2]==now and ev[0][3]=='llm_lease_'+state and
             _payload(ev[0])=={'lease_id':active['lease_id'],'by':args['owner']},'TRANSITION_ACQUIRE_PREVIOUS')
        active.update(state=state,updated_at=now)
    rows[lid]={**result,'state':'active','acquired_at':now,'updated_at':now,
               'metadata':json.dumps({'reason':args['reason'],'mode':'switchable','max_active_llms':1},sort_keys=True)}
    _check_rows(rows,after)


def _logical_finish(before, after, result, args):
    rows=_lease_map(before);active=_active(rows)
    ev,=_event_delta(before,after,count=1,run='_runtime')
    now=ev[2]
    need(active is not None and (args['lease_id'] is None or active['lease_id']==args['lease_id']),
         'TRANSITION_FINISH_SCOPE')
    state='expired' if _timestamp(active['expires_at'])<=_timestamp(now) else ('preempted' if args['preempt'] else 'released')
    need(result=={'lease_id':active['lease_id'],'state':state} and ev[3]=='llm_lease_'+state and
         _payload(ev)=={'lease_id':active['lease_id'],**({'reason':args['reason']} if args['preempt'] else {})},
         'TRANSITION_FINISH_EVENT')
    active.update(state=state,updated_at=now);_check_rows(rows,after)


def _physical_delta(before,after,*,kind,ticket,pid=None,creation_ticks=None,exit_code=None,total=None,terminated=None):
    from dataclasses import asdict
    rows=_lease_map(before);active=_active(rows);scope=ticket.scope
    need(active is not None and (active['lease_id'],active['owner'],active['task_id'])==
         (scope.lease_id,scope.owner,scope.task_id),'TRANSITION_FENCE_SCOPE')
    ev,=_event_delta(before,after,count=1,run=physical.RUN)
    need(ev[3]==kind,'TRANSITION_FENCE_EVENT')
    meta=physical._parse(active['metadata']);old=meta.get(physical.KEY)
    base={'scope':asdict(scope),'ticket_sha256':physical._digest(ticket),'root':None}
    if kind==physical.OPEN:
        need(old is None,'TRANSITION_FENCE_PREVIOUS');new=base
    else:
        root=physical._root(pid,creation_ticks);new={**base,'root':root}
        need(old==(base if kind==physical.BOUND else new),'TRANSITION_FENCE_PREVIOUS')
        if kind==physical.CLOSED:
            new={**new,'drain':{'exit_code':exit_code,'total':total,'terminated':terminated}}
    physical._record(new,kind)
    need(_payload(ev)==new,'TRANSITION_FENCE_EVENT')
    if kind==physical.CLOSED:del meta[physical.KEY]
    else:meta[physical.KEY]=new
    active.update(metadata=physical._json(meta),updated_at=ev[2]);_check_rows(rows,after)


def validate_ledger_append(before,after,*,kind,payload):
    """Exact one-event append only; semantic Supervisor replay is separate."""
    _unchanged(before,after,part='ledger')
    need(after.ledger.startswith(before.ledger),'TRANSITION_LEDGER_HISTORY')
    tail=after.ledger[len(before.ledger):]
    need(tail.endswith(b'\n') and tail.count(b'\n')==1,'TRANSITION_LEDGER_DELTA')
    row=snapshot._decode(tail[:-1],'TRANSITION_LEDGER_DELTA')
    need(row['kind']==kind and snapshot._canonical(row['payload'])==snapshot._canonical(payload),
         'TRANSITION_LEDGER_EVENT')


def validate_claim_add(before,after,*,name,record):
    """Exactly one new immutable claim, no historical claim deletion/change."""
    _unchanged(before,after,part='claims');entries=dict(before.claims)
    need(name not in entries,'TRANSITION_CLAIM_REPLAY');entries[name]=record
    need(tuple(sorted(entries.items()))==after.claims,'TRANSITION_CLAIM_DELTA')



@dataclass(frozen=True)
class _Refusal:
    error: Exception


def _preflight(conn, operation, args):
    """Reject predictable API refusals before creating an irreversible PREPARE.

    This is not permission to skip the existing atomic checks. The actual
    operation revalidates the current time, scope and state in its own txn.
    A later unexpected refusal still leaves PREPARE pending.
    """
    conn.execute('BEGIN IMMEDIATE')
    try:
        now=datetime.now(timezone.utc)
        if operation in ('acquire','finish'):
            physical.assert_available(conn)
            active,expired=atomic._active_row(conn,now)
            if operation=='acquire':
                atomic._id(args['owner']);atomic._id(args['task_id']);atomic._id(args['lease_id'])
                need(type(args['priority']) is int and -(2**63)<=args['priority']<2**63 and
                     type(args['ttl_seconds']) is int and args['ttl_seconds']>0 and
                     type(args['reason']) is str and len(args['reason'])<=4096 and
                     type(args['preempt']) is bool,'TRANSITION_REQUEST')
                try:now+timedelta(seconds=args['ttl_seconds'])
                except OverflowError:raise ValueError('TRANSITION_REQUEST') from None
                if conn.execute('SELECT 1 FROM llm_leases WHERE lease_id=?',(args['lease_id'],)).fetchone():
                    raise atomic.LeaseError('lease_id_reused')
                if active and not expired and not args['preempt']:
                    raise atomic.LeaseError('lease_busy',active)
            else:
                need(type(args['preempt']) is bool and type(args['reason']) is str and
                     len(args['reason'])<=4096,'TRANSITION_REQUEST')
                if not active or active['lease_id']!=args['lease_id']:
                    raise atomic.LeaseError('lease_not_active')
        elif operation=='reserve':
            scope=args['scope'];physical.require(type(scope) is physical.FenceScope,'physical_fence_scope_invalid')
            physical.assert_available(conn)
            physical._matching_active(conn,scope,now,fresh=True)
            physical.require(conn.execute("SELECT 1 FROM events WHERE run_id=? AND json_extract(payload,'$.scope.call_id')=? LIMIT 1",(physical.RUN,scope.call_id)).fetchone() is None,'physical_fence_call_reused')
        elif operation in ('bind','complete'):
            root=physical._root(args['pid'],args['creation_ticks'])
            kind,rec,_=physical._owned(conn,args['ticket'],now,fresh=operation=='bind')
            if operation=='bind':
                physical.require(kind==physical.OPEN,'physical_fence_root_already_bound')
            else:
                physical.require(kind==physical.BOUND and rec['root']==root,'physical_fence_root_mismatch')
                physical._record({**rec,'drain':{k:args[k] for k in ('exit_code','total','terminated')}},physical.CLOSED)
        else:raise ValueError('TRANSITION_OPERATION')
    finally:conn.execute('ROLLBACK')


_EXPECTED_REFUSALS=frozenset(('lease_busy','lease_id_reused','lease_not_active',
                            'lease_physical_fence_pending','physical_fence_lease_scope',
                            'physical_fence_call_reused','physical_fence_root_already_bound',
                            'physical_fence_root_mismatch','physical_fence_not_pending',
                            'physical_fence_ticket_mismatch'))


def _unwrap(result):
    if type(result) is _Refusal:raise result.error
    return result

class WitnessedTransitions:
    """Local broker-side protocol client, not itself a security boundary.

    Endpoint exposes inspect/verify_current/prepare/commit for one pinned scope;
    it must be an authenticated independent service before production use.
    barrier() is the trusted all-writer exclusion context, held across both
    durable acknowledgments. Never pass a request-supplied callback. Unknown
    result poisons this instance; no automatic recovery or no-op commit.
    """
    def __init__(self, *, endpoint, pin, database, barrier, read_files):
        need(type(pin) is witness.WitnessPin,'TRANSITION_WITNESS_PIN')
        path=Path(database)
        need(path.is_absolute() and path.is_file() and path.resolve()==path,
             'TRANSITION_DATABASE_PIN')
        self._endpoint=endpoint;self._pin=pin;self._database=path
        self._barrier=barrier;self._read_files=read_files;self._faulted=False

    def _locked(self, action):
        # Never mistake a suppressed exception or failed lock teardown for
        # successful verification. Conservatively fault this client.
        try:
            done=False
            with self._barrier():
                result=action();done=True
            need(done,'TRANSITION_BARRIER_SUPPRESSED')
            return result
        except BaseException:
            self._faulted=True;raise

    def _check(self, conn):
        need(not self._faulted,'TRANSITION_UNAVAILABLE')
        need(type(conn) is sqlite3.Connection and not conn.in_transaction,'TRANSITION_CONNECTION')
        dbs=conn.execute('PRAGMA database_list').fetchall()
        need(len(dbs)==1 and dbs[0][1]=='main' and Path(dbs[0][2])==self._database,
             'TRANSITION_DATABASE_PIN')
        before=observe(conn,read_files=self._read_files)
        head=self._endpoint.inspect()
        need(type(head) is witness.Head,'TRANSITION_WITNESS_HEAD')
        verified=self._endpoint.verify_current(current=before.digest,generation=head.generation)
        need(type(verified) is witness.Head and verified==head and head.pending_operation is None and
             head.state_sha256==before.digest.digest(),'TRANSITION_WITNESS_HEAD')
        return before,head

    def verify_current(self,conn):
        return self._locked(lambda:self._check(conn)[1])

    def _mutate(self, conn, *, operation_id, action, validate, preflight=None, postcheck=None,
                preflight_observation=None):
        def operation():
            before,head=self._check(conn)
            if preflight_observation is not None:
                preflight_observation(before)
            if preflight is not None:
                try:preflight()
                except atomic.LeaseError as exc:
                    if str(exc) in _EXPECTED_REFUSALS:return _Refusal(exc)
                    raise
            # Even a failed prepare acknowledgment may be durable. Poison this
            # instance on any uncertainty after attempting PREPARE.
            try:
                ticket=self._endpoint.prepare(current=before.digest,generation=head.generation,operation_id=operation_id)
                need(type(ticket) is witness.Ticket and ticket.witness_id==self._pin.witness_id and
                     ticket.scope_sha256==self._pin.scope_sha256 and ticket.generation==head.generation and
                     ticket.operation_id==operation_id and ticket.before_sha256==head.state_sha256,
                     'TRANSITION_WITNESS_TICKET')
                result=action()
                after=observe(conn,read_files=self._read_files)
                validate(before,after,result)
                # In the witnessed physical mode, a metadata failure after
                # SQLite COMMIT must leave witness PREPARE pending, not bless
                # CLOSED. This check is not atomic with external OS changes.
                if postcheck is not None:postcheck()
                committed=self._endpoint.commit(ticket=ticket,after=after.digest)
                need(type(committed) is witness.Head and committed.generation==head.generation+1 and
                     committed.pending_operation is None and committed.state_sha256==after.digest.digest(),
                     'TRANSITION_WITNESS_COMMIT')
                verified=self._endpoint.verify_current(current=after.digest,generation=committed.generation)
                need(type(verified) is witness.Head and verified==committed,'TRANSITION_WITNESS_COMMIT_READBACK')
                return result
            except BaseException:
                self._faulted=True;raise
        return _unwrap(self._locked(operation))

    def acquire(self,conn,*,operation_id,owner,task_id,priority=50,ttl_seconds=600,lease_id=None,reason='',preempt=False):
        args=dict(owner=owner,task_id=task_id,priority=priority,ttl_seconds=ttl_seconds,
                  lease_id=lease_id if lease_id is not None else 'lease_'+uuid.uuid4().hex,reason=reason,preempt=preempt)
        return self._mutate(conn,operation_id=operation_id,action=lambda:atomic.acquire(conn,**args),
                            validate=lambda b,a,r:_logical_acquire(b,a,r,args),
                            preflight=lambda:_preflight(conn,'acquire',args))

    def finish(self,conn,*,operation_id,lease_id,preempt=False,reason=''):
        # Require a concrete lease; the legacy no-active preempt no-op must
        # not create a durable witness PREPARE without a state transition.
        atomic._id(lease_id)
        args=dict(lease_id=lease_id,preempt=preempt,reason=reason)
        return self._mutate(conn,operation_id=operation_id,action=lambda:atomic.finish(conn,**args),
                            validate=lambda b,a,r:_logical_finish(b,a,r,args),
                            preflight=lambda:_preflight(conn,'finish',args))

    def active_snapshot(self,conn):
        def operation():
            self._check(conn)
            try:return atomic.active_snapshot(conn)
            except atomic.LeaseError as exc:
                if str(exc)=='lease_physical_fence_pending':return _Refusal(exc)
                raise
        return _unwrap(self._locked(operation))

    def status_snapshot(self,conn,*,limit):
        """Keep the verified active and historical lease rows under one barrier."""
        def operation():
            self._check(conn)
            try:return atomic._status_snapshot(conn,limit)
            except atomic.LeaseError as exc:
                if str(exc) in ('lease_physical_fence_pending','lease_invalid_limit'):return _Refusal(exc)
                raise
        return _unwrap(self._locked(operation))

    def reserve(self,conn,*,operation_id,scope,checkpoint=None):
        return self._mutate(conn,operation_id=operation_id,action=lambda:physical.reserve(conn,scope=scope,checkpoint=checkpoint),
                            validate=lambda b,a,t:_physical_delta(b,a,kind=physical.OPEN,ticket=t),
                            preflight=lambda:_preflight(conn,'reserve',dict(scope=scope)),postcheck=checkpoint)

    def bind_root(self,conn,*,operation_id,ticket,pid,creation_ticks,checkpoint=None):
        return self._mutate(conn,operation_id=operation_id,action=lambda:physical.bind_root(conn,ticket=ticket,pid=pid,creation_ticks=creation_ticks,checkpoint=checkpoint),
                            validate=lambda b,a,r:_physical_delta(b,a,kind=physical.BOUND,ticket=ticket,pid=pid,creation_ticks=creation_ticks),
                            preflight=lambda:_preflight(conn,'bind',dict(ticket=ticket,pid=pid,creation_ticks=creation_ticks)),postcheck=checkpoint)

    def verify_fence(self,conn,*,ticket,bound,checkpoint=None):
        def operation():
            self._check(conn)
            physical.verify(conn,ticket=ticket,bound=bound,checkpoint=checkpoint)
        return self._locked(operation)

    def complete(self,conn,*,operation_id,ticket,pid,creation_ticks,exit_code,total,terminated,checkpoint=None):
        args=dict(ticket=ticket,pid=pid,creation_ticks=creation_ticks,exit_code=exit_code,total=total,terminated=terminated)
        return self._mutate(conn,operation_id=operation_id,action=lambda:physical.complete(conn,checkpoint=checkpoint,**args),
                            validate=lambda b,a,r:_physical_delta(b,a,kind=physical.CLOSED,**args),
                            preflight=lambda:_preflight(conn,'complete',args),postcheck=checkpoint)
