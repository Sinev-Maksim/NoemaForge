"""NEC candidate evidence normalization/accounting, not a capture or admission authority.

Only already classified, authorized source evidence may enter this pure module.
A reconciled manifest establishes agreement with supplied inventory, not actual
source completeness. No I/O, model calls, signing or security mutation.
"""
from collections import Counter
from datetime import datetime
import re

from nec_canonical import MAX_INTEGER, canonical_bytes, digest, parse_canonical, require

API = 'noemaforge.nec/v1'
ID = re.compile(r'[a-z0-9][a-z0-9._-]{0,62}:[a-z0-9][a-z0-9._-]{0,95}')
SHA = re.compile(r'[0-9a-f]{64}')
TIMESTAMP = re.compile(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}Z', re.ASCII)
PHASES = ('requested', 'approved', 'denied', 'started', 'succeeded', 'failed', 'cancelled', 'unknown',
          'reserved', 'receipt_complete')
TERMINAL = frozenset(('denied', 'succeeded', 'failed', 'cancelled', 'unknown', 'receipt_complete'))
NEXT = {'requested': {'approved', 'denied', 'cancelled', 'unknown'},
        'approved': {'started', 'cancelled', 'unknown'},
        'started': {'succeeded', 'failed', 'cancelled', 'unknown'},
        'reserved': {'receipt_complete', 'unknown'}}
# Units are fixed by v1; cost is integer micro-USD, not floating currency.
METRICS = {'wall_ms': ('ms', 'sum'), 'cpu_ms': ('ms', 'sum'), 'gpu_ms': ('ms', 'sum'),
           'peak_ram_bytes': ('bytes', 'max'), 'peak_vram_bytes': ('bytes', 'max'),
           'input_tokens': ('tokens', 'sum'), 'cached_input_tokens': ('tokens', 'sum'),
           'output_tokens': ('tokens', 'sum'), 'read_bytes': ('bytes', 'sum'),
           'write_bytes': ('bytes', 'sum'), 'network_rx_bytes': ('bytes', 'sum'),
           'network_tx_bytes': ('bytes', 'sum'), 'estimated_cost_microusd': ('microUSD', 'sum'),
           'billed_cost_microusd': ('microUSD', 'sum')}
MODEL_METRICS = frozenset(('input_tokens', 'cached_input_tokens', 'output_tokens',
                           'estimated_cost_microusd', 'billed_cost_microusd'))
MAX_EVENTS = 512
MAX_INPUT_BYTES = 8 * 1024 * 1024


def matches(value, pattern):
    return type(value) is str and pattern.fullmatch(value) is not None


def fields(obj, required, optional=(), code='NEC_FIELDS'):
    require(type(obj) is dict and set(required) <= obj.keys() <= set(required) | set(optional), code)


def integer(value):
    return type(value) is int and 0 <= value <= MAX_INTEGER


def timestamp(value):
    require(matches(value, TIMESTAMP), 'NEC_EVENT_TIME')
    try:
        datetime.strptime(value, '%Y-%m-%dT%H:%M:%S.%fZ')
    except ValueError as exc:
        raise ValueError('NEC_EVENT_TIME') from exc


def validate_source(ref):
    fields(ref, ('stream_id', 'record_id', 'sha256'), code='NEC_SOURCE')
    require(matches(ref['stream_id'], ID) and matches(ref['record_id'], ID) and
            matches(ref['sha256'], SHA), 'NEC_SOURCE')
    return ref['stream_id'], ref['record_id']


def validate_context(ctx):
    fields(ctx, ('domain_id', 'task_id', 'run_id', 'scope_ref', 'policy_epoch', 'visibility'), code='NEC_EVENT_SCOPE')
    require(all(matches(ctx[k], ID) for k in ('domain_id', 'task_id', 'run_id', 'scope_ref')) and
            matches(ctx['policy_epoch'], SHA) and ctx['visibility'] in ('local', 'shared'), 'NEC_EVENT_SCOPE')


