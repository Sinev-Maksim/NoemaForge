"""Classify restart state and verify completed review without dispatch/replay.

Recovery is inspection only. It never authenticates the host, issues a grant,
appends an event, invokes a model or clears an ambiguous reservation.
"""
import hashlib
from nw_native_cli_accounting import require, sha
from nw_native_cli_receipts import prepare_receipt

ELIGIBLE = frozenset({'PENDING', 'RUNNING', 'PROGRESS_EVIDENCED', 'PAUSED_RESOURCE'})


def recovery_state(state):
    lab = state['lab_accounting']
    if lab['unresolved'] or any(c['outcome'] in ('UNKNOWN_RESERVED', 'UNKNOWN') for c in state['calls'].values()):
        return 'UNKNOWN_CALL_NO_RETRY'
    if lab['round_commit_pending']:
        return 'REVIEW_COMMIT_RECOVERY_REQUIRED'
    if any(g['pending_implementer_call_id'] is not None for g in lab['grants'].values()):
        return 'IMPLEMENTER_COMPLETE_REVIEW_RECOVERY_REQUIRED'
    if any(t['status'] in ELIGIBLE for t in state['tasks'].values()):
        return 'ELIGIBLE_FOR_PREFLIGHT'
    return 'NO_ELIGIBLE_TASK'


def verify_completed_pair(state, *, grant_id, candidate_sha256, baseline_test_sha256, reviewer_stdout, review_utf8):
    """Verify already committed receipts vs local broker-owned artifacts, no repair mutation."""
    require(recovery_state(state) == 'REVIEW_COMMIT_RECOVERY_REQUIRED', 'LAB_RECOVERY_PHASE_MISMATCH')
    lab = state['lab_accounting']; g = lab['grants'][grant_id]
    a = lab['calls'][g['pending_implementer_call_id']]; b = lab['calls'][g['pending_reviewer_call_id']]
    require(a['outcome'] == b['outcome'] == 'COMPLETE', 'LAB_RECOVERY_PAIR_INCOMPLETE')
    require(sha(candidate_sha256) == a['candidate_sha256'] == b['candidate_sha256'] and
            sha(baseline_test_sha256) == a['baseline_test_sha256'] == b['baseline_test_sha256'], 'LAB_RECOVERY_SCOPE_DRIFT')
    require(type(review_utf8) is bytes and hashlib.sha256(review_utf8).hexdigest() == b['review_sha256'], 'LAB_RECOVERY_REVIEW_DRIFT')
    observed = prepare_receipt(reservation={**b, 'outcome': 'UNKNOWN_RESERVED'}, observed_exe_sha256=b['exe_sha256'],
        observed_stdout_sha256=b['log_sha256'], exit_code=0, timed_out=False, stdout=reviewer_stdout,
        candidate_sha256=candidate_sha256, test_sha256=baseline_test_sha256)
    require(observed.review_utf8 == review_utf8 and all(b[k] == v for k, v in observed.accounting_payload.items()), 'LAB_RECOVERY_RECEIPT_DRIFT')
    return {'status': 'REVIEW_ARTIFACTS_MATCH_COMMITTED_RECEIPTS', 'grant_id': grant_id,
            'implementer_call_id': a['id'], 'reviewer_call_id': b['id'], 'candidate_sha256': candidate_sha256,
            'baseline_test_sha256': baseline_test_sha256, 'review_sha256': b['review_sha256'],
            'requires_trusted_scope_and_verdict_recheck': True, 'new_model_calls_authorized': 0,
            'ledger_modified': False, 'release': 'BLOCKED'}
