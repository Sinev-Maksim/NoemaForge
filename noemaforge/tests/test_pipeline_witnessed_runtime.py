"""Handler-only wiring qualification, deliberately not a full runtime import.

Execute the actual four canonical handler definitions, with a stub parser and
unrelated catalog/monitoring fixtures. The lease adapter, Supervisor, Witness
and SQLite paths are real disposable implementations. No runtime dispatch.
"""
import argparse
import ast
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import sqlite3
import sys
from types import SimpleNamespace
from typing import Any, Dict, List, Optional
import unittest
from unittest.mock import Mock

NF = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(NF / p) for p in ('src', 'tools')]
import pipeline_lease_atomic as a
import test_nw_witnessed_writers as fixture


class ProtectedRuntimeHandlerTests(unittest.TestCase):
    connect = fixture.WriterTests.connect
    files = fixture.WriterTests.files
    observe = fixture.WriterTests.observe
    new_client = fixture.WriterTests.new_client
    head = fixture.WriterTests.head

    def setUp(self):
        fixture.WriterTests.setUp(self)
        # Unrelated metrics table only, outside the protected snapshot scope.
        self.db.execute('CREATE TABLE runs(status TEXT)')
        self.db.execute("INSERT INTO runs VALUES ('approved')")
        self.ns = dict(argparse=argparse, sqlite3=sqlite3, Path=Path, re=re,
                       Any=Any, Dict=Dict, List=List, Optional=Optional,
                       LEGACY_LEASE_ACCESS=a.LEGACY_LEASE_ACCESS, lease_access=a.lease_access,
                       DEFAULT_ROOT=self.root, DEFAULT_STATE=self.path.parent,
                       ACTIVE_STATUSES={'approved'}, PAUSED_STATUSES=set(), RUNTIME_VERSION='test',
                       db_connect=Mock(side_effect=AssertionError('unexpected legacy initialization')),
                       safe_id=lambda x:x, runtime_snapshot=lambda:{'ok':True},
                       degraded_readonly_state=lambda:{'active':False},
                       load_pipeline_catalog=lambda root: {}, load_pattern_catalog=lambda root: {},
                       load_persona_catalog=lambda root: {}, json_dumps=json.dumps,
                       normalize_global_argv=lambda argv:argv, _DB_CONNECTION_TRACK_STACK=[],
                       _close_tracked_db_connections=Mock())
        path = NF / 'src' / 'pipeline_runtime.py'
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
        names = ('_active_unexpired_lease','lease_cmd','metrics_cmd','main')
        defs = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
        self.assertEqual(len(defs), len(names))
        exec(compile(ast.Module(body=defs,type_ignores=[]), str(path), 'exec'), self.ns)

    def dispatch(self, name, **kw):
        args = argparse.Namespace(**({'func':self.ns[name], 'root':str(self.root),
                                     'state':str(self.path.parent), 'lease_action':'status',
                                     'limit':20, 'owner':'broker', 'task_id':'task', 'priority':50,
                                     'ttl_seconds':600, 'lease_id':'lease-1', 'reason':None,
                                     'preempt':False, 'format':'json'} | kw))
        self.ns['build_parser'] = lambda: SimpleNamespace(parse_args=lambda argv:args)
        return args

    def invoke(self, **kw):
        out = io.StringIO()
        with redirect_stdout(out):
            result = self.ns['main']([], **kw)
        self.assertEqual(result, 0)
        return json.loads(out.getvalue()) if out.getvalue() else None

    def test_main_protected_acquire_status_and_metrics(self):
        with self.s.ledger.lease():
            self.dispatch('lease_cmd', lease_action='acquire')
            self.assertTrue(self.invoke(protected_writers=self.w)['ok'])
            self.dispatch('lease_cmd')
            status = self.invoke(protected_writers=self.w)
            self.assertEqual(status['active']['lease_id'], 'lease-1')
            self.dispatch('metrics_cmd')
            metrics = self.invoke(protected_writers=self.w)
            self.assertEqual(metrics['llm_lease']['lease_id'], 'lease-1')
        self.assertEqual(self.head().generation, 1)
        self.ns['db_connect'].assert_not_called()

    def test_protected_none_is_not_legacy_even_with_namespace_override(self):
        self.dispatch('lease_cmd', protected_writers=self.w)
        with self.assertRaisesRegex(a.LeaseError, '^lease_witness_client_required$'):
            self.invoke(protected_writers=None)
        self.ns['db_connect'].assert_not_called()

    def test_protected_main_rejects_nonlease_handler(self):
        other = Mock()
        self.ns['other'] = other
        self.dispatch('other')
        with self.assertRaisesRegex(ValueError, '^lease_witness_runtime_command_required$'):
            self.invoke(protected_writers=self.w)
        other.assert_not_called()
        self.ns['db_connect'].assert_not_called()

    def test_protected_metrics_pending_does_not_report_free(self):
        self.endpoint.prepare(current=self.observe().digest, generation=0, operation_id='pending')
        self.dispatch('metrics_cmd', format='prometheus')
        out = io.StringIO()
        with self.s.ledger.lease(), redirect_stdout(out), self.assertRaisesRegex(a.LeaseError, '^lease_witness_pending$'):
            self.ns['main']([], protected_writers=self.w)
        self.assertEqual(out.getvalue(), '')
        self.ns['db_connect'].assert_not_called()

    def test_ordinary_dispatch_cannot_import_binding_from_namespace(self):
        self.ns['db_connect'] = Mock(return_value=self.db)
        self.dispatch('lease_cmd', protected_writers=self.w)
        status = self.invoke()
        self.assertTrue(status['ok'])
        self.ns['db_connect'].assert_called_once_with(self.path.parent)
        self.assertEqual(self.head().generation, 0)


if __name__ == '__main__': unittest.main()
