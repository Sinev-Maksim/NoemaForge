"""Pure NEC candidate regression; no network, storage or runtime admission."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import nec_canonical as c
import nec_discovery as d
from test_nec_discovery_header_schema import domain, task, SCHEMA
from jsonschema import Draft202012Validator


class CanonicalTests(unittest.TestCase):
    def test_exact_hash_vectors(self):
        value = {'z': 'é', 'a': [True, None, -1]}
        self.assertEqual(c.canonical_bytes(value), b'{"a":[true,null,-1],"z":"\\u00e9"}')
        self.assertEqual(c.digest('discovery-header', value), '5bfd397e9ef121a38adf0d6126d6c6396b0614bf92c494d530119ebed8a89002')
        self.assertEqual(c.digest('event', value), 'edfaca4696a1a2222b75a17b1bae2ba0f7520c6fe4c15988c21f4a374be645fb')
        self.assertEqual(c.parse_canonical(c.canonical_bytes(value)), value)

    def test_key_order_and_astral_encoding(self):
        self.assertEqual(c.canonical_bytes({'😀': 2, '\ue000': 1}),
                         b'{"\\ue000":1,"\\ud83d\\ude00":2}')
        self.assertEqual(c.digest('block', {'b': 2, 'a': 1}), c.digest('block', {'a': 1, 'b': 2}))

    def test_noncanonical_rejected(self):
        for raw in (b'{"z":1,"a":2}', b'{"a": 1}', b'{"a":1}\n', b'-0', b'"\\u0061"',
                    b'"\\u00E9"', b'"\\ud800"', b'"e\\u0301"', '"é"'.encode()):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                c.parse_canonical(raw)

    def test_duplicate_keys_rejected(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":1,"\\u0061":2}', b'{"x":{"a":1,"a":2}}'):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, 'NEC_DUPLICATE_KEY'):
                c.parse_canonical(raw)

    def test_integer_bounds_and_types(self):
        self.assertEqual(c.parse_canonical(c.canonical_bytes(c.MAX_INTEGER)), c.MAX_INTEGER)
        self.assertNotEqual(c.canonical_bytes(True), c.canonical_bytes(1))
        for value in (c.MAX_INTEGER+1, -c.MAX_INTEGER-1, 1.0, float('nan'), (1,), {1: 'x'}, b'x'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                c.canonical_bytes(value)
        for raw in (b'1.0', b'1e0', b'NaN', b'Infinity'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                c.parse_canonical(raw)

    def test_bounds_and_cycles(self):
        cycle = []
        cycle.append(cycle)
        with self.assertRaisesRegex(ValueError, 'NEC_CANONICAL_LIMIT'):
            c.canonical_bytes(cycle)
        with patch.object(c, 'MAX_BYTES', 8):
            with self.assertRaisesRegex(ValueError, 'NEC_CANONICAL_LIMIT'):
                c.canonical_bytes('éé')
            with self.assertRaisesRegex(ValueError, 'NEC_CANONICAL_LIMIT'):
                c.parse_canonical(b'123456789')
        with patch.object(c, 'MAX_NODES', 3):
            with self.assertRaisesRegex(ValueError, 'NEC_CANONICAL_LIMIT'):
                c.canonical_bytes([1, 2, 3])

    def test_hash_domain(self):
        with self.assertRaisesRegex(ValueError, 'NEC_HASH_DOMAIN'):
            c.digest('arbitrary', {})
        self.assertNotEqual(c.digest('event', {}), c.digest('block', {}))


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.p = d.DiscoveryProjection()
        self.base = domain()
        self.base_hash = self.p.append(self.base)

    def bad(self, code, header):
        with self.assertRaisesRegex(ValueError, '^'+code+'$'):
            self.p.append(header)

    def revised(self, header, **changes):
        return dict(header, header_revision=header['header_revision']+1,
                    supersedes_header_sha256=c.digest('discovery-header', header), **changes)

    def test_schema_parity_and_owner_namespace(self):
        validator = Draft202012Validator(SCHEMA)
        for header in (domain(), task(), dict(task(), owner_namespace='bob', task_id='bob:rollback')):
            d.validate_header(header)
            validator.validate(header)
        self.bad('NEC_OWNER_NAMESPACE', dict(task(), owner_namespace='bob'))
        self.bad('NEC_HEADER_FIELDS', dict(task(), unexpected='x'))

    def test_required_visible_titles(self):
        for value in (' ', '\u200b', 'a\u202e', ' title ', '\u0301'):
            self.bad('NEC_HEADER_TITLE', dict(task(), task_title=value))
        self.p.append(dict(task(), task_title='Защита от отката'))

    def test_normalized_alias_duplicates(self):
        self.bad('NEC_HEADER_DUPLICATE_LABEL', dict(task(), aliases=['TEST', 'test']))
        self.bad('NEC_HEADER_DUPLICATE_LABEL', dict(task(), tags=['Ａ', 'a']))
        self.assertEqual(d.search_key('  Ａ   B '), 'a b')

    def test_missing_domain_and_title_drift(self):
        self.bad('NEC_HEADER_DOMAIN_MISSING', dict(task(), domain_id='alice:missing'))
        self.bad('NEC_HEADER_DOMAIN_TITLE_DRIFT', dict(task(), domain_title='Incorrect'))

    def test_rename_history_and_snapshot_isolation(self):
        t = task()
        h = self.p.append(t)
        t['task_title'] = 'Changed outside'
        self.assertEqual(self.p.get(d.TASK, 'alice:rollback')['task_title'], 'Rollback protection')
        copy = self.p.get(d.TASK, 'alice:rollback')
        copy['aliases'].append('external')
        self.assertEqual(self.p.get(d.TASK, 'alice:rollback')['aliases'], [])
        v2 = self.revised(task(), task_title='Rollback verification')
        self.assertEqual(v2['supersedes_header_sha256'], h)
        self.p.append(v2)
        self.assertEqual([x['task_title'] for x in self.p.history(d.TASK, 'alice:rollback')],
                         ['Rollback protection', 'Rollback verification'])

    def test_revision_gap_replay_and_wrong_predecessor(self):
        t = task()
        self.bad('NEC_HEADER_REVISION_GAP', self.revised(t))
        self.p.append(t)
        self.bad('NEC_HEADER_REVISION_GAP', t)
        self.bad('NEC_HEADER_REVISION_GAP', dict(self.revised(t), header_revision=3))
        self.bad('NEC_HEADER_PREDECESSOR', dict(self.revised(t), supersedes_header_sha256='0'*64))
        self.assertEqual(len(self.p.history(d.TASK, t['task_id'])), 1)

    def test_domain_rename_and_task_revision(self):
        t = task()
        self.p.append(t)
        self.p.append(self.revised(self.base, domain_title='New security'))
        self.assertEqual(self.p.get(d.TASK, t['task_id'])['domain_title'], 'Security')
        self.bad('NEC_HEADER_DOMAIN_TITLE_DRIFT', self.revised(t))
        self.p.append(self.revised(t, domain_title='New security'))

    def test_domain_cycle_and_missing_parent(self):
        self.bad('NEC_HEADER_PARENT_CYCLE', self.revised(self.base, parent_domain_id=self.base['domain_id']))
        self.bad('NEC_HEADER_PARENT_MISSING', dict(domain(), domain_id='alice:child', parent_domain_id='alice:missing'))
        child = dict(domain(), domain_id='alice:child', parent_domain_id=self.base['domain_id'])
        self.p.append(child)
        self.bad('NEC_HEADER_PARENT_CYCLE', self.revised(self.base, parent_domain_id=child['domain_id']))

    def test_task_cycle_and_cross_domain_parent(self):
        t = task()
        self.p.append(t)
        child = dict(t, task_id='alice:child', parent_task_id=t['task_id'])
        self.p.append(child)
        self.bad('NEC_HEADER_PARENT_CYCLE', self.revised(t, parent_task_id=child['task_id']))
        self.p.append(dict(domain(), domain_id='alice:other', domain_title='Other'))
        self.bad('NEC_HEADER_PARENT_DOMAIN', dict(t, task_id='alice:new', domain_id='alice:other',
                                                  domain_title='Other', parent_task_id=t['task_id']))
        self.bad('NEC_HEADER_IDENTITY_DRIFT', self.revised(t, domain_id='alice:other', domain_title='Other'))

    def test_cross_namespace_and_same_title(self):
        self.p.append(task())
        self.p.append(dict(task(), owner_namespace='bob', author_ref='bob:author', task_id='bob:rollback'))
        self.assertEqual(self.p.get(d.TASK, 'bob:rollback')['task_title'], task()['task_title'])

    def test_capacity_fails_without_mutation(self):
        with patch.object(d, 'MAX_REVISIONS', 1):
            self.bad('NEC_HEADER_HISTORY_LIMIT', task())
        self.assertIsNone(self.p.get(d.TASK, 'alice:rollback'))
        with patch.object(d, 'MAX_HISTORY_BYTES', 1):
            self.bad('NEC_HEADER_HISTORY_LIMIT', task())
        self.p.append(task())

    def test_malformed_refs_and_policy(self):
        self.bad('NEC_HEADER_REFERENCES', dict(task(), related_refs=[{'kind': 'task', 'id': 'alice:x', 'extra': 1}]))
        self.bad('NEC_HEADER_DUPLICATE_REFERENCE', dict(task(), related_refs=[{'kind': 'task', 'id': 'alice:x'}]*2))
        self.bad('NEC_HEADER_POLICY', dict(task(), visibility='public'))
        self.p.append(dict(task(), visibility='shared', related_refs=[{'kind': 'artifact', 'id': 'alice:x'}]))


if __name__ == '__main__':
    unittest.main()
