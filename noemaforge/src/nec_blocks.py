"""NEC closed-window block construction and replay, pure diagnostic candidate.

Input evidence and header revisions must be independently authorized and retained.
A matching hash is not an authenticated source, a durable Witness commit or an
execution grant. This module has no storage, network, OS or provider side effects.
"""
from nec_canonical import canonical_bytes, digest, parse_canonical, require
from nec_discovery import DOMAIN, TASK, validate_header
from nec_events import (API, ID, SHA, fields, freeze_events, integer, matches, summarize,
                        timestamp, validate_context, validate_source)

MAX_BLOCKS = 512
MAX_BLOCK_HISTORY_BYTES = 32 * 1024 * 1024
MAX_CHAIN_IDENTITIES = 65536


def _frozen(value):
    return parse_canonical(canonical_bytes(value))


def header_binding(context, domain, task):
    require(validate_header(domain) == (DOMAIN, context['domain_id']) and
            validate_header(task) == (TASK, context['task_id']), 'NEC_BLOCK_HEADER_ID')
    require(task['domain_id'] == domain['domain_id'] and task['domain_title'] == domain['domain_title'],
            'NEC_BLOCK_HEADER_DOMAIN')
    # Conservative single-scope pilot. Cross-namespace sharing needs trust policy.
    require(all(header[k] == context[k] for header in (domain, task)
                for k in ('scope_ref', 'policy_epoch', 'visibility')), 'NEC_BLOCK_HEADER_SCOPE')
    return {'domain_title': domain['domain_title'], 'task_title': task['task_title'],
            'domain_revision': domain['header_revision'], 'task_revision': task['header_revision'],
            'domain_header_sha256': digest('discovery-header', domain),
            'task_header_sha256': digest('discovery-header', task)}


def _integrity(context, links):
    require(type(links) is list and len(links) <= 128, 'NEC_BLOCK_INTEGRITY')
    last = {}
    for link in links:
        fields(link, ('witness_id', 'scope_ref', 'first_generation', 'last_generation',
                      'committed_root_sha256', 'head_sha256'), code='NEC_BLOCK_INTEGRITY')
        require(matches(link['witness_id'], ID) and link['scope_ref'] == context['scope_ref'] and
                integer(link['first_generation']) and integer(link['last_generation']) and
                1 <= link['first_generation'] <= link['last_generation'] and
                matches(link['committed_root_sha256'], SHA) and matches(link['head_sha256'], SHA), 'NEC_BLOCK_INTEGRITY')
        witness = link['witness_id']
        require(link['first_generation'] > last.get(witness, 0), 'NEC_BLOCK_INTEGRITY_OVERLAP')
        last[witness] = link['last_generation']
    # This layer cannot verify external Witness evidence; do not claim it did.
    return {'status': 'references_only' if links else 'diagnostic_unlinked', 'links': links}


def _delta(items, event_hashes, headers, artifact_refs, prior_hashes):
    require(type(items) is list and len(items) <= 128 and type(artifact_refs) is list and
            len(artifact_refs) <= 256, 'NEC_BLOCK_CONTEXT')
    artifacts = set()
    for ref in artifact_refs:
        require(matches(ref, SHA) and ref not in artifacts, 'NEC_BLOCK_ARTIFACT_REF')
        artifacts.add(ref)
    allowed = {'event': event_hashes,
               'header': {headers['domain_header_sha256'], headers['task_header_sha256']},
               'artifact': artifacts, 'prior-block': prior_hashes}
    seen = set()
    for item in items:
        fields(item, ('item_id', 'kind', 'state', 'text', 'evidence'), code='NEC_BLOCK_CONTEXT')
        require(matches(item['item_id'], ID) and item['item_id'] not in seen and
                item['kind'] in ('fact', 'hypothesis', 'decision', 'outcome', 'correction') and
                item['state'] in ('observed', 'claimed', 'inferred', 'contradicted', 'superseded', 'unknown') and
                type(item['text']) is str and 0 < len(item['text']) <= 2048 and bool(item['text'].strip()), 'NEC_BLOCK_CONTEXT')
        seen.add(item['item_id'])
        refs = item['evidence']
        require(type(refs) is list and len(refs) <= 32, 'NEC_BLOCK_CONTEXT_REF')
        unique = set()
        for ref in refs:
            fields(ref, ('kind', 'sha256'), code='NEC_BLOCK_CONTEXT_REF')
            require(type(ref['kind']) is str and ref['kind'] in allowed and matches(ref['sha256'], SHA) and
                    ref['sha256'] in allowed[ref['kind']], 'NEC_BLOCK_CONTEXT_REF')
            key = (ref['kind'], ref['sha256'])
            require(key not in unique, 'NEC_BLOCK_CONTEXT_REF')
            unique.add(key)
        if item['state'] in ('observed', 'inferred', 'contradicted', 'superseded'):
            require(bool(refs), 'NEC_BLOCK_CONTEXT_UNSUPPORTED')
        if item['kind'] == 'correction' or item['state'] == 'superseded':
            require(any(r['kind'] == 'prior-block' for r in refs), 'NEC_BLOCK_CORRECTION_REF')
    return {'items': items, 'artifact_sha256': sorted(artifacts)}


def validate_pin(pin):
    fields(pin, ('chain_id', 'genesis_sha256', 'context'), code='NEC_CHAIN_PIN')
    require(matches(pin['chain_id'], ID) and matches(pin['genesis_sha256'], SHA), 'NEC_CHAIN_PIN')
    validate_context(pin['context'])


