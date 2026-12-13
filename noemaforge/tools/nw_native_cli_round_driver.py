"""Option A external-lab round orchestration. No default live transport.

A production transport must be separately attested: role-specific native
login, OS containment, controlled egress, broker-owned stdout/stderr and
actual executable identity. Never fall back to the legacy subprocess backend.
The existing supervisor policy remains disabled; offline tests use fixtures.
"""
from dataclasses import dataclass
import contextlib
import hashlib
from pathlib import Path
import os
import stat
from typing import Protocol

from nw_native_cli_accounting import PINS, MODE, ident, sha, money, require
from nw_native_cli_receipts import prepare_receipt
from nw_provider_usage_evidence import MAX_LOG_BYTES

SOURCE = Path('noemaforge/src/windows_toolproxy_ipc.py')
TEST = Path('noemaforge/tests/test_windows_native_toolproxy_ipc.py')
MAX_PROMPT_BYTES = 100_000


@dataclass(frozen=True)
class TransportResult:
    role: str
    call_id: str
    exe_sha256: str
    stdout_sha256: str
    exit_code: int
    timed_out: bool


class NativeCliTransport(Protocol):
    def call(self, *, role, call_id, prompt, cwd, stdout, stderr,
             timeout_sec, claude_estimate_cap_usd) -> TransportResult: ...


class DenyByDefaultPermits:
    def check(self, **kw):
        raise ValueError('NATIVE_CLI_HOST_AND_OWNER_PERMIT_REQUIRED')


@dataclass(frozen=True)
class ScopeSnapshot:
    source_sha256: str
    test_sha256: str
    inventory: dict
    git_identity: tuple


class IpcScopeGuard:
    """Use the already implemented IPC worktree checks, not a second scanner."""
    def snapshot(self, workspace, base_test_sha):
        from nw_ipc_provider_driver import statically_validate, exact_inventory, exact_git_identity
        source = statically_validate(workspace, base_test_sha, SOURCE, TEST)
        return ScopeSnapshot(source, base_test_sha, exact_inventory(workspace), exact_git_identity(workspace))

    def baseline(self, snapshot, task):
        from nw_ipc_execution_bridge import GIT_HEAD, FILE_HASHES, SOURCE as SRC, TEST as TST
        require(snapshot.git_identity[0] == GIT_HEAD, 'IPC_PINNED_GIT_HEAD_CHANGED')
        require(snapshot.test_sha256 == FILE_HASHES[TST] and
                snapshot.source_sha256 == (task['rounds'][-1]['candidate_sha256'] if task['rounds'] else FILE_HASHES[SRC]),
                'IPC_SOURCE_LINEAGE_OR_TEST_SHA_DRIFT')

    def after_implementer(self, before, after):
        from nw_ipc_provider_driver import require_source_only_delta
        require(before.git_identity == after.git_identity and before.test_sha256 == after.test_sha256,
                'IMPLEMENTER_GIT_OR_TEST_CHANGED')
        require_source_only_delta(before.inventory, after.inventory, SOURCE)

    def after_reviewer(self, before, after):
        require(before == after, 'REVIEWER_MUTATED_WORKTREE')

    def review(self, report):
        from nw_ipc_provider_driver import parse_review
        return parse_review(report.decode('utf-8'))


def _plain(path, *, directory=False):
    require(path.is_absolute() and '..' not in path.parts, 'LAB_OUTPUT_ABSOLUTE_REQUIRED')
    for p in (path, *path.parents):
        st = p.lstat()
        require(not stat.S_ISLNK(st.st_mode) and not
                (getattr(st, 'st_file_attributes', 0) & 0x400), 'LAB_OUTPUT_REPARSE_BLOCKED')
    st = path.lstat()
    require(stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode), 'LAB_OUTPUT_NOT_PLAIN')
    return st


