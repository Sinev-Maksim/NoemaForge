#!/usr/bin/env python3
"""Night Watch durable 24/7 supervisor core (external-lab, provider DISABLED).

No imports of agent-written code, model calls, test execution, git mutation,
or product code mutation. Native Night Watch adapter is a separate, gated task.
"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import sys
import threading
import time
import uuid

from nw_native_cli_accounting import LabAccounting, KINDS as LAB_EVENT_KINDS
from nw_native_cli_recovery import recovery_state

API = 'noemaforge.nw-continuous-supervisor/v1'
SHA = re.compile(r'^[a-f0-9]{64}$')
ID = re.compile(r'^[A-Za-z0-9._-]{1,80}$')
POLICY = {'checkpoint_interval': 3, 'stagnation_limit_per_product_task': 2,
          'control_recovery_limit': 4, 'provider_execution_enabled': False, 'trusted_native_adapter_attested': False,
          'native_nf_model_calls_authorized': 0, 'release': 'BLOCKED'}
NONTERMINAL = {'PENDING', 'RUNNING', 'PROGRESS_EVIDENCED', 'PAUSED_RESOURCE',
               'TECHNICAL_RECOVERY', 'CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED'}
END_TASK = {'STOPPED_RECURSION', 'BLOCKED_INTEGRITY', 'BLOCKED_GLOBAL_DECISION',
            'READY_FOR_FINAL_ACCEPTANCE'}


def canonical(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=True,
                      separators=(',', ':'), allow_nan=False).encode('ascii')


def digest(obj):
    return hashlib.sha256(canonical(obj)).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def valid_id(s):
    require(isinstance(s, str) and ID.fullmatch(s), 'BAD_ID')
    return s


def valid_sha(s):
    require(isinstance(s, str) and SHA.fullmatch(s), 'BAD_SHA256')
    return s


def utc():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def atomic_json(path, value):
    path = Path(path)
    require(not path.is_symlink(), 'SYMLINK_TARGET_FORBIDDEN')
    data = canonical(value) + b'\n'
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    with open(tmp, 'xb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


class ExclusiveHostLease:
    """OS-released exclusive file lock; no stale PID deletion or lease stealing."""
    def __init__(self, path):
        self.path = Path(path)
        self.file = None

    def __enter__(self):
        require(not self.path.is_symlink(), 'SYMLINK_LEASE_FORBIDDEN')
        self.file = open(self.path, 'a+b')
        try:
            self.file.seek(0)
            if not self.file.read(1):
                self.file.seek(0)
                self.file.write(b'1')
                self.file.flush()
            self.file.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (OSError, IOError, ValueError):
            self.file.close()
            self.file = None
            raise RuntimeError('ANOTHER_SUPERVISOR_ACTIVE_OR_LOCK_UNAVAILABLE') from None
        return self

    def __exit__(self, *exc):
        if self.file is not None:
            try:
                self.file.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            finally:
                self.file.close()
                self.file = None


class Ledger:
    """Append-only SHA-256 chain; no automatic recovery of ambiguous/torn writes."""
    def __init__(self, root):
        raw_root = Path(root).absolute()
        require(not raw_root.is_symlink(), 'ROOT_SYMLINK_FORBIDDEN')
        self.root = raw_root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'events.jsonl'
        self.lock_path = self.root / 'supervisor.lock'
        self.heartbeat = self.root / 'heartbeat.json'
        require(not self.path.is_symlink(), 'LEDGER_SYMLINK_FORBIDDEN')
        self._lease_owner = None
        self._lease_faulted = False
        self._lease_guard = threading.Lock()

    def require_lease(self):
        """Local lease ownership check, not an OS principal or writer-exclusion proof."""
        require(not self._lease_faulted, 'LEDGER_LEASE_FAULTED')
        require(self._lease_owner == (os.getpid(), threading.current_thread()),
                'LEDGER_LEASE_REQUIRED')

    def read(self):
        if not self.path.exists():
            return []
        require(not self.path.is_symlink(), 'LEDGER_SYMLINK_FORBIDDEN')
        data = self.path.read_bytes()
        require(not data or data.endswith(b'\n'), 'TORN_LEDGER_LAST_LINE')
        previous = '0' * 64
        rows = []
        for lineno, raw in enumerate(data.splitlines(), start=1):
            require(len(raw) < 100_000, 'LEDGER_RECORD_TOO_LARGE')
            try:
                entry = json.loads(raw.decode('ascii'))
                require(isinstance(entry, dict), 'LEDGER_NOT_OBJECT')
                require(set(entry) == {'seq', 'prev', 'time', 'kind', 'payload', 'hash'}, 'LEDGER_SCHEMA')
                require(entry['seq'] == lineno and type(entry['seq']) is int, 'LEDGER_SEQUENCE')
                require(entry['prev'] == previous, 'LEDGER_CHAIN_PREV')
                h = entry['hash']
                require(valid_sha(h) == digest({k: v for k, v in entry.items() if k != 'hash'}), 'LEDGER_CHAIN_HASH')
                previous = h
                rows.append(entry)
            except (ValueError, TypeError, UnicodeDecodeError, KeyError) as err:
                raise ValueError('LEDGER_TAMPER_OR_CORRUPTION_LINE_' + str(lineno)) from err
        return rows

    def append(self, kind, payload):
        require(kind in {'REGISTER', 'GRANT', 'RESERVE', 'SETTLE', 'ROUND', 'PAUSE', 'RESUME', 'NATIVE_BIND', 'IPC_BIND', 'IPC_HANDOFF'} | LAB_EVENT_KINDS, 'BAD_EVENT_KIND')
        rows = self.read()
        event = {'seq': len(rows) + 1, 'prev': rows[-1]['hash'] if rows else '0' * 64,
                 'time': utc(), 'kind': kind, 'payload': payload}
        event['hash'] = digest(event)
        line = canonical(event) + b'\n'
        # Cross-process writes are serialized by the mandatory OS lock in public operations.
        with open(self.path, 'ab') as f:
            f.write(line)
            f.flush()
            os.fsync(f.fileno())
        return event

    @contextlib.contextmanager
    def lease(self):
        owner = (os.getpid(), threading.current_thread())
        require(not self._lease_faulted, 'LEDGER_LEASE_FAULTED')
        if not self._lease_guard.acquire(blocking=False):
            raise RuntimeError('ANOTHER_SUPERVISOR_ACTIVE_OR_LOCK_UNAVAILABLE')
        entered = False
        body_error = None
        body_finished = False
        try:
            require(not self._lease_faulted, 'LEDGER_LEASE_FAULTED')
            with ExclusiveHostLease(self.lock_path):
                entered = True
                require(self._lease_owner is None, 'LEDGER_LEASE_CONFLICT')
                self._lease_owner = owner
                try:
                    yield
                    body_finished = True
                except BaseException as exc:
                    body_error = exc
                    raise
                finally:
                    self._lease_owner = None
            require(body_finished, 'LEDGER_LEASE_SUPPRESSED')
        except BaseException as exc:
            if entered and exc is not body_error:
                self._lease_faulted = True
            raise
        finally:
            self._lease_guard.release()


def as_money(v):
    require(isinstance(v, str) and re.fullmatch(r'\d{1,8}(?:\.\d{1,6})?', v), 'BAD_MONEY')
    try:
        return Decimal(v)
    except InvalidOperation as e:
        raise ValueError('BAD_MONEY') from e


class Supervisor:
    """Pure evidence-based decisions plus durable event/single-host administration."""
    def __init__(self, root):
        self.ledger = Ledger(root)

    def state(self):
        return self._replay(self.ledger.read())

    def _replay(self, rows):
        tasks = {}
        grants = {}
        calls = {}
        lab = LabAccounting()
        for entry in rows:
            kind, p = entry['kind'], entry['payload']
            require(isinstance(p, dict), 'BAD_PAYLOAD')
            if kind == 'REGISTER':
                i = valid_id(p['id'])
                require(i not in tasks, 'DUPLICATE_TASK')
                tasks[i] = {'id': i, 'base_sha256': valid_sha(p['base_sha256']),
                            'allow_paths': p['allow_paths'], 'required_gates': p['required_gates'],
                            'immutable_tests': p['immutable_tests'], 'rounds': [],
                            'status': 'PENDING', 'stagnation': 0, 'checkpoints': [],
                            'native_bindings': [], 'ipc_bindings': [], 'ipc_handoffs': []}
            elif kind == 'GRANT':
                require(not lab.grants, 'ACCOUNTING_MODE_MIX_FORBIDDEN')
                i = valid_id(p['id'])
                require(i not in grants, 'DUPLICATE_GRANT')
                grants[i] = {**p, 'calls_used': {'implementer': 0, 'reviewer': 0},
                             'estimated_usd_used': '0', 'calls_reserved': []}
            elif kind == 'RESERVE':
                i = valid_id(p['id'])
                require(i not in calls, 'REPLAY_CALL_ID')
                g = grants[p['grant_id']]
                require(p['role'] in ('implementer', 'reviewer'), 'BAD_ROLE')
                g['calls_used'][p['role']] += 1
                g['calls_reserved'].append(i)
                calls[i] = {**p, 'outcome': 'UNKNOWN_RESERVED'}
            elif kind == 'SETTLE':
                c = calls[p['id']]
                require(c['outcome'] == 'UNKNOWN_RESERVED', 'DUPLICATE_SETTLEMENT')
                c['outcome'] = p['outcome']
                c['estimate_usd'] = p['estimated_usd']
                g = grants[c['grant_id']]
                g['estimated_usd_used'] = str(as_money(g['estimated_usd_used']) + as_money(p['estimated_usd']))
            elif kind in LAB_EVENT_KINDS:
                # Replay only; neither a hash chain nor a grant digest proves owner authority.
                require(not grants and not calls, 'ACCOUNTING_MODE_MIX_FORBIDDEN')
                if kind == 'LAB_GRANT':
                    require(isinstance(p.get('task_id'), str) and p['task_id'] in tasks and
                            tasks[p['task_id']]['status'] not in END_TASK, 'LAB_TASK_NOT_ELIGIBLE')
                elif kind == 'LAB_RESERVE':
                    require(isinstance(p.get('grant_id'), str) and p['grant_id'] in lab.grants and
                            tasks[lab.grants[p['grant_id']]['task_id']]['status'] not in END_TASK,
                            'LAB_TASK_NOT_ELIGIBLE')
                if kind == 'LAB_ROUND':
                    evidence = p.get('evidence')
                    required = {'id', 'round', 'candidate_sha256', 'review_sha256', 'blockers',
                                'passed_gates', 'verdict', 'implementer', 'reviewer', 'independent',
                                'global_decision', 'scope_verified', 'immutable_tests_unchanged',
                                'sandbox_attested', 'windows_native_tests_attested', 'regression_attested'}
                    require(type(evidence) is dict and set(evidence) == required, 'LAB_ROUND_EVIDENCE_SCHEMA')
                    require(isinstance(evidence.get('id'), str) and evidence['id'] in tasks and
                            tasks[evidence['id']]['status'] not in END_TASK, 'LAB_TASK_NOT_ELIGIBLE')
                    lab.apply(kind, p, tasks)
                    t = tasks[evidence['id']]
                    t['last_decision'] = self._apply_round(t, evidence)
                else:
                    lab.apply(kind, p, tasks)
            elif kind == 'ROUND':
                require(not lab.grants, 'LAB_ROUND_ADAPTER_NOT_ATTESTED')
                t = tasks[p['id']]
                require(t['status'] not in END_TASK, 'ROUND_AFTER_TERMINAL')
                decision = self._apply_round(t, p)
                t['last_decision'] = decision
            elif kind == 'NATIVE_BIND':
                i = valid_id(p['id'])
                require(i in tasks, 'NATIVE_BIND_UNKNOWN_TASK')
                require(set(p) == {'id', 'task_sha256', 'archive_sha256', 'git_base_sha1',
                                   'native_git_base_sha1', 'status', 'installed_verified',
                                   'report_sha256'}, 'NATIVE_BIND_SCHEMA')
                for name in ('task_sha256', 'archive_sha256'):
                    valid_sha(p[name])
                require(p['native_git_base_sha1'] ==
                        'a3c172f5d60113876f0c103010de411fc30b8c38',
                        'NATIVE_BASE_DRIFT')
                require(isinstance(p['git_base_sha1'], str) and
                        re.fullmatch(r'[0-9a-f]{40}', p['git_base_sha1']), 'NATIVE_TASK_BASE_INVALID')
                require(p['status'] in {'NATIVE_BASE_MATCH_REQUIRES_HOST_AND_OWNER_GATE',
                                        'NATIVE_EXACT_BASE_MISMATCH_BLOCKED'}, 'NATIVE_STATUS_INVALID')
                require(type(p['installed_verified']) is bool, 'NATIVE_INSTALL_ATTESTATION_BAD')
                require(p['report_sha256'] is None or valid_sha(p['report_sha256']), 'NATIVE_REPORT_SHA_BAD')
                require(not any(old['task_sha256'] == p['task_sha256'] and
                                old['archive_sha256'] == p['archive_sha256'] and
                                old['report_sha256'] == p['report_sha256']
                                for old in tasks[i]['native_bindings']), 'NATIVE_BIND_DUPLICATE')
                tasks[i]['native_bindings'].append(p)
            elif kind == 'IPC_BIND':
                from nw_ipc_execution_bridge import (API as IPC_API, GIT_HEAD as IPC_HEAD,
                    FILE_HASHES, SOURCE as IPC_SOURCE, TEST as IPC_TEST, SAVED_SHA)
                i = valid_id(p['id'])
                require(i in tasks, 'IPC_BIND_UNKNOWN_TASK')
                require(set(p) == {'id', 'apiVersion', 'status', 'git_head_sha1',
                                   'source_sha256', 'test_sha256', 'review_sha256',
                                   'evidence_state_sha256', 'native_compatible',
                                   'execution_authorized'}, 'IPC_BIND_SCHEMA')
                require(p['apiVersion'] == IPC_API and
                        p['status'] == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH' and
                        p['git_head_sha1'] == IPC_HEAD and
                        p['source_sha256'] == FILE_HASHES[IPC_SOURCE] and
                        p['test_sha256'] == FILE_HASHES[IPC_TEST] and
                        p['review_sha256'] == SAVED_SHA['round-04-review-partial/verdict.md'] and
                        p['evidence_state_sha256'] == SAVED_SHA['state.json'] and
                        p['native_compatible'] is False and
                        p['execution_authorized'] is False, 'IPC_BIND_UNTRUSTED')
                require(not tasks[i]['ipc_bindings'], 'IPC_BIND_DUPLICATE')
                tasks[i]['ipc_bindings'].append(p)
            elif kind == 'IPC_HANDOFF':
                # Historical source/review handoff is never a paid-call approval.
                from nw_ipc_execution_gate import (API as HANDOFF_API,
                    BLOCKERS as HANDOFF_BLOCKERS, B1_B4 as HANDOFF_B1_B4)
                from nw_ipc_execution_bridge import (GIT_HEAD as IPC_HEAD,
                    FILE_HASHES, SOURCE as IPC_SOURCE, TEST as IPC_TEST, SAVED_SHA)
                i = valid_id(p['id'])
                require(i in tasks, 'IPC_HANDOFF_UNKNOWN_TASK')
                t = tasks[i]
                require(len(t['ipc_bindings']) == 1 and not t['ipc_handoffs'],
                        'IPC_HANDOFF_MISSING_BIND_OR_REPLAY')
                require(set(p) == {'id', 'apiVersion', 'stage', 'prior_ledger_head',
                                   'git_head_sha1', 'source_sha256', 'test_sha256',
                                   'review_sha256', 'evidence_state_sha256', 'archive_sha256',
                                   'unresolved_stable_blockers', 'legacy_calls_consumed',
                                   'legacy_calls_remaining_at_snapshot',
                                   'ready_for_provider_dispatch', 'new_model_calls_authorized',
                                   'generated_tests_executed', 'pending_gates', 'release'},
                        'IPC_HANDOFF_SCHEMA')
                require(p['apiVersion'] == HANDOFF_API and
                        p['stage'] == 'HANDOFF_ONLY_NO_DISPATCH' and
                        p['prior_ledger_head'] == entry['prev'] and
                        p['git_head_sha1'] == IPC_HEAD and
                        p['source_sha256'] == FILE_HASHES[IPC_SOURCE] and
                        p['test_sha256'] == FILE_HASHES[IPC_TEST] and
                        p['review_sha256'] == SAVED_SHA['round-04-review-partial/verdict.md'] and
                        p['evidence_state_sha256'] == SAVED_SHA['state.json'] and
                        valid_sha(p['archive_sha256']) and
                        p['unresolved_stable_blockers'] == list(HANDOFF_B1_B4) and
                        p['legacy_calls_consumed'] == {'implementer': 1, 'reviewer': 1} and
                        p['legacy_calls_remaining_at_snapshot'] == {'implementer': 1, 'reviewer': 1} and
                        p['ready_for_provider_dispatch'] is False and
                        type(p['new_model_calls_authorized']) is int and
                        p['new_model_calls_authorized'] == 0 and
                        p['generated_tests_executed'] is False and
                        p['pending_gates'] == list(HANDOFF_BLOCKERS) and
                        p['release'] == 'BLOCKED',
                        'IPC_HANDOFF_CANNOT_AUTHORIZE_EXECUTION')
                t['ipc_handoffs'].append(p)
            elif kind == 'PAUSE':
                t = tasks[p['id']]
                require(t['status'] not in END_TASK, 'PAUSE_AFTER_TERMINAL')
                t['status'] = 'PAUSED_RESOURCE'
                t['reason'] = p['reason']
            elif kind == 'RESUME':
                t = tasks[p['id']]
                require(t['status'] == 'PAUSED_RESOURCE', 'BAD_RESUME_STATE')
                t['status'] = 'PENDING'
            else:
                raise ValueError('BAD_KIND')
        return {'tasks': tasks, 'grants': grants, 'calls': calls,
                'lab_accounting': lab.snapshot(),
                'event_count': len(rows), 'head_hash': rows[-1]['hash'] if rows else '0' * 64,
                'policy': POLICY}

    def _preview_lab_event_locked(self, kind, payload):
        """Validate a prospective event under the existing exclusive lease, no append."""
        require(kind in LAB_EVENT_KINDS, 'LAB_BAD_EVENT')
        rows = self.ledger.read()
        previous = rows[-1]['hash'] if rows else '0' * 64
        # A prospective record cannot be mistaken for an on-disk signed event.
        event = {'kind': kind, 'payload': payload, 'prev': previous, 'hash': '0' * 64}
        return self._replay(rows + [event])

    def _append_lab_event_locked(self, kind, payload):
        """Internal trusted adapter only, caller holds lease and authenticated permit."""
        require(POLICY['provider_execution_enabled'] is True and
                POLICY['trusted_native_adapter_attested'] is True and
                POLICY['native_nf_model_calls_authorized'] == 0,
                'PROVIDER_DISPATCH_POLICY_DISABLED')
        self._preview_lab_event_locked(kind, payload)
        self.ledger.append(kind, payload)
        return self.state()

    @staticmethod
    def _apply_round(t, p):
        require(isinstance(p['blockers'], list) and all(valid_id(x) for x in p['blockers']) and
                len(set(p['blockers'])) == len(p['blockers']), 'BAD_BLOCKERS')
        require(isinstance(p['passed_gates'], list) and all(valid_id(x) for x in p['passed_gates']) and
                len(set(p['passed_gates'])) == len(p['passed_gates']), 'BAD_GATE_IDS')
        require(p['round'] == len(t['rounds']) + 1 and type(p['round']) is int, 'ROUND_OUT_OF_ORDER')
        valid_sha(p['candidate_sha256'])
        valid_sha(p['review_sha256'])
        require(p['verdict'] in ('PASS', 'FAIL'), 'BAD_VERDICT')
        require(type(p['independent']) is bool and p['independent'], 'INDEPENDENT_REVIEW_MISSING')
        require(valid_id(p['implementer']) != valid_id(p['reviewer']), 'SELF_REVIEW_FORBIDDEN')
        require(p['global_decision'] in ('NOT_REQUIRED', 'REQUIRED'), 'BAD_GLOBAL_DECISION')
        require(p['scope_verified'] is True, 'SCOPE_NOT_VERIFIED')
        require(p['immutable_tests_unchanged'] is True, 'IMMUTABLE_TESTS_CHANGED')
        require(not (set(p['blockers']) & set(p['passed_gates'])), 'CONTRADICTORY_GATES')
        if p['verdict'] == 'PASS':
            require(not p['blockers'], 'CONTRADICTORY_REVIEW_PASS')
        if p['verdict'] == 'FAIL':
            require(p['blockers'], 'FAIL_WITHOUT_BLOCKERS')
        prior = t['rounds'][-1] if t['rounds'] else None
        # Any source/review replay proves no fresh independent candidate/review.
        if any(p['candidate_sha256'] == old['candidate_sha256'] or
               p['review_sha256'] == old['review_sha256'] for old in t['rounds']):
            status, reason = 'STOPPED_RECURSION', 'REPEATED_SOURCE_OR_REVIEW_SHA'
        elif p['global_decision'] == 'REQUIRED':
            status, reason = 'BLOCKED_GLOBAL_DECISION', 'GLOBAL_DECISION_REQUIRED'
        else:
            prev = set(prior['blockers']) if prior else set(p['blockers'])
            cur = set(p['blockers'])
            # Progress is a strict subset and must not introduce new failures;
            # when no prior round, this is only an observed baseline.
            improved = prior is not None and cur < prev and set(prior['passed_gates']) <= set(p['passed_gates'])
            t['stagnation'] = 0 if improved else (t['stagnation'] + 1 if prior else 0)
            if t['stagnation'] >= POLICY['stagnation_limit_per_product_task']:
                status, reason = 'STOPPED_RECURSION', 'STABLE_TASK_STAGNATION_LIMIT'
            elif p['verdict'] == 'PASS':
                # This module has NO trusted Native NW attestation adapter.
                # Self-reported booleans, even all True, cannot grant acceptance.
                status = 'CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED'
                reason = 'TRUSTED_NATIVE_ADAPTER_NOT_YET_ATTESTED'
            else:
                status, reason = ('PROGRESS_EVIDENCED', 'BLOCKERS_STRICTLY_DECREASED') if improved else ('RUNNING', 'NEEDS_FURTHER_PROGRESS')
        t['rounds'].append(p)
        n = len(t['rounds'])
        if n % POLICY['checkpoint_interval'] == 0:
            window = t['rounds'][-POLICY['checkpoint_interval']:]
            # At checkpoint require at least one independently evidenced blocker reduction
            # across this window; count decreases alone never mark DONE.
            progressing = any(set(window[i]['blockers']) < set(window[i-1]['blockers'])
                              for i in range(1, len(window)))
            t['checkpoints'].append({'round': n, 'progress': progressing,
                                     'source_sha256': p['candidate_sha256'],
                                     'review_sha256': p['review_sha256']})
            if not progressing and status not in END_TASK:
                status, reason = 'STOPPED_RECURSION', 'CHECKPOINT_NO_VERIFIED_PROGRESS'
        t['status'] = status
        t['reason'] = reason
        return {'status': status, 'reason': reason, 'round': n}

    def register(self, task):
        require(set(task) == {'id', 'base_sha256', 'allow_paths', 'required_gates', 'immutable_tests'}, 'TASK_SCHEMA')
        valid_id(task['id'])
        valid_sha(task['base_sha256'])
        require(isinstance(task['allow_paths'], list) and bool(task['allow_paths']) and
                all(isinstance(x, str) and x.startswith('noemaforge/') and '..' not in x.split('/')
                    and not x.startswith('noemaforge/tests/') for x in task['allow_paths']), 'BAD_SCOPE')
        require(isinstance(task['required_gates'], list) and task['required_gates'] and
                all(valid_id(x) for x in task['required_gates']), 'BAD_REQUIRED_GATES')
        require(task['immutable_tests'] is True, 'TEST_TREE_NOT_IMMUTABLE')
        with self.ledger.lease():
            require(task['id'] not in self.state()['tasks'], 'DUPLICATE_TASK')
            self.ledger.append('REGISTER', task)
        return self.state()

    def attest_round(self, evidence):
        # External attestation ingestion is deliberately unexposed through the CLI
        # until Native Night Watch producer cryptographic identity is integrated.
        required = {'id', 'round', 'candidate_sha256', 'review_sha256', 'blockers',
                    'passed_gates', 'verdict', 'implementer', 'reviewer', 'independent',
                    'global_decision', 'scope_verified', 'immutable_tests_unchanged',
                    'sandbox_attested', 'windows_native_tests_attested', 'regression_attested'}
        require(set(evidence) == required, 'ROUND_EVIDENCE_SCHEMA')
        with self.ledger.lease():
            st = self.state()
            require(evidence['id'] in st['tasks'], 'UNKNOWN_TASK')
            require(not st['lab_accounting']['grants'], 'LAB_ROUND_ADAPTER_NOT_ATTESTED')
            import copy
            t = copy.deepcopy(st['tasks'][evidence['id']])
            self._apply_round(t, evidence)  # validate before durable append
            self.ledger.append('ROUND', evidence)
        return self.state()['tasks'][evidence['id']]['last_decision']

    def grant(self, grant, *, owner_confirm=False):
        require(owner_confirm, 'OWNER_GRANT_REQUIRED')
        require(set(grant) == {'id', 'work_item_id', 'max_implementer_calls',
                               'max_reviewer_calls', 'max_estimated_usd'}, 'GRANT_SCHEMA')
        valid_id(grant['id']); valid_id(grant['work_item_id'])
        for k in ('max_implementer_calls', 'max_reviewer_calls'):
            require(type(grant[k]) is int and 0 <= grant[k] <= 100000, 'BAD_CALL_LIMIT')
        as_money(grant['max_estimated_usd'])
        with self.ledger.lease():
            st = self.state()
            require(not st['lab_accounting']['grants'], 'ACCOUNTING_MODE_MIX_FORBIDDEN')
            require(grant['work_item_id'] in st['tasks'], 'GRANT_UNKNOWN_TASK')
            require(grant['id'] not in st['grants'], 'DUPLICATE_GRANT')
            self.ledger.append('GRANT', grant)

    def reserve(self, *, grant_id, call_id, role, estimated_max_usd):
        valid_id(call_id)
        cap = as_money(estimated_max_usd)
        with self.ledger.lease():
            s = self.state()
            require(grant_id in s['grants'], 'UNKNOWN_GRANT')
            grant = s['grants'][grant_id]
            require(role in ('implementer', 'reviewer'), 'BAD_ROLE')
            require(call_id not in s['calls'], 'REPLAY_CALL_ID')
            require(not any(c['outcome'] == 'UNKNOWN_RESERVED' for c in s['calls'].values()),
                    'AMBIGUOUS_PREVIOUS_PROVIDER_CALL')
            field = 'max_implementer_calls' if role == 'implementer' else 'max_reviewer_calls'
            require(grant['calls_used'][role] < grant[field], 'CALL_BUDGET_EXHAUSTED')
            require(as_money(grant['estimated_usd_used']) + cap <= as_money(grant['max_estimated_usd']),
                    'USD_BUDGET_EXHAUSTED')
            # Reservation has no provider dispatch: future attested adapter must
            # invoke dispatch only after fsync and independent trust checks.
            self.ledger.append('RESERVE', {'id': call_id, 'grant_id': grant_id,
                                           'role': role, 'estimated_max_usd': estimated_max_usd})
        return 'RESERVED_NOT_DISPATCHED'

    def settle(self, *, call_id, outcome, estimated_usd):
        require(outcome in ('COMPLETE', 'ERROR', 'UNKNOWN'), 'BAD_CALL_OUTCOME')
        amount = as_money(estimated_usd)
        with self.ledger.lease():
            s = self.state()
            require(call_id in s['calls'] and s['calls'][call_id]['outcome'] == 'UNKNOWN_RESERVED',
                    'CALL_NOT_SETTLEABLE')
            require(amount <= as_money(s['calls'][call_id]['estimated_max_usd']), 'CALL_ESTIMATE_OVERSHOOT')
            self.ledger.append('SETTLE', {'id': call_id, 'outcome': outcome,
                                          'estimated_usd': estimated_usd})

    def native_bind(self, *, archive, task_file, installed_root=None, saved_report=None):
        """Record validated sealed native eligibility as a NON-AUTHORIZING observation.

        Does not run the archived runner, touch product workspace, or grant models.
        Any saved native report is deliberately only a local observation, not PASS.
        """
        from nw_native_v385_bridge import (plain_file, qualify, inspect_native_report)
        raw = plain_file(Path(task_file), 100_000)
        task = json.loads(raw.decode('utf-8-sig'))
        qualification = qualify(Path(archive), task,
                                Path(installed_root) if installed_root is not None else None)
        report = (inspect_native_report(Path(saved_report))
                  if saved_report is not None else None)
        binding = {
            'id': task['id'], 'task_sha256': hashlib.sha256(raw).hexdigest(),
            'archive_sha256': qualification['outer_sha256'],
            'git_base_sha1': task['git_base_sha1'],
            'native_git_base_sha1': qualification['native_sealed_git_base_sha1'],
            'status': qualification['status'],
            'installed_verified': qualification['installed'] is not None,
            'report_sha256': report['report_sha256'] if report is not None else None,
        }
        with self.ledger.lease():
            st = self.state()
            require(binding['id'] in st['tasks'], 'NATIVE_BIND_UNKNOWN_TASK')
            registered = st['tasks'][binding['id']]
            require(set(task['allowed_paths']) == set(registered['allow_paths']) and
                    set(task['required_gates']) == set(registered['required_gates']) and
                    registered['immutable_tests'] is True, 'NATIVE_BIND_SCOPE_MISMATCH')
            require(not any(old['task_sha256'] == binding['task_sha256'] and
                            old['archive_sha256'] == binding['archive_sha256'] and
                            old['report_sha256'] == binding['report_sha256']
                            for old in registered['native_bindings']), 'NATIVE_BIND_DUPLICATE')
            self.ledger.append('NATIVE_BIND', binding)
            # Ledger append must be replay-valid before reporting success.
            self.state()
        return {'status': qualification['status'], 'binding_recorded': True,
                'installed_verified': binding['installed_verified'],
                'model_calls': 0, 'native_runner_executed': False, 'release': 'BLOCKED'}

    def ipc_bind(self, *, id, workspace, evidence_zip):
        """Read-only IPC host/evidence probe; append an immutable NON-AUTHORIZING fact."""
        from nw_ipc_execution_bridge import probe, API as IPC_API, SOURCE, FILE_HASHES
        valid_id(id)
        qualified = probe(workspace, evidence_zip)
        p = {
            'id': id, 'apiVersion': IPC_API,
            'status': qualified['status'],
            'git_head_sha1': qualified['workspace']['git_head_sha1'],
            'source_sha256': qualified['workspace']['observed_source_sha256'],
            'test_sha256': qualified['workspace']['observed_test_sha256'],
            'review_sha256': qualified['evidence']['saved_verdict_sha256'],
            'evidence_state_sha256': qualified['evidence']['saved_state_sha256'],
            'native_compatible': False, 'execution_authorized': False,
        }
        with self.ledger.lease():
            state = self.state()
            require(id in state['tasks'], 'IPC_BIND_UNKNOWN_TASK')
            t = state['tasks'][id]
            require(t['base_sha256'] == FILE_HASHES[SOURCE] and
                    t['allow_paths'] == [SOURCE] and
                    set(t['required_gates']) == {'B1', 'B2', 'B3', 'B4'} and
                    t['immutable_tests'] is True, 'IPC_BIND_TASK_CONTRACT_MISMATCH')
            require(not t['ipc_bindings'], 'IPC_BIND_DUPLICATE')
            self.ledger.append('IPC_BIND', p)
            self.state()  # ensure authoritative full replay before reporting success
        return {'status': 'IPC_BIND_RECORDED_NO_DISPATCH',
                'source_sha256': p['source_sha256'],
                'review_sha256': p['review_sha256'],
                'native_runner_executed': False, 'provider_calls': 0,
                'release': 'BLOCKED'}

    def ipc_handoff(self, *, id, workspace, evidence_zip):
        """Record an exact saved-FAIL execution handoff, never dispatch providers."""
        from nw_ipc_execution_gate import prepare
        return prepare(self, task_id=id, workspace=workspace,
                       evidence_zip=evidence_zip)

    def _tick_locked(self):
        state = self.state()
        status = 'PAUSED_RESOURCE'
        reason = 'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL'
        phase = recovery_state(state)
        if phase == 'UNKNOWN_CALL_NO_RETRY':
            status, reason = 'STOPPED_INTEGRITY', 'UNRECONCILED_PROVIDER_CALL'
        elif phase == 'REVIEW_COMMIT_RECOVERY_REQUIRED':
            status, reason = 'STOPPED_INTEGRITY', 'LAB_REVIEW_COMPLETE_ROUND_COMMIT_REQUIRED'
        elif phase == 'IMPLEMENTER_COMPLETE_REVIEW_RECOVERY_REQUIRED':
            status, reason = 'STOPPED_INTEGRITY', 'LAB_IMPLEMENTER_COMPLETE_REVIEW_RECOVERY_REQUIRED'
        elif state['tasks'] and all(t['status'] in END_TASK for t in state['tasks'].values()):
            status, reason = 'WAITING_OWNER_OR_NEXT_TASK', 'NO_ELIGIBLE_TASKS'
        elif phase == 'NO_ELIGIBLE_TASK' and state['tasks']:
            status, reason = 'PAUSED_RESOURCE', 'NO_DISPATCH_ELIGIBLE_TASK_OR_ADVISORY_PASS'
        heartbeat = {'apiVersion': API, 'time': utc(), 'pid': os.getpid(),
                     'hostname': socket.gethostname(), 'status': status, 'reason': reason,
                     'ledger_seq': state['event_count'], 'ledger_head': state['head_hash'],
                     'provider_calls_executed_by_supervisor': None if POLICY['provider_execution_enabled'] else 0,
                     'provider_attempts_reserved': len(state['calls']) + len(state['lab_accounting']['calls']),
                     'recovery_phase': phase, 'release': 'BLOCKED'}
        atomic_json(self.ledger.heartbeat, heartbeat)
        return heartbeat

    def tick(self):
        with self.ledger.lease():
            return self._tick_locked()

    def serve(self, *, poll_seconds=30, max_ticks=None, trusted_round_hook=None):
        """One manually started foreground loop with optional *internal* worker.

        The CLI cannot specify or dynamically import a worker. Enabling one
        requires a separately reviewed, hash-pinned trusted adapter and owner
        cost/sandbox grant. No autostart, service, scheduler or watchdog.
        """
        require(type(poll_seconds) is int and 1 <= poll_seconds <= 3600, 'BAD_POLL_INTERVAL')
        require(max_ticks is None or type(max_ticks) is int and max_ticks > 0, 'BAD_MAX_TICKS')
        if trusted_round_hook is not None:
            require(POLICY['provider_execution_enabled'] is True and
                    POLICY['trusted_native_adapter_attested'] is True,
                    'TRUSTED_IPC_ROUND_HOOK_NOT_ENABLED')
        # Exclusive OS lock is held for the ENTIRE foreground session, including calls.
        with self.ledger.lease():
            count = 0
            while True:
                # Never invoke a worker on a task that has already reached a
                # terminal goal/recursion/global-decision state, including on
                # manual restart from the saved append-only ledger.
                pre = self.state()
                if pre['tasks'] and all(t['status'] in END_TASK for t in pre['tasks'].values()):
                    print(json.dumps(self._tick_locked(), sort_keys=True), flush=True)
                    break
                if trusted_round_hook is not None and recovery_state(pre) == 'ELIGIBLE_FOR_PREFLIGHT':
                    # A partial round, unknown call, or advisory PASS is not
                    # an eligible work item. Do not invoke even a trusted hook.
                    # Production hook still attests host+spend on EVERY call.
                    trusted_round_hook(self)
                heartbeat = self._tick_locked()
                print(json.dumps(heartbeat, sort_keys=True), flush=True)
                count += 1
                if heartbeat['status'] == 'WAITING_OWNER_OR_NEXT_TASK':
                    break
                if max_ticks is not None and count >= max_ticks:
                    break
                time.sleep(poll_seconds)


def main(argv=None):
    p = argparse.ArgumentParser(description='Night Watch persistent supervisor, NO PROVIDER ADAPTER')
    sub = p.add_subparsers(dest='command', required=True)
    for name in ('init', 'status', 'verify', 'tick', 'serve', 'native-bind', 'ipc-bind', 'ipc-handoff'):
        cmd = sub.add_parser(name)
        cmd.add_argument('--root', type=Path, required=True)
        if name == 'init':
            cmd.add_argument('--task-file', type=Path, required=True)
        if name == 'native-bind':
            cmd.add_argument('--task-file', required=True, type=Path)
            cmd.add_argument('--archive', required=True, type=Path)
            cmd.add_argument('--installed-root', type=Path)
            cmd.add_argument('--saved-report', type=Path)
        if name == 'ipc-bind':
            cmd.add_argument('--workspace', type=Path, required=True)
            cmd.add_argument('--evidence-zip', type=Path, required=True)
            cmd.add_argument('--task-id', required=True)
        if name == 'ipc-handoff':
            cmd.add_argument('--workspace', type=Path, required=True)
            cmd.add_argument('--evidence-zip', type=Path, required=True)
            cmd.add_argument('--task-id', required=True)
        if name == 'serve':
            cmd.add_argument('--poll-seconds', type=int, default=30)
            cmd.add_argument('--max-ticks', type=int)
    args = p.parse_args(argv)
    try:
        supervisor = Supervisor(args.root)
        if args.command == 'init':
            require(args.task_file.is_file() and not args.task_file.is_symlink(), 'TASK_FILE_MISSING')
            task = json.loads(args.task_file.read_text(encoding='utf-8'))
            state = supervisor.register(task)
            result = {'status': 'REGISTERED_NO_MODEL_CALLS', 'tasks': list(state['tasks'])}
        elif args.command == 'native-bind':
            result = supervisor.native_bind(archive=args.archive,
                                            task_file=args.task_file,
                                            installed_root=args.installed_root,
                                            saved_report=args.saved_report)
        elif args.command == 'ipc-bind':
            result = supervisor.ipc_bind(id=args.task_id, workspace=args.workspace,
                                         evidence_zip=args.evidence_zip)
        elif args.command == 'ipc-handoff':
            result = supervisor.ipc_handoff(id=args.task_id,
                                            workspace=args.workspace,
                                            evidence_zip=args.evidence_zip)
        elif args.command in ('status', 'verify'):
            state = supervisor.state()
            result = {'status': 'CHAIN_VERIFIED_NO_MODEL_CALLS', 'seq': state['event_count'],
                      'head': state['head_hash'], 'tasks': {k: v['status'] for k, v in state['tasks'].items()},
                      'policy': state['policy']}
            if state['lab_accounting']['grants']:
                result['lab_accounting'] = state['lab_accounting']
        elif args.command == 'tick':
            result = supervisor.tick()
        else:
            supervisor.serve(poll_seconds=args.poll_seconds, max_ticks=args.max_ticks)
            return 0
        print(json.dumps(result, sort_keys=True))
        return 0
    except (ValueError, RuntimeError, OSError, KeyError, TypeError, json.JSONDecodeError) as err:
        print('FAIL_CLOSED=' + str(err), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
