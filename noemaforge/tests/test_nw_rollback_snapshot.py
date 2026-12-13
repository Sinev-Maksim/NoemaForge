"""Actual SQLite + exact ledger/claim serialization, not native OS collection."""
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import nw_rollback_witness as w
import nw_rollback_snapshot as s
import pipeline_lease_atomic as a
import pipeline_lease_physical as f

LEASE="CREATE TABLE llm_leases (lease_id TEXT PRIMARY KEY, owner TEXT NOT NULL, task_id TEXT NOT NULL, priority INTEGER NOT NULL, state TEXT NOT NULL, acquired_at TEXT NOT NULL, expires_at TEXT NOT NULL, updated_at TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}')"
EVENT="CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL, ts TEXT NOT NULL, event_type TEXT NOT NULL, payload TEXT NOT NULL)"


def event(seq,prev,kind='REGISTER'):
    row={'seq':seq,'prev':prev,'time':'2026-12-13T00:00:00Z','kind':kind,'payload':{}}
    row['hash']=hashlib.sha256(s._canonical(row)).hexdigest()
    return row,s._canonical(row)+b'\n'


def claim(cid):
    return cid+'.claim.json',s._canonical({'call_id':cid,'launch_sha256':'a'*64,'owner_grant_sha256':'b'*64,'host_epoch':'c'*64})+b'\n'


