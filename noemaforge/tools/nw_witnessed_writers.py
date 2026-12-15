"""Explicit witnessed Supervisor ledger and launch-claim writer composition.

Uses the actual existing Ledger.append and claim_launch writers. This is a
local integration candidate, not an installed OS boundary or grant issuer.
The independently configured transition client must provide a complete retained
collector and all-writer barrier. The caller still owns grant authorization
and the supervisor lease (lock order: supervisor lease -> transition barrier).
Old Supervisor instances and direct writers are NOT excluded by this module.
"""
from contextlib import contextmanager
from dataclasses import asdict
import json
import os
from pathlib import Path
import sqlite3
import threading
import uuid

import nw_rollback_snapshot as snapshot
import nw_witnessed_transitions as transitions
import pipeline_lease_physical as physical
from windows_claim_guard import claim_record


def need(ok, code):
    if not ok:
        raise ValueError(code)


def _separate(a, b):
    return a != b and a not in b.parents and b not in a.parents


class _LedgerView:
    """The supervisor's existing public ledger interface; no raw append fallback."""
    def __init__(self, writers, raw):
        self._writers = writers
        self.root, self.path = raw.root, raw.path
        self.lock_path, self.heartbeat = raw.lock_path, raw.heartbeat

    def read(self):
        return self._writers.read()

    def append(self, kind, payload):
        return self._writers.append(kind, payload)

    @contextmanager
    def lease(self):
        # The supervisor lease is always outside the transition barrier.
        owner=threading.get_ident()
        self._writers.require_bound()
        need(self._writers._lease_owner != owner,'WRITERS_LEASE_REENTRY')
        body_error=None
        body_finished=False
        entered=False
        try:
            with self._writers._raw.lease():
                entered=True
                need(self._writers._lease_owner is None,'WRITERS_LEASE_CONFLICT')
                self._writers._lease_owner=owner
                try:
                    yield
                    body_finished=True
                except BaseException as exc:
                    body_error=exc
                    raise
                finally:
                    self._writers._lease_owner=None
            need(body_finished,'WRITERS_LEASE_SUPPRESSED')
        except BaseException as exc:
            if entered and exc is not body_error:
                self._writers._client._faulted=True
            raise


