"""Offline NEC signed review candidate. No trust enrollment or execution authority.

A trusted external verifier and independently pinned membership snapshot are
mandatory. Ed25519 is a candidate envelope profile, not a deployed key policy.
"""
from nec_canonical import canonical_bytes, digest, parse_canonical, require
from nec_blocks import EvidenceChain
from nec_events import API, ID, SHA, fields, integer, matches, timestamp
import re

SIG = re.compile(r'[0-9a-f]{128}')
MAX_MEMBERS = 128
MAX_REVIEWS = 128


def frozen(value):
    return parse_canonical(canonical_bytes(value))


def trust_digest(snapshot):
    canonical_bytes(snapshot)
    fields(snapshot, ('apiVersion', 'kind', 'trust_id', 'revision', 'scope_ref', 'policy_epoch',
                      'visibility', 'members', 'quorum', 'distinct_environments'), code='NEC_TRUST_FIELDS')
    require(snapshot['apiVersion'] == API and snapshot['kind'] == 'NECTrustSnapshot' and
            matches(snapshot['trust_id'], ID) and matches(snapshot['scope_ref'], ID) and
            matches(snapshot['policy_epoch'], SHA) and snapshot['visibility'] in ('local', 'shared') and
            integer(snapshot['revision']) and snapshot['revision'] > 0 and
            type(snapshot['distinct_environments']) is bool, 'NEC_TRUST_FIELDS')
    members = snapshot['members']
    require(type(members) is list and 1 <= len(members) <= MAX_MEMBERS, 'NEC_TRUST_MEMBERS')
    ids, keys, key_ids = set(), set(), set()
    reviewers = 0
    for member in members:
        fields(member, ('participant_ref', 'key_id', 'public_key_hex', 'roles', 'valid_from', 'valid_until',
                        'revoked'), code='NEC_TRUST_MEMBER')
        pid, key_id, key = (member[k] for k in ('participant_ref', 'key_id', 'public_key_hex'))
        require(matches(pid, ID) and matches(key_id, ID) and matches(key, SHA) and
                pid not in ids and key_id not in key_ids and key not in keys and
                type(member['revoked']) is bool, 'NEC_TRUST_MEMBER')
        ids.add(pid); key_ids.add(key_id); keys.add(key)
        roles = member['roles']
        require(type(roles) is list and roles in (['author'], ['reviewer'], ['author', 'reviewer']), 'NEC_TRUST_ROLES')
        timestamp(member['valid_from']); timestamp(member['valid_until'])
        require(member['valid_from'] < member['valid_until'], 'NEC_TRUST_TIME')
        reviewers += int('reviewer' in roles and not member['revoked'])
    require([m['participant_ref'] for m in members] == sorted(ids), 'NEC_TRUST_MEMBER_ORDER')
    require(integer(snapshot['quorum']) and 1 <= snapshot['quorum'] <= reviewers, 'NEC_TRUST_QUORUM')
    return digest('signature-input', snapshot)


def validate_review(review):
    canonical_bytes(review)
    fields(review, ('apiVersion', 'kind', 'review_id', 'chain_id', 'block_sha256', 'evidence_root_sha256',
                    'candidate_sha256', 'baseline_test_sha256', 'environment_sha256', 'test_matrix_sha256',
                    'reviewer_chain_id', 'reviewer_block_sha256', 'review_evidence_sha256', 'producer_ref', 'reviewer_ref', 'context', 'created_at', 'fresh_until', 'decision',
                    'findings', 'limitations'), code='NEC_REVIEW_FIELDS')
    require(review['apiVersion'] == API and review['kind'] == 'NECIndependentReview' and
            all(matches(review[k], ID) for k in ('review_id', 'chain_id', 'reviewer_chain_id', 'producer_ref', 'reviewer_ref')) and
            all(matches(review[k], SHA) for k in ('block_sha256', 'evidence_root_sha256', 'candidate_sha256',
                'baseline_test_sha256', 'environment_sha256', 'test_matrix_sha256', 'reviewer_block_sha256',
                'review_evidence_sha256')) and review['reviewer_chain_id'] != review['chain_id'] and
            review['reviewer_block_sha256'] != review['block_sha256'] and
            review['producer_ref'] != review['reviewer_ref'] and
            review['decision'] in ('pass', 'request_changes', 'blocked'), 'NEC_REVIEW_FIELDS')
    from nec_events import validate_context
    validate_context(review['context'])
    timestamp(review['created_at']); timestamp(review['fresh_until'])
    require(review['created_at'] < review['fresh_until'], 'NEC_REVIEW_FRESHNESS')
    for key in ('findings', 'limitations'):
        vals = review[key]
        require(type(vals) is list and len(vals) <= 64 and all(matches(v, ID) for v in vals) and
                vals == sorted(set(vals)), 'NEC_REVIEW_FINDINGS')
    if review['decision'] != 'pass':
        require(bool(review['findings'] or review['limitations']), 'NEC_REVIEW_FINDINGS')
    return digest('review', review)