def crash_after_broker_change(witness_path, broker_path, pin, before):
    witness=sqlite3.connect(witness_path,isolation_level=None)
    witness.execute('PRAGMA synchronous=FULL')
    w.prepare(witness,pin,current=before,generation=0,operation_id='crash-after-change')
    broker=sqlite3.connect(broker_path,isolation_level=None)
    broker.execute('PRAGMA synchronous=FULL')
    broker.execute("UPDATE llm_leases SET state='RELEASED'")
    broker.close()
    os._exit(38)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
        self.path=self.root/'broker.sqlite';self.db=sqlite3.connect(self.path,isolation_level=None);self.addCleanup(self.db.close)
        self.db.execute(LEASE);self.db.execute(EVENT)
        self.first,self.ledger=event(1,'0'*64);self.claims=(claim('first'),)
        self.db.execute("INSERT INTO llm_leases VALUES('lease','broker','task',50,'ACTIVE','a','b','a','{}')")
        self.db.execute("INSERT INTO events(run_id,ts,event_type,payload) VALUES('_native_physical_fence','a','llm_physical_fence_open','{}')")

    def collect(self,ledger=None,claims=None):
        self.db.execute('BEGIN IMMEDIATE')
        try:return s.collect(self.db,ledger_bytes=self.ledger if ledger is None else ledger,claims=self.claims if claims is None else claims)
        finally:self.db.execute('ROLLBACK')

    def code(self,code,fn,*args,**kw):
        with self.assertRaisesRegex(ValueError,'^'+code+'$'):fn(*args,**kw)

    def test_stable_and_order_independent_claims(self):
        a=self.collect(claims=(claim('second'),*self.claims));b=self.collect(claims=(*self.claims,claim('second')))
        self.assertEqual(a,b);self.assertEqual(a.database_sha256,self.collect().database_sha256)
        self.assertNotEqual(a.claims_sha256,self.collect().claims_sha256)

    def test_transaction_required(self):self.code('SNAPSHOT_TRANSACTION_REQUIRED',s.database_digest,self.db)
    def test_row_mutation_detected(self):
        before=self.collect();self.db.execute("UPDATE llm_leases SET metadata='changed'")
        self.assertNotEqual(before.database_sha256,self.collect().database_sha256)
    def test_event_mutation_detected(self):
        before=self.collect();self.db.execute("UPDATE events SET payload='changed'")
        self.assertNotEqual(before.database_sha256,self.collect().database_sha256)
    def test_invalid_sequence_detected(self):
        self.db.execute("UPDATE sqlite_sequence SET seq=0 WHERE name='events'")
        self.code('SNAPSHOT_SEQUENCE_DRIFT',self.collect)
    def test_unrelated_events_do_not_change_checkpoint(self):
        before=self.collect()
        self.db.execute("INSERT INTO events(run_id,ts,event_type,payload) VALUES('other','a','job_progress','{}')")
        self.db.execute("INSERT INTO events(run_id,ts,event_type,payload) VALUES('_runtime','a','other_event','{}')")
        self.assertEqual(before,self.collect())
    def test_logical_lease_audit_included(self):
        before=self.collect()
        self.db.execute("INSERT INTO events(run_id,ts,event_type,payload) VALUES('_runtime','a','llm_lease_active','{}')")
        self.assertNotEqual(before.database_sha256,self.collect().database_sha256)
    def test_wrong_schema(self):
        self.db.execute('ALTER TABLE llm_leases ADD COLUMN extra TEXT')
        self.code('SNAPSHOT_SCHEMA',self.collect)
    def test_wrong_storage_type(self):
        self.db.execute("UPDATE llm_leases SET priority='not-an-integer'")
        self.code('SNAPSHOT_ROW_TYPE_SIZE',self.collect)
    def test_field_and_rows_bound(self):
        with patch.object(s,'MAX_FIELD',1):self.code('SNAPSHOT_ROW_TYPE_SIZE',self.collect)
        with patch.object(s,'MAX_ROWS',0):self.code('SNAPSHOT_ROW_COUNT',self.collect)
    def test_torn_ledger(self):self.code('SNAPSHOT_LEDGER_SIZE_OR_TORN',s.ledger_digest,self.ledger[:-1])
    def test_ledger_hash(self):
        row=dict(self.first,payload={'altered':True})
        self.code('SNAPSHOT_LEDGER_HASH',s.ledger_digest,s._canonical(row)+b'\n')
    def test_ledger_sequence_and_duplicate_key(self):
        _,bad=event(2,'0'*64);self.code('SNAPSHOT_LEDGER_CHAIN',s.ledger_digest,bad)
        self.code('SNAPSHOT_LEDGER_RECORD',s.ledger_digest,self.ledger.replace(b'"seq":1',b'"seq":1,"seq":1'))
    def test_ledger_append_changes_digest(self):
        _,second=event(2,self.first['hash'],'LAB_RESERVE')
        self.assertNotEqual(s.ledger_digest(self.ledger),s.ledger_digest(self.ledger+second))
    def test_claim_extra_duplicate_mismatch(self):
        self.code('SNAPSHOT_CLAIM_NAME',s.claims_digest,(self.claims[0],self.claims[0]))
        self.code('SNAPSHOT_CLAIM_RECORD',s.claims_digest,(('other.claim.json',self.claims[0][1]),))
        self.code('SNAPSHOT_CLAIM_FORMAT',s.claims_digest,(('extra.txt',b'x\n'),))
    def test_claim_noncanonical_and_reserved(self):
        self.code('SNAPSHOT_CLAIM_FORMAT',s.claims_digest,((self.claims[0][0],b' '+self.claims[0][1]),))
        self.code('SNAPSHOT_CLAIM_NAME',s.claims_digest,(claim('con'),))
    def test_actual_backup_restore_detected(self):
        ledger_file=self.root/'events.jsonl';ledger_file.write_bytes(self.ledger)
        claims_root=self.root/'claims';claims_root.mkdir()
        for name,raw in self.claims:(claims_root/name).write_bytes(raw)
        def from_disk():
            return self.collect(ledger_file.read_bytes(),tuple((p.name,p.read_bytes()) for p in claims_root.iterdir()))
        old=from_disk();backup=sqlite3.connect(self.root/'old.sqlite');self.addCleanup(backup.close);self.db.backup(backup)
        witness=sqlite3.connect(self.root/'independent.sqlite',isolation_level=None);self.addCleanup(witness.close)
        witness.execute('PRAGMA synchronous=FULL');witness.execute('PRAGMA journal_mode=WAL')
        pin=w.WitnessPin('1'*64,'2'*64,old);w.provision(witness,pin)
        ticket=w.prepare(witness,pin,current=old,generation=0,operation_id='mutate')
        self.db.execute("UPDATE llm_leases SET state='RELEASED'")
        self.db.execute("INSERT INTO events(run_id,ts,event_type,payload) VALUES('_native_physical_fence','b','llm_physical_fence_drained','{}')")
        _,next_line=event(2,self.first['hash'],'LAB_RECEIPT');new_ledger=self.ledger+next_line;new_claims=self.claims+(claim('second'),)
        ledger_file.write_bytes(new_ledger)
        for name,raw in new_claims:(claims_root/name).write_bytes(raw)
        after=from_disk();w.commit(witness,pin,ticket=ticket,after=after)
        self.assertEqual(w.verify_current(witness,pin,current=after,generation=1).generation,1)
        # Restore entire broker database from old snapshot, including audit.
        backup.backup(self.db)
        ledger_file.write_bytes(self.ledger);(claims_root/'second.claim.json').unlink()
        reverted=from_disk();self.assertEqual(reverted,old)
        self.code('WITNESS_STATE_DRIFT',w.verify_current,witness,pin,current=reverted,generation=1)
        # Partial rollback with latest ledger and claims is likewise detected.
        self.code('WITNESS_STATE_DRIFT',w.verify_current,witness,pin,current=self.collect(new_ledger,new_claims),generation=1)

    def test_crash_after_canonical_change_before_witness_commit(self):
        before=self.collect();path=self.root/'witness.sqlite'
        witness=sqlite3.connect(path,isolation_level=None);self.addCleanup(witness.close)
        witness.execute('PRAGMA synchronous=FULL');witness.execute('PRAGMA journal_mode=WAL')
        pin=w.WitnessPin('1'*64,'2'*64,before);w.provision(witness,pin)
        proc=mp.get_context('spawn').Process(target=crash_after_broker_change,args=(str(path),str(self.path),pin,before))
        proc.start();proc.join(15)
        try:self.assertEqual(proc.exitcode,38)
        finally:
            if proc.is_alive():proc.terminate();proc.join(5)
            proc.close()
        after=self.collect();self.assertNotEqual(after,before)
        self.assertEqual(self.db.execute('SELECT state FROM llm_leases').fetchone()[0],'RELEASED')
        self.assertEqual(w.inspect(witness,pin).pending_operation,'crash-after-change')
        for state,generation in ((before,0),(after,0),(after,1)):
            self.code('WITNESS_PENDING_RECOVERY_REQUIRED',w.verify_current,witness,pin,current=state,generation=generation)

    def test_ledger_nonfinite_and_empty_line(self):
        self.code('SNAPSHOT_LEDGER_RECORD',s.ledger_digest,self.ledger.replace(b'"payload":{}',b'"payload":{"x":1e999}'))
        self.code('SNAPSHOT_LEDGER_LINE',s.ledger_digest,self.ledger+b'\n')


