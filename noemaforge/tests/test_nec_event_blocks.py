"""Offline NEC normalized events, accounting and closed-window block qualification."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import nec_canonical as c
import nec_events as e
import nec_blocks as b

CONTEXT = dict(domain_id='nf:security', task_id='nf:rollback', run_id='nf:run1',
               scope_ref='nf:scope', policy_epoch='a'*64, visibility='local')
PIN = dict(chain_id='nf:chain', genesis_sha256='b'*64, context=CONTEXT)
TIME = '2026-12-14T12:00:00.000000Z'
SEAL = '2026-12-14T12:00:01.000000Z'
LATER = '2026-12-14T12:00:02.000000Z'


def headers():
    domain = dict(apiVersion=e.API, kind='NECDomainHeader', domain_id='nf:security',
                  domain_title='Security', owner_namespace='nf', author_ref='nf:author',
                  header_revision=1, objective='Verify integrity', tags=[], aliases=[],
                  language='en', scope_ref='nf:scope', policy_epoch='a'*64, visibility='local')
    task = dict(domain, kind='NECTaskHeader', task_id='nf:rollback', task_title='Rollback protection')
    return domain, task


def source(name):
    return {'stream_id': 'nf:source', 'record_id': 'nf:'+name,
            'sha256': hashlib.sha256(name.encode()).hexdigest()}


def metric(name, value, status='observed', receipt=None):
    return dict(status=status, value=value, unit=e.METRICS[name][0],
                source=None if status == 'unknown' else source(receipt or 'receipt-'+name))


def attempt(name='a', number=1, terminal='succeeded', *, model=False, parent=None, metrics=None, phases=None):
    phases = phases or (['requested', 'denied'] if terminal == 'denied' else
                        ['requested', 'approved', 'started', terminal])
    items = []
    for i, phase in enumerate(phases):
        event_id = f'{name}-{number}-{i}'
        item = dict(apiVersion=e.API, kind='NECActionEvent', event_id='nf:event-'+event_id,
                    action_id='nf:action-'+name, attempt_id=f'nf:attempt-{name}-{number}',
                    attempt_no=number, context=deepcopy(CONTEXT), source=source('source-'+event_id),
                    time=TIME, phase=phase, tool_id='nf:llm' if model else 'nf:read',
                    tool_version='nf:v1', action_kind='model' if model else 'tool',
                    metrics=deepcopy(metrics or {}) if phase == terminal else {})
        if model:
            item['model'] = dict(provider_id='nf:provider', model_id='nf:model', model_version='nf:model-v1')
        if number > 1:
            item['retry_of'] = f'nf:attempt-{name}-{number-1}'
        if parent is not None:
            item['parent_action_id'] = 'nf:action-'+parent
        items.append(item)
    return items


def inventory(events, *, status='reconciled', missing=(), reasons=()):
    refs = {(r['stream_id'], r['record_id']): r for r in missing}
    for item in events:
        for ref in [item['source']] + [m['source'] for m in item['metrics'].values() if m['source'] is not None]:
            refs[(ref['stream_id'], ref['record_id'])] = ref
    return {'status': status, 'expected': [refs[k] for k in sorted(refs)], 'reason_codes': sorted(reasons)}


def evidence(events=None, **changes):
    domain, task = headers()
    events = attempt() if events is None else events
    return dict(dict(author_ref='nf:author', sealed_at=SEAL, domain_header=domain, task_header=task,
                     events=events, inventory=inventory(events), context_delta=[], artifact_refs=[],
                     integrity_links=[]), **changes)


def link(first=1, last=3):
    return dict(witness_id='nf:witness', scope_ref='nf:scope', first_generation=first,
                last_generation=last, committed_root_sha256='c'*64, head_sha256='d'*64)


class EventTests(unittest.TestCase):
    def summary(self, events, inv=None):
        return e.summarize(events, CONTEXT, inventory(events) if inv is None else inv)

    def bad(self, code, events, inv=None):
        with self.assertRaisesRegex(ValueError, '^'+code+'$'):
            self.summary(events, inv)

    def test_logical_actions_and_retries(self):
        events = attempt(terminal='failed') + attempt(number=2) + attempt('b', terminal='denied')
        out = self.summary(events)
        self.assertEqual((out['logical_actions'], out['attempts'], out['retries'], out['captured_events']), (2, 3, 1, 10))
        self.assertEqual(out['phase_counts']['started'], 2)
        self.assertEqual(out['tool_inventory'][0]['outcomes'], dict(cancelled=0, denied=1, failed=1, succeeded=1, unknown=0, receipt_complete=0))

    def test_unknown_not_started_not_zero(self):
        events = attempt(terminal='unknown', model=True, phases=['requested', 'approved', 'unknown'])
        out = self.summary(events)
        self.assertEqual(out['unknown_start_attempts'], 1)
        self.assertEqual(out['phase_counts']['started'], 0)
        usage = out['metrics']['input_tokens']
        self.assertEqual(usage['eligible_attempts'], 1)
        self.assertEqual(usage['unknown_attempts'], 1)
        self.assertIsNone(usage['observed']['value'])
        self.assertIsNone(usage['estimated']['value'])

    def test_separate_observed_estimated_and_billed(self):
        first = attempt(model=True, metrics={'input_tokens': metric('input_tokens', 100, receipt='first'),
                        'cached_input_tokens': metric('cached_input_tokens', 20, receipt='first'),
                        'estimated_cost_microusd': metric('estimated_cost_microusd', 120, 'estimated', 'first'),
                        'peak_ram_bytes': metric('peak_ram_bytes', 50, receipt='first')})
        second = attempt('b', model=True, metrics={'input_tokens': metric('input_tokens', 120, 'estimated', 'second'),
                         'billed_cost_microusd': metric('billed_cost_microusd', 0, receipt='second'),
                         'peak_ram_bytes': metric('peak_ram_bytes', 100, receipt='second')})
        out = self.summary(first+second)
        self.assertEqual(out['metrics']['input_tokens']['observed'], {'value': 100, 'count': 1})
        self.assertEqual(out['metrics']['input_tokens']['estimated'], {'value': 120, 'count': 1})
        self.assertEqual(out['metrics']['billed_cost_microusd']['observed'], {'value': 0, 'count': 1})
        self.assertEqual(out['metrics']['billed_cost_microusd']['unknown_attempts'], 1)
        self.assertEqual(out['metrics']['peak_ram_bytes']['observed']['value'], 100)
        self.assertEqual(out['coverage']['captured_records'], 10)

    def test_zero_eligible_is_not_zero_measured(self):
        out = self.summary(attempt(terminal='denied'))
        self.assertEqual(out['metrics']['wall_ms']['eligible_attempts'], 0)
        self.assertIsNone(out['metrics']['wall_ms']['observed']['value'])

    def test_incomplete_inventory_preserved(self):
        events = attempt()
        inv = inventory(events, status='incomplete', missing=[source('missing')], reasons=['nf:capture-gap'])
        out = self.summary(events, inv)
        self.assertEqual(out['coverage']['missing_records'], 1)
        self.assertEqual(out['coverage']['reason_codes'], ['nf:capture-gap'])
        self.assertEqual(out['metrics']['wall_ms']['inventory_status'], 'incomplete')
        self.bad('NEC_INVENTORY_GAP', events, dict(inv, status='reconciled', reason_codes=[]))
        self.bad('NEC_INVENTORY_REASON', events, dict(inv, reason_codes=[]))

    def test_inventory_mismatch_and_order(self):
        events = attempt()
        inv = inventory(events)
        inv['expected'][0] = dict(inv['expected'][0], sha256='0'*64)
        self.bad('NEC_INVENTORY_UNEXPECTED', events, inv)
        inv = inventory(events)
        inv['expected'].reverse()
        self.bad('NEC_INVENTORY_ORDER', events, inv)
        self.bad('NEC_INVENTORY_UNEXPECTED', events, dict(inventory(events), expected=[]))

    def test_open_attempt_and_bad_transition(self):
        events = attempt()
        self.bad('NEC_OPEN_ATTEMPT', events[:-1])
        self.bad('NEC_PHASE_ORDER', [events[0], events[2], events[3]])
        self.bad('NEC_PHASE_ORDER', [events[1], events[2], events[3]])
        replay = deepcopy(events[-1]); replay['event_id'] = 'nf:new'; replay['source'] = source('new')
        self.bad('NEC_PHASE_ORDER', events+[replay])

    def test_event_id_source_and_scope_replay(self):
        events = attempt()
        events[1]['event_id'] = events[0]['event_id']
        self.bad('NEC_EVENT_REPLAY', events)
        events = attempt()
        events[1]['source'] = events[0]['source']
        self.bad('NEC_SOURCE_REPLAY', events)
        events = attempt()
        events[1]['context']['scope_ref'] = 'nf:wrong'
        self.bad('NEC_EVENT_SCOPE', events)

    def test_retry_order_and_attempt_drift(self):
        self.bad('NEC_RETRY_ORDER', attempt(number=2))
        events = attempt()+attempt(number=2)
        events[4]['retry_of'] = 'nf:wrong'
        self.bad('NEC_RETRY_ORDER', events)
        events = attempt()
        events[2]['tool_version'] = 'nf:v2'
        self.bad('NEC_ATTEMPT_DRIFT', events)

    def test_causal_parent(self):
        self.bad('NEC_ACTION_PARENT', attempt('b', parent='a'))
        out = self.summary(attempt()+attempt('b', parent='a'))
        self.assertEqual(out['logical_actions'], 2)
        self.bad('NEC_ACTION_PARENT', attempt('a', parent='a'))

    def test_timestamps_are_valid_and_monotonic_per_attempt(self):
        events = attempt()
        events[1]['time'] = '2026-02-30T12:00:00.000000Z'
        self.bad('NEC_EVENT_TIME', events)
        events = attempt()
        events[1]['time'] = LATER
        self.bad('NEC_EVENT_TIME_ORDER', events)

    def test_metric_rules(self):
        cases = [('NEC_METRIC_UNKNOWN', 'wall_ms', metric('wall_ms', 0, 'unknown')),
                 ('NEC_METRIC_VALUE', 'wall_ms', metric('wall_ms', True)),
                 ('NEC_METRIC_UNIT', 'wall_ms', dict(metric('wall_ms', 2), unit='s')),
                 ('NEC_METRIC_COST_CLASS', 'estimated_cost_microusd', metric('estimated_cost_microusd', 3)),
                 ('NEC_METRIC_COST_CLASS', 'billed_cost_microusd', metric('billed_cost_microusd', 3, 'estimated'))]
        for code, name, value in cases:
            with self.subTest(code=code):
                self.bad(code, attempt(model=True, metrics={name: value}))
        self.bad('NEC_METRIC_APPLICABILITY', attempt(metrics={'input_tokens': metric('input_tokens', 3)}))
        self.bad('NEC_METRIC_CACHED_RANGE', attempt(model=True, metrics={'input_tokens': metric('input_tokens', 2),
                                                                       'cached_input_tokens': metric('cached_input_tokens', 3)}))
        self.bad('NEC_METRIC_UNSTARTED', attempt(terminal='cancelled', phases=['requested','cancelled'],
                                                 metrics={'wall_ms': metric('wall_ms', 1)}))

    def test_metric_source_cannot_be_double_counted(self):
        first = attempt(metrics={'wall_ms': metric('wall_ms', 1, receipt='same')})
        second = attempt('b', metrics={'cpu_ms': metric('cpu_ms', 2, receipt='same')})
        self.bad('NEC_SOURCE_BINDING', first+second)
        events = attempt(metrics={'wall_ms': metric('wall_ms', 1, receipt='same'),
                                  'cpu_ms': metric('cpu_ms', 2, receipt='same')})
        events[-1]['metrics']['cpu_ms']['source']['sha256'] = '0'*64
        self.bad('NEC_SOURCE_BINDING', events)

    def test_overflow_and_bounds(self):
        a = attempt(metrics={'wall_ms': metric('wall_ms', c.MAX_INTEGER, receipt='a')})
        bb = attempt('b', metrics={'wall_ms': metric('wall_ms', 1, receipt='b')})
        self.bad('NEC_METRIC_OVERFLOW', a+bb)
        with patch.object(e, 'MAX_INPUT_BYTES', 1):
            self.bad('NEC_EVENT_LIMIT', attempt())
        with patch.object(e, 'MAX_EVENTS', 1):
            self.bad('NEC_EVENT_LIMIT', attempt())


class BlockTests(unittest.TestCase):
    def setUp(self):
        self.chain = b.EvidenceChain(PIN)

    def add(self, data=None):
        data = evidence() if data is None else data
        block = self.chain.preview(**data)
        self.chain.append(block, **data)
        return block

    def test_build_replay_and_detached_state(self):
        data = evidence()
        first = self.add(data)
        self.assertEqual(first['previous_sha256'], PIN['genesis_sha256'])
        self.assertEqual(first['payload']['headers']['task_title'], 'Rollback protection')
        second_data = evidence(attempt('b'), sealed_at=LATER)
        second = self.add(second_data)
        self.assertEqual(second['previous_sha256'], first['block_sha256'])
        replay = b.EvidenceChain(PIN)
        replay.append(first, **data); replay.append(second, **second_data)
        replay.verify_checkpoint(sequence=2, head_sha256=second['block_sha256'])
        returned = replay.blocks()[0]; returned['payload']['headers']['task_title'] = 'tampered'
        self.assertEqual(replay.blocks()[0], first)

    def test_fixed_vector(self):
        block = self.chain.preview(**evidence())
        self.assertEqual(block['block_sha256'], FIXED_BLOCK_HASH)
        self.assertEqual(block['evidence_root_sha256'], FIXED_PAYLOAD_HASH)

    def test_recomputed_self_hash_does_not_hide_bad_counts(self):
        data = evidence(); block = self.chain.preview(**data)
        block['payload']['accounting']['logical_actions'] = 999
        block['evidence_root_sha256'] = c.digest('block', {'kind':'NECBlockPayload','payload':block['payload']})
        block.pop('block_sha256'); block['block_sha256'] = c.digest('block', block)
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_MISMATCH'):
            self.chain.append(block, **data)
        self.assertEqual(self.chain.sequence, 0)

    def test_wrong_head_and_missing_original_events(self):
        data = evidence(); block = self.chain.preview(**data)
        block['previous_sha256'] = '0'*64
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_MISMATCH'):
            self.chain.append(block, **data)
        block = self.chain.preview(**data)
        with self.assertRaises(ValueError):
            self.chain.append(block, **evidence([]))
        self.assertEqual(self.chain.sequence, 0)

    def test_cross_block_reuse_of_action_and_source(self):
        self.add()
        data = evidence(sealed_at=LATER)
        with self.assertRaisesRegex(ValueError, 'NEC_CHAIN_IDENTITY_REPLAY'):
            self.add(data)
        events = attempt('b'); events[0]['source'] = attempt()[0]['source']
        with self.assertRaisesRegex(ValueError, 'NEC_CHAIN_IDENTITY_REPLAY'):
            self.add(evidence(events, sealed_at=LATER))
        self.assertEqual(self.chain.sequence, 1)

    def test_cross_block_metric_source_replay(self):
        self.add(evidence(attempt(metrics={'wall_ms': metric('wall_ms', 1, receipt='shared')})))
        data = evidence(attempt('b', metrics={'cpu_ms': metric('cpu_ms', 2, receipt='shared')}), sealed_at=LATER)
        with self.assertRaisesRegex(ValueError, 'NEC_CHAIN_IDENTITY_REPLAY'):
            self.add(data)

    def test_integrity_reference_not_admission(self):
        first = self.add(evidence(integrity_links=[link()]))
        self.assertEqual(first['payload']['integrity']['status'], 'references_only')
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_INTEGRITY_OVERLAP'):
            self.add(evidence(attempt('b'), sealed_at=LATER, integrity_links=[link(3, 4)]))
        self.add(evidence(attempt('b'), sealed_at=LATER, integrity_links=[link(4, 5)]))
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_INTEGRITY'):
            self.chain.preview(**evidence(attempt('c'), integrity_links=[dict(link(6,7), scope_ref='nf:other')]))

    def test_header_scope_and_identity(self):
        domain, task = headers()
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_HEADER_SCOPE'):
            self.chain.preview(**evidence(task_header=dict(task, visibility='shared')))
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_HEADER_ID'):
            self.chain.preview(**evidence(task_header=dict(task, task_id='nf:other')))
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_HEADER_DOMAIN'):
            self.chain.preview(**evidence(task_header=dict(task, domain_title='Other')))

    def test_context_delta_provenance(self):
        events = attempt()
        item = dict(item_id='nf:fact', kind='fact', state='observed', text='Read completed',
                    evidence=[{'kind':'event','sha256':c.digest('event', events[-1])}])
        block = self.add(evidence(events, context_delta=[item]))
        self.assertEqual(block['payload']['context_delta']['items'][0], item)
        missing = dict(item, item_id='nf:other', evidence=[dict(kind='event', sha256='0'*64)])
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_CONTEXT_REF'):
            self.chain.preview(**evidence(attempt('b'), context_delta=[missing]))
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_CONTEXT_UNSUPPORTED'):
            self.chain.preview(**evidence(attempt('b'), context_delta=[dict(missing, evidence=[])]))
        correction = dict(item_id='nf:correction', kind='correction', state='superseded', text='Corrected claim',
                          evidence=[dict(kind='prior-block', sha256=block['block_sha256'])])
        self.add(evidence(attempt('b'), context_delta=[correction], sealed_at=LATER))

    def test_tampered_external_inventory_and_event_hash(self):
        data = evidence(); block = self.chain.preview(**data)
        bad = deepcopy(data); bad['events'][0]['time'] = '2026-12-14T11:59:59.000000Z'
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_MISMATCH'):
            self.chain.append(block, **bad)
        bad = deepcopy(data); bad['inventory']['status']='incomplete'; bad['inventory']['reason_codes']=['nf:missing']
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_MISMATCH'):
            self.chain.append(block, **bad)

    def test_independent_checkpoint_rejects_old_prefix(self):
        first = self.add(); second = self.add(evidence(attempt('b'), sealed_at=LATER))
        old = b.EvidenceChain(PIN); old.append(first, **evidence())
        with self.assertRaisesRegex(ValueError, 'NEC_CHAIN_CHECKPOINT'):
            old.verify_checkpoint(sequence=2, head_sha256=second['block_sha256'])
        old.verify_checkpoint(sequence=1, head_sha256=first['block_sha256'])

    def test_capacity_and_time(self):
        with patch.object(b, 'MAX_BLOCKS', 0):
            with self.assertRaisesRegex(ValueError, 'NEC_CHAIN_CAPACITY'):
                self.add()
        self.assertEqual(self.chain.sequence, 0)
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_TIME'):
            self.chain.preview(**evidence(sealed_at='2026-12-14T11:00:00.000000Z'))
        self.add(evidence(sealed_at=LATER))
        with self.assertRaisesRegex(ValueError, 'NEC_BLOCK_TIME_ORDER'):
            self.add(evidence(attempt('b')))


class ContractTests(unittest.TestCase):
    def test_schemas_accept_exact_runtime_objects(self):
        events = attempt(model=True, metrics={'input_tokens': metric('input_tokens', 4),
                                               'billed_cost_microusd': metric('billed_cost_microusd', None, 'unknown')})
        block = b.EvidenceChain(PIN).preview(**evidence(events))
        for name, objects in [('nec_action_event', events), ('nec_evidence_block', [block])]:
            schema = json.loads((ROOT/'contracts'/f'{name}.schema.json').read_text())
            Draft202012Validator.check_schema(schema)
            validator = Draft202012Validator(schema)
            for obj in objects:
                validator.validate(obj)
                self.assertFalse(validator.is_valid(dict(obj, hidden='not allowed')))

    def test_event_schema_rejects_bad_metric_and_missing_model(self):
        schema = json.loads((ROOT/'contracts'/'nec_action_event.schema.json').read_text())
        validator = Draft202012Validator(schema)
        event = attempt(model=True)[-1]
        event.pop('model'); self.assertFalse(validator.is_valid(event))
        event = attempt(model=True, metrics={'input_tokens': metric('input_tokens', 0, 'unknown')})[-1]
        self.assertFalse(validator.is_valid(event))
        event = attempt(metrics={'input_tokens': metric('input_tokens', 1)})[-1]
        self.assertFalse(validator.is_valid(event))


FIXED_BLOCK_HASH = '4c7ab95f01511554fc3680ee6d58f357a4b7de423a6670babc2c1a2bd04892ae'
FIXED_PAYLOAD_HASH = '10642fc5d321b6e44d56ba05f032c38e0fd453c48429f2fdeb5b5a1c6df95abb'

if __name__ == '__main__':
    unittest.main()