def signature_descriptor(*, subject_kind, subject_sha256, block, signer_ref, key_id,
                         trust_sha256, signed_at):
    require(subject_kind in ('block', 'review') and matches(subject_sha256, SHA) and
            matches(signer_ref, ID) and matches(key_id, ID) and matches(trust_sha256, SHA), 'NEC_SIGNATURE_FIELDS')
    timestamp(signed_at)
    return {'apiVersion': API, 'kind': 'NECSignatureInput', 'algorithm': 'ed25519',
            'subject_kind': subject_kind, 'subject_sha256': subject_sha256,
            'chain_id': block['chain_id'], 'block_sha256': block['block_sha256'],
            'evidence_root_sha256': block['evidence_root_sha256'], 'context': block['context'],
            'producer_ref': block['author_ref'], 'signer_ref': signer_ref, 'key_id': key_id,
            'trust_sha256': trust_sha256, 'signed_at': signed_at}


def signing_message(descriptor):
    """32 bytes, not a hexadecimal string or Ed25519ph; domain-separated digest."""
    return bytes.fromhex(digest('signature-input', descriptor))


def verify_envelope(envelope, *, block, subject_kind, subject_sha256, signer_ref, snapshot,
                    pinned_trust_sha256, now, verifier, earliest, latest):
    envelope = frozen(envelope)
    fields(envelope, ('apiVersion', 'kind', 'input', 'signature_hex'), code='NEC_SIGNATURE_FIELDS')
    require(envelope['apiVersion'] == API and envelope['kind'] == 'NECSignatureEnvelope' and
            matches(envelope['signature_hex'], SIG) and callable(verifier), 'NEC_SIGNATURE_FIELDS')
    require(trust_digest(snapshot) == pinned_trust_sha256, 'NEC_TRUST_PIN')
    require(all(snapshot[k] == block['context'][k] for k in ('scope_ref', 'policy_epoch', 'visibility')), 'NEC_TRUST_SCOPE')
    member = next((m for m in snapshot['members'] if m['participant_ref'] == signer_ref), None)
    role = 'author' if subject_kind == 'block' else 'reviewer'
    require(member is not None and role in member['roles'] and not member['revoked'], 'NEC_SIGNATURE_MEMBER')
    require(type(envelope['input']) is dict, 'NEC_SIGNATURE_FIELDS')
    signed_at = envelope['input'].get('signed_at')
    timestamp(signed_at); timestamp(now)
    require(member['valid_from'] <= signed_at <= now <= member['valid_until'] and
            earliest <= signed_at <= latest, 'NEC_SIGNATURE_TIME')
    expected = signature_descriptor(subject_kind=subject_kind, subject_sha256=subject_sha256, block=block,
                                   signer_ref=signer_ref, key_id=member['key_id'], trust_sha256=pinned_trust_sha256,
                                   signed_at=signed_at)
    require(envelope['input'] == expected, 'NEC_SIGNATURE_BINDING')
    try:
        accepted = verifier(bytes.fromhex(member['public_key_hex']), signing_message(expected),
                            bytes.fromhex(envelope['signature_hex']))
    except Exception as exc:
        raise ValueError('NEC_SIGNATURE_VERIFIER_ERROR') from exc
    require(accepted is True, 'NEC_SIGNATURE_INVALID')
    return digest('signature-input', envelope)


