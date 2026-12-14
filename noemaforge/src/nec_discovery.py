"""Bounded in-memory NEC header projection; validation is not authentication.

Input must come from an independently authorized, classified evidence source.
No database, index publication, signature, execution or trust enrollment occurs.
"""
import re
import unicodedata

from nec_canonical import MAX_INTEGER, canonical_bytes, digest, parse_canonical, require

API = 'noemaforge.nec/v1'
DOMAIN = 'NECDomainHeader'
TASK = 'NECTaskHeader'
MAX_REVISIONS = 4096
MAX_HISTORY_BYTES = 32 * 1024 * 1024
_NAMESPACE = re.compile(r'[a-z0-9][a-z0-9._-]{0,62}')
_ID = re.compile(r'[a-z0-9][a-z0-9._-]{0,62}:[a-z0-9][a-z0-9._-]{0,95}')
_SHA = re.compile(r'[0-9a-f]{64}')
_LANG = re.compile(r'[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,6}')
_COMMON = frozenset('apiVersion kind domain_id domain_title owner_namespace author_ref header_revision objective tags aliases language scope_ref policy_epoch visibility'.split())
_OPTIONAL = frozenset(('related_refs', 'supersedes_header_sha256'))


def _matches(value, pattern):
    return type(value) is str and pattern.fullmatch(value) is not None


def _title(value):
    return (type(value) is str and 0 < len(value) <= 256 and value == value.strip()
            and any(unicodedata.category(c)[0] in 'LNSP' for c in value)
            and not any(unicodedata.category(c) in ('Cc', 'Cf', 'Cs') for c in value))


def search_key(value):
    """Search projection only; never used as identity or canonical hash input."""
    require(type(value) is str and len(value) <= 4096, 'NEC_SEARCH_INPUT')
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def validate_header(header):
    """Strict subset of the v1 JSON Schema with canonical/semantic constraints."""
    canonical_bytes(header)
    require(type(header) is dict and _COMMON <= header.keys(), 'NEC_HEADER_FIELDS')
    kind = header['kind']
    require(header['apiVersion'] == API and kind in (DOMAIN, TASK), 'NEC_HEADER_KIND')
    required = _COMMON | (frozenset(('task_id', 'task_title')) if kind == TASK else frozenset())
    parent = 'parent_task_id' if kind == TASK else 'parent_domain_id'
    require(required <= header.keys() <= required | _OPTIONAL | {parent}, 'NEC_HEADER_FIELDS')
    for key in ('domain_id', 'author_ref', 'scope_ref', 'task_id', parent):
        if key in header:
            require(_matches(header[key], _ID), 'NEC_HEADER_ID')
    namespace = header['owner_namespace']
    entity_id = header['task_id'] if kind == TASK else header['domain_id']
    require(_matches(namespace, _NAMESPACE) and entity_id.split(':', 1)[0] == namespace,
            'NEC_OWNER_NAMESPACE')
    for key in ('domain_title', 'task_title'):
        if key in header:
            require(_title(header[key]), 'NEC_HEADER_TITLE')
    objective = header['objective']
    require(type(objective) is str and 0 < len(objective) <= 4096 and bool(objective.strip()), 'NEC_HEADER_OBJECTIVE')
    for key in ('tags', 'aliases'):
        values = header[key]
        require(type(values) is list and len(values) <= 32 and all(_title(v) for v in values), 'NEC_HEADER_LABELS')
        normalized = [search_key(v) for v in values]
        require(len(set(normalized)) == len(normalized), 'NEC_HEADER_DUPLICATE_LABEL')
    require(_matches(header['language'], _LANG), 'NEC_HEADER_LANGUAGE')
    require(_matches(header['policy_epoch'], _SHA) and header['visibility'] in ('local', 'shared'), 'NEC_HEADER_POLICY')
    rev = header['header_revision']
    require(type(rev) is int and 1 <= rev <= MAX_INTEGER, 'NEC_HEADER_REVISION')
    require(('supersedes_header_sha256' not in header) if rev == 1 else
            _matches(header.get('supersedes_header_sha256'), _SHA), 'NEC_HEADER_PREDECESSOR')
    refs = header.get('related_refs', [])
    require(type(refs) is list and len(refs) <= 128, 'NEC_HEADER_REFERENCES')
    seen = set()
    for ref in refs:
        require(type(ref) is dict and ref.keys() == {'kind', 'id'} and
                ref['kind'] in ('domain', 'task', 'block', 'artifact', 'review') and
                _matches(ref['id'], _ID), 'NEC_HEADER_REFERENCES')
        key = (ref['kind'], ref['id'])
        require(key not in seen, 'NEC_HEADER_DUPLICATE_REFERENCE')
        seen.add(key)
    return kind, entity_id


class DiscoveryProjection:
    """Replay ordered, already authorized headers. Single caller; no persistence.

    Historical domain titles remain valid as-of task creation. Cross-domain task
    hierarchy is not supported in v1; use typed related_refs instead. Non-parent
    related refs are syntax checked only, never implicitly trusted or resolved.
    """
    def __init__(self):
        self._current = {}
        self._history = []
        self._history_bytes = 0

    def get(self, kind, entity_id):
        raw = self._current.get((kind, entity_id))
        return None if raw is None else parse_canonical(raw)

    def _check_parent(self, key, header):
        kind, entity_id = key
        field = 'parent_task_id' if kind == TASK else 'parent_domain_id'
        parent = header.get(field)
        seen = {entity_id}
        while parent is not None:
            require(parent not in seen, 'NEC_HEADER_PARENT_CYCLE')
            seen.add(parent)
            ancestor = self.get(kind, parent)
            require(ancestor is not None, 'NEC_HEADER_PARENT_MISSING')
            if kind == TASK:
                require(ancestor['domain_id'] == header['domain_id'], 'NEC_HEADER_PARENT_DOMAIN')
            parent = ancestor.get(field)

    def append(self, header):
        raw = canonical_bytes(header)
        frozen = parse_canonical(raw)
        key = validate_header(frozen)
        kind, entity_id = key
        previous = self.get(kind, entity_id)
        if previous is None:
            require(frozen['header_revision'] == 1, 'NEC_HEADER_REVISION_GAP')
        else:
            require(frozen['header_revision'] == previous['header_revision'] + 1, 'NEC_HEADER_REVISION_GAP')
            require(frozen['supersedes_header_sha256'] == digest('discovery-header', previous), 'NEC_HEADER_PREDECESSOR')
            require(all(frozen[k] == previous[k] for k in ('domain_id', 'owner_namespace')), 'NEC_HEADER_IDENTITY_DRIFT')
        if kind == TASK:
            domain = self.get(DOMAIN, frozen['domain_id'])
            require(domain is not None, 'NEC_HEADER_DOMAIN_MISSING')
            require(frozen['domain_title'] == domain['domain_title'], 'NEC_HEADER_DOMAIN_TITLE_DRIFT')
        self._check_parent(key, frozen)
        require(len(self._history) < MAX_REVISIONS and self._history_bytes + len(raw) <= MAX_HISTORY_BYTES,
                'NEC_HEADER_HISTORY_LIMIT')
        result = digest('discovery-header', frozen)
        self._current[key] = raw
        self._history.append((key, raw))
        self._history_bytes += len(raw)
        return result

    def history(self, kind, entity_id):
        return tuple(parse_canonical(raw) for key, raw in self._history if key == (kind, entity_id))