class WitnessedWriters:
    """Attach exactly once to an actual Supervisor, after checking clean state.

    All existing supervisor calls through self.ledger now use the same client.
    Raw legacy mode is deliberately not removed yet. This does not authenticate
    a human owner, prove trusted storage or replace the production deny gate.
    """
    def __init__(self, *, supervisor, client, claim_root):
        from nw_continuous_supervisor import Supervisor, Ledger
        need(type(supervisor) is Supervisor and type(supervisor.ledger) is Ledger,
             'WRITERS_SUPERVISOR_REQUIRED')
        need(type(client) is transitions.WitnessedTransitions,'WRITERS_CLIENT_REQUIRED')
        root = Path(claim_root)
        raw = supervisor.ledger
        raw.require_lease()
        from nw_native_cli_round_driver import _plain
        _plain(raw.root,directory=True);_plain(raw.path);_plain(root,directory=True)
        need(root.resolve() == root and raw.root.resolve() == raw.root and
             _separate(root,raw.root) and _separate(root,client._database.parent) and
             _separate(raw.root,client._database.parent),'WRITERS_ROOT_SCOPE')
        self._supervisor, self._client, self._raw = supervisor, client, raw
        self.claim_root = root
        self._lease_owner = None
        self._view = _LedgerView(self, raw)
        # No initialization or creation of a missing ledger/witness/DB here.
        # Caller holds the supervisor lease during attachment.
        with self._connection() as conn:
            def check():
                before,_ = client._check(conn)
                self._rows(before)
                self._claims(before)
            client._locked(check)
        raw.require_lease()
        supervisor.ledger = self._view

    def require_bound(self, *, supervisor=None, database=None, claim_root=None, ledger_root=None):
        need(self._supervisor.ledger is self._view and self._view._writers is self and
             self._view.root == self._raw.root and self._view.path == self._raw.path and
             self._view.lock_path == self._raw.lock_path and self._view.heartbeat == self._raw.heartbeat and
             not self._raw._lease_faulted and not self._client._faulted,'WRITERS_UNAVAILABLE')
        need((supervisor is None or supervisor is self._supervisor) and
             (database is None or Path(database) == self._client._database) and
             (claim_root is None or Path(claim_root) == self.claim_root) and
             (ledger_root is None or Path(ledger_root) == self._raw.root),'WRITERS_SCOPE_DRIFT')

    def require_lease(self):
        self.require_bound()
        need(self._lease_owner == threading.get_ident(),'WRITERS_SUPERVISOR_LEASE_REQUIRED')
        self._raw.require_lease()

    def _connect(self):
        conn = sqlite3.connect(self._client._database.as_uri()+'?mode=rw',uri=True,timeout=5)
        try:
            conn.execute('PRAGMA synchronous=FULL')
            need(conn.execute('PRAGMA journal_mode').fetchone()==('wal',),'WRITERS_DATABASE_WAL_REQUIRED')
            return conn
        except BaseException:
            conn.close();raise

    @contextmanager
    def _connection(self):
        conn = self._connect()
        try:
            yield conn
        finally:
            try:
                conn.close()
            except BaseException:
                self._client._faulted=True
                raise

    def _rows(self, observation):
        from nw_continuous_supervisor import canonical
        from nw_native_cli_round_driver import _plain
        info = _plain(self._raw.path)
        need(info.st_nlink == 1 and info.st_size == len(observation.ledger),'WRITERS_LEDGER_SCOPE')
        rows = self._raw.read()
        need(b''.join(canonical(row)+b'\n' for row in rows) == observation.ledger,
             'WRITERS_LEDGER_SCOPE')
        return rows, self._supervisor._replay(rows)

    def _claims(self, observation):
        # Compare actual pinned root names/bytes to the collector inventory.
        # This is corroboration, not OS retention; the trusted collector and
        # writer exclusion must still independently establish completeness.
        from nw_native_cli_round_driver import _plain
        _plain(self.claim_root,directory=True)
        entries=[]
        for p in self.claim_root.iterdir():
            need(len(entries)<snapshot.MAX_CLAIMS,'WRITERS_CLAIM_INVENTORY')
            info=_plain(p)
            need(info.st_nlink==1 and 0<info.st_size<=snapshot.MAX_CLAIM_BYTES,'WRITERS_CLAIM_INVENTORY')
            with p.open('rb') as f:raw=f.read(snapshot.MAX_CLAIM_BYTES+1)
            need(len(raw)==info.st_size,'WRITERS_CLAIM_INVENTORY')
            entries.append((p.name,raw))
        need(tuple(sorted(entries))==observation.claims,'WRITERS_CLAIM_SCOPE')

    def read(self):
        self.require_bound()
        with self._connection() as conn:
            def action():
                before,_=self._client._check(conn)
                self._claims(before)
                return self._rows(before)[0]
            return self._client._locked(action)

    def append(self, kind, payload):
        from nw_continuous_supervisor import canonical,digest,utc,LAB_EVENT_KINDS,POLICY
        self.require_lease()
        # Freeze the exact bytes before taking the barrier. No external mutation
        # of the dict may change the event between semantic replay and append.
        need(type(payload) is dict and type(kind) is str and kind in snapshot._KINDS,'WRITERS_EVENT_SCHEMA')
        if kind in LAB_EVENT_KINDS:
            need(POLICY['provider_execution_enabled'] is True and POLICY['trusted_native_adapter_attested'] is True and
                 POLICY['native_nf_model_calls_authorized']==0,'PROVIDER_DISPATCH_POLICY_DISABLED')
        payload=json.loads(canonical(payload))
        def preflight(before):
            rows,_=self._rows(before);self._claims(before)
            prospective={'seq':len(rows)+1,'prev':rows[-1]['hash'] if rows else '0'*64,
                         'time':utc(),'kind':kind,'payload':payload}
            prospective['hash']=digest(prospective)
            snapshot.ledger_digest(before.ledger+canonical(prospective)+b'\n')
            self._supervisor._replay(rows+[prospective])
        def validate(before,after,result):
            transitions.validate_ledger_append(before,after,kind=kind,payload=payload)
            need(after.ledger[len(before.ledger):]==canonical(result)+b'\n','WRITERS_LEDGER_RESULT')
            self._rows(after);self._claims(after)
        with self._connection() as conn:
            return self._client._mutate(conn,operation_id='ledger-'+uuid.uuid4().hex,
                action=lambda:self._raw.append(kind,payload),validate=validate,preflight_observation=preflight)

    def claim(self, *, ticket, owner_grant_sha256, checkpoint, retain):
        """Create exactly one claim for the witnessed OPEN and reserved call.

        Only called by the protected NativeHostAuthority after its actual grant
        verification. checkpoint and retain are the host-side guard operations,
        not worker inputs. Retention and its verification precede witness COMMIT.
        """
        from nw_native_cli_grant import claim_launch
        self.require_lease()
        ticket_hash=physical._digest(ticket);scope=ticket.scope
        args=dict(call_id=scope.call_id,launch_sha256=scope.launch_sha256,
                  owner_grant_sha256=owner_grant_sha256,host_epoch=scope.host_epoch)
        record=claim_record(**args);name=scope.call_id+'.claim.json';path=self.claim_root/name
        def preflight(before):
            checkpoint()
            self._claims(before);_,state=self._rows(before)
            need(name not in dict(before.claims) and not os.path.lexists(path),'LAB_LAUNCH_ALREADY_CLAIMED')
            lab=state['lab_accounting'];call=lab['calls'].get(scope.call_id)
            need(type(call) is dict and call['outcome']=='UNKNOWN_RESERVED' and call['role']==scope.role,
                 'WRITERS_CLAIM_RESERVATION')
            grant=lab['grants'].get(call['grant_id'])
            need(type(grant) is dict and grant['task_id']==scope.task_id and
                 grant['owner_grant_sha256']==owner_grant_sha256,'WRITERS_CLAIM_GRANT')
            active=transitions._active(transitions._lease_map(before))
            expected={'scope':asdict(scope),'ticket_sha256':ticket_hash,'root':None}
            audit=[r for r in before.events if r[1]==physical.RUN]
            need(active is not None and (active['lease_id'],active['owner'],active['task_id'])==
                 (scope.lease_id,scope.owner,scope.task_id) and
                 physical._parse(active['metadata']).get(physical.KEY)==expected and
                 bool(audit) and audit[-1][3]==physical.OPEN and physical._parse(audit[-1][4])==expected,
                 'WRITERS_CLAIM_OPEN_REQUIRED')
        def action():
            result=claim_launch(self.claim_root,**args)
            need(result==path,'WRITERS_CLAIM_RESULT')
            retain(**args)
            return result
        def validate(before,after,result):
            transitions.validate_claim_add(before,after,name=name,record=record)
            self._rows(after);self._claims(after)
        with self._connection() as conn:
            return self._client._mutate(conn,operation_id='claim-'+uuid.uuid4().hex,
                action=action,validate=validate,preflight_observation=preflight,postcheck=checkpoint)
