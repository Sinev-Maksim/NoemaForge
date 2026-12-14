"""Read-only NW external-lab ledger adapter for NEC candidate capture.

Uses existing LabAccounting and Supervisor replay; no new dispatch authority.
Do not treat a local hash-chain match or supplied checkpoint as independent
Witness/host proof. No provider, subprocess or source mutations.
"""
from datetime import datetime
import hashlib

from nec_canonical import canonical_bytes, parse_canonical, require
from nec_events import API, ID, SHA, METRICS, MAX_EVENTS, matches, integer, summarize, validate_context, validate_event
from nw_native_cli_accounting import LabAccounting, KINDS, MODE, ROLES, money

MAX_LEDGER_ROWS = 8192
MAX_LEDGER_BYTES = 32 * 1024 * 1024


def _id(kind, stream_id, raw_id):
    return 'nw:' + kind + '-' + hashlib.sha256((stream_id + '\0' + str(raw_id)).encode('utf-8')).hexdigest()


def _time(value):
    require(type(value) is str and len(value) <= 40, 'NEC_NW_TIME')
    try:
        parsed = datetime.fromisoformat(value)
        require(parsed.utcoffset() is not None and parsed.utcoffset().total_seconds() == 0, 'NEC_NW_TIME')
        return parsed.strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    except ValueError as exc:
        raise ValueError('NEC_NW_TIME') from exc


def _source(row, stream_id):
    return {'stream_id': stream_id, 'record_id': 'nw:ledger-'+str(row['seq']), 'sha256': row['hash']}


def _event(row, *, reserve, context, stream_id, phase, metrics):
    role, call_id = reserve['role'], reserve['id']
    provider = 'claude' if role == 'implementer' else 'codex'
    event = {'apiVersion': API, 'kind': 'NECActionEvent', 'event_id': _id('event', stream_id, row['seq']),
             'action_id': _id('call', stream_id, call_id), 'attempt_id': _id('attempt', stream_id, call_id),
             'attempt_no': 1, 'context': context, 'source': _source(row, stream_id), 'time': _time(row['time']),
             'phase': phase, 'tool_id': 'nw:'+provider+'-cli', 'tool_version': 'nw:sha256-'+reserve['exe_sha256'],
             'action_kind': 'model', 'capture_profile': 'nw_lab_receipt',
             'model': {'provider_id': 'nw:'+provider, 'model_id': None, 'model_version': None}, 'metrics': metrics}
    validate_event(event)
    return event


