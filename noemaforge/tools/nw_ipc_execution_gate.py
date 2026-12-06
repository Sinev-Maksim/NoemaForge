#!/usr/bin/env python3
"""Night Watch IPC execution handoff gate, **no provider dispatch**.

This component moves the verified Stage4 IPC source/review into an immutable,
replay-checked supervisor handoff.  It DOES NOT qualify a Windows sandbox,
install a service, execute generated code/tests, or use Claude/Codex.

A real transport belongs in a later independently attested implementation;
never treat any JSON field or a previous finite owner authorization as a new
execution capability.  All CLI paths are intentionally read-only except the
explicit one-time local ledger handoff event, under the supervisor's lease.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import nw_ipc_execution_bridge as ipc

API = 'noemaforge.nw-ipc-execution-gate/v1'
B1_B4 = ('B1', 'B2', 'B3', 'B4')
BLOCKERS = ('TRUSTED_IPC_EXECUTOR_NOT_ATTESTED',
            'WINDOWS_SANDBOX_NOT_ATTESTED',
            'ROLLING_PROVIDER_BUDGET_NOT_AUTHORIZED')


class ExecutionGateError(ValueError):
    pass


def require(ok: bool, code: str) -> None:
    if not ok:
        raise ExecutionGateError(code)


def no_dispatch(*args, **kwargs):
    """Explicit production dispatch barrier. Fake test runners cannot change it."""
    raise ExecutionGateError('REAL_PROVIDER_DISPATCH_NOT_IMPLEMENTED_OR_AUTHORIZED')


def strictly_verify_bound_state(state, task_id: str, report: dict) -> dict:
    """Verify historical IPC_BIND and ledger status without trusting report flags."""
    require(isinstance(state, dict) and isinstance(state.get('tasks'), dict),
            'SUPERVISOR_STATE_INVALID')
    require(task_id in state['tasks'], 'IPC_WORK_ITEM_NOT_REGISTERED')
    t = state['tasks'][task_id]
    require(t['status'] in {'PENDING', 'PAUSED_RESOURCE'}, 'TASK_NOT_ELIGIBLE_FOR_HANDOFF')
    require(t['base_sha256'] == ipc.FILE_HASHES[ipc.SOURCE]
            and t['allow_paths'] == [ipc.SOURCE]
            and set(t['required_gates']) == set(B1_B4)
            and t['immutable_tests'] is True, 'WORK_ITEM_SCOPE_CONTRACT_DRIFT')
    require(not any(c.get('outcome') in ('UNKNOWN_RESERVED', 'UNKNOWN')
                    for c in state.get('calls', {}).values()),
            'PROVIDER_CALL_OUTCOME_UNRECONCILED')
    bindings = t.get('ipc_bindings')
    require(isinstance(bindings, list) and len(bindings) == 1,
            'EXACTLY_ONE_IPC_BIND_REQUIRED')
    b = bindings[0]
    require(report.get('status') == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH'
            and report.get('provider_execution_authorized') is False
            and report.get('native_runner_compatible') is False
            and report.get('provider_calls_executed_by_probe') == 0
            and report.get('generated_tests_executed_by_probe') is False
            and report.get('nf_native_calls_authorized') == 0
            and report.get('release') == 'BLOCKED',
            'IPC_PROBE_AUTHORITY_DRIFT')
    workspace = report['workspace']
    evidence = report['evidence']
    require(workspace['git_head_sha1'] == ipc.GIT_HEAD
            and workspace['observed_source_sha256'] == ipc.FILE_HASHES[ipc.SOURCE]
            and workspace['observed_test_sha256'] == ipc.FILE_HASHES[ipc.TEST]
            and workspace['verified_worktree_inventory_files'] == 2376
            and set(workspace['modified_paths']) == {ipc.SOURCE, ipc.TEST},
            'IPC_WORKTREE_NOT_EXACTLY_ATTESTED')
    require(evidence['saved_verdict'] == 'FAIL_B1_B2_B3_B4'
            and evidence['saved_verdict_sha256'] == ipc.SAVED_SHA['round-04-review-partial/verdict.md']
            and evidence['saved_state_sha256'] == ipc.SAVED_SHA['state.json']
            and evidence['saved_claude_calls_consumed'] == 1
            and evidence['saved_codex_calls_consumed'] == 1
            and evidence['remaining_calls_legacy_owner_authorization'] == {'claude': 1, 'codex': 1},
            'IPC_PREVIOUS_REVIEW_OR_BUDGET_DRIFT')
    require(b == {
        'id': task_id, 'apiVersion': ipc.API,
        'status': 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH',
        'git_head_sha1': ipc.GIT_HEAD,
        'source_sha256': ipc.FILE_HASHES[ipc.SOURCE],
        'test_sha256': ipc.FILE_HASHES[ipc.TEST],
        'review_sha256': ipc.SAVED_SHA['round-04-review-partial/verdict.md'],
        'evidence_state_sha256': ipc.SAVED_SHA['state.json'],
        'native_compatible': False, 'execution_authorized': False,
    }, 'IPC_BIND_OR_SOURCE_MISMATCH')
    policy = state['policy']
    require(policy['provider_execution_enabled'] is False
            and policy['trusted_native_adapter_attested'] is False
            and policy['native_nf_model_calls_authorized'] == 0
            and policy['release'] == 'BLOCKED',
            'SUPERVISOR_AUTHORITY_UNEXPECTED')
    require(isinstance(t.get('ipc_handoffs'), list) and not t['ipc_handoffs'],
            'IPC_HANDOFF_ALREADY_RECORDED')
    require(state.get('event_count', 0) >= 2 and isinstance(state.get('head_hash'), str)
            and len(state['head_hash']) == 64,
            'SUPERVISOR_LEDGER_NOT_BOUND')
    return b


def construct_handoff(state: dict, task_id: str, report: dict,
                      *, zip_sha256: str) -> dict:
    """Only a non-authorizing, exact-evidence handoff; never a model call grant."""
    strictly_verify_bound_state(state, task_id, report)
    require(ipc.SHA256.fullmatch(zip_sha256) is not None, 'BAD_ARCHIVE_SHA')
    return {
        'id': task_id,
        'apiVersion': API,
        'stage': 'HANDOFF_ONLY_NO_DISPATCH',
        'prior_ledger_head': state['head_hash'],
        'git_head_sha1': ipc.GIT_HEAD,
        'source_sha256': ipc.FILE_HASHES[ipc.SOURCE],
        'test_sha256': ipc.FILE_HASHES[ipc.TEST],
        'review_sha256': ipc.SAVED_SHA['round-04-review-partial/verdict.md'],
        'evidence_state_sha256': ipc.SAVED_SHA['state.json'],
        'archive_sha256': zip_sha256,
        'unresolved_stable_blockers': list(B1_B4),
        'legacy_calls_consumed': {'implementer': 1, 'reviewer': 1},
        'legacy_calls_remaining_at_snapshot': {'implementer': 1, 'reviewer': 1},
        'ready_for_provider_dispatch': False,
        'new_model_calls_authorized': 0,
        'generated_tests_executed': False,
        'pending_gates': list(BLOCKERS),
        'release': 'BLOCKED',
    }


def prepare(supervisor, *, task_id: str, workspace: Path, evidence_zip: Path) -> dict:
    """One host-probe and a single durable handoff event; no model/test execution.

    This is not a trusted pre-dispatch proof: future adapter must re-attest the
    filesystem after acquiring its independent process/sandbox lock.
    """
    from nw_continuous_supervisor import valid_id

    valid_id(task_id)
    report = ipc.probe(workspace, evidence_zip)
    raw_zip = ipc.read_plain(evidence_zip)
    zip_sha256 = hashlib.sha256(raw_zip).hexdigest()
    with supervisor.ledger.lease():
        state = supervisor.state()  # rejects truncated/forged chain
        proposal = construct_handoff(state, task_id, report, zip_sha256=zip_sha256)
        supervisor.ledger.append('IPC_HANDOFF', proposal)
        post = supervisor.state()  # replay validates the precise event before success
        require(post['event_count'] == state['event_count'] + 1 and
                post['tasks'][task_id]['ipc_handoffs'] == [proposal],
                'IPC_HANDOFF_REPLAY_FAILED')
    return {
        'status': 'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH',
        'work_item': task_id,
        'ledger_head': post['head_hash'],
        'ledger_seq': post['event_count'],
        'prior_source_sha256': proposal['source_sha256'],
        'review_sha256': proposal['review_sha256'],
        'legacy_budget_is_new_authorization': False,
        'real_provider_dispatch': False,
        'pending_gates': list(BLOCKERS),
        'release': 'BLOCKED',
    }


# Internal helper only: invoke through nw_continuous_supervisor.py ipc-handoff.
