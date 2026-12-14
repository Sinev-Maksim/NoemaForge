"""Synthetic offline Ed25519 verification, not host or peer enrollment evidence."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import unittest

from jsonschema import Draft202012Validator
from test_nec_event_blocks import b, c, evidence, PIN, SEAL, LATER, CONTEXT

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import nec_reviews as r

try:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    CRYPTO = True
except ImportError:
    CRYPTO = False

NOW = '2026-12-14T12:00:03.000000Z'
FUTURE = '2026-12-14T12:01:00.000000Z'
EXPIRY = '2026-12-14T12:00:10.000000Z'
STALE = '2026-12-14T12:00:11.000000Z'
EARLY = '2026-12-14T11:00:00.000000Z'
CANDIDATE = 'a'*64
BASELINE = 'b'*64


def verifier(pub, message, signature):
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(signature, message)
        return True
    except (InvalidSignature, ValueError):
        return False


@unittest.skipUnless(CRYPTO, 'NEC crypto qualification requires optional cryptography test backend')
class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.keys = {name: Ed25519PrivateKey.from_private_bytes(hashlib.sha256(('fixture-'+name).encode()).digest())
                     for name in ('author','alice','bob','charlie')}
        self.chain = b.EvidenceChain(PIN)
        data = evidence(artifact_refs=[CANDIDATE, BASELINE])
        self.block = self.chain.preview(**data); self.chain.append(self.block, **data)
        members = [dict(participant_ref='nf:'+name, key_id='nf:key-'+name,
                        public_key_hex=key.public_key().public_bytes_raw().hex(),
                        roles=['author'] if name=='author' else ['reviewer'],
                        valid_from=EARLY, valid_until=FUTURE, revoked=False) for name,key in sorted(self.keys.items())]
        self.trust = dict(apiVersion=r.API, kind='NECTrustSnapshot', trust_id='nf:trust', revision=1,
                          scope_ref='nf:scope', policy_epoch='a'*64, visibility='local', members=members,
                          quorum=2, distinct_environments=True)
        self.pin = r.trust_digest(self.trust)
        self.author = self.envelope('author','block',self.block['block_sha256'], signed_at=LATER)

    def envelope(self, name, kind, subject, *, signed_at=NOW, trust_pin=None):
        desc = r.signature_descriptor(subject_kind=kind, subject_sha256=subject, block=self.block,
                                      signer_ref='nf:'+name, key_id='nf:key-'+name,
                                      trust_sha256=trust_pin or self.pin, signed_at=signed_at)
        return dict(apiVersion=r.API, kind='NECSignatureEnvelope', input=desc,
                    signature_hex=self.keys[name].sign(r.signing_message(desc)).hex())

    def review(self, name='alice', **changes):
        data = dict(apiVersion=r.API, kind='NECIndependentReview', review_id='nf:review-'+name,
                    chain_id=self.block['chain_id'], block_sha256=self.block['block_sha256'],
                    evidence_root_sha256=self.block['evidence_root_sha256'], candidate_sha256=CANDIDATE,
                    baseline_test_sha256=BASELINE, environment_sha256=hashlib.sha256(name.encode()).hexdigest(),
                    test_matrix_sha256='e'*64, producer_ref='nf:author', reviewer_ref='nf:'+name,
                    reviewer_chain_id='nf:peer-'+name, reviewer_block_sha256='c'*64, review_evidence_sha256='d'*64,
                    context=deepcopy(CONTEXT), created_at=LATER, fresh_until=EXPIRY, decision='pass', findings=[], limitations=[])
        return dict(data, **changes)

    def projection(self, **changes):
        args = dict(chain=self.chain, block_sha256=self.block['block_sha256'], candidate_sha256=CANDIDATE,
                    baseline_test_sha256=BASELINE, snapshot=self.trust, pinned_trust_sha256=self.pin,
                    author_envelope=self.author, now=NOW, verifier=verifier)
        return r.ReviewProjection(**dict(args,**changes))

    def add(self, projection, review=None, name='alice', envelope=None, now=NOW):
        review = self.review(name) if review is None else review
        env = self.envelope(name,'review',r.validate_review(review)) if envelope is None else envelope
        return projection.append(review,env,now=now)

    def test_real_signatures_and_distinct_quorum(self):
        p = self.projection(); self.add(p); self.assertEqual(p.status(now=NOW)['status'],'PENDING_ENDORSEMENTS')
        self.add(p,name='bob')
        status = p.status(now=NOW)
        self.assertEqual(status['status'],'ENDORSEMENT_THRESHOLD_MET')
        self.assertEqual(status['peer_evidence_status'],'references_only')
        self.assertFalse(status['dispatch_authorized']); self.assertFalse(status['merge_authorized']); self.assertFalse(status['release_authorized'])
        old = p.records(); old[0][0]['decision']='blocked'
        self.assertEqual(p.records()[0][0]['decision'],'pass')

    def test_wrong_signature_and_forged_binding(self):
        p = self.projection(); review=self.review(); envelope=self.envelope('alice','review',r.validate_review(review))
        bad=deepcopy(envelope); bad['signature_hex']='0'*128
        with self.assertRaisesRegex(ValueError,'NEC_SIGNATURE_INVALID'): self.add(p,review,envelope=bad)
        bad=deepcopy(envelope); bad['input']['block_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'NEC_SIGNATURE_BINDING'): self.add(p,review,envelope=bad)
        bad=deepcopy(envelope); bad['signature_hex']=self.envelope('bob','review',r.validate_review(review))['signature_hex']
        with self.assertRaisesRegex(ValueError,'NEC_SIGNATURE_INVALID'): self.add(p,review,envelope=bad)
        self.assertEqual(p.records(),())

    def test_review_mutation_and_wrong_candidate(self):
        p=self.projection(); review=self.review(); envelope=self.envelope('alice','review',r.validate_review(review))
        review['test_matrix_sha256']='0'*64
        with self.assertRaisesRegex(ValueError,'NEC_SIGNATURE_BINDING'): self.add(p,review,envelope=envelope)
        with self.assertRaisesRegex(ValueError,'NEC_REVIEW_TARGET'): self.add(p,self.review(candidate_sha256='0'*64))
        with self.assertRaisesRegex(ValueError,'NEC_REVIEW_TARGET_ARTIFACTS'): self.projection(candidate_sha256='0'*64)

    def test_author_cannot_review_and_peer_chain_is_distinct(self):
        with self.assertRaisesRegex(ValueError,'NEC_REVIEW_FIELDS'): r.validate_review(self.review('author'))
        with self.assertRaisesRegex(ValueError,'NEC_REVIEW_FIELDS'): r.validate_review(self.review(reviewer_chain_id=self.block['chain_id']))
        with self.assertRaisesRegex(ValueError,'NEC_REVIEW_FIELDS'): r.validate_review(self.review(reviewer_block_sha256=self.block['block_sha256']))

    def test_replay_and_second_key_same_participant(self):
        p=self.projection(); self.add(p)
        with self.assertRaisesRegex(ValueError,'NEC_REVIEW_REPLAY'): self.add(p)
        with self.assertRaisesRegex(ValueError,'NEC_REVIEW_REPLAY'): self.add(p,self.review(review_id='nf:another'))
        bad=deepcopy(self.trust); bad['members'][1]['public_key_hex']=bad['members'][0]['public_key_hex']
        with self.assertRaisesRegex(ValueError,'NEC_TRUST_MEMBER'): r.trust_digest(bad)
        bad=deepcopy(self.trust); bad['members'][1]['participant_ref']=bad['members'][0]['participant_ref']
        with self.assertRaisesRegex(ValueError,'NEC_TRUST_MEMBER'): r.trust_digest(bad)

    def test_same_environment_does_not_increase_quorum(self):
        p=self.projection(); a=self.review(); self.add(p,a)
        self.add(p,self.review('bob',environment_sha256=a['environment_sha256']),name='bob')
        self.assertEqual(p.status(now=NOW)['status'],'PENDING_ENDORSEMENTS')
        self.add(p,name='charlie'); self.assertEqual(p.status(now=NOW)['status'],'ENDORSEMENT_THRESHOLD_MET')

    def test_negative_review_preserved_even_if_stale(self):
        p=self.projection(); self.add(p); self.add(p,name='bob')
        self.add(p,self.review('charlie',decision='request_changes',findings=['nf:regression']),name='charlie')
        self.assertEqual(p.status(now=NOW)['status'],'CONFLICT_RECONCILIATION_REQUIRED')
        self.assertEqual(p.status(now=STALE)['status'],'CONFLICT_RECONCILIATION_REQUIRED')
        self.assertEqual(p.status(now=STALE)['stale_reviews'],3)

    def test_freshness_and_time_regression(self):
        p=self.projection(); self.add(p); self.add(p,name='bob')
        self.assertEqual(p.status(now=STALE)['status'],'PENDING_ENDORSEMENTS')
        with self.assertRaisesRegex(ValueError,'NEC_REVIEW_TIME_REGRESSION'): p.status(now=NOW)
        p=self.projection()
        with self.assertRaisesRegex(ValueError,'NEC_REVIEW_FRESHNESS'): self.add(p,now=STALE)

    def test_pinned_trust_and_revocation(self):
        bad=deepcopy(self.trust); bad['quorum']=1
        with self.assertRaisesRegex(ValueError,'NEC_TRUST_PIN'): self.projection(snapshot=bad)
        bad=deepcopy(self.trust); next(m for m in bad['members'] if m['participant_ref']=='nf:alice')['revoked']=True
        pin=r.trust_digest(bad); author=self.envelope('author','block',self.block['block_sha256'],signed_at=LATER,trust_pin=pin)
        p=self.projection(snapshot=bad,pinned_trust_sha256=pin,author_envelope=author)
        review=self.review(); envelope=self.envelope('alice','review',r.validate_review(review),trust_pin=pin)
        with self.assertRaisesRegex(ValueError,'NEC_SIGNATURE_MEMBER'): self.add(p,review,envelope=envelope)

    def test_wrong_scope_and_missing_verifier(self):
        with self.assertRaisesRegex(ValueError,'NEC_SIGNATURE_FIELDS'): self.projection(verifier=None)
        with self.assertRaisesRegex(ValueError,'NEC_SIGNATURE_INVALID'): self.projection(verifier=lambda *args: 1)
        bad=deepcopy(self.trust);bad['scope_ref']='nf:other';pin=r.trust_digest(bad)
        with self.assertRaisesRegex(ValueError,'NEC_TRUST_SCOPE'): self.projection(snapshot=bad,pinned_trust_sha256=pin)
        def fail(*args): raise RuntimeError('backend unavailable')
        with self.assertRaisesRegex(ValueError,'NEC_SIGNATURE_VERIFIER_ERROR'): self.projection(verifier=fail)

    def test_schema_parity(self):
        schema=json.loads((Path(__file__).resolve().parents[1]/'contracts'/'nec_review_exchange.schema.json').read_text())
        Draft202012Validator.check_schema(schema); validator=Draft202012Validator(schema)
        review=self.review(); envelope=self.envelope('alice','review',r.validate_review(review))
        for record in (self.trust,review,envelope):
            validator.validate(record); self.assertFalse(validator.is_valid(dict(record,extra='x')))
        bad=deepcopy(envelope);bad['signature_hex']='invalid';self.assertFalse(validator.is_valid(bad))

if __name__ == '__main__': unittest.main()