def capture_verified_rows(*, rows, supervisor_state, ledger_digest, expected_head, stream_id, source_task_id,
                          grant_id, context, after_seq=0, after_sha256='0'*64):
    """Project a closed reservation/receipt window from the actual existing ledger.

    Caller must provide rows from Ledger.read under its sole-writer lease, the
    exact Supervisor._replay(rows) state, original ledger digest and an externally
    retained head/cursor. This function checks local consistency, not origin.
    Context mapping to the task is caller-authorized; no trust inference.
    """
    validate_context(context)
    require(context['visibility'] == 'local' and matches(stream_id, ID) and matches(expected_head, SHA) and
            integer(after_seq) and matches(after_sha256, SHA) and callable(ledger_digest), 'NEC_NW_SCOPE')
    require(type(rows) is list and 0 < len(rows) <= MAX_LEDGER_ROWS and after_seq < len(rows), 'NEC_NW_LEDGER_LIMIT')
    # Full source replay for accounting; bounded normalized event selection.
    lab = LabAccounting(); tasks = {}; previous = '0'*64; size = 0
    for seq, row in enumerate(rows, 1):
        raw = canonical_bytes(row); size += len(raw)
        require(size <= MAX_LEDGER_BYTES, 'NEC_NW_LEDGER_LIMIT')
        require(type(row) is dict and row.keys() == {'seq','prev','time','kind','payload','hash'} and
                type(row['seq']) is int and row['seq'] == seq and row['prev'] == previous and
                matches(row['hash'], SHA) and row['hash'] == ledger_digest({k:v for k,v in row.items() if k != 'hash'}), 'NEC_NW_LEDGER_CHAIN')
        previous = row['hash']; kind, payload = row['kind'], row['payload']
        if kind == 'REGISTER':
            require(payload['id'] not in tasks, 'NEC_NW_TASK_REPLAY')
            tasks[payload['id']] = payload
        elif kind in ('GRANT','RESERVE','SETTLE'):
            raise ValueError('NEC_NW_LEGACY_ACCOUNTING_NOT_SUPPORTED')
        elif kind in KINDS:
            lab.apply(kind, payload, tasks)
    require(previous == expected_head, 'NEC_NW_HEAD_DRIFT')
    require(after_sha256 == (rows[after_seq-1]['hash'] if after_seq else '0'*64), 'NEC_NW_CURSOR_DRIFT')
    state = lab.snapshot()
    require(type(supervisor_state) is dict and supervisor_state.get('lab_accounting') == state and
            source_task_id in supervisor_state.get('tasks', {}), 'NEC_NW_REPLAY_DRIFT')
    grant = state['grants'].get(grant_id)
    require(grant is not None and grant['task_id'] == source_task_id and grant['mode'] == MODE, 'NEC_NW_GRANT_SCOPE')
    calls = {cid: call for cid, call in state['calls'].items() if call['grant_id'] == grant_id}
    for role in ROLES:
        require(grant['attempts'][role] == sum(c['role'] == role for c in calls.values()), 'NEC_NW_COUNT_DRIFT')
    events, refs, supporting = [], [], []
    selected, receipts = set(), set()
    for row in rows:
        kind, payload = row['kind'], row['payload']
        if kind == 'LAB_GRANT' and payload['id'] == grant_id:
            supporting.append(_source(row, stream_id))
        elif kind == 'LAB_ROUND' and payload['grant_id'] == grant_id and row['seq'] > after_seq:
            supporting.append(_source(row, stream_id))
        if row['seq'] <= after_seq or kind not in ('LAB_RESERVE','LAB_RECEIPT') or payload['id'] not in calls:
            continue
        cid = payload['id']; call = calls[cid]; ref = _source(row, stream_id)
        if kind == 'LAB_RESERVE':
            selected.add(cid); phase, metrics = 'reserved', {}
        else:
            require(cid in selected, 'NEC_NW_SPLIT_ATTEMPT_WINDOW')
            receipts.add(cid); phase, metrics = ('receipt_complete' if payload['outcome'] == 'COMPLETE' else 'unknown'), {}
            if phase == 'receipt_complete':
                values = payload['codex_tokens'] or {}
                for name, value in values.items():
                    metrics[name] = {'status':'observed','value':value,'unit':METRICS[name][0],'source':ref}
                if payload['claude_estimated_usd'] is not None:
                    metrics['estimated_cost_microusd'] = {'status':'estimated',
                        'value':int(money(payload['claude_estimated_usd'])*1_000_000),'unit':'microUSD','source':ref}
                # Actual billed cost and exact model/version remain unknown.
        events.append(_event(row, reserve=call, context=context, stream_id=stream_id, phase=phase, metrics=metrics))
        refs.append(ref)
    require(bool(events), 'NEC_NW_EMPTY_WINDOW')
    require(len(events) <= MAX_EVENTS, 'NEC_EVENT_LIMIT')
    reasons = ['nw:actual-billing-unobserved','nw:host-resource-usage-unobserved','nw:model-identity-unobserved',
               'nw:provider-internal-tools-unobserved','nw:request-approval-start-not-separately-observed']
    if selected != receipts:
        reasons.append('nw:reservation-unresolved')
    inventory = {'status':'incomplete','expected':sorted(refs,key=lambda r:(r['stream_id'],r['record_id'])),
                 'reason_codes':sorted(reasons)}
    # No invented terminal event for UNKNOWN_RESERVED; caller retains staging.
    pending = selected - receipts
    accounting = None if pending else summarize(events, context, inventory)
    return parse_canonical(canonical_bytes({'status':'PENDING_RESERVATION_NO_SEAL' if pending else 'CLOSED_WINDOW_CAPTURED',
        'source_task_id':source_task_id,'grant_id':grant_id,'stream_id':stream_id,'after_seq':after_seq,
        'after_sha256':after_sha256,'through_seq':len(rows),'ledger_head_sha256':previous,'source_chain_status':'local_replay_not_independent',
        'events':events,'inventory':inventory,'supporting_source_records':supporting,'accounting':accounting,
        'reserved_attempts':len(selected),'receipt_attempts':len(receipts),'pending_reservations':len(pending),
        'round_commit_pending':state['round_commit_pending'],'unresolved':state['unresolved'],
        'billing_authoritative':False,'dispatch_authorized':False,'release_authorized':False}))


def capture_supervisor(supervisor, **inputs):
    """Actual read-only integration entry; no use in live runtime yet.

    Acquire the existing ledger lease; use the existing replay once on exactly
    those rows. This may create the existing lease file, so call only within an
    authorized diagnostic/runtime path. Never append, recover or dispatch.
    """
    from nw_continuous_supervisor import Supervisor, digest
    require(type(supervisor) is Supervisor, 'NEC_NW_SUPERVISOR_TYPE')
    with supervisor.ledger.lease():
        rows = supervisor.ledger.read()
        return capture_verified_rows(rows=rows, supervisor_state=supervisor._replay(rows),
                                     ledger_digest=digest, **inputs)
