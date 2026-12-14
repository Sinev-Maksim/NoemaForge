"""NEC v1 candidate canonical JSON and domain-separated hashes; no I/O or authority."""
import hashlib
import json
import unicodedata

MAX_BYTES = 1_048_576
MAX_DEPTH = 32
MAX_NODES = 100_000
MAX_INTEGER = 2**53 - 1
DOMAINS = frozenset(('discovery-header', 'event', 'block', 'review', 'signature-input'))


def require(condition, code):
    if not condition:
        raise ValueError(code)


def _check(value):
    nodes = 0
    text_size = 0

    def visit(item, depth):
        nonlocal nodes, text_size
        nodes += 1
        require(nodes <= MAX_NODES and depth <= MAX_DEPTH, 'NEC_CANONICAL_LIMIT')
        typ = type(item)
        if typ is str:
            require(len(item) <= MAX_BYTES, 'NEC_CANONICAL_LIMIT')
            require(not any(0xD800 <= ord(c) <= 0xDFFF for c in item), 'NEC_UNICODE_SURROGATE')
            require(unicodedata.normalize('NFC', item) == item, 'NEC_UNICODE_NOT_NFC')
            text_size += len(item)
            require(text_size <= MAX_BYTES, 'NEC_CANONICAL_LIMIT')
        elif typ is int:
            require(-MAX_INTEGER <= item <= MAX_INTEGER, 'NEC_INTEGER_RANGE')
        elif typ is bool or item is None:
            pass
        elif typ is list:
            require(len(item) <= MAX_NODES, 'NEC_CANONICAL_LIMIT')
            for child in item:
                visit(child, depth + 1)
        elif typ is dict:
            require(len(item) <= MAX_NODES, 'NEC_CANONICAL_LIMIT')
            for key, child in item.items():
                require(type(key) is str, 'NEC_OBJECT_KEY')
                visit(key, depth + 1)
                visit(child, depth + 1)
        else:
            raise ValueError('NEC_CANONICAL_TYPE')

    visit(value, 0)


def canonical_bytes(value):
    """ASCII JSON, code-point key order, NFC inputs, safe integers, no floats."""
    _check(value)
    raw = json.dumps(value, ensure_ascii=True, sort_keys=True,
                     separators=(',', ':'), allow_nan=False).encode('ascii')
    require(len(raw) <= MAX_BYTES, 'NEC_CANONICAL_LIMIT')
    return raw


def parse_canonical(raw):
    """Only exact canonical byte representations are accepted at this boundary."""
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, 'NEC_CANONICAL_LIMIT')

    def pairs(items):
        obj = {}
        for key, value in items:
            require(key not in obj, 'NEC_DUPLICATE_KEY')
            obj[key] = value
        return obj

    def reject_number(_):
        raise ValueError('NEC_CANONICAL_TYPE')

    try:
        value = json.loads(raw.decode('ascii'), object_pairs_hook=pairs,
                           parse_float=reject_number, parse_constant=reject_number)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError('NEC_CANONICAL_PARSE') from exc
    require(canonical_bytes(value) == raw, 'NEC_NONCANONICAL_BYTES')
    return value


def digest(domain, value):
    require(type(domain) is str and domain in DOMAINS, 'NEC_HASH_DOMAIN')
    prefix = b'NoemaForge.NEC.v1\0' + domain.encode('ascii') + b'\0'
    return hashlib.sha256(prefix + canonical_bytes(value)).hexdigest()