def validate_metric(name, metric):
    require(name in METRICS, 'NEC_METRIC_NAME')
    fields(metric, ('status', 'value', 'unit', 'source'), code='NEC_METRIC_FIELDS')
    require(metric['unit'] == METRICS[name][0], 'NEC_METRIC_UNIT')
    status = metric['status']
    if status == 'unknown':
        require(metric['value'] is None and metric['source'] is None, 'NEC_METRIC_UNKNOWN')
    else:
        require(status in ('observed', 'estimated') and integer(metric['value']), 'NEC_METRIC_VALUE')
        validate_source(metric['source'])
        if name == 'estimated_cost_microusd':
            require(status == 'estimated', 'NEC_METRIC_COST_CLASS')
        if name == 'billed_cost_microusd':
            require(status == 'observed', 'NEC_METRIC_COST_CLASS')


def validate_event(event):
    canonical_bytes(event)
    fields(event, ('apiVersion', 'kind', 'event_id', 'action_id', 'attempt_id', 'attempt_no',
                   'context', 'source', 'time', 'phase', 'tool_id', 'tool_version',
                   'action_kind', 'metrics'), ('retry_of', 'model', 'parent_action_id', 'capture_profile'), 'NEC_EVENT_FIELDS')
    require(event['apiVersion'] == API and event['kind'] == 'NECActionEvent', 'NEC_EVENT_KIND')
    require(all(matches(event[k], ID) for k in ('event_id', 'action_id', 'attempt_id', 'tool_id', 'tool_version')), 'NEC_EVENT_ID')
    require(integer(event['attempt_no']) and event['attempt_no'] > 0, 'NEC_ATTEMPT_NUMBER')
    require((event['attempt_no'] == 1 and 'retry_of' not in event) or
            (event['attempt_no'] > 1 and matches(event.get('retry_of'), ID)), 'NEC_RETRY_REF')
    if 'parent_action_id' in event:
        require(matches(event['parent_action_id'], ID) and event['parent_action_id'] != event['action_id'], 'NEC_ACTION_PARENT')
    validate_context(event['context'])
    validate_source(event['source'])
    timestamp(event['time'])
    require(event['phase'] in PHASES and event['action_kind'] in ('tool', 'model', 'control'), 'NEC_EVENT_PHASE')
    profile = event.get('capture_profile', 'explicit_lifecycle')
    require(profile in ('explicit_lifecycle', 'nw_lab_receipt'), 'NEC_CAPTURE_PROFILE')
    if profile == 'nw_lab_receipt':
        require(event['action_kind'] == 'model' and event['attempt_no'] == 1 and
                event['phase'] in ('reserved', 'receipt_complete', 'unknown'), 'NEC_CAPTURE_PROFILE')
    else:
        require(event['phase'] not in ('reserved', 'receipt_complete'), 'NEC_CAPTURE_PROFILE')
    if event['action_kind'] == 'model':
        model = event.get('model')
        fields(model, ('provider_id', 'model_id', 'model_version'), code='NEC_MODEL_ID')
        require(matches(model['provider_id'], ID) and all(model[k] is None or matches(model[k], ID)
                for k in ('model_id', 'model_version')) and
                (model['model_id'] is not None or model['model_version'] is None), 'NEC_MODEL_ID')
    else:
        require('model' not in event, 'NEC_MODEL_ID')
    metrics = event['metrics']
    require(type(metrics) is dict and (not metrics or event['phase'] in TERMINAL - {'denied'}), 'NEC_METRIC_PHASE')
    for name, metric in metrics.items():
        require(event['action_kind'] == 'model' or name not in MODEL_METRICS, 'NEC_METRIC_APPLICABILITY')
        validate_metric(name, metric)
    inp, cached = metrics.get('input_tokens'), metrics.get('cached_input_tokens')
    if inp and cached and inp['status'] == cached['status'] != 'unknown':
        require(cached['value'] <= inp['value'], 'NEC_METRIC_CACHED_RANGE')
    return digest('event', event)