def build_block(*, pin, sequence, previous_sha256, author_ref, sealed_at, domain_header,
                task_header, events, inventory, context_delta, artifact_refs,
                integrity_links, prior_hashes):
    """Deterministically build a closed-window block from supplied retained evidence.

    The pin, actual header history, event inventory and witness references are
    external inputs. This function is not a trusted collector or anchor.
    """
    pin = _frozen(pin)
    validate_pin(pin)
    require(integer(sequence) and sequence >= 1 and matches(previous_sha256, SHA) and
            matches(author_ref, ID), 'NEC_BLOCK_HEADER')
    require(type(prior_hashes) is frozenset and len(prior_hashes) == sequence - 1 and
            all(matches(h, SHA) for h in prior_hashes), 'NEC_BLOCK_PRIOR')
    require((sequence == 1 and previous_sha256 == pin['genesis_sha256']) or
            (sequence > 1 and previous_sha256 in prior_hashes), 'NEC_BLOCK_PREVIOUS')
    timestamp(sealed_at)
    context = pin['context']
    # Freeze all included records before computing hashes, no mutable aliasing.
    events = freeze_events(events)
    inventory = _frozen(inventory)
    headers = header_binding(context, _frozen(domain_header), _frozen(task_header))
    accounting = summarize(events, context, inventory)
    require(all(e['time'] <= sealed_at for e in events), 'NEC_BLOCK_TIME')
    manifest = [{'event_id': e['event_id'], 'event_sha256': digest('event', e)} for e in events]
    # Hash only manifest and compact delta: source event bytes remain separately
    # retained and are required for an independent full verification.
    delta = _delta(_frozen(context_delta), {m['event_sha256'] for m in manifest}, headers,
                   _frozen(artifact_refs), prior_hashes)
    integrity = _integrity(context, _frozen(integrity_links))
    payload = {'headers': headers, 'events': manifest, 'accounting': accounting,
               'context_delta': delta, 'integrity': integrity}
    block = {'apiVersion': API, 'kind': 'NECEvidenceBlock', 'chain_id': pin['chain_id'],
             'genesis_sha256': pin['genesis_sha256'], 'sequence': sequence, 'previous_sha256': previous_sha256,
             'context': context, 'author_ref': author_ref, 'sealed_at': sealed_at,
             'payload': payload, 'evidence_root_sha256': digest('block', {'kind': 'NECBlockPayload', 'payload': payload})}
    block['block_sha256'] = digest('block', block)
    return _frozen(block)


def verify_block(block, **inputs):
    """Rebuild all hashes, counts and references; not merely check a self-hash."""
    received = canonical_bytes(block)
    expected = build_block(**inputs)
    require(received == canonical_bytes(expected), 'NEC_BLOCK_MISMATCH')
    return expected['block_sha256']


class EvidenceChain:
    """Bounded single-caller projection with an externally supplied genesis pin.

    No durable append, signatures, independent checkpoint or authentication.
    Replay starts at genesis; a valid old prefix alone cannot establish freshness.
    All attempts of a logical action fit a single block in this initial profile.
    """
    def __init__(self, pin):
        self._pin = canonical_bytes(pin)
        validate_pin(parse_canonical(self._pin))
        self._blocks = []
        self._hashes = set()
        self._identities = set()
        self._integrity_end = {}
        self._size = 0
        self._head = pin['genesis_sha256']
        self._last_time = None

    @property
    def head(self):
        return self._head

    @property
    def sequence(self):
        return len(self._blocks)

    def _inputs(self, evidence):
        return dict(evidence, pin=parse_canonical(self._pin), sequence=self.sequence + 1,
                    previous_sha256=self._head, prior_hashes=frozenset(self._hashes))

    def preview(self, **evidence):
        return build_block(**self._inputs(evidence))

    def append(self, block, **evidence):
        inputs = self._inputs(evidence)
        # Freeze external event input once; this is a single-caller API, not a
        # transaction over a concurrently changing external event store.
        inputs['events'] = freeze_events(inputs['events'])
        block = _frozen(block)
        block_hash = verify_block(block, **inputs)
        require(block_hash not in self._hashes, 'NEC_BLOCK_REPLAY')
        require(self._last_time is None or block['sealed_at'] >= self._last_time, 'NEC_BLOCK_TIME_ORDER')
        identities = set()
        for event in inputs['events']:
            for field in ('event_id', 'action_id', 'attempt_id'):
                identities.add((field, event[field]))
            identities.add(('source', *validate_source(event['source'])))
            for name, metric in event['metrics'].items():
                if metric['source'] is not None:
                    identities.add(('source', *validate_source(metric['source'])))
        for item in block['payload']['context_delta']['items']:
            identities.add(('context_item', item['item_id']))
        require(not self._identities.intersection(identities), 'NEC_CHAIN_IDENTITY_REPLAY')
        ends = dict(self._integrity_end)
        for link in block['payload']['integrity']['links']:
            witness = link['witness_id']
            require(link['first_generation'] > ends.get(witness, 0), 'NEC_BLOCK_INTEGRITY_OVERLAP')
            ends[witness] = link['last_generation']
        raw = canonical_bytes(block)
        require(self.sequence < MAX_BLOCKS and self._size + len(raw) <= MAX_BLOCK_HISTORY_BYTES and
                len(self._identities) + len(identities) <= MAX_CHAIN_IDENTITIES, 'NEC_CHAIN_CAPACITY')
        self._blocks.append(raw)
        self._hashes.add(block_hash)
        self._identities.update(identities)
        self._integrity_end = ends
        self._size += len(raw)
        self._head = block_hash
        self._last_time = block['sealed_at']
        return block_hash

    def blocks(self):
        return tuple(parse_canonical(b) for b in self._blocks)

    def verify_checkpoint(self, *, sequence, head_sha256):
        """Compare against caller's independently retained checkpoint, not self-pin."""
        require(type(sequence) is int and sequence == self.sequence and head_sha256 == self.head,
                'NEC_CHAIN_CHECKPOINT')