class ReviewProjection:
    """Verified offline block author and distinct reviewer endorsements.

    No consensus finality, authorization, merge or release result. A negative
    review is preserved and prevents the conservative threshold-met projection.
    Caller must provide actual independent identity enrollment, trustworthy
    clock and expected candidate/baseline pins; those are not inferred here.
    """
    def __init__(self, *, chain, block_sha256, candidate_sha256, baseline_test_sha256,
                 snapshot, pinned_trust_sha256, author_envelope, now, verifier):
        require(type(chain) is EvidenceChain and matches(block_sha256, SHA) and
                matches(candidate_sha256, SHA) and matches(baseline_test_sha256, SHA), 'NEC_REVIEW_TARGET')
        blocks = [b for b in chain.blocks() if b['block_sha256'] == block_sha256]
        require(len(blocks) == 1, 'NEC_REVIEW_TARGET')
        require({candidate_sha256, baseline_test_sha256} <= set(blocks[0]['payload']['context_delta']['artifact_sha256']),
                'NEC_REVIEW_TARGET_ARTIFACTS')
        self._block = canonical_bytes(blocks[0]); self._trust = canonical_bytes(snapshot)
        self._pin = pinned_trust_sha256; self._candidate = candidate_sha256; self._baseline = baseline_test_sha256
        self._verifier = verifier; self._author = canonical_bytes(author_envelope)
        self._reviews = {}; self._review_ids = set(); self._now = now
        self._verify_author(now)

    def _verify_author(self, now):
        block = parse_canonical(self._block); trust = parse_canonical(self._trust)
        return verify_envelope(parse_canonical(self._author), block=block, subject_kind='block',
                               subject_sha256=block['block_sha256'], signer_ref=block['author_ref'],
                               snapshot=trust, pinned_trust_sha256=self._pin, now=now, verifier=self._verifier,
                               earliest=block['sealed_at'], latest=now)

    def append(self, review, envelope, *, now):
        timestamp(now); require(now >= self._now, 'NEC_REVIEW_TIME_REGRESSION')
        review = frozen(review); envelope = frozen(envelope); review_hash = validate_review(review)
        block = parse_canonical(self._block); trust = parse_canonical(self._trust)
        require(review['context'] == block['context'] and review['chain_id'] == block['chain_id'] and
                review['block_sha256'] == block['block_sha256'] and review['evidence_root_sha256'] == block['evidence_root_sha256'] and
                review['producer_ref'] == block['author_ref'] and review['candidate_sha256'] == self._candidate and
                review['baseline_test_sha256'] == self._baseline, 'NEC_REVIEW_TARGET')
        require(block['sealed_at'] <= review['created_at'] <= now <= review['fresh_until'], 'NEC_REVIEW_FRESHNESS')
        require(review['review_id'] not in self._review_ids and review['reviewer_ref'] not in self._reviews and
                len(self._reviews) < MAX_REVIEWS, 'NEC_REVIEW_REPLAY')
        self._verify_author(now)
        verify_envelope(envelope, block=block, subject_kind='review', subject_sha256=review_hash,
                        signer_ref=review['reviewer_ref'], snapshot=trust, pinned_trust_sha256=self._pin,
                        now=now, verifier=self._verifier, earliest=review['created_at'], latest=review['fresh_until'])
        self._reviews[review['reviewer_ref']] = (canonical_bytes(review), canonical_bytes(envelope))
        self._review_ids.add(review['review_id']); self._now = now
        return review_hash

    def records(self):
        return tuple((parse_canonical(r), parse_canonical(e)) for r, e in self._reviews.values())

    def status(self, *, now):
        timestamp(now); require(now >= self._now, 'NEC_REVIEW_TIME_REGRESSION')
        self._verify_author(now)
        trust = parse_canonical(self._trust); block = parse_canonical(self._block)
        current, stale = [], []
        for review, envelope in self.records():
            member = next(m for m in trust['members'] if m['participant_ref'] == review['reviewer_ref'])
            if now > review['fresh_until'] or now > member['valid_until']:
                stale.append(review); continue
            verify_envelope(envelope, block=block, subject_kind='review', subject_sha256=validate_review(review),
                            signer_ref=review['reviewer_ref'], snapshot=trust, pinned_trust_sha256=self._pin,
                            now=now, verifier=self._verifier, earliest=review['created_at'], latest=review['fresh_until'])
            current.append(review)
        passes = [r for r in current if r['decision'] == 'pass']
        negatives = [r for r in current if r['decision'] != 'pass']
        environments = len({r['environment_sha256'] for r in passes})
        threshold = environments if trust['distinct_environments'] else len(passes)
        # Even an expired negative remains recorded; do not silently erase a
        # finding to create a successful threshold. Reconciliation is future work.
        historical_negative = any(r['decision'] != 'pass' for r, _ in self.records())
        state = ('CONFLICT_RECONCILIATION_REQUIRED' if historical_negative else
                 'ENDORSEMENT_THRESHOLD_MET' if threshold >= trust['quorum'] else 'PENDING_ENDORSEMENTS')
        self._now = now
        return {'status': state, 'quorum': trust['quorum'], 'current_passes': len(passes),
                'distinct_pass_environments': environments, 'current_negative': len(negatives),
                'stale_reviews': len(stale), 'records': len(self._reviews),
                'peer_evidence_status': 'references_only', 'dispatch_authorized': False,
                'merge_authorized': False, 'release_authorized': False}