def reconcile_inventory(events, inventory):
    """Reconcile exact source-record identity/digest, not truth/completeness."""
    fields(inventory, ('status', 'expected', 'reason_codes'), code='NEC_INVENTORY')
    status = inventory['status']
    require(status in ('reconciled', 'incomplete'), 'NEC_INVENTORY_STATUS')
    expected = inventory['expected']
    reasons = inventory['reason_codes']
    require(type(expected) is list and len(expected) <= MAX_EVENTS and type(reasons) is list and
            len(reasons) <= 32 and all(matches(x, ID) for x in reasons), 'NEC_INVENTORY')
    require(reasons == sorted(set(reasons)), 'NEC_INVENTORY_ORDER')
    by_key = {}
    for ref in expected:
        key = validate_source(ref)
        require(key not in by_key, 'NEC_SOURCE_REPLAY')
        by_key[key] = ref['sha256']
    require(list(by_key) == sorted(by_key), 'NEC_INVENTORY_ORDER')
    actual = {}
    for event in events:
        refs = [event['source']] + [m['source'] for m in event['metrics'].values() if m['source'] is not None]
        for ref in refs:
            key = validate_source(ref)
            require(key in by_key and by_key[key] == ref['sha256'], 'NEC_INVENTORY_UNEXPECTED')
            actual[key] = ref['sha256']
    if status == 'reconciled':
        require(actual == by_key and not reasons, 'NEC_INVENTORY_GAP')
    else:
        require(bool(reasons), 'NEC_INVENTORY_REASON')
    return {'status': status, 'expected_records': len(by_key), 'captured_records': len(actual),
            'missing_records': len(by_key) - len(actual), 'reason_codes': list(reasons),
            'inventory_sha256': digest('block', {'kind': 'NECSourceInventory', 'inventory': inventory})}


def freeze_events(events):
    require(type(events) is list and len(events) <= MAX_EVENTS, 'NEC_EVENT_LIMIT')
    frozen, size = [], 0
    for event in events:
        raw = canonical_bytes(event)
        size += len(raw)
        require(size <= MAX_INPUT_BYTES, 'NEC_EVENT_LIMIT')
        frozen.append(parse_canonical(raw))
    return frozen


