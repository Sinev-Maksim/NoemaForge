"""CLI adapter and cross-process SQLite qualification using temporary state."""
from argparse import Namespace
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import multiprocessing
import re
import sqlite3
import unittest

import pipeline_lease_atomic as a
from test_pipeline_lease_atomic import LEASE_SCHEMA, EVENT_SCHEMA, LEGACY_INSERT


def _contender(db, i, barrier, queue):
    with closing(sqlite3.connect(db, timeout=10)) as conn:
        barrier.wait(timeout=10)
        try:
            a.acquire(conn, owner='owner-'+str(i), task_id='task', lease_id='id-'+str(i))
            queue.put('acquired')
        except a.LeaseError as exc:
            queue.put(str(exc))


def _safe_id(value):
    # Exact canonical safe_id semantics for these command-level fixtures.
    return re.sub(r'[^a-zA-Z0-9_.-]+', '_', (value or '').strip()).strip('_') or 'task'


class LeaseCliTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.db=Path(tmp.name)/'pipeline_registry.sqlite'
        self.conn=sqlite3.connect(self.db,timeout=5);self.addCleanup(self.conn.close)
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute(LEASE_SCHEMA);self.conn.execute(EVENT_SCHEMA);self.conn.commit()

    def cli(self, action, **kw):
        args=Namespace(**{'lease_action':action,'owner':'broker','task_id':'task','priority':50,'ttl_seconds':600,'lease_id':None,'reason':None,'preempt':False,'limit':20,**kw})
        return a.command(self.conn,args,safe_id=_safe_id,runtime_snapshot=lambda:{'ok':True})

    def test_cli_acquire_status_release(self):
        r=self.cli('acquire',lease_id='a')
        self.assertTrue(r['ok']);self.assertEqual(r['lease_id'],'a')
        status=self.cli('status');self.assertTrue(status['ok']);self.assertEqual(status['active']['lease_id'],'a')
        self.assertEqual(self.cli('release',lease_id='a'),{'ok':True,'lease_id':'a','state':'released'})
        self.assertIsNone(self.cli('status')['active'])

    def test_cli_busy_result_preserved(self):
        self.cli('acquire',lease_id='a');r=self.cli('acquire',lease_id='b')
        self.assertFalse(r['ok']);self.assertEqual(r['error'],'lease_busy');self.assertEqual(r['active']['lease_id'],'a');self.assertIn('hint',r)

    def test_cli_explicit_preempt(self):
        self.cli('acquire',lease_id='a');self.assertTrue(self.cli('acquire',lease_id='b',preempt=True)['ok'])
        self.assertEqual(self.cli('status')['active']['lease_id'],'b')
        self.assertEqual(self.cli('preempt'),{'ok':True,'lease_id':'b','state':'preempted'})
        self.assertEqual(self.cli('preempt'),{'ok':True,'changed':False,'reason':'no_active_lease'})

    def test_cli_no_normalization_of_explicit_id(self):
        self.assertEqual(self.cli('acquire',lease_id='../a'),{'ok':False,'error':'lease_invalid_id'})
        self.assertEqual(self.cli('acquire',lease_id=''),{'ok':False,'error':'lease_invalid_id'})

    def test_cli_invalid_and_replayed_id(self):
        self.cli('acquire',lease_id='a');self.cli('release',lease_id='a')
        self.assertEqual(self.cli('acquire',lease_id='a'),{'ok':False,'error':'lease_id_reused'})
        self.assertEqual(self.cli('release',lease_id='a'),{'ok':False,'error':'lease_not_active'})

    def test_cli_error_does_not_report_available(self):
        self.cli('acquire',lease_id='a')
        self.conn.execute("INSERT INTO llm_leases SELECT 'b',owner,task_id,priority,state,acquired_at,expires_at,updated_at,metadata FROM llm_leases WHERE lease_id='a'");self.conn.commit()
        for action in ('status','acquire','preempt','release'):
            self.assertEqual(self.cli(action,lease_id='c'),{'ok':False,'error':'lease_ambiguous'})

    def test_cli_event_failure_is_not_success(self):
        self.conn.execute('DROP TABLE events');self.conn.commit()
        self.assertEqual(self.cli('acquire',lease_id='a'),{'ok':False,'error':'lease_database_error'})
        self.assertFalse(self.conn.execute('SELECT * FROM llm_leases').fetchall())

    def test_cli_status_invalid_limit(self):
        self.assertEqual(self.cli('status',limit=-1),{'ok':False,'error':'lease_invalid_limit'})

    def test_legacy_same_id_replace_overwrites_history(self):
        self.cli('acquire',lease_id='a');self.cli('release',lease_id='a')
        row=self.conn.execute('SELECT * FROM llm_leases WHERE lease_id=?',('a',)).fetchone()
        self.conn.execute(LEGACY_INSERT,('a','new-owner',*row[2:4],'active',*row[5:]));self.conn.commit()
        self.assertEqual(self.conn.execute('SELECT owner,state FROM llm_leases').fetchall(),[('new-owner','active')])
        # Mixed-version writers remain outside the guarantees of the new API.

    def test_multiprocess_distinct_connections_one_winner(self):
        ctx=multiprocessing.get_context('spawn');count=8
        barrier=ctx.Barrier(count);queue=ctx.Queue();children=[]
        try:
            for i in range(count):
                proc=ctx.Process(target=_contender,args=(str(self.db),i,barrier,queue));proc.start();children.append(proc)
            results=[queue.get(timeout=15) for _ in range(count)]
            for proc in children:
                proc.join(10);self.assertEqual(proc.exitcode,0)
            self.assertEqual(results.count('acquired'),1);self.assertEqual(results.count('lease_busy'),count-1)
            self.assertEqual(self.conn.execute("SELECT count(*) FROM llm_leases WHERE state='active'").fetchone()[0],1)
            self.assertEqual(self.conn.execute('SELECT event_type FROM events').fetchall(),[('llm_lease_acquired',)])
        finally:
            for proc in children:
                if proc.is_alive():proc.terminate();proc.join(5)
                if not proc.is_alive():proc.close()
            queue.close();queue.join_thread()


if __name__=='__main__':unittest.main()
