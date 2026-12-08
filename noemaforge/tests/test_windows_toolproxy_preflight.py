"""Tests against real caps/epoch APIs and disposable canonical lease schema."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

import caps
import windows_toolproxy_preflight as p


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.contracts = self.root / 'contracts'
        (self.contracts / 'epochs' / 'epoch-1').mkdir(parents=True)
        self.marker = self.contracts / 'epochs' / 'current_epoch.txt'
        self.marker.write_text('epoch-1', encoding='utf-8')
        self.tokens = self.root / 'tokens'
        self.scope = p.BoundScope('implementer','run-1','project-1','task-1','stream-1','epoch-1','lease-1','broker-1','fs.read')
        with patch.dict(os.environ, {'NOEMAFORGE_CONTRACTS_ROOT': str(self.contracts)}):
            self.token = caps.issue_token(str(self.tokens), {'role':'implementer','run_id':'run-1','project_id':'project-1'}, [{'action':'fs.read'}], ttl_sec=600)
        self.record = self.tokens / (self.token.split('.')[0] + '.json')
        self.db = self.root / 'pipeline_registry.sqlite'
        now = datetime.now(timezone.utc)
        self.row = ('lease-1','broker-1','task-1',50,'active',(now-timedelta(seconds=10)).isoformat(),(now+timedelta(minutes=5)).isoformat(),now.isoformat(),'{}')
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("CREATE TABLE llm_leases (lease_id TEXT PRIMARY KEY, owner TEXT NOT NULL, task_id TEXT NOT NULL, priority INTEGER NOT NULL, state TEXT NOT NULL, acquired_at TEXT NOT NULL, expires_at TEXT NOT NULL, updated_at TEXT NOT NULL, metadata TEXT NOT NULL DEFAULT '{}')")
            c.execute('INSERT INTO llm_leases VALUES (?,?,?,?,?,?,?,?,?)',self.row)

    def run_check(self, **kw):
        return p.check_bound_state(**{'scope':self.scope,'token':self.token,'tokens_dir':self.tokens,'contracts_root':self.contracts,'lease_db':self.db,**kw})

    def edit(self, **kw):
        data=json.loads(self.record.read_text());data.update(kw);self.record.write_text(json.dumps(data))

    def sql(self, sql, args=()):
        with closing(sqlite3.connect(self.db)) as c, c:c.execute(sql,args)

    def test_exact_canonical_records_match_without_mutation(self):
        before=[hashlib.sha256(x.read_bytes()).digest() for x in (self.record,self.db,self.marker)]
        self.assertEqual(self.run_check(),p.MATCH)
        self.assertEqual(before,[hashlib.sha256(x.read_bytes()).digest() for x in (self.record,self.db,self.marker)])

    def test_bad_secret(self):
        tid,secret=self.token.split('.');bad=('A' if secret[0]!='A' else 'B')+secret[1:]
        self.assertEqual(self.run_check(token=tid+'.'+bad),'CAPABILITY_REJECTED')

    def test_path_traversal_token(self):
        with patch.object(p,'verify_token') as verify:
            self.assertEqual(self.run_check(token='../other.secret'),'TOKEN_FORMAT_REJECTED');verify.assert_not_called()

    def test_expired_token(self):
        self.edit(expires_at='2000-01-01T00:00:00Z');self.assertEqual(self.run_check(),'CAPABILITY_REJECTED')

    def test_epoch_default_rejected(self):
        self.marker.unlink();self.assertEqual(self.run_check(scope=replace(self.scope,epoch_id='00000')),'EPOCH_NOT_CURRENT')

    def test_epoch_drift(self):
        self.marker.write_text('epoch-2');self.assertEqual(self.run_check(),'EPOCH_NOT_CURRENT')

    def test_token_epoch_drift(self):
        self.edit(epoch_id='epoch-2');self.assertEqual(self.run_check(),'TOKEN_EPOCH_MISMATCH')

    def test_cross_role(self):
        self.assertEqual(self.run_check(scope=replace(self.scope,role='reviewer')),'TOKEN_SCOPE_MISMATCH')

    def test_wrong_project(self):
        self.assertEqual(self.run_check(scope=replace(self.scope,project_id='other')),'TOKEN_SCOPE_MISMATCH')

    def test_wrong_run(self):
        self.assertEqual(self.run_check(scope=replace(self.scope,run_id='other')),'TOKEN_SCOPE_MISMATCH')

    def test_no_cap(self):
        self.edit(caps=[{'action':'roadmap.list'}]);self.assertEqual(self.run_check(),'CAPABILITY_ACTION_MISSING')

    def test_exec_never_preflight_match(self):
        self.edit(caps=[{'action':'exec.run'}]);self.assertEqual(self.run_check(scope=replace(self.scope,action='exec.run')),'ACTION_OUTSIDE_PREFLIGHT')

    def test_stream_presence_is_not_scope(self):
        self.assertEqual(self.run_check(scope=replace(self.scope,stream_id='present')),'SCOPE_INVALID')

    def test_two_active_rows(self):
        self.sql('INSERT INTO llm_leases VALUES (?,?,?,?,?,?,?,?,?)',('lease-2',*self.row[1:]))
        self.assertEqual(self.run_check(),'LEASE_NOT_EXCLUSIVE_SNAPSHOT')

    def test_released_lease(self):
        self.sql("UPDATE llm_leases SET state='released'");self.assertEqual(self.run_check(),'LEASE_NOT_EXCLUSIVE_SNAPSHOT')

    def test_wrong_lease_scope(self):
        self.assertEqual(self.run_check(scope=replace(self.scope,task_id='other')),'LEASE_SCOPE_MISMATCH')

    def test_expired_lease(self):
        self.sql("UPDATE llm_leases SET expires_at='2000-01-01T00:00:00Z'");self.assertEqual(self.run_check(),'LEASE_OR_TOKEN_TIME_INVALID')

    def test_malformed_lease_time(self):
        self.sql("UPDATE llm_leases SET expires_at='bad'");self.assertEqual(self.run_check(),'CANONICAL_STATE_UNAVAILABLE')

    def test_missing_db_not_created(self):
        missing=self.root/'missing.sqlite';self.assertEqual(self.run_check(lease_db=missing),'CANONICAL_STATE_UNAVAILABLE');self.assertFalse(missing.exists())

    def test_epoch_changes_after_lease(self):
        with patch.object(p,'_epoch_matches',side_effect=[True,False]):
            self.assertEqual(self.run_check(),'EPOCH_CHANGED')

    def test_token_record_size(self):
        self.record.write_bytes(b' '*65537);self.assertEqual(self.run_check(),'TOKEN_RECORD_TOO_LARGE')

    def test_record_id_mismatch(self):
        self.edit(token_id='wrong');self.assertEqual(self.run_check(),'CAPABILITY_REJECTED')

    def test_bad_expiry_timezone(self):
        self.edit(expires_at='2099-01-01T00:00:00');self.assertEqual(self.run_check(),'CANONICAL_STATE_UNAVAILABLE')

    def test_lease_future_acquired(self):
        self.sql("UPDATE llm_leases SET acquired_at='2099-01-01T00:00:00Z'");self.assertEqual(self.run_check(),'LEASE_OR_TOKEN_TIME_INVALID')

    def test_windows_reserved_epoch(self):
        self.assertEqual(self.run_check(scope=replace(self.scope,epoch_id='NUL.txt')),'SCOPE_INVALID')

    def test_trailing_dot_epoch(self):
        self.assertEqual(self.run_check(scope=replace(self.scope,epoch_id='epoch-1.')),'SCOPE_INVALID')

    def test_wrong_lease_owner(self):
        self.assertEqual(self.run_check(scope=replace(self.scope,lease_owner='other')),'LEASE_SCOPE_MISMATCH')

    def test_wrong_lease_id(self):
        self.assertEqual(self.run_check(scope=replace(self.scope,lease_id='other')),'LEASE_SCOPE_MISMATCH')

    def test_duplicate_active_expired_row(self):
        self.sql('INSERT INTO llm_leases VALUES (?,?,?,?,?,?,?,?,?)',('lease-2',*self.row[1:6],'2000-01-01T00:00:00Z',*self.row[7:]))
        self.assertEqual(self.run_check(),'LEASE_NOT_EXCLUSIVE_SNAPSHOT')

    def test_actual_epoch_dir_missing(self):
        (self.contracts/'epochs'/'epoch-1').rmdir()
        self.assertEqual(self.run_check(),'EPOCH_NOT_CURRENT')