def summarize(events, context, inventory):
    """Closed-window v1: each included attempt starts and terminates in this window.

    Return exact captured counts, per-tool attempts, separate metric estimates and
    observations. An incomplete manifest or unknown execution prevents claiming
    complete usage. No inference of zero from missing data or absent receipts.
    """
    validate_context(context)
    require(type(events) is list and len(events) <= MAX_EVENTS, 'NEC_EVENT_LIMIT')
    events = freeze_events(events)
    canonical_bytes(inventory)
    event_ids, attempts, actions = set(), {}, {}
    counts = Counter()
    metric_sources, event_sources, source_owners = set(), set(), {}

    def bind_source(ref, attempt_id):
        key = validate_source(ref)
        owner = (ref['sha256'], attempt_id)
        require(key not in source_owners or source_owners[key] == owner, 'NEC_SOURCE_BINDING')
        source_owners[key] = owner
        return key

    for event in events:
        validate_event(event)
        require(event['context'] == context, 'NEC_EVENT_SCOPE')
        eid, aid, tid, phase = (event[k] for k in ('event_id', 'action_id', 'attempt_id', 'phase'))
        require(eid not in event_ids, 'NEC_EVENT_REPLAY')
        event_ids.add(eid)
        source_key = bind_source(event['source'], tid)
        require(source_key not in event_sources, 'NEC_SOURCE_REPLAY')
        event_sources.add(source_key)
        desc = (event['tool_id'], event['tool_version'], event['action_kind'])
        parent = event.get('parent_action_id')
        profile = event.get('capture_profile', 'explicit_lifecycle')
        identity = (aid, event['attempt_no'], event.get('retry_of'), desc, event.get('model'), parent, profile)
        prior = attempts.get(tid)
        if prior is None:
            require(phase == ('reserved' if profile == 'nw_lab_receipt' else 'requested'), 'NEC_PHASE_ORDER')
            prev = actions.get(aid)
            if prev is None:
                require(event['attempt_no'] == 1, 'NEC_RETRY_ORDER')
                require(parent is None or parent in actions, 'NEC_ACTION_PARENT')
                actions[aid] = (tid, 1, desc, parent)
            else:
                last_id, last_no, last_desc, last_parent = prev
                require(event['attempt_no'] == last_no + 1 and event.get('retry_of') == last_id and
                        desc == last_desc and parent == last_parent and
                        attempts[last_id]['phase'] in TERMINAL, 'NEC_RETRY_ORDER')
                actions[aid] = (tid, last_no + 1, desc, parent)
            prior = {'identity': identity, 'phase': phase, 'started': False, 'time': event['time'], 'metrics': {}}
            attempts[tid] = prior
        else:
            require(prior['identity'] == identity, 'NEC_ATTEMPT_DRIFT')
            require(phase in NEXT.get(prior['phase'], ()), 'NEC_PHASE_ORDER')
            require(event['time'] >= prior['time'], 'NEC_EVENT_TIME_ORDER')
            prior['phase'] = phase
            prior['started'] |= phase == 'started'
            prior['time'] = event['time']
        if event['metrics']:
            require(prior['started'] or phase in ('unknown', 'receipt_complete'), 'NEC_METRIC_UNSTARTED')
            for name, metric in event['metrics'].items():
                if metric['source'] is not None:
                    key = (name, *bind_source(metric['source'], tid))
                    require(key not in metric_sources, 'NEC_METRIC_SOURCE_REPLAY')
                    metric_sources.add(key)
            prior['metrics'] = event['metrics']
        counts[phase] += 1
    require(all(a['phase'] in TERMINAL for a in attempts.values()), 'NEC_OPEN_ATTEMPT')
    coverage = reconcile_inventory(events, inventory)
    tools = {}
    possible = []
    for attempt in attempts.values():
        _, _, _, desc, model, _, _ = attempt['identity']
        key = desc + (() if model is None else tuple(model[k] for k in ('provider_id', 'model_id', 'model_version')))
        tool = tools.setdefault(key, Counter())
        tool['attempts'] += 1
        tool[attempt['phase']] += 1
        tool['started'] += int(attempt['started'])
        tool['confirmed_execution'] += int(attempt['started'] or attempt['phase'] == 'receipt_complete')
        if attempt['started'] or attempt['phase'] in ('unknown', 'receipt_complete'):
            possible.append(attempt)
        if not attempt['started'] and attempt['phase'] == 'unknown':
            tool['unknown_start'] += 1
    metrics = {}
    for name, (unit, aggregation) in METRICS.items():
        applicable = [a for a in possible if name not in MODEL_METRICS or a['identity'][3][2] == 'model']
        by_status = {'observed': [], 'estimated': []}
        for attempt in applicable:
            metric = attempt['metrics'].get(name)
            if metric and metric['status'] != 'unknown':
                by_status[metric['status']].append(metric['value'])
        agg = {}
        for status, values in by_status.items():
            value = (sum(values) if aggregation == 'sum' else max(values)) if values else None
            require(value is None or integer(value), 'NEC_METRIC_OVERFLOW')
            agg[status] = {'value': value, 'count': len(values)}
        unknown = len(applicable) - sum(v['count'] for v in agg.values())
        metrics[name] = {'unit': unit, 'aggregation': aggregation, 'eligible_attempts': len(applicable),
                         'unknown_attempts': unknown, **agg,
                         'inventory_status': coverage['status']}
    return {'coverage': coverage, 'captured_events': len(events), 'logical_actions': len(actions),
            'attempts': len(attempts), 'retries': len(attempts) - len(actions),
            'phase_counts': {p: counts[p] for p in PHASES},
            'unknown_start_attempts': sum(not a['started'] and a['phase'] == 'unknown' for a in attempts.values()),
            'confirmed_execution_attempts': sum(a['started'] or a['phase'] == 'receipt_complete' for a in attempts.values()),
            'tool_inventory': [{'tool_id': key[0], 'tool_version': key[1], 'action_kind': key[2],
                                'model': dict(zip(('provider_id', 'model_id', 'model_version'), key[3:])) if len(key) > 3 else None,
                                'attempts': v['attempts'], 'started': v['started'], 'confirmed_execution': v['confirmed_execution'], 'unknown_start': v['unknown_start'],
                                'outcomes': {p: v[p] for p in sorted(TERMINAL)}} for key, v in sorted(tools.items(), key=lambda pair: tuple('' if x is None else x for x in pair[0]))],
            'metrics': metrics}