def _read_stdout(path):
    info = _plain(path)
    require(0 < info.st_size <= MAX_LOG_BYTES, 'LAB_STDOUT_SIZE')
    def identity(st):
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns
    with path.open('rb') as f:
        require(identity(os.fstat(f.fileno())) == identity(info), 'LAB_STDOUT_CHANGED_ON_OPEN')
        data = f.read(MAX_LOG_BYTES + 1)
        require(identity(os.fstat(f.fileno())) == identity(info), 'LAB_STDOUT_CHANGED_DURING_READ')
    require(identity(path.lstat()) == identity(info) and len(data) == info.st_size, 'LAB_STDOUT_CHANGED')
    return data


def _review_prompt(candidate, baseline):
    return (
        'Independent security review of EXACT candidate SHA256 ' + candidate +
        '; immutable baseline test SHA256 ' + baseline + '. Read only; DO NOT EDIT any file. '
        'Read noemaforge/src/windows_toolproxy_ipc.py. First line: Verdict: PASS or Verdict: FAIL. '
        'On separate lines give exactly CANDIDATE_SHA256: ' + candidate +
        ' and BASELINE_TEST_SHA256: ' + baseline + '. '
        'For B1 through B4 give distinct blocking/resolved/untested dispositions with concrete path:line evidence. '
        'Unsupported resolution is untested. B1: pipe listener/accept handle ownership, CPython Finalize races, '
        'explicit close failure and clean stop semantics. B2: validate-and-send action/stream ID atomically, '
        'typed deny/error responses and exec.run rejection. B3: preallocation caps, mutable bytearray/authkey, '
        'overridden encoder methods and monotonic deadline. B4: finite/depth-bounded JSON decoder and encoder '
        'symmetry for unpaired Unicode surrogates in strings/keys. '
        'Last line: GLOBAL_DECISION: NOT_REQUIRED or GLOBAL_DECISION: REQUIRED. '
        'No review authorizes release or claims unrun Windows-native tests.'
    )