class FenceWitnessTests(unittest.TestCase):
    """Actual existing fence/lease transactions, manually wrapped in the candidate protocol.

    This demonstrates required ordering, not production wiring or OS drain.
    """
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);root=Path(tmp.name)
        self.db=sqlite3.connect(root/'pipeline_registry.sqlite',isolation_level=None);self.addCleanup(self.db.close)
        self.witness=sqlite3.connect(root/'witness.sqlite',isolation_level=None);self.addCleanup(self.witness.close)
        for conn in (self.db,self.witness):
            conn.execute('PRAGMA synchronous=FULL');conn.execute('PRAGMA journal_mode=WAL')
        self.db.execute(LEASE);self.db.execute(EVENT)
        a.acquire(self.db,owner='broker',task_id='task',lease_id='lease-1')
        self.scope=f.FenceScope('lease-1','broker','task','call-1','implementer','a'*64,'b'*64,'c'*64)
        self.current=self.capture();self.pin=w.WitnessPin('1'*64,'2'*64,self.current);self.generation=0
        w.provision(self.witness,self.pin)

    def capture(self):
        self.db.execute('BEGIN IMMEDIATE')
        try:return s.collect(self.db,ledger_bytes=b'',claims=())
        finally:self.db.execute('ROLLBACK')

    def prepare(self,operation):
        return w.prepare(self.witness,self.pin,current=self.capture(),generation=self.generation,operation_id=operation)

    def mutate(self,operation,fn):
        t=self.prepare(operation);result=fn();self.current=self.capture()
        self.generation=w.commit(self.witness,self.pin,ticket=t,after=self.current).generation
        return result

    def open_bound(self):
        t=self.mutate('reserve-fence',lambda:f.reserve(self.db,scope=self.scope))
        self.mutate('bind-root',lambda:f.bind_root(self.db,ticket=t,pid=123,creation_ticks=456))
        return t

    def close_fence(self,t):
        f.complete(self.db,ticket=t,pid=123,creation_ticks=456,exit_code=0,total=2,terminated=2)

    def test_existing_fence_and_lease_transactions_can_be_checkpointed(self):
        t=self.open_bound()
        with self.assertRaisesRegex(a.LeaseError,'physical_fence'):
            a.active_snapshot(self.db)
        self.mutate('close-fence',lambda:self.close_fence(t))
        self.mutate('release-lease',lambda:a.finish(self.db,lease_id='lease-1'))
        self.mutate('next-lease',lambda:a.acquire(self.db,owner='next',task_id='next'))
        self.assertEqual(self.generation,5)
        self.assertEqual(w.verify_current(self.witness,self.pin,current=self.capture(),generation=5).generation,5)
        self.assertEqual(a.active_snapshot(self.db)['owner'],'next')

    def test_witness_pending_after_actual_fence_closed(self):
        t=self.open_bound();self.prepare('close-fence');self.close_fence(t)
        # The old physical API sees CLOSED. This is precisely why all writer
        # and admission paths must independently require a clean witness.
        self.assertEqual(self.db.execute('SELECT event_type FROM events WHERE run_id=? ORDER BY id DESC LIMIT 1',(f.RUN,)).fetchone()[0],f.CLOSED)
        self.assertEqual(a.active_snapshot(self.db)['lease_id'],'lease-1')
        self.assertEqual(w.inspect(self.witness,self.pin).pending_operation,'close-fence')
        with self.assertRaisesRegex(ValueError,'WITNESS_PENDING_RECOVERY_REQUIRED'):
            w.verify_current(self.witness,self.pin,current=self.capture(),generation=3)
        with self.assertRaisesRegex(ValueError,'WITNESS_PENDING_RECOVERY_REQUIRED'):
            self.prepare('next-lease')


if __name__=='__main__':unittest.main()
