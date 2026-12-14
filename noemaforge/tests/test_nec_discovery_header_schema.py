"""Offline candidate schema checks; no authentication, storage or runtime admission."""
import json
from pathlib import Path
import unittest

from jsonschema import Draft202012Validator

SCHEMA = json.loads((Path(__file__).resolve().parents[1] / 'contracts' /
                     'nec_discovery_header.schema.json').read_text(encoding='utf-8'))


def domain():
    return dict(apiVersion='noemaforge.nec/v1', kind='NECDomainHeader',
                domain_id='alice:security', domain_title='Security',
                owner_namespace='alice', author_ref='alice:author',
                header_revision=1, objective='Verify integrity', tags=[], aliases=[],
                language='en', scope_ref='alice:scope', policy_epoch='a'*64,
                visibility='local')


def task():
    return dict(domain(), kind='NECTaskHeader', task_id='alice:rollback',
                task_title='Rollback protection')


class DiscoveryHeaderSchemaTests(unittest.TestCase):
    def setUp(self):
        Draft202012Validator.check_schema(SCHEMA)
        self.validator = Draft202012Validator(SCHEMA)

    def accepted(self, obj):
        self.validator.validate(obj)

    def rejected(self, obj):
        self.assertFalse(self.validator.is_valid(obj), obj)

    def test_domain_and_task(self):
        self.accepted(domain())
        self.accepted(task())

    def test_titles_are_required(self):
        for source, field in ((domain, 'domain_title'), (task, 'domain_title'), (task, 'task_title')):
            with self.subTest(field=field):
                obj = source()
                del obj[field]
                self.rejected(obj)

    def test_invalid_titles(self):
        for title in ('', ' \t ', 'title\nmore', 'x'*257):
            with self.subTest(title=repr(title)):
                self.rejected(dict(task(), task_title=title))

    def test_multilingual_title_and_alias(self):
        self.accepted(dict(task(), task_title='Защита от отката', aliases=['Rollback'], language='ru'))

    def test_duplicate_titles_do_not_define_identity(self):
        self.accepted(dict(task(), task_id='alice:rollback-v2'))
        self.accepted(dict(task(), task_id='bob:rollback', owner_namespace='bob', author_ref='bob:author'))

    def test_ids_are_namespaced_and_bounded(self):
        for value in ('rollback', 'Alice:rollback', 'alice:', 'alice:rollback\n', 'alice:../x', 'a'*64+':x'):
            with self.subTest(value=value):
                self.rejected(dict(task(), task_id=value))

    def test_type_specific_fields(self):
        self.rejected(dict(domain(), task_id='alice:task'))
        self.rejected(dict(domain(), parent_task_id='alice:task'))
        self.rejected(dict(task(), parent_domain_id='alice:parent'))
        self.accepted(dict(domain(), parent_domain_id='alice:parent'))
        self.accepted(dict(task(), parent_task_id='alice:parent'))

    def test_revision_requires_previous_hash(self):
        self.rejected(dict(task(), header_revision=2))
        self.rejected(dict(task(), supersedes_header_sha256='b'*64))
        self.accepted(dict(task(), header_revision=2, supersedes_header_sha256='b'*64))
        self.rejected(dict(task(), header_revision=True))
        self.rejected(dict(task(), header_revision=9007199254740992))

    def test_visibility_and_policy_are_explicit(self):
        self.rejected(dict(task(), visibility='public'))
        self.rejected(dict(task(), policy_epoch='unverified'))
        self.accepted(dict(task(), visibility='shared'))

    def test_extra_fields_and_duplicates(self):
        self.rejected(dict(task(), credential='not-allowed'))
        self.rejected(dict(task(), aliases=['one', 'one']))
        self.rejected(dict(task(), related_refs=[dict(kind='task', id='alice:other', secret='x')]))
        self.accepted(dict(task(), related_refs=[dict(kind='task', id='alice:other')]))


if __name__ == '__main__':
    unittest.main()
