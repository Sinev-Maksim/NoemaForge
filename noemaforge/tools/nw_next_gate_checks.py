"""Full patched pipeline_runtime CLI on temporary SQLite state, no model calls."""
from contextlib import closing, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import pipeline_runtime as runtime


class RuntimeLeaseTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup)
        self.state=Path(td.name).resolve();self.db=self.state/'pipeline_registry.sqlite'

    def cli(self,*args):
        out=io.StringIO()
        with redirect_stdout(out):
            try:code=runtime.main(['--state',str(self.state),'lease',*args])
            except SystemExit as exc:code=exc.code
        return code,json.loads(out.getvalue())

    def acquire(self,lid,*extra):
        return self.cli('acquire','--owner','broker-1','--task-id','task-1','--lease-id',lid,*extra)

    def rows(self):
        with closing(sqlite3.connect(self.db.as_uri()+'?mode=ro',uri=True)) as conn:
            return conn.execute('SELECT lease_id,state FROM llm_leases ORDER BY lease_id').fetchall(),conn.execute('SELECT event_type FROM events ORDER BY id').fetchall()

    def test_acquire_busy_release_replay(self):
        self.assertEqual(self.acquire('a')[0],0)
        code,answer=self.acquire('b');self.assertEqual((code,answer['error']),(1,'lease_busy'))
        self.assertEqual(self.cli('status')[1]['active']['lease_id'],'a')
        self.assertEqual(self.cli('release','a')[0],0)
        code,answer=self.acquire('a');self.assertEqual((code,answer['error']),(1,'lease_id_reused'))
        self.assertEqual(self.rows(),([('a','released')],[('llm_lease_acquired',),('llm_lease_released',)]))

    def test_explicit_preempt_and_stale_release(self):
        self.assertEqual(self.acquire('a')[0],0);self.assertEqual(self.acquire('b','--preempt')[0],0)
        code,answer=self.cli('release','a');self.assertEqual((code,answer['error']),(1,'lease_not_active'))
        self.assertEqual(self.cli('preempt','b')[0],0)
        self.assertEqual(self.rows(),([('a','preempted'),('b','preempted')],[('llm_lease_acquired',),('llm_lease_preempted',),('llm_lease_acquired',),('llm_lease_preempted',)]))

    def test_audit_failure_rolls_back_real_cli(self):
        self.assertEqual(self.acquire('a')[0],0)
        with closing(sqlite3.connect(self.db)) as conn,conn:
            conn.execute("CREATE TRIGGER reject_acquire BEFORE INSERT ON events WHEN NEW.event_type='llm_lease_acquired' BEGIN SELECT RAISE(ABORT,'fixture'); END")
        code,answer=self.acquire('b','--preempt');self.assertEqual((code,answer['error']),(1,'lease_database_error'))
        self.assertEqual(self.rows(),([('a','active')],[('llm_lease_acquired',)]))

    def test_ambiguity_fails_closed(self):
        self.assertEqual(self.acquire('a')[0],0)
        with closing(sqlite3.connect(self.db)) as conn,conn:
            conn.execute("INSERT INTO llm_leases SELECT 'b',owner,task_id,priority,state,acquired_at,expires_at,updated_at,metadata FROM llm_leases WHERE lease_id='a'")
        for args in (('status',),('preempt',),('release','a')):
            code,answer=self.cli(*args);self.assertEqual((code,answer['error']),(1,'lease_ambiguous'))
        self.assertEqual(self.rows()[0],[('a','active'),('b','active')])
