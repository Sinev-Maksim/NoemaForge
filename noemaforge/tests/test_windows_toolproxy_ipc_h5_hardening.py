"""Additional H5 regressions; original recovered tests stay byte-identical."""
import json
import struct
import time
import unittest
from unittest import mock
import windows_toolproxy_ipc as m


def raw(payload):
    return struct.pack('>4sBBI', m.FRAME_MAGIC, m.FRAME_VERSION, m.FRAME_FLAGS, len(payload)) + payload


class H5HardeningTests(unittest.TestCase):
    def test_string_size_matches_encoder_all_control_chars_and_unicode(self):
        samples = ['', ''.join(chr(i) for i in range(128)), 'é€😀', '\\"\n\x00', '\u2028\u2029', chr(0x10ffff)]
        for value in samples:
            with self.subTest(value=repr(value)):
                expected = len(json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8'))
                self.assertEqual(m._json_string_size(value, expected, None), expected)
                with self.assertRaises(m.FrameTooLarge):
                    m._json_string_size(value, expected - 1, None)

    def test_control_expansion_rejected_without_encoder(self):
        with mock.patch.object(json.encoder, 'encode_basestring', side_effect=AssertionError('escape')):
            with self.assertRaises(m.FrameTooLarge):
                m.encode_frame({'a': '\x00' * 200}, max_payload_bytes=256)

    def test_string_walk_checks_deadline_mid_value(self):
        with mock.patch.object(m.time, 'monotonic', side_effect=[0, 0, 2]):
            with self.assertRaises(m.IpcTimeout):
                m._json_string_size('a' * 1000, 2000, 1)

    def test_surrogate_rejection_symmetric_for_keys_and_values(self):
        for value, payload in [({'a': '\ud800'}, b'{"a":"\\ud800"}'), ({'\udfff': 1}, b'{"\\udfff":1}'), ({'a':['\udfff']}, b'{"a":["\\udfff"]}')]:
            with self.subTest(payload=payload):
                for fn in (lambda: m.encode_frame(value), lambda: m.decode_frame(raw(payload))):
                    with self.assertRaises(m.FrameError) as cm:
                        fn()
                    self.assertEqual(cm.exception.code, 'FRAME_BAD_JSON')

    def test_valid_surrogate_pair_and_quoted_brackets(self):
        payload = b'{"a":"\\ud83d\\ude00","b":"[{}]\\\"[\\\\]"}'
        value = m.decode_frame(raw(payload))
        self.assertEqual(value['a'], '😀')
        self.assertEqual(m.decode_frame(m.encode_frame(value)), value)

    def test_wire_depth_checked_before_parser(self):
        payload = b'{"a":' + b'[' * 5000 + b']' * 5000 + b'}'
        with mock.patch.object(json, 'loads', side_effect=AssertionError('parser reached')):
            with self.assertRaises(m.FrameError):
                m.decode_frame(raw(payload))

    def test_subclasses_cannot_supply_unchecked_serialization(self):
        class BadDict(dict):
            def items(self): raise AssertionError('custom items')
            def get(self, *args): raise AssertionError('custom get')
        class BadList(list):
            def __iter__(self): raise AssertionError('custom iter')
        class BadFloat(float):
            def __float__(self): raise AssertionError('custom float')
        class BadStr(str):
            def __str__(self): raise AssertionError('custom str')
        for value in (BadDict(a=1), BadList([1]), BadFloat(1), BadStr('a')):
            with self.subTest(kind=type(value).__name__), self.assertRaises(m.FrameError):
                m.encode_frame({'a': value})

    def test_huge_timeout_and_subclass_typed_rejection(self):
        class BadInt(int):
            def __float__(self): raise AssertionError('custom float')
        for value in (1 << 100000, BadInt(1)):
            with self.assertRaises(m.IpcConfigError):
                m.validate_timeout(value)
        with self.assertRaises(m.IpcConfigError):
            m.validate_max_bytes(BadInt(1024))

    def test_valid_non_ascii_byte_budget_boundary(self):
        data = {'a': '😀' * 62}
        payload = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
        self.assertEqual(len(payload), 256)
        self.assertEqual(m.decode_frame(m.encode_frame(data, max_payload_bytes=256), max_payload_bytes=256), data)
        with self.assertRaises(m.FrameTooLarge):
            m.encode_frame({'a': '😀' * 63}, max_payload_bytes=256)

    def test_bad_wire_never_yields_authorized_result(self):
        resp = m.handle_request_frame(raw(b'{"action":"fs.read","args":{"a":"\\ud800"}}'))
        self.assertIs(resp['authorized'], False)
        self.assertEqual(resp['code'], 'FRAME_BAD_JSON')
        self.assertEqual(resp['error_class'], 'error')
        self.assertEqual(m.validate_response(resp), resp)