class NativeCliRoundDriver:
    """One evidence-bound round; no CLI flags or default process launch path."""
    def __init__(self, supervisor, transport: NativeCliTransport, *, permits=None, scope=None):
        self.s = supervisor
        self.transport = transport
        self.permits = permits if permits is not None else DenyByDefaultPermits()
        self.scope = scope if scope is not None else IpcScopeGuard()

    def _permit(self, *, task_id, grant_id, workspace, role):
        self.permits.check(task_id=task_id, grant_id=grant_id, worktree=workspace, role=role)

    def _reserve(self, *, grant_id, cid, role, cap):
        return {'id': cid, 'grant_id': grant_id, 'role': role, 'exe_sha256': PINS[role],
                'claude_estimate_cap_usd': cap}

    def _call(self, *, role, cid, prompt, workspace, output_dir, timeout_sec, cap):
        stdout = output_dir / (cid + '.stdout.jsonl')
        stderr = output_dir / (cid + '.stderr.log')
        require(not os.path.lexists(stdout) and not os.path.lexists(stderr), 'LAB_OUTPUT_REPLAY')
        from nw_production_composition import require_live_transport
        require_live_transport(self.transport,supervisor=self.s)
        result = self.transport.call(role=role, call_id=cid, prompt=prompt, cwd=workspace,
                                     stdout=stdout, stderr=stderr, timeout_sec=timeout_sec,
                                     claude_estimate_cap_usd=cap)
        require(type(result) is TransportResult and result.role == role and result.call_id == cid,
                'LAB_TRANSPORT_RESULT_IDENTITY')
        require(result.exe_sha256 == PINS[role] and type(result.exit_code) is int and
                result.exit_code == 0 and result.timed_out is False, 'LAB_CALL_OUTCOME_UNKNOWN_NO_RETRY')
        data = _read_stdout(stdout)
        require(sha(result.stdout_sha256) == hashlib.sha256(data).hexdigest(), 'LAB_STDOUT_HASH_DRIFT')
        # stderr is a separate broker-owned diagnostic artifact, not JSON evidence.
        info = _plain(stderr)
        require(0 <= info.st_size <= MAX_LOG_BYTES, 'LAB_STDERR_SIZE')
        return result, data

    def _receipt(self, *, result, data, candidate, baseline):
        reservation = self.s.state()['lab_accounting']['calls'][result.call_id]
        return prepare_receipt(reservation=reservation, observed_exe_sha256=result.exe_sha256,
                               observed_stdout_sha256=result.stdout_sha256, exit_code=result.exit_code,
                               timed_out=result.timed_out, stdout=data, candidate_sha256=candidate,
                               test_sha256=baseline)

    def one_round(self, *, task_id, grant_id, workspace, base_test_sha, prompt,
                  output_dir, call_ids, implementer_cap, timeout_sec=1800, _lease_already_held=False):
        ident(task_id); ident(grant_id); sha(base_test_sha)
        require(type(call_ids) is tuple and len(call_ids) == 2 and call_ids[0] != call_ids[1], 'LAB_CALL_IDS')
        for cid in call_ids: ident(cid)
        require(type(timeout_sec) is int and 30 <= timeout_sec <= 3600, 'LAB_TIMEOUT')
        require(money(implementer_cap) > 0, 'LAB_ESTIMATE_CAP_REQUIRED')
        require(isinstance(prompt, str) and 0 < len(prompt.encode('utf-8')) <= MAX_PROMPT_BYTES, 'LAB_PROMPT_SIZE')
        workspace = Path(workspace); output_dir = Path(output_dir)
        _plain(output_dir, directory=True); _plain(workspace, directory=True)
        workspace = workspace.resolve(strict=True); output_dir = output_dir.resolve(strict=True)
        ledger_root = Path(self.s.ledger.root).resolve(strict=True)
        require(output_dir != ledger_root and ledger_root not in output_dir.parents and output_dir not in ledger_root.parents,
                'LAB_OUTPUT_LEDGER_OVERLAP')
        require(output_dir != workspace and workspace not in output_dir.parents and output_dir not in workspace.parents,
                'LAB_OUTPUT_WORKSPACE_OVERLAP')
        require(not any(output_dir.iterdir()), 'LAB_OUTPUT_NOT_FRESH')
        with (contextlib.nullcontext() if _lease_already_held else self.s.ledger.lease()):
            state = self.s.state(); policy = state['policy']
            require(policy['provider_execution_enabled'] is True and
                    policy['trusted_native_adapter_attested'] is True and
                    policy['native_nf_model_calls_authorized'] == 0, 'PROVIDER_DISPATCH_POLICY_DISABLED')
            # Refuse an incomplete host composition before preview or durable reservation.
            from nw_production_composition import require_live_transport
            require_live_transport(self.transport,supervisor=self.s,baseline_sha256=base_test_sha,workspace=str(workspace))
            require(task_id in state['tasks'], 'LAB_UNKNOWN_TASK')
            task = state['tasks'][task_id]
            require(len(task['ipc_bindings']) == len(task['ipc_handoffs']) == 1, 'LAB_HANDOFF_REQUIRED')
            require(task['status'] in {'PENDING', 'PAUSED_RESOURCE', 'RUNNING', 'PROGRESS_EVIDENCED'}, 'LAB_TASK_NOT_ELIGIBLE')
            lab = state['lab_accounting']
            require(lab['mode'] == MODE and not state['grants'] and not state['calls'] and
                    grant_id in lab['grants'] and lab['grants'][grant_id]['task_id'] == task_id, 'LAB_GRANT_SCOPE')
            g = lab['grants'][grant_id]
            require(all(cid not in lab['calls'] for cid in call_ids), 'LAB_CALL_ID_REPLAY')
            require(not lab['unresolved'] and not lab['round_commit_pending'] and
                    g['pending_implementer_call_id'] is None and g['pending_reviewer_call_id'] is None,
                    'LAB_PREVIOUS_ROUND_RECOVERY_REQUIRED')
            reserve_impl = self._reserve(grant_id=grant_id, cid=call_ids[0], role='implementer', cap=implementer_cap)
            # Preview includes reviewer capacity and conservative Claude estimate budget.
            self.s._preview_lab_event_locked('LAB_RESERVE', reserve_impl)
            for role in ('implementer', 'reviewer'):
                self._permit(task_id=task_id, grant_id=grant_id, workspace=workspace, role=role)
            before = self.scope.snapshot(workspace, base_test_sha)
            self.scope.baseline(before, task)
            require_live_transport(self.transport,supervisor=self.s,baseline_sha256=base_test_sha,workspace=str(workspace))
            self.s._append_lab_event_locked('LAB_RESERVE', reserve_impl)
            impl, impl_data = self._call(role='implementer', cid=call_ids[0], prompt=prompt, workspace=workspace,
                                         output_dir=output_dir, timeout_sec=timeout_sec, cap=implementer_cap)
            candidate = self.scope.snapshot(workspace, base_test_sha)
            self.scope.after_implementer(before, candidate)
            impl_evidence = self._receipt(result=impl, data=impl_data, candidate=candidate.source_sha256, baseline=base_test_sha)
            self.s._append_lab_event_locked('LAB_RECEIPT', impl_evidence.accounting_payload)
            self._permit(task_id=task_id, grant_id=grant_id, workspace=workspace, role='reviewer')
            require(self.scope.snapshot(workspace, base_test_sha) == candidate, 'LAB_CANDIDATE_DRIFT_BEFORE_REVIEW')
            require_live_transport(self.transport,supervisor=self.s,baseline_sha256=base_test_sha,workspace=str(workspace))
            self.s._append_lab_event_locked('LAB_RESERVE', self._reserve(grant_id=grant_id, cid=call_ids[1], role='reviewer', cap=None))
            rev, rev_data = self._call(role='reviewer', cid=call_ids[1], prompt=_review_prompt(candidate.source_sha256, base_test_sha),
                                       workspace=workspace, output_dir=output_dir, timeout_sec=timeout_sec, cap=None)
            self.scope.after_reviewer(candidate, self.scope.snapshot(workspace, base_test_sha))
            rev_evidence = self._receipt(result=rev, data=rev_data, candidate=candidate.source_sha256, baseline=base_test_sha)
            verdict, global_decision, blockers = self.scope.review(rev_evidence.review_utf8)
            # Save the exact report before marking reviewer receipt complete. No
            # overwrite, no generated code execution, no release attestation.
            review_path = output_dir / (call_ids[1] + '.review.md')
            with review_path.open('xb') as f:
                f.write(rev_evidence.review_utf8); f.flush(); os.fsync(f.fileno())
            require(hashlib.sha256(_read_stdout(review_path)).hexdigest() == rev_evidence.review_sha256, 'LAB_REVIEW_ARTIFACT_DRIFT')
            self.s._append_lab_event_locked('LAB_RECEIPT', rev_evidence.accounting_payload)
            evidence = {'id': task_id, 'round': len(task['rounds']) + 1, 'candidate_sha256': candidate.source_sha256,
                        'review_sha256': rev_evidence.review_sha256, 'blockers': blockers, 'passed_gates': [], 'verdict': verdict,
                        'implementer': 'claude', 'reviewer': 'codex', 'independent': True, 'global_decision': global_decision,
                        'scope_verified': True, 'immutable_tests_unchanged': True, 'sandbox_attested': False,
                        'windows_native_tests_attested': False, 'regression_attested': False}
            after = self.s._append_lab_event_locked('LAB_ROUND', {'grant_id': grant_id, 'implementer_call_id': call_ids[0],
                         'reviewer_call_id': call_ids[1], 'baseline_test_sha256': base_test_sha, 'evidence': evidence})
            return {'status': after['tasks'][task_id]['status'], 'round': evidence['round'],
                    'candidate_sha256': candidate.source_sha256, 'review_sha256': rev_evidence.review_sha256,
                    'blockers': blockers, 'actual_billed_usd': None, 'native_acceptance': False, 'release': 'BLOCKED'}
