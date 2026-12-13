"""Disposable SQLite evidence for the independent-witness protocol only."""
from dataclasses import replace
import json
import multiprocessing as mp
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import nw_rollback_witness as w

A = w.StateDigest('a'*64, 'b'*64, 'c'*64)
B = replace(A, database_sha256='d'*64)
C = replace(B, ledger_sha256='e'*64)
PIN = w.WitnessPin('1'*64, '2'*64, A)


def connect(path, *, create=False):
    uri = Path(path).resolve().as_uri() + ('?mode=rwc' if create else '?mode=rw')
    conn = sqlite3.connect(uri, uri=True, timeout=10, isolation_level=None)
    conn.execute('PRAGMA synchronous=FULL')
    return conn


def race(path, gate, queue, index):
    conn = connect(path)
    try:
        gate.wait(10)
        try:
            w.prepare(conn, PIN, current=A, generation=0, operation_id='race-'+str(index))
        except ValueError as exc:
            queue.put(str(exc))
        else:
            queue.put('PREPARED')
    finally:
        conn.close()


def crash(path):
    conn = connect(path)
    w.prepare(conn, PIN, current=A, generation=0, operation_id='crash')
    os._exit(37)


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'witness.sqlite'
        self.conn = connect(self.path, create=True); self.addCleanup(self.conn.close)
        self.conn.execute('PRAGMA journal_mode=WAL')
        w.provision(self.conn, PIN)

    def prepare(self, **kw):
        return w.prepare(self.conn, PIN, **({'current': A, 'generation': 0, 'operation_id': 'op-1'} | kw))

    def verify(self, state=A, generation=0):
        return w.verify_current(self.conn, PIN, current=state, generation=generation)

    def commit(self, ticket, after=B):
        return w.commit(self.conn, PIN, ticket=ticket, after=after)

    def assertCode(self, code, fn, *args, **kw):
        with self.assertRaisesRegex(ValueError, '^'+code+'$'):
            fn(*args, **kw)

    def test_genesis_current(self):
        self.assertEqual(self.verify().generation, 0)
        self.assertIsNone(self.verify().pending_operation)
        self.assertEqual(self.verify().state_sha256, A.digest())

    def test_prepare_commit_reopen(self):
        t = self.prepare(); self.assertEqual(w.inspect(self.conn, PIN).pending_operation, 'op-1')
        head = self.commit(t); self.assertEqual(head.generation, 1)
        self.assertIsNone(head.pending_operation); self.assertEqual(head.state_sha256, B.digest())
        reopened = connect(self.path)
        try: self.assertEqual(w.verify_current(reopened, PIN, current=B, generation=1), head)
        finally: reopened.close()

    def test_pending_denies_original_and_proposed_state(self):
        self.prepare()
        for state, generation in ((A,0),(B,1),(B,0)):
            self.assertCode('WITNESS_PENDING_RECOVERY_REQUIRED',self.verify,state,generation)
        self.assertCode('WITNESS_PENDING_RECOVERY_REQUIRED',self.prepare,operation_id='other')

    def test_whole_broker_state_rollback(self):
        self.commit(self.prepare())
        self.assertCode('WITNESS_STATE_DRIFT',self.verify,A,0)
        self.assertCode('WITNESS_STATE_DRIFT',self.verify,A,1)
        self.assertCode('WITNESS_STATE_DRIFT',self.verify,B,0)
        self.assertEqual(self.verify(B,1).generation,1)

    def test_partial_rollback_each_component(self):
        after=w.StateDigest('d'*64,'e'*64,'f'*64); self.commit(self.prepare(),after)
        for field in ('database_sha256','ledger_sha256','claims_sha256'):
            self.assertCode('WITNESS_STATE_DRIFT',self.verify,replace(after,**{field:getattr(A,field)}),1)

    def test_operation_replay(self):
        self.commit(self.prepare())
        self.assertCode('WITNESS_OPERATION_REPLAY',self.prepare,current=B,generation=1)
        self.assertEqual(self.verify(B,1).generation,1)

    def test_ticket_replay(self):
        t=self.prepare(); self.commit(t)
        self.assertCode('WITNESS_TICKET_MISMATCH',self.commit,t,C)
        self.assertEqual(self.verify(B,1).generation,1)

    def test_ticket_scope_generation_nonce_before(self):
        t=self.prepare()
        for kwargs in ({'witness_id':'3'*64},{'scope_sha256':'4'*64},{'generation':1},
                       {'operation_id':'other'},{'before_sha256':B.digest()},{'nonce':b'x'*32}):
            with self.subTest(kwargs=list(kwargs)):
                self.assertCode('WITNESS_TICKET_MISMATCH',self.commit,replace(t,**kwargs))
        self.assertEqual(self.commit(t).generation,1)

    def test_nonce_not_persisted_or_repr(self):
        t=self.prepare(); raw=''.join(row[0] for row in self.conn.execute('SELECT payload FROM nw_rollback_events'))
        self.assertNotIn(t.nonce.hex(),raw);self.assertNotIn(repr(t.nonce),repr(t))
        self.assertIn(t.digest(),raw)

    def test_noop_preserves_pending(self):
        t=self.prepare();self.assertCode('WITNESS_NO_STATE_CHANGE',self.commit,t,A)
        self.assertEqual(w.inspect(self.conn,PIN).pending_operation,'op-1')

    def test_historical_state_cannot_be_reblessed(self):
        self.commit(self.prepare());t=self.prepare(current=B,generation=1,operation_id='op-2')
        self.assertCode('WITNESS_HISTORICAL_STATE_REPLAY',self.commit,t,A)
        self.assertEqual(w.inspect(self.conn,PIN).pending_operation,'op-2')
        self.assertEqual(self.commit(t,C).generation,2)

    def test_wrong_genesis_or_scope_pin(self):
        for pin in (replace(PIN,genesis=B),replace(PIN,witness_id='3'*64),replace(PIN,scope_sha256='3'*64)):
            self.assertCode('WITNESS_HISTORY_DRIFT',w.inspect,self.conn,pin)

    def test_reprovision_refused(self):
        self.assertCode('WITNESS_ALREADY_PROVISIONED',w.provision,self.conn,PIN)

    def test_missing_schema_not_auto_initialized(self):
        empty=connect(Path(self.temp.name)/'empty.sqlite',create=True)
        try:
            self.assertCode('WITNESS_SCHEMA',w.inspect,empty,PIN)
            self.assertCode('WITNESS_SCHEMA',w.prepare,empty,PIN,current=A,generation=0,operation_id='x')
            self.assertEqual(empty.execute('SELECT name FROM sqlite_master').fetchall(),[])
        finally: empty.close()

    def test_tampered_record_hash(self):
        self.prepare();self.conn.execute("UPDATE nw_rollback_events SET digest=? WHERE seq=2",('a'*64,))
        self.assertCode('WITNESS_EVENT_HASH',w.inspect,self.conn,PIN)

    def test_rehashed_record_semantic_corruption(self):
        self.prepare();payload=self.conn.execute('SELECT payload FROM nw_rollback_events WHERE seq=2').fetchone()[0]
        record=json.loads(payload);record['generation']=False
        raw=w._json(record);digest=w._hash('event',raw.encode('ascii'))
        self.conn.execute('UPDATE nw_rollback_events SET payload=?,digest=? WHERE seq=2',(raw,digest))
        self.assertCode('WITNESS_HISTORY_DRIFT',w.inspect,self.conn,PIN)

    def test_missing_middle_event(self):
        self.commit(self.prepare());self.conn.execute('DELETE FROM nw_rollback_events WHERE seq=2')
        self.assertCode('WITNESS_HISTORY_LAYOUT',w.inspect,self.conn,PIN)

    def test_unknown_schema_trigger(self):
        self.conn.execute('CREATE TRIGGER extra AFTER INSERT ON nw_rollback_events BEGIN SELECT 1; END')
        self.assertCode('WITNESS_SCHEMA',w.inspect,self.conn,PIN)

    def test_bounded_record(self):
        self.conn.execute('UPDATE nw_rollback_events SET payload=? WHERE seq=1',('x'*(w.MAX_RECORD+1),))
        self.assertCode('WITNESS_HISTORY_LAYOUT',w.inspect,self.conn,PIN)

    def test_capacity_reserves_commit_slot(self):
        with patch.object(w,'MAX_EVENTS',2):
            self.assertCode('WITNESS_CAPACITY',self.prepare)
        self.assertEqual(self.verify().generation,0)

    def test_durable_journal_required(self):
        self.conn.execute('PRAGMA synchronous=NORMAL')
        self.assertCode('WITNESS_DURABILITY_REQUIRED',self.prepare)
        self.conn.execute('PRAGMA synchronous=FULL')
        self.assertEqual(self.verify().generation,0)

    def test_no_memory_database(self):
        conn=sqlite3.connect(':memory:',isolation_level=None)
        try:self.assertCode('WITNESS_FILE_DATABASE_REQUIRED',w.provision,conn,PIN)
        finally:conn.close()

    def test_attached_database_denied(self):
        self.conn.execute('ATTACH DATABASE ? AS other',(str(Path(self.temp.name)/'other.sqlite'),))
        self.assertCode('WITNESS_FILE_DATABASE_REQUIRED',self.verify)

    def test_existing_transaction_denied(self):
        self.conn.execute('BEGIN IMMEDIATE')
        try:self.assertCode('WITNESS_CONNECTION',self.prepare)
        finally:self.conn.execute('ROLLBACK')

    def test_failure_after_prepare_insert_rolls_back(self):
        original=w._append
        def fail(*args):
            original(*args);raise RuntimeError('injected')
        with patch.object(w,'_append',fail),self.assertRaises(RuntimeError): self.prepare()
        self.assertEqual(self.verify().generation,0)
        self.commit(self.prepare())

    def test_failure_after_commit_insert_preserves_pending(self):
        t=self.prepare();original=w._append
        def fail(*args):
            original(*args);raise RuntimeError('injected')
        with patch.object(w,'_append',fail),self.assertRaises(RuntimeError): self.commit(t)
        self.assertEqual(w.inspect(self.conn,PIN).pending_operation,'op-1')
        self.assertEqual(self.commit(t).generation,1)

    def test_strict_types(self):
        for value in (True,1,None,'A'*64):
            self.assertCode('WITNESS_DIGEST',w.StateDigest,value,'a'*64,'b'*64)
        self.assertCode('WITNESS_CURRENT_REQUIRED',self.verify,A,False)
        self.assertCode('WITNESS_OPERATION_ID',self.prepare,operation_id='../x')

    def test_explicit_sql_commit_durable_under_autocommit_true(self):
        # Python 3.12+ exposes autocommit; older Python uses isolation_level=None.
        if hasattr(self.conn,'autocommit'):
            self.conn.autocommit=True
        t=self.prepare();self.assertFalse(self.conn.in_transaction)
        other=connect(self.path)
        try:self.assertEqual(w.inspect(other,PIN).pending_operation,'op-1')
        finally:other.close()
        self.commit(t);self.assertFalse(self.conn.in_transaction)

    def test_crash_after_prepare_before_broker_mutation(self):
        proc=mp.get_context('spawn').Process(target=crash,args=(str(self.path),));proc.start();proc.join(15)
        try:self.assertEqual(proc.exitcode,37)
        finally:
            if proc.is_alive():proc.terminate();proc.join(5)
            proc.close()
        self.assertEqual(w.inspect(self.conn,PIN).pending_operation,'crash')
        self.assertCode('WITNESS_PENDING_RECOVERY_REQUIRED',self.verify)

    def test_cross_process_single_prepare(self):
        ctx=mp.get_context('spawn');gate=ctx.Event();queue=ctx.Queue()
        procs=[ctx.Process(target=race,args=(str(self.path),gate,queue,i)) for i in range(8)]
        try:
            for p in procs:p.start()
            gate.set();results=[queue.get(timeout=20) for _ in procs]
            for p in procs:p.join(10);self.assertEqual(p.exitcode,0)
            self.assertEqual(results.count('PREPARED'),1)
            self.assertEqual(results.count('WITNESS_PENDING_RECOVERY_REQUIRED'),7)
        finally:
            for p in procs:
                if p.is_alive():p.terminate();p.join(5)
                p.close()
            queue.close();queue.join_thread()
        self.assertIsNotNone(w.inspect(self.conn,PIN).pending_operation)


if __name__ == '__main__': unittest.main()
