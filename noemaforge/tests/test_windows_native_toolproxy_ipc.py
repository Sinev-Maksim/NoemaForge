"""Fail-closed tests for the Windows-native ToolProxy IPC adapter (first slice).

Pure framing/authorization tests run everywhere. Handshake/timeout tests use
multiprocessing.Pipe() (named pipes on Windows, socketpair elsewhere). Real
AF_PIPE server tests run only on native Windows; skips are not target evidence.
"""
from __future__ import annotations

import ast
import json
import multiprocessing
import pathlib
import struct
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
import windows_toolproxy_ipc as m

SRC = pathlib.Path(m.__file__).resolve()
SECRET_TOKEN = "nf-cap-SECRET-DO-NOT-ECHO-7f3a"
# Shape of a caps.py bearer token: "<uuid4 token_id>.<urlsafe-b64 secret>".
# It passes the old client trace_id alphabet, so it must never be echoed.
TOKEN_SHAPED_TRACE = "0f8e7d6c-5b4a-4321-8fed-cba987654321.Zm9vYmFy_c2VjcmV0-dG9rZW4xMjM0NTY3"
UUID4_RE = r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"


def _envelope(action: str = "fs.read", **meta_overrides):
    meta = {"role": "worker", "project_id": "p", "run_id": "r", "stream_id": "s1", "trace_id": "trace-1"}
    meta.update(meta_overrides)
    return {"token": SECRET_TOKEN, "action": action, "args": {"path": "x"}, "meta": meta}


def _raw_frame(payload: bytes, *, magic=m.FRAME_MAGIC, version=m.FRAME_VERSION, flags=m.FRAME_FLAGS, length=None):
    n = len(payload) if length is None else length
    return struct.pack(">4sBBI", magic, version, flags, n) + payload


def _disable_int_str_limit(test):
    """Model an interpreter with the int<->str digit limit disabled (restored on cleanup)."""
    if not hasattr(sys, "set_int_max_str_digits"):
        test.skipTest("interpreter has no int/str digit limit")
    old = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(0)
    test.addCleanup(sys.set_int_max_str_digits, old)


def _nested(k):
    """{"a": <k nested lists>} -- innermost list sits at node depth k."""
    x = []
    for _ in range(k - 1):
        x = [x]
    return {"a": x}


# ---------------------------------------------------------------------------
# Framing
# ---------------------------------------------------------------------------
class FramingTests(unittest.TestCase):
    def test_roundtrip(self):
        env = _envelope()
        frame = m.encode_frame(env)
        self.assertEqual(frame[:4], b"NFTP")
        self.assertEqual(len(frame), m.FRAME_HEADER_LEN + struct.unpack(">I", frame[6:10])[0])
        self.assertEqual(m.decode_frame(frame), env)

    def test_encode_rejects_oversize_before_transport(self):
        env = {"action": "fs.read", "args": {"blob": "a" * 2000}}
        with self.assertRaises(m.FrameTooLarge):
            m.encode_frame(env, max_payload_bytes=1024)

    def test_encode_aborts_before_full_serialization(self):
        consumed = []

        class CountingList(list):
            def __iter__(self):
                for i, v in enumerate(list.__iter__(self)):
                    consumed.append(i)
                    yield v

        big = CountingList(["a" * 100] * 10_000)
        with self.assertRaises(m.FrameTooLarge):
            m.encode_frame({"args": big}, max_payload_bytes=1024)
        self.assertLess(len(consumed), 100, "encoder must stop once the byte budget is exceeded")

    def test_single_huge_string_rejected_without_escaping(self):
        # One oversized value/key must be rejected from its length alone,
        # before iterencode escapes it as a single chunk.
        huge = "\x00" * 5_000_000
        with mock.patch.object(json.JSONEncoder, "iterencode", side_effect=AssertionError("escaped")), \
                mock.patch.object(json.encoder, "encode_basestring", side_effect=AssertionError("escaped")):
            for obj in ({"args": {"b": huge}}, {huge: 1}):
                with self.subTest(key=len(next(iter(obj)))), self.assertRaises(m.FrameTooLarge):
                    m.encode_frame(obj, max_payload_bytes=1024)

    def test_bounded_size_matches_compact_json(self):
        obj = {"a": [1, 2.5, None, True, False, "é\"\n"], "b": {"c": ""}, "d": -7}
        exact = len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        self.assertEqual(m._bounded_json_size(obj, m.HARD_MAX_REQUEST_BYTES), exact)

    def test_encode_multibyte_budget_is_bytes(self):
        with self.assertRaises(m.FrameTooLarge):
            m.encode_frame({"x": "é" * 600}, max_payload_bytes=1024)  # 1200 UTF-8 bytes

    def test_encode_rejects_non_object_and_nan(self):
        with self.assertRaises(m.FrameError):
            m.encode_frame([1, 2])  # type: ignore[arg-type]
        with self.assertRaises(m.FrameError) as cm:
            m.encode_frame({"x": float("nan")})
        self.assertEqual(cm.exception.code, "FRAME_BAD_JSON")

    def test_decode_negative_cases(self):
        good = json.dumps({"a": 1}).encode()
        cases = [
            (b"NFT", "FRAME_TRUNCATED"),
            (_raw_frame(good, magic=b"XXXX"), "FRAME_BAD_MAGIC"),
            (_raw_frame(good, version=2), "FRAME_BAD_VERSION"),
            (_raw_frame(good, flags=1), "FRAME_BAD_FLAGS"),
            (_raw_frame(good, length=len(good) + 5), "FRAME_LENGTH_MISMATCH"),
            (_raw_frame(good, length=len(good) - 1), "FRAME_LENGTH_MISMATCH"),
            (_raw_frame(good) + b"trailing", "FRAME_LENGTH_MISMATCH"),
            (_raw_frame(b"\xff\xfe{}"), "FRAME_BAD_UTF8"),
            (_raw_frame(b"{not json"), "FRAME_BAD_JSON"),
            (_raw_frame(b'{"a":1,"a":2}'), "FRAME_BAD_JSON"),
            (_raw_frame(b'{"a":NaN}'), "FRAME_BAD_JSON"),
            (_raw_frame(b'{"a":Infinity}'), "FRAME_BAD_JSON"),
            (_raw_frame(b"[1,2]"), "FRAME_NOT_OBJECT"),
            (_raw_frame(b'"str"'), "FRAME_NOT_OBJECT"),
        ]
        for frame, code in cases:
            with self.subTest(code=code, frame=frame[:20]):
                with self.assertRaises(m.FrameError) as cm:
                    m.decode_frame(frame)
                self.assertEqual(cm.exception.code, code)

    def test_declared_length_bounded_before_parse(self):
        # Header claims more than the limit; payload must not be parsed at all.
        frame = _raw_frame(b"{}", length=m.HARD_MAX_REQUEST_BYTES + 1)
        with self.assertRaises(m.FrameTooLarge):
            m.decode_frame(frame)
        frame = _raw_frame(b"{}", length=5000)
        with self.assertRaises(m.FrameTooLarge):
            m.decode_frame(frame, max_payload_bytes=1024)

    def test_deep_nesting_fails_closed(self):
        payload = b"[" * 200_000 + b"]" * 200_000
        frame = _raw_frame(payload)
        with self.assertRaises(m.FrameError) as cm:
            m.decode_frame(frame, max_payload_bytes=m.HARD_MAX_REQUEST_BYTES)
        self.assertEqual(cm.exception.code, "FRAME_BAD_JSON")

    # --- B4: symmetric JSON decode policy ----------------------------------
    def test_decode_rejects_exponent_overflow_and_non_finite(self):
        for payload in (b'{"a":1e10000}', b'{"a":-1e10000}', b'{"a":1E400}', b'{"a":[0.5,1e999]}',
                        b'{"a":{"b":-2.5e309}}', b'{"a":NaN}', b'{"a":Infinity}', b'{"a":-Infinity}'):
            with self.subTest(payload=payload), self.assertRaises(m.FrameError) as cm:
                m.decode_frame(_raw_frame(payload))
            self.assertEqual(cm.exception.code, "FRAME_BAD_JSON")

    def test_nesting_limit_is_symmetric(self):
        limit = m._MAX_JSON_DEPTH

        def raw(k):
            return _raw_frame(b'{"a":' + b"[" * k + b"]" * k + b"}")

        # Bounded valid JSON at the limit is preserved on both sides.
        self.assertEqual(m.decode_frame(raw(limit)), _nested(limit))
        self.assertEqual(m.decode_frame(m.encode_frame(_nested(limit))), _nested(limit))
        for k in (limit + 1, limit + 50, 900):
            with self.subTest(k=k), self.assertRaises(m.FrameError) as cm:
                m.decode_frame(raw(k))
            self.assertEqual(cm.exception.code, "FRAME_BAD_JSON")
        with self.assertRaises(m.FrameError) as cm:
            m.encode_frame(_nested(limit + 1))
        self.assertEqual(cm.exception.code, "FRAME_BAD_JSON")
        # A scalar one level below the deepest allowed container is also rejected.
        with self.assertRaises(m.FrameError) as cm:
            m.decode_frame(_raw_frame(b'{"a":' + b"[" * limit + b"1" + b"]" * limit + b"}"))
        self.assertEqual(cm.exception.code, "FRAME_BAD_JSON")

    def test_decode_preserves_bounded_valid_numbers(self):
        big = "9" * m._MAX_INT_DIGITS
        payload = ('{"f":1e308,"g":-0.0,"h":1e-10000,"i":%s,"j":-%s,"k":2.5E3,"l":0}' % (big, big)).encode()
        obj = m.decode_frame(_raw_frame(payload), max_payload_bytes=m.HARD_MAX_REQUEST_BYTES)
        self.assertEqual(obj["f"], 1e308)
        self.assertEqual(obj["h"], 0.0)
        self.assertEqual(obj["k"], 2500.0)
        self.assertEqual(obj["i"], int(big))
        self.assertEqual(obj["j"], -int(big))
        self.assertEqual(obj["l"], 0)

    def test_int_digit_cap_symmetric_and_independent_of_interpreter_limit(self):
        _disable_int_str_limit(self)
        over = "9" * (m._MAX_INT_DIGITS + 1)
        for payload in (('{"a":%s}' % over).encode(), ('{"a":-%s}' % over).encode()):
            with self.subTest(n=len(payload)), self.assertRaises(m.FrameError) as cm:
                m.decode_frame(_raw_frame(payload))
            self.assertEqual(cm.exception.code, "FRAME_BAD_JSON")
        with self.assertRaises(m.FrameError) as cm:
            m.encode_frame({"a": int(over)})
        self.assertEqual(cm.exception.code, "FRAME_BAD_JSON")

    def test_server_maps_overflow_and_nesting_in_args_to_bad_json_not_deny(self):
        payloads = (
            b'{"action":"fs.read","args":{"x":1e10000},"meta":{"stream_id":"s"}}',
            b'{"action":"exec.run","args":{"x":-1e999},"meta":{"stream_id":"s"}}',
            b'{"action":"fs.read","args":{"x":' + b"[" * 150 + b"]" * 150 + b'},"meta":{"stream_id":"s"}}',
        )
        for payload in payloads:
            with self.subTest(payload=payload[:40]):
                resp = m.handle_request_frame(_raw_frame(payload))
                self.assertEqual(resp["error_class"], "error")
                self.assertEqual(resp["code"], "FRAME_BAD_JSON")
                self.assertIs(resp["authorized"], False)
                self.assertIs(m.validate_response(resp), resp)

    # --- B3: bound preprocessing before allocation/conversion --------------
    def test_huge_int_rejected_by_bit_length_before_decimal_conversion(self):
        _disable_int_str_limit(self)

        class NoRepr(int):
            def __repr__(self):
                raise AssertionError("converted")

            def bit_length(self):  # must not be trusted
                return 1

        for value in (1 << 5_000_000, -(1 << 5_000_000), NoRepr(1 << 100_000)):
            with self.subTest(bits=int.bit_length(value)):
                t0 = time.monotonic()
                # FrameTooLarge (not FRAME_BAD_JSON from a ValueError) proves no conversion ran.
                with self.assertRaises(m.FrameTooLarge):
                    m._bounded_json_size({"a": value}, 1024)
                self.assertLess(time.monotonic() - t0, 1.0)

    def test_int_digit_lower_bound_never_overestimates(self):
        for k in list(range(0, 64)) + [100, 1000, 4000]:  # str() stays under the default digit limit
            for n in {10 ** k, 10 ** k - 1, 2 ** k, 2 ** k - 1, 10 ** k + 1}:
                if n <= 0:
                    continue
                with self.subTest(n_bits=n.bit_length()):
                    self.assertLessEqual(m._int_min_decimal_digits(n.bit_length()), len(str(n)))
        self.assertEqual(m._bounded_json_size({"a": -12345}, 1024),
                         len(json.dumps({"a": -12345}, separators=(",", ":"))))

    def test_oversized_container_rejected_before_iteration(self):
        sentinel = object()  # FRAME_BAD_JSON if ever visited
        cases = (
            [sentinel] * 2000,
            tuple([sentinel] * 2000),
            {str(i): sentinel for i in range(300)},
        )
        for obj in cases:
            with self.subTest(kind=type(obj).__name__), self.assertRaises(m.FrameTooLarge):
                m._bounded_json_size({"a": obj}, 1024)

        class ShortList(list):
            def __len__(self):
                return 0

            def __iter__(self):
                raise AssertionError("subclass iteration must not be trusted")

        with self.assertRaises(m.FrameTooLarge):
            m._bounded_json_size({"a": ShortList([sentinel] * 2000)}, 1024)

    def test_single_huge_string_subclass_cannot_underreport_length(self):
        class ShortStr(str):
            def __len__(self):
                return 0

        with mock.patch.object(json.encoder, "encode_basestring", side_effect=AssertionError("escaped")), \
                self.assertRaises(m.FrameTooLarge):
            m._bounded_json_size({"a": ShortStr("x" * 5_000_000)}, 1024)

    def test_preprocessing_honours_monotonic_deadline(self):
        with self.assertRaises(m.IpcTimeout):
            m._bounded_json_size({"a": [1, 2, 3]}, 1024, deadline=time.monotonic() - 1.0)
        self.assertGreater(m._bounded_json_size({"a": [1]}, 1024, deadline=time.monotonic() + 5.0), 0)

    def test_authkey_exact_length_checked_before_copy(self):
        class LyingKey(bytearray):
            def __len__(self):
                return m.AUTHKEY_BYTES

        for bad in (b"k" * 31, b"k" * 33, bytearray(b"k" * 10_000_000), memoryview(b"k" * 32),
                    "k" * 32, None, LyingKey(b"k" * 1_000_000)):
            with self.subTest(kind=type(bad).__name__), self.assertRaises(m.IpcConfigError):
                m._validate_authkey(bad)
        self.assertEqual(m._validate_authkey(bytearray(b"k" * 32)), b"k" * 32)
        self.assertIs(type(m._validate_authkey(bytearray(b"k" * 32))), bytes)

    def test_limit_validation(self):
        for bad in (True, 0, m.MIN_REQUEST_BYTES - 1, m.HARD_MAX_REQUEST_BYTES + 1, 1.5, "1024", None):
            with self.subTest(bad=bad), self.assertRaises(m.IpcConfigError):
                m.validate_max_bytes(bad)
        self.assertEqual(m.validate_max_bytes(m.MIN_REQUEST_BYTES), m.MIN_REQUEST_BYTES)
        self.assertEqual(m.validate_max_bytes(m.HARD_MAX_REQUEST_BYTES), m.HARD_MAX_REQUEST_BYTES)
        for bad in (0, -1, float("nan"), float("inf"), m.MAX_TIMEOUT + 1, True, "1"):
            with self.subTest(bad=bad), self.assertRaises(m.IpcConfigError):
                m.validate_timeout(bad)
        self.assertEqual(m.validate_timeout(0.5), 0.5)


# ---------------------------------------------------------------------------
# Authorization (typed, fail-closed)
# ---------------------------------------------------------------------------
class AuthorizationTests(unittest.TestCase):
    def test_state_enum_has_no_allow_member(self):
        names = {s.name for s in m.AuthorizationState}
        self.assertEqual(names, {"BLOCKED"})

    def test_default_evidence_blocks_with_all_reasons(self):
        d = m.evaluate_authorization()
        self.assertEqual(d.state, m.AuthorizationState.BLOCKED)
        self.assertFalse(d.authorized)
        for b in (
            m.AuthorizationBlocker.NATIVE_WINDOWS_REQUIRED,
            m.AuthorizationBlocker.PIPE_DACL_UNATTESTED,
            m.AuthorizationBlocker.PEER_IDENTITY_UNATTESTED,
            m.AuthorizationBlocker.CAPABILITY_TOKEN_UNVERIFIED,
            m.AuthorizationBlocker.CONTRACT_EPOCH_UNATTESTED,
            m.AuthorizationBlocker.RESOURCE_LEASE_UNATTESTED,
            m.AuthorizationBlocker.SANDBOX_UNATTESTED,
            m.AuthorizationBlocker.PRIVILEGED_BINDING_DISABLED,
        ):
            self.assertIn(b, d.blockers)

    def test_full_evidence_still_cannot_authorize(self):
        ev = m.AuthorizationEvidence(*([True] * 7))
        d = m.evaluate_authorization(ev)
        self.assertFalse(d.authorized)
        self.assertEqual(d.blockers, (m.AuthorizationBlocker.PRIVILEGED_BINDING_DISABLED,))
        self.assertEqual(d.to_dict()["authorization_state"], "BLOCKED")
        self.assertIs(d.to_dict()["authorized"], False)

    def test_truthy_non_bool_is_unattested(self):
        ev = m.AuthorizationEvidence(native_windows="yes", pipe_dacl_attested=1)  # type: ignore[arg-type]
        d = m.evaluate_authorization(ev)
        self.assertIn(m.AuthorizationBlocker.NATIVE_WINDOWS_REQUIRED, d.blockers)
        self.assertIn(m.AuthorizationBlocker.PIPE_DACL_UNATTESTED, d.blockers)

    def test_wrong_evidence_type_is_default(self):
        d = m.evaluate_authorization({"pipe_dacl_attested": True})  # type: ignore[arg-type]
        self.assertIn(m.AuthorizationBlocker.PIPE_DACL_UNATTESTED, d.blockers)

    def test_exec_run_explicitly_disabled(self):
        d = m.evaluate_authorization(action="exec.run")
        self.assertIn(m.AuthorizationBlocker.EXEC_RUN_DISABLED, d.blockers)

    def test_handle_valid_request_is_denied_without_echo(self):
        resp = m.handle_request_frame(m.encode_frame(_envelope()))
        self.assertIs(resp["ok"], False)
        self.assertEqual(resp["error_class"], "deny")
        self.assertEqual(resp["code"], "WINDOWS_TOOLPROXY_FAIL_CLOSED")
        # Client trace_id is never echoed; server generates its own uuid4.
        self.assertNotEqual(resp["trace_id"], "trace-1")
        self.assertRegex(resp["trace_id"], UUID4_RE)
        self.assertEqual(resp["authorization_state"], "BLOCKED")
        self.assertIs(m.validate_response(resp), resp)
        blob = json.dumps(resp)
        self.assertNotIn(SECRET_TOKEN, blob)
        self.assertNotIn("args", resp)
        self.assertNotIn("token", resp)

    def test_handle_exec_run_denied(self):
        resp = m.handle_request_frame(m.encode_frame(_envelope("exec.run")))
        self.assertEqual(resp["error_class"], "deny")
        self.assertIn("EXEC_RUN_DISABLED", resp["blockers"])

    def test_missing_stream_matches_core_reason(self):
        resp = m.handle_request_frame(m.encode_frame(_envelope(stream_id="")))
        self.assertEqual(resp["code"], "missing_stream_id")
        self.assertEqual(resp["error_class"], "deny")

    def test_malformed_envelopes_are_typed_errors(self):
        cases = [
            ({"action": "fs.read", "extra": 1}, "ENVELOPE_UNKNOWN_KEY"),
            ({"action": "fs.read", "token": 5}, "ENVELOPE_BAD_TOKEN_TYPE"),
            ({"action": "../etc"}, "ENVELOPE_BAD_ACTION"),
            ({"action": ""}, "ENVELOPE_BAD_ACTION"),
            ({"action": "fs.read\n"}, "ENVELOPE_BAD_ACTION"),
            ({}, "ENVELOPE_BAD_ACTION"),
            ({"action": "fs.read", "args": []}, "ENVELOPE_BAD_ARGS"),
            ({"action": "fs.read", "meta": "x"}, "ENVELOPE_BAD_META"),
            ({"action": "fs.read", "meta": {"stream_id": 1}}, "ENVELOPE_BAD_META"),
        ]
        for env, code in cases:
            with self.subTest(code=code):
                resp = m.handle_request_frame(m.encode_frame(env))
                self.assertEqual(resp["error_class"], "error")
                self.assertEqual(resp["code"], code)
                self.assertIs(resp["ok"], False)
                self.assertIs(m.validate_response(resp), resp)

    def test_bad_frame_is_typed_error(self):
        resp = m.handle_request_frame(b"garbage-bytes")
        self.assertEqual(resp["error_class"], "error")
        self.assertEqual(resp["code"], "FRAME_BAD_MAGIC")
        self.assertIs(m.validate_response(resp), resp)

    def test_every_server_variant_passes_validator(self):
        frames = [m.encode_frame(_envelope()), m.encode_frame(_envelope("exec.run")),
                  m.encode_frame(_envelope(stream_id="")), m.encode_frame(_envelope("exec.run", stream_id="")),
                  b"NFT", _raw_frame(b"{}", length=m.HARD_MAX_REQUEST_BYTES + 1)]
        for frame in frames:
            with self.subTest(frame=frame[:12]):
                resp = m.handle_request_frame(frame)
                self.assertIs(m.validate_response(resp), resp)

    def test_unsafe_trace_id_replaced(self):
        resp = m.handle_request_frame(m.encode_frame(_envelope(trace_id="bad id\n<script>")))
        self.assertNotIn("<script>", resp["trace_id"])
        self.assertRegex(resp["trace_id"], r"^[0-9a-f-]{36}$")

    def test_token_shaped_trace_id_never_echoed(self):
        for action in ("fs.read", "exec.run"):
            with self.subTest(action=action):
                resp = m.handle_request_frame(m.encode_frame(_envelope(action, trace_id=TOKEN_SHAPED_TRACE)))
                self.assertNotIn(TOKEN_SHAPED_TRACE, json.dumps(resp))
                self.assertNotIn("Zm9vYmFy", json.dumps(resp))
                self.assertRegex(resp["trace_id"], UUID4_RE)

    def test_validate_response_rejects_contradictory_or_untyped(self):
        good = m.handle_request_frame(m.encode_frame(_envelope()))
        m.validate_response(dict(good))
        mutations = {
            "ok_true": {"ok": True},
            "ok_truthy": {"ok": 0},
            "authorized_true": {"authorized": True},
            "state_allowed": {"authorization_state": "ALLOWED"},
            "api_version": {"apiVersion": "other/v1"},
            "error_class_ok": {"error_class": "ok"},
            "empty_code": {"code": ""},
            "trace_not_uuid": {"trace_id": TOKEN_SHAPED_TRACE},
            "blockers_empty": {"blockers": []},
            "blockers_unknown": {"blockers": ["PRIVILEGED_BINDING_DISABLED", "ALLOW_ALL"]},
            "blockers_no_binding": {"blockers": ["PIPE_DACL_UNATTESTED"]},
            "blockers_not_list": {"blockers": "PRIVILEGED_BINDING_DISABLED"},
            "blockers_hide_dacl": {"blockers": [b for b in good["blockers"] if b != "PIPE_DACL_UNATTESTED"]},
            "blockers_only_binding": {"blockers": ["PRIVILEGED_BINDING_DISABLED"]},
            "blockers_duplicated": {"blockers": good["blockers"] + ["PRIVILEGED_BINDING_DISABLED"]},
            "code_free_text": {"code": "C:\\secret\\path " + SECRET_TOKEN},
            "code_not_str": {"code": ["WINDOWS_TOOLPROXY_FAIL_CLOSED"]},
            "error_free_text": {"error": "granted"},
            "deny_with_malformed_error": {"error": "malformed_request"},
            "error_class_swapped": {"error_class": "error"},
        }
        for name, patch in mutations.items():
            with self.subTest(name=name):
                bad = dict(good)
                bad.update(patch)
                with self.assertRaises(m.ResponseRejected):
                    m.validate_response(bad)
        extra = dict(good, result={"stdout": "x"})
        with self.assertRaises(m.ResponseRejected):
            m.validate_response(extra)
        missing = dict(good)
        missing.pop("authorized")
        with self.assertRaises(m.ResponseRejected):
            m.validate_response(missing)
        with self.assertRaises(m.ResponseRejected):
            m.validate_response([good])
        # exec.run blocker is only valid on the deny path.
        err = m.handle_request_frame(b"garbage-bytes")
        exec_blockers = m.handle_request_frame(m.encode_frame(_envelope("exec.run")))["blockers"]
        with self.assertRaises(m.ResponseRejected):
            m.validate_response(dict(err, blockers=exec_blockers))
        with self.assertRaises(m.ResponseRejected):
            m.validate_response(dict(err, code="WINDOWS_TOOLPROXY_FAIL_CLOSED"))

    def test_validate_response_binds_blockers_to_sent_action(self):
        base = m.handle_request_frame(m.encode_frame(_envelope()))
        exe = m.handle_request_frame(m.encode_frame(_envelope("exec.run")))
        self.assertIs(m.validate_response(base, action="fs.read"), base)
        self.assertIs(m.validate_response(exe, action="exec.run"), exe)
        with self.assertRaises(m.ResponseRejected):
            m.validate_response(base, action="exec.run")  # missing EXEC_RUN_DISABLED
        with self.assertRaises(m.ResponseRejected):
            m.validate_response(exe, action="fs.read")

    # --- B2: request-bound deny/error evidence ------------------------------
    def test_bound_validation_rejects_every_malformed_reply(self):
        err = m.handle_request_frame(b"garbage-bytes")
        exec_blockers = m.handle_request_frame(m.encode_frame(_envelope("exec.run")))["blockers"]
        self.assertIs(m.validate_response(err), err)  # unbound: server variant still valid
        for action in ("exec.run", "fs.read"):
            for stream in (True, False):
                for variant in (err, dict(err, code="ENVELOPE_BAD_ACTION"), dict(err, blockers=exec_blockers)):
                    with self.subTest(action=action, stream=stream, code=variant["code"]):
                        with self.assertRaises(m.ResponseRejected):
                            m.validate_response(variant, action=action, stream_id_sent=stream)
                        with self.assertRaises(m.ResponseRejected):
                            m.validate_response(variant, action=action)
                        with self.assertRaises(m.ResponseRejected):
                            m.validate_response(variant, stream_id_sent=stream)

    def test_bound_validation_rejects_contradictory_stream_code(self):
        for action in ("fs.read", "exec.run"):
            with_stream = m.handle_request_frame(m.encode_frame(_envelope(action)))
            missing = m.handle_request_frame(m.encode_frame(_envelope(action, stream_id="")))
            with self.subTest(action=action):
                self.assertEqual(with_stream["code"], "WINDOWS_TOOLPROXY_FAIL_CLOSED")
                self.assertEqual(missing["code"], "missing_stream_id")
                self.assertIs(m.validate_response(with_stream, action=action, stream_id_sent=True), with_stream)
                self.assertIs(m.validate_response(missing, action=action, stream_id_sent=False), missing)
                with self.assertRaises(m.ResponseRejected):
                    m.validate_response(missing, action=action, stream_id_sent=True)
                with self.assertRaises(m.ResponseRejected):
                    m.validate_response(with_stream, action=action, stream_id_sent=False)
        # exec.run always needs EXEC_RUN_DISABLED, whatever the stream variant.
        base_missing = m.handle_request_frame(m.encode_frame(_envelope(stream_id="")))
        with self.assertRaises(m.ResponseRejected):
            m.validate_response(base_missing, action="exec.run", stream_id_sent=False)

    def test_bound_validation_rejects_invalid_binding(self):
        good = m.handle_request_frame(m.encode_frame(_envelope()))
        for kw in ({"action": "../x"}, {"action": 5}, {"action": "fs.read\n"},
                   {"action": "fs.read", "stream_id_sent": "yes"},
                   {"action": "fs.read", "stream_id_sent": 1}):
            with self.subTest(kw=kw), self.assertRaises(m.ResponseRejected):
                m.validate_response(good, **kw)

    def test_slice_status_never_attests(self):
        s = m.slice_status()
        self.assertEqual(s["status"], "BLOCKED")
        for key in ("privileged_handler_bound", "exec_run_enabled", "contract_epoch_modified",
                    "toolproxy_windows_acl_attested", "peer_identity_attested",
                    "toolproxy_capability_epoch_lease_attested",
                    "windows_generated_test_sandbox_attested", "native_e2e_attested",
                    "native_runtime_started"):
            self.assertIs(s[key], False, key)
        self.assertEqual(s["model_calls_authorized"], 0)
        self.assertEqual(s["tokens_issued"], 0)


# ---------------------------------------------------------------------------
# Bounded transport + handshake over multiprocessing.Pipe()
# ---------------------------------------------------------------------------
class TransportHelperTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = multiprocessing.Pipe(duplex=True)

    def tearDown(self):
        for c in (self.a, self.b):
            try:
                c.close()
            except OSError:
                pass

    def test_recv_timeout_is_bounded(self):
        t0 = time.monotonic()
        with self.assertRaises(m.IpcTimeout):
            m.recv_bounded(self.b, 512, 0.2)
        self.assertLess(time.monotonic() - t0, 3.0)

    def test_recv_oversize_rejected(self):
        self.a.send_bytes(b"x" * 1000)
        with self.assertRaises(m.FrameTooLarge):
            m.recv_bounded(self.b, 256, 1.0)

    def test_recv_small_bound_defence_in_depth(self):
        # Below the Windows 128-byte first-read size the stdlib may not enforce maxlength.
        self.a.send_bytes(b"y" * 100)
        with self.assertRaises(m.FrameTooLarge):
            m.recv_bounded(self.b, 64, 1.0)

    def test_recv_peer_closed(self):
        self.a.close()
        with self.assertRaises((m.TransportClosed, m.IpcTimeout)):
            m.recv_bounded(self.b, 64, 0.5)

    def test_recv_within_bound(self):
        self.a.send_bytes(b"ok")
        self.assertEqual(m.recv_bounded(self.b, 64, 1.0), b"ok")

    def _run_server_hs(self, key, timeout=2.0):
        result = {}

        def run():
            try:
                m.server_handshake(self.a, key, timeout)
                result["ok"] = True
            except m.WindowsToolProxyIpcError as exc:
                result["err"] = exc
                self.a.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t, result

    def test_mutual_handshake_success(self):
        key = b"k" * 32
        t, result = self._run_server_hs(key)
        m.client_handshake(self.b, key, 2.0)
        t.join(3)
        self.assertTrue(result.get("ok"), result)

    def test_handshake_wrong_key_fails_both_sides(self):
        t, result = self._run_server_hs(b"k" * 32)
        with self.assertRaises(m.HandshakeFailed):
            m.client_handshake(self.b, b"z" * 32, 2.0)
        t.join(3)
        self.assertIsInstance(result.get("err"), m.HandshakeFailed)

    def test_handshake_silent_peer_times_out(self):
        t0 = time.monotonic()
        with self.assertRaises(m.IpcTimeout):
            m.server_handshake(self.a, b"k" * 32, 0.2)
        self.assertLess(time.monotonic() - t0, 3.0)

    def test_handshake_rejects_short_key(self):
        with self.assertRaises(m.IpcConfigError):
            m.server_handshake(self.a, b"short", 1.0)
        with self.assertRaises(m.IpcConfigError):
            m.client_handshake(self.b, b"short", 1.0)

    def test_client_rejects_malformed_challenge(self):
        self.a.send_bytes(b"NOT-A-CHALLENGE")
        with self.assertRaises(m.HandshakeFailed):
            m.client_handshake(self.b, b"k" * 32, 1.0)


# ---------------------------------------------------------------------------
# Client deadline / response validation / bounded stop (scripted fakes)
# ---------------------------------------------------------------------------
class _FakePeer:
    """In-memory Connection stand-in that completes the mutual handshake."""

    def __init__(self, key, response=None, block_send=False):
        self.key = key
        self.nonce_s = b"s" * 32
        self.inbox = [m._HS_CHALLENGE + self.nonce_s]
        self.response = response
        self.block_send = block_send
        self.sends = 0
        self.sent = []
        self.closed = False
        self.released = threading.Event()

    def poll(self, timeout):
        if not self.inbox:
            self.released.wait(timeout)
        return bool(self.inbox)

    def recv_bytes(self, maxlength=None):
        if not self.inbox:
            raise EOFError
        return self.inbox.pop(0)

    def send_bytes(self, data):
        self.sends += 1
        self.sent.append(bytes(data))
        if self.sends == 1:
            nonce_c = bytes(data[-32:])
            self.inbox.append(m._HS_CONFIRM + m._mac(self.key, b"s2c", self.nonce_s, nonce_c))
            return
        if self.block_send:
            self.released.wait(30)
            raise OSError("closed while writing")
        if self.response is not None:
            self.inbox.append(m.encode_frame(self.response, max_payload_bytes=m.DEFAULT_MAX_RESPONSE_BYTES))

    def close(self):
        self.closed = True
        self.released.set()


class ClientDeadlineAndResponseTests(unittest.TestCase):
    KEY = b"k" * 32

    def setUp(self):
        p = mock.patch.object(m, "_is_windows_runtime", return_value=True)
        p.start()
        self.addCleanup(p.stop)

    def _call(self, connect, timeout=2.0, envelope=None, **kw):
        env = _envelope() if envelope is None else envelope
        with mock.patch.object(m, "_pipe_connect", side_effect=connect):
            return m.client_request(m.new_pipe_address(), self.KEY, env, timeout=timeout, platform="win32", **kw)

    @staticmethod
    def _client_threads():
        return [t for t in threading.enumerate() if t.name == "nf-win-toolproxy-ipc-client" and t.is_alive()]

    def _assert_no_client_threads(self, within=1.0):
        end = time.monotonic() + within
        while self._client_threads() and time.monotonic() < end:
            time.sleep(0.02)
        self.assertEqual(self._client_threads(), [], "client worker outlived the deadline")

    def test_valid_typed_deny_accepted(self):
        good = m.handle_request_frame(m.encode_frame(_envelope()))
        peer = _FakePeer(self.KEY, response=good)
        resp = self._call(lambda *a, **k: peer)
        self.assertEqual(resp, good)
        self.assertTrue(peer.closed)

    def test_bearer_token_never_transmitted(self):
        good = m.handle_request_frame(m.encode_frame(_envelope()))
        peer = _FakePeer(self.KEY, response=good)
        self._call(lambda *a, **k: peer)
        wire = b"".join(peer.sent)
        self.assertNotIn(SECRET_TOKEN.encode(), wire)
        request = m.decode_frame(peer.sent[-1])
        self.assertNotIn("token", request)
        self.assertEqual(request["action"], "fs.read")

    def test_token_in_meta_or_args_never_transmitted(self):
        env = _envelope(trace_id=TOKEN_SHAPED_TRACE, role=SECRET_TOKEN, stream_id=SECRET_TOKEN + "-s")
        env["args"] = {"path": SECRET_TOKEN, "nested": [{"k": TOKEN_SHAPED_TRACE}]}
        good = m.handle_request_frame(m.encode_frame(_envelope()))
        peer = _FakePeer(self.KEY, response=good)
        self._call(lambda *a, **k: peer, envelope=env)
        wire = b"".join(peer.sent)
        for secret in (SECRET_TOKEN, TOKEN_SHAPED_TRACE, "Zm9vYmFy"):
            self.assertNotIn(secret.encode(), wire)
        # Exactly the fields the typed deny depends on.
        self.assertEqual(m.decode_frame(peer.sent[-1]),
                         {"action": "fs.read", "meta": {"stream_id": m._STREAM_ID_PRESENT}})

    def test_missing_stream_id_sends_no_meta(self):
        missing = m.handle_request_frame(m.encode_frame(_envelope(stream_id="")))
        peer = _FakePeer(self.KEY, response=missing)
        resp = self._call(lambda *a, **k: peer, envelope=_envelope(stream_id=""))
        self.assertEqual(resp["code"], "missing_stream_id")
        self.assertEqual(m.decode_frame(peer.sent[-1]), {"action": "fs.read"})

    def test_malformed_envelope_rejected_before_connect(self):
        connect = mock.Mock(side_effect=AssertionError("must not connect"))
        for env, code in (({"action": "../x"}, "ENVELOPE_BAD_ACTION"),
                          ({"action": "fs.read", "extra": SECRET_TOKEN}, "ENVELOPE_UNKNOWN_KEY"),
                          ({"action": "fs.read", "args": []}, "ENVELOPE_BAD_ARGS")):
            with self.subTest(code=code), self.assertRaises(m.FrameError) as cm:
                self._call(connect, envelope=env)
            self.assertEqual(cm.exception.code, code)
        connect.assert_not_called()

    def test_single_huge_arg_rejected_before_copy_or_connect(self):
        connect = mock.Mock(side_effect=AssertionError("must not connect"))
        env = {"action": "fs.read", "args": {"blob": "\x00" * 5_000_000}}
        t0 = time.monotonic()
        with mock.patch.object(json.encoder, "encode_basestring", side_effect=AssertionError("escaped")), \
                self.assertRaises(m.FrameTooLarge):
            self._call(connect, envelope=env, max_request_bytes=1024)
        self.assertLess(time.monotonic() - t0, 1.0)
        connect.assert_not_called()

    def test_exec_run_deny_without_exec_blocker_rejected(self):
        base = m.handle_request_frame(m.encode_frame(_envelope()))  # lacks EXEC_RUN_DISABLED
        peer = _FakePeer(self.KEY, response=base)
        with self.assertRaises(m.ResponseRejected):
            self._call(lambda *a, **k: peer, envelope=_envelope("exec.run"))
        exe = m.handle_request_frame(m.encode_frame(_envelope("exec.run")))
        peer = _FakePeer(self.KEY, response=exe)
        resp = self._call(lambda *a, **k: peer, envelope=_envelope("exec.run"))
        self.assertIn("EXEC_RUN_DISABLED", resp["blockers"])

    def test_client_rejects_malformed_reply_to_validated_request(self):
        err = m.handle_request_frame(b"garbage-bytes")  # base blockers, no EXEC_RUN_DISABLED
        for action in ("exec.run", "fs.read"):
            for code in ("FRAME_BAD_JSON", "ENVELOPE_BAD_ACTION", "FRAME_TOO_LARGE"):
                with self.subTest(action=action, code=code):
                    peer = _FakePeer(self.KEY, response=dict(err, code=code))
                    with self.assertRaises(m.ResponseRejected):
                        self._call(lambda *a, **k: peer, envelope=_envelope(action))

    def test_client_binds_deny_code_to_transmitted_stream_id(self):
        for action in ("fs.read", "exec.run"):
            missing = m.handle_request_frame(m.encode_frame(_envelope(action, stream_id="")))
            with_stream = m.handle_request_frame(m.encode_frame(_envelope(action)))
            with self.subTest(action=action, sent="stream_id"):
                peer = _FakePeer(self.KEY, response=missing)
                with self.assertRaises(m.ResponseRejected):
                    self._call(lambda *a, **k: peer, envelope=_envelope(action))
                self.assertEqual(m.decode_frame(peer.sent[-1]).get("meta"), {"stream_id": m._STREAM_ID_PRESENT})
            with self.subTest(action=action, sent="no stream_id"):
                peer = _FakePeer(self.KEY, response=with_stream)
                with self.assertRaises(m.ResponseRejected):
                    self._call(lambda *a, **k: peer, envelope=_envelope(action, stream_id=""))
                self.assertNotIn("meta", m.decode_frame(peer.sent[-1]))

    def test_client_preprocessing_bounded_by_caller_deadline(self):
        seen = {}
        real = m._bounded_json_size

        def spy(obj, budget, _depth=0, *, deadline=None):
            if _depth == 0:
                seen.setdefault("deadline", deadline)
            return real(obj, budget, _depth, deadline=deadline)

        good = m.handle_request_frame(m.encode_frame(_envelope()))
        peer = _FakePeer(self.KEY, response=good)
        t0 = time.monotonic()
        with mock.patch.object(m, "_bounded_json_size", side_effect=spy):
            self._call(lambda *a, **k: peer, timeout=2.0)
        self.assertIsNotNone(seen.get("deadline"))
        self.assertLessEqual(seen["deadline"], t0 + 2.0 + 0.05)

    def test_client_huge_int_rejected_before_conversion_or_connect(self):
        _disable_int_str_limit(self)
        connect = mock.Mock(side_effect=AssertionError("must not connect"))
        env = {"action": "fs.read", "args": {"n": 1 << 4_000_000}}
        t0 = time.monotonic()
        with self.assertRaises(m.FrameTooLarge):
            self._call(connect, envelope=env, max_request_bytes=1024)
        self.assertLess(time.monotonic() - t0, 1.0)
        connect.assert_not_called()

    def test_client_rejects_oversized_or_subclassed_authkey_before_connect(self):
        class LyingKey(bytearray):
            def __len__(self):
                return m.AUTHKEY_BYTES

        connect = mock.Mock(side_effect=AssertionError("must not connect"))
        with mock.patch.object(m, "_pipe_connect", connect):
            for key in (bytearray(10_000_000), LyingKey(b"k" * 1_000_000), b"k" * 33):
                with self.subTest(kind=type(key).__name__), self.assertRaises(m.IpcConfigError):
                    m.client_request(m.new_pipe_address(), key, _envelope(), timeout=2.0, platform="win32")
        connect.assert_not_called()

    def test_connect_receives_caller_deadline_and_cancel(self):
        seen = {}
        good = m.handle_request_frame(m.encode_frame(_envelope()))
        peer = _FakePeer(self.KEY, response=good)

        def connect(address, deadline, cancelled=None):
            seen.update(address=address, deadline=deadline, cancelled=cancelled)
            return peer

        t0 = time.monotonic()
        self._call(connect, timeout=2.0)
        self.assertLessEqual(seen["deadline"], t0 + 2.0 + 0.05)
        self.assertIsInstance(seen["cancelled"], threading.Event)

    def test_contradictory_success_response_is_protocol_error(self):
        good = m.handle_request_frame(m.encode_frame(_envelope("exec.run")))
        for patch in ({"ok": True}, {"authorized": True}, {"authorization_state": "ALLOWED"},
                      {"ok": True, "authorized": True, "authorization_state": "ALLOWED", "blockers": []}):
            with self.subTest(patch=patch):
                peer = _FakePeer(self.KEY, response=dict(good, **patch))
                with self.assertRaises(m.ResponseRejected):
                    self._call(lambda *a, **k: peer, envelope=_envelope("exec.run"))

    def test_pending_connect_bounded_and_no_worker_accumulation(self):
        # Models _pipe_connect: busy pipe polled in slices until deadline/cancel.
        def busy_connect(address, deadline, cancelled=None):
            while time.monotonic() < deadline and not (cancelled and cancelled.is_set()):
                time.sleep(0.01)
            raise m.IpcTimeout(detail="connect deadline exceeded")

        t0 = time.monotonic()
        for _ in range(5):
            with self.assertRaises(m.IpcTimeout):
                self._call(busy_connect, timeout=0.2)
        self.assertLess(time.monotonic() - t0, 4.0)
        # No releasing cleanup: workers must finish on their own.
        self._assert_no_client_threads()

    def test_blocked_send_bounded_and_connection_closed(self):
        peer = _FakePeer(self.KEY, block_send=True)
        self.addCleanup(peer.released.set)
        t0 = time.monotonic()
        with self.assertRaises(m.IpcTimeout):
            self._call(lambda *a, **k: peer, timeout=0.3)
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertTrue(peer.closed, "pending write must be cancelled by closing the connection")
        self._assert_no_client_threads()

    def test_stop_bounded_then_retry_completes_without_wake_client(self):
        srv = m.WindowsToolProxyIpcServer(platform="linux")
        release = threading.Event()
        self.addCleanup(release.set)
        busy = threading.Thread(target=release.wait, args=(30,), daemon=True)
        busy.start()
        srv._thread = busy  # simulate a serving thread stuck past the first deadline
        connect = mock.Mock(side_effect=AssertionError("stop must not open a wake client"))
        with mock.patch.object(m, "_pipe_connect", connect):
            t0 = time.monotonic()
            report = srv.stop(join_timeout=0.4)
            self.assertLess(time.monotonic() - t0, 2.0)
            self.assertFalse(report["clean"])
            self.assertTrue(report["thread_alive"])
            release.set()
            report = srv.stop(join_timeout=2.0)  # retry after timeout must still work
        self.assertTrue(report["clean"], report)
        self.assertFalse(report["thread_alive"])
        connect.assert_not_called()

    def test_serve_passes_stop_event_to_accept(self):
        srv = m.WindowsToolProxyIpcServer(platform="linux")
        seen = []

        class Listener:
            def accept(self, cancelled=None):
                seen.append(cancelled)
                srv._stop.set()
                raise m.TransportClosed(detail="accept cancelled")

            def close(self):
                pass

        srv._listener = Listener()
        t = threading.Thread(target=srv._serve, daemon=True)
        t.start()
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(seen, [srv._stop])
        self.assertNotIn("ACCEPT_FAILED", [r["code"] for r in srv.audit_snapshot()])

    def test_stop_rejects_invalid_join_timeout(self):
        srv = m.WindowsToolProxyIpcServer(platform="linux")
        for bad in (0, -1, float("inf"), True):
            with self.subTest(bad=bad), self.assertRaises(m.IpcConfigError):
                srv.stop(join_timeout=bad)

    def test_stop_default_timeout_valid_for_max_config(self):
        # Regression: 30 + 30 passed validation but stop() computed 62 > MAX_TIMEOUT.
        srv = m.WindowsToolProxyIpcServer(platform="linux", handshake_timeout=30, io_timeout=30)
        report = srv.stop()
        self.assertTrue(report["clean"], report)
        self.assertTrue(srv._stop.is_set())
        srv2 = m.WindowsToolProxyIpcServer(platform="linux", handshake_timeout=m.MAX_TIMEOUT,
                                           io_timeout=m.MAX_TIMEOUT)
        srv2.__exit__(None, None, None)
        self.assertTrue(srv2._stop.is_set())

    def test_stop_aborts_active_connection(self):
        srv = m.WindowsToolProxyIpcServer(platform="linux")
        conn = _ScriptConn()
        srv._active_conn = conn
        self.assertTrue(srv.stop(join_timeout=1.0)["clean"])
        self.assertTrue(conn.closed)
        self.assertIsNone(srv._active_conn)


# ---------------------------------------------------------------------------
# Serving loop: per-connection isolation and deadline (scripted fakes)
# ---------------------------------------------------------------------------
class _ScriptConn:
    def __init__(self, send_exc=None, poll_exc=None, block_send=False):
        self.send_exc = send_exc
        self.poll_exc = poll_exc
        self.block_send = block_send
        self.closed = False
        self._closed_evt = threading.Event()

    def send_bytes(self, data):
        if self.block_send:
            self._closed_evt.wait(30)  # peer never reads; only close cancels
            raise OSError("closed while writing")
        if self.send_exc is not None:
            raise self.send_exc

    def poll(self, timeout):
        if self.poll_exc is not None:
            raise self.poll_exc
        return False

    def recv_bytes(self, maxlength=None):
        raise EOFError

    def close(self):
        self.closed = True
        self._closed_evt.set()


class _ScriptListener:
    def __init__(self, srv, conns):
        self.srv = srv
        self.conns = list(conns)

    def accept(self, cancelled=None):
        if self.conns:
            return self.conns.pop(0)
        self.srv._stop.set()
        raise OSError("listener closed")

    def close(self):
        pass


class ServeLoopTests(unittest.TestCase):
    def _serve(self, conns, **kw):
        srv = m.WindowsToolProxyIpcServer(platform="linux", **kw)
        srv._listener = _ScriptListener(srv, conns)
        t = threading.Thread(target=srv._serve, daemon=True)
        t.start()
        t.join(10)
        self.assertFalse(t.is_alive(), "serving loop must not hang")
        return srv

    def test_write_failure_isolated_to_one_connection(self):
        bad_assert = _ScriptConn(send_exc=AssertionError())
        bad_runtime = _ScriptConn(poll_exc=RuntimeError("boom"))
        last = _ScriptConn()
        srv = self._serve([bad_assert, bad_runtime, last], handshake_timeout=0.1, io_timeout=0.1)
        stats = srv.stats()
        # All three connections were served: the loop survived both failures.
        self.assertEqual(stats["connections"], 3)
        self.assertGreaterEqual(stats["handshake_failures"], 2)
        self.assertGreaterEqual(stats["errors"], 1)
        self.assertIn("CONNECTION_FAILED", [r["code"] for r in srv.audit_snapshot()])
        for c in (bad_assert, bad_runtime, last):
            self.assertTrue(c.closed)
        self.assertIsNone(srv._active_conn)

    def test_server_write_bounded_by_connection_deadline(self):
        stuck = _ScriptConn(block_send=True)
        t0 = time.monotonic()
        srv = self._serve([stuck, _ScriptConn()], handshake_timeout=0.2, io_timeout=0.2)
        self.assertLess(time.monotonic() - t0, 5.0)
        self.assertTrue(stuck.closed, "watchdog must close a connection whose write never completes")
        self.assertEqual(srv.stats()["connections"], 2)
        self.assertEqual([t for t in threading.enumerate()
                          if isinstance(t, threading.Timer) and t.is_alive()], [])


# ---------------------------------------------------------------------------
# B1: listener ownership across stop() timeouts (scripted fakes)
# ---------------------------------------------------------------------------
class ListenerLifecycleTests(unittest.TestCase):
    def test_stop_timeout_is_unclean_repeatable_and_never_closes_live_listener(self):
        srv = m.WindowsToolProxyIpcServer(platform="linux")
        closes = []

        class Listener:
            def close(self):
                closes.append(1)

        srv._listener = Listener()
        release = threading.Event()
        self.addCleanup(release.set)
        busy = threading.Thread(target=release.wait, args=(30,), daemon=True)
        busy.start()
        srv._thread = busy  # serving thread (accept owner) stuck past the deadline
        for _ in range(2):  # repeated timeouts stay unclean and never touch the listener
            report = srv.stop(join_timeout=0.2)
            self.assertFalse(report["clean"], report)
            self.assertTrue(report["thread_alive"])
            self.assertFalse(report["listener_closed"])
            self.assertEqual(closes, [])
        release.set()
        busy.join(5)
        report = srv.stop(join_timeout=2.0)
        self.assertTrue(report["clean"], report)
        self.assertTrue(report["listener_closed"])
        self.assertEqual(closes, [1])
        report = srv.stop(join_timeout=1.0)  # idempotent: no second close
        self.assertTrue(report["clean"], report)
        self.assertEqual(closes, [1])

    def test_stop_during_accept_leaves_close_to_serving_thread(self):
        srv = m.WindowsToolProxyIpcServer(platform="linux")
        closes = []
        in_accept = threading.Event()
        proceed = threading.Event()
        self.addCleanup(proceed.set)

        class Listener:
            closed_during_accept = None

            def accept(self, cancelled=None):
                in_accept.set()
                proceed.wait(10)
                self.closed_during_accept = bool(closes)
                raise m.TransportClosed(detail="accept cancelled")

            def close(self):
                closes.append(1)

        lst = Listener()
        srv._listener = lst
        t = threading.Thread(target=srv._serve, daemon=True)
        srv._thread = t
        t.start()
        self.assertTrue(in_accept.wait(5))
        report = srv.stop(join_timeout=0.2)  # accept still owns its handle
        self.assertFalse(report["clean"], report)
        self.assertTrue(report["thread_alive"])
        self.assertEqual(closes, [], "stop() must not close the listener under a live accept()")
        proceed.set()
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertIs(lst.closed_during_accept, False)
        self.assertEqual(closes, [1], "serving thread closes the listener exactly once")
        report = srv.stop(join_timeout=1.0)
        self.assertTrue(report["clean"], report)
        self.assertEqual(closes, [1])

    def test_serve_closes_listener_once_on_accept_error(self):
        srv = m.WindowsToolProxyIpcServer(platform="linux")
        closes = []

        class Listener:
            def accept(self, cancelled=None):
                raise OSError("GetOverlappedResult failed")

            def close(self):
                closes.append(1)

        srv._listener = Listener()
        t = threading.Thread(target=srv._serve, daemon=True)
        t.start()
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(closes, [1])
        self.assertIsNone(srv._listener)
        self.assertIn("ACCEPT_FAILED", [r["code"] for r in srv.audit_snapshot()])


# ---------------------------------------------------------------------------
# Platform gating, addressing, static safety
# ---------------------------------------------------------------------------
class GatingAndStaticTests(unittest.TestCase):
    def test_non_windows_server_start_fails_closed(self):
        srv = m.WindowsToolProxyIpcServer(platform="linux")
        with self.assertRaises(m.WindowsIpcUnavailable):
            srv.start()
        self.assertFalse(srv.running)
        self.assertTrue(srv.stop()["clean"])

    def test_non_windows_client_fails_closed(self):
        with self.assertRaises(m.WindowsIpcUnavailable):
            m.client_request(m.new_pipe_address(), b"k" * 32, _envelope(), platform="linux")

    def test_runtime_platform_mismatch_denied(self):
        if sys.platform == "win32":
            self.skipTest("only meaningful off Windows")
        with self.assertRaises(m.WindowsIpcUnavailable):
            m.WindowsToolProxyIpcServer(platform="win32").start()

    def test_pipe_address_validation(self):
        good = m.new_pipe_address()
        self.assertEqual(m.validate_pipe_address(good), good)
        for bad in ("\\\\.\\pipe\\other", "\\\\remote\\pipe\\NoemaForge_ToolProxyIpc_" + "0" * 32,
                    good + "x", good + "\n", "", None, good.upper()):
            with self.subTest(bad=bad), self.assertRaises(m.IpcConfigError):
                m.validate_pipe_address(bad)

    def test_server_config_validated(self):
        with self.assertRaises(m.IpcConfigError):
            m.WindowsToolProxyIpcServer(max_request_bytes=m.HARD_MAX_REQUEST_BYTES + 1)
        with self.assertRaises(m.IpcConfigError):
            m.WindowsToolProxyIpcServer(io_timeout=0)

    def test_module_is_stdlib_only_and_never_binds_privileged_runtime(self):
        tree = ast.parse(SRC.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
        allowed = {"__future__", "enum", "hashlib", "hmac", "json", "math", "re", "secrets",
                   "struct", "sys", "threading", "time", "uuid", "collections", "dataclasses",
                   "multiprocessing", "typing", "_winapi"}
        self.assertLessEqual(imported, allowed, imported - allowed)
        for forbidden in ("toolproxy", "caps", "epoch", "sandbox", "subprocess", "os", "socket"):
            self.assertNotIn(forbidden, imported)


# ---------------------------------------------------------------------------
# Real native AF_PIPE server (Windows only)
# ---------------------------------------------------------------------------
@unittest.skipUnless(sys.platform == "win32", "Native AF_PIPE requires Windows; skip is not target evidence")
class NativeServerTests(unittest.TestCase):
    def setUp(self):
        self.srv = m.WindowsToolProxyIpcServer(max_request_bytes=4096, io_timeout=1.0, handshake_timeout=0.5)
        self.srv.start()

    def tearDown(self):
        self.srv.stop()

    def _req(self, env, **kw):
        return m.client_request(self.srv.address, self.srv.authkey, env, timeout=3.0, **kw)

    def test_roundtrip_is_typed_deny(self):
        resp = self._req(_envelope())
        self.assertIs(resp["ok"], False)
        self.assertEqual(resp["error_class"], "deny")
        self.assertEqual(resp["authorization_state"], "BLOCKED")
        self.assertIn("PIPE_DACL_UNATTESTED", resp["blockers"])
        self.assertNotIn(SECRET_TOKEN, json.dumps(resp))
        self.assertEqual(self.srv.stats()["denied"], 1)
        self.assertNotIn(SECRET_TOKEN, json.dumps(self.srv.audit_snapshot()))

    def test_token_shaped_trace_not_in_response_or_audit(self):
        resp = self._req(_envelope(trace_id=TOKEN_SHAPED_TRACE))
        self.assertRegex(resp["trace_id"], UUID4_RE)
        self.assertNotIn(TOKEN_SHAPED_TRACE, json.dumps(resp))
        self.assertNotIn(TOKEN_SHAPED_TRACE, json.dumps(self.srv.audit_snapshot()))

    def test_exec_run_denied_over_pipe(self):
        resp = self._req(_envelope("exec.run"))
        self.assertIn("EXEC_RUN_DISABLED", resp["blockers"])

    def test_client_oversize_rejected_before_connect(self):
        with self.assertRaises(m.FrameTooLarge):
            self._req({"action": "fs.read", "args": {"b": "a" * 5000}}, max_request_bytes=1024)
        self.assertEqual(self.srv.stats()["connections"], 0)

    def _raw_connect(self, within=2.0):
        # Same SQOS-restricted open as the client (never stdlib Client).
        return m._pipe_connect(self.srv.address, time.monotonic() + within)

    def test_server_rejects_oversize_frame_and_keeps_serving(self):
        conn = self._raw_connect()
        try:
            m.client_handshake(conn, self.srv.authkey, 2.0)
            try:
                conn.send_bytes(b"N" * 20_000)
            except (OSError, AssertionError):
                pass
            with self.assertRaises((m.TransportClosed, m.IpcTimeout)):
                m.recv_bounded(conn, 4096, 2.0)
        finally:
            conn.close()
        self.assertEqual(self._req(_envelope())["error_class"], "deny")
        self.assertGreaterEqual(self.srv.stats()["oversize"], 1)

    def test_silent_client_times_out_then_server_continues(self):
        conn = self._raw_connect()
        try:
            time.sleep(0.9)  # exceed handshake_timeout=0.5
        finally:
            conn.close()
        self.assertEqual(self._req(_envelope())["error_class"], "deny")
        self.assertGreaterEqual(self.srv.stats()["timeouts"], 1)

    def test_wrong_authkey_rejected(self):
        with self.assertRaises(m.HandshakeFailed):
            m.client_request(self.srv.address, b"w" * 32, _envelope(), timeout=2.0)
        self.assertGreaterEqual(self.srv.stats()["handshake_failures"], 1)
        self.assertEqual(self.srv.stats()["denied"], 0)

    def test_clean_shutdown_idempotent_and_no_restart(self):
        self.assertTrue(self.srv.running)
        t0 = time.monotonic()
        report = self.srv.stop()
        self.assertTrue(report["clean"], report)
        self.assertFalse(self.srv.running)
        self.assertLess(time.monotonic() - t0, 5.0)
        self.assertTrue(self.srv.stop()["clean"])
        with self.assertRaises(m.IpcConfigError):
            self.srv.start()
        with self.assertRaises((m.TransportClosed, m.HandshakeFailed)):
            m.client_request(self.srv.address, self.srv.authkey, _envelope(), timeout=1.0)

    def test_listener_rejects_remote_clients(self):
        import _winapi
        modes = []
        real = _winapi.CreateNamedPipe

        def spy(*args):
            modes.append(args[2])
            return real(*args)

        with mock.patch.object(_winapi, "CreateNamedPipe", side_effect=spy):
            lst = m._make_pipe_listener(m.new_pipe_address())
            lst.close()
        self.assertTrue(modes)
        for mode in modes:
            self.assertTrue(mode & m._PIPE_REJECT_REMOTE_CLIENTS)

    def test_client_restricts_impersonation_level(self):
        import _winapi
        flags = []
        real = _winapi.CreateFile

        def spy(*args):
            flags.append(args[5])
            return real(*args)

        with mock.patch.object(_winapi, "CreateFile", side_effect=spy):
            resp = self._req(_envelope())
            self._raw_connect().close()  # test-side raw opens use the same flags
        self.assertEqual(resp["error_class"], "deny")
        self.assertGreaterEqual(len(flags), 2)
        for f in flags:
            self.assertTrue(f & m._SECURITY_SQOS_PRESENT)
            self.assertEqual(f & 0x00030000, m._SECURITY_IDENTIFICATION)

    def test_peer_broken_write_then_next_client_gets_blocked(self):
        conn = self._raw_connect()
        conn.close()  # vanish before the server's challenge write completes
        resp = self._req(_envelope())
        self.assertEqual(resp["error_class"], "deny")
        self.assertEqual(resp["authorization_state"], "BLOCKED")
        self.assertTrue(self.srv.running)

    def test_stop_leaves_no_owned_threads(self):
        self._req(_envelope())
        report = self.srv.stop()
        self.assertTrue(report["clean"], report)
        names = {t.name for t in threading.enumerate() if t.is_alive()}
        self.assertNotIn("nf-win-toolproxy-ipc", names)

    def test_stop_cancels_pending_accept_without_any_client(self):
        # Regression: no wake client may be needed to unblock accept().
        connect = mock.Mock(side_effect=AssertionError("stop must not open a wake client"))
        with mock.patch.object(m, "_pipe_connect", connect):
            t0 = time.monotonic()
            report = self.srv.stop(join_timeout=2.0)
        self.assertTrue(report["clean"], report)
        self.assertLess(time.monotonic() - t0, 2.0)
        self.assertFalse(self.srv.running)
        connect.assert_not_called()

    def test_fresh_key_and_address_per_server(self):
        other = m.WindowsToolProxyIpcServer()
        self.assertNotEqual(other.address, self.srv.address)
        self.assertNotEqual(other.authkey, self.srv.authkey)
        self.assertEqual(len(other.authkey), m.AUTHKEY_BYTES)
        other.stop()


class _FakeOverlapped:
    def __init__(self, result=(0, 0), result_exc=None):
        self.event = 0
        self.result = result
        self.result_exc = result_exc
        self.cancels = 0

    def cancel(self):
        self.cancels += 1

    def GetOverlappedResult(self, wait):
        if self.result_exc is not None:
            raise self.result_exc
        return self.result


@unittest.skipUnless(sys.platform == "win32", "Native pipe handles require Windows; skip is not target evidence")
class NativeListenerOwnershipTests(unittest.TestCase):
    """B1: every dequeued pipe handle has exactly one owner."""

    def setUp(self):
        import _winapi
        self.w = _winapi
        self.lst = m._make_pipe_listener(m.new_pipe_address())
        self.addCleanup(self.lst.close)
        self.closed = []
        real_close = _winapi.CloseHandle

        def spy_close(handle):
            self.closed.append(handle)
            return real_close(handle)

        p = mock.patch.object(_winapi, "CloseHandle", side_effect=spy_close)
        p.start()
        self.addCleanup(p.stop)

    def _patch_connect(self, ov, on_connect=None):
        handles = []

        def fake(handle, overlapped=True):
            handles.append(handle)
            if on_connect is not None:
                on_connect()
            return ov

        return handles, mock.patch.object(self.w, "ConnectNamedPipe", side_effect=fake)

    def test_get_overlapped_result_exception_closes_dequeued_handle_once(self):
        for exc in (OSError(22, "boom"), RuntimeError("boom")):
            self.closed.clear()
            ov = _FakeOverlapped(result_exc=exc)
            handles, p = self._patch_connect(ov)
            with p, mock.patch.object(self.w, "WaitForMultipleObjects", return_value=self.w.WAIT_OBJECT_0):
                with self.subTest(exc=type(exc).__name__), self.assertRaises(type(exc)):
                    self.lst.accept(threading.Event())
            self.assertEqual(self.closed.count(handles[0]), 1)
            self.assertNotIn(handles[0], self.lst._handle_queue)
            self.assertGreaterEqual(ov.cancels, 1, "pending overlapped op must be settled before close")

    def test_cancel_path_cleanup_exception_still_closes_once(self):
        cancelled = threading.Event()
        ov = _FakeOverlapped(result_exc=OSError(995, "aborted"))

        def wait(*args):
            cancelled.set()
            return self.w.WAIT_TIMEOUT

        handles, p = self._patch_connect(ov)
        with p, mock.patch.object(self.w, "WaitForMultipleObjects", side_effect=wait):
            with self.assertRaises(m.TransportClosed):
                self.lst.accept(cancelled)
        self.assertEqual(self.closed.count(handles[0]), 1)
        self.assertEqual(ov.cancels, 1)

    def test_nonzero_overlapped_error_closes_once(self):
        ov = _FakeOverlapped(result=(0, 232))
        handles, p = self._patch_connect(ov)
        with p, mock.patch.object(self.w, "WaitForMultipleObjects", return_value=self.w.WAIT_OBJECT_0):
            with self.assertRaises(m.TransportClosed):
                self.lst.accept(threading.Event())
        self.assertEqual(self.closed.count(handles[0]), 1)

    def test_concurrent_close_cannot_close_in_use_handle(self):
        spares = []

        def close_during_accept():
            spares.extend(self.lst._handle_queue)
            self.lst.close()  # what a racing stop() used to do

        ov = _FakeOverlapped(result=(0, 0))
        handles, p = self._patch_connect(ov, on_connect=close_during_accept)
        with p, mock.patch.object(self.w, "WaitForMultipleObjects", return_value=self.w.WAIT_OBJECT_0):
            conn = self.lst.accept(threading.Event())
        try:
            self.assertTrue(spares)
            for h in spares:
                self.assertIn(h, self.closed, "listener-owned spare must be closed by close()")
            self.assertNotIn(handles[0], self.closed, "close() reached the dequeued in-use handle")
            self.assertEqual(conn.fileno(), handles[0])
            create = mock.Mock(side_effect=AssertionError("closed listener created an instance"))
            with mock.patch.object(self.w, "CreateNamedPipe", create), self.assertRaises(m.TransportClosed):
                self.lst.accept(threading.Event())
            create.assert_not_called()
        finally:
            conn.close()

    def test_accept_without_event_uses_owned_path(self):
        ov = _FakeOverlapped(result_exc=OSError(22, "boom"))
        handles, p = self._patch_connect(ov)
        with p, mock.patch.object(self.w, "WaitForMultipleObjects", return_value=self.w.WAIT_OBJECT_0):
            with self.assertRaises(OSError):
                self.lst.accept()
        self.assertEqual(self.closed.count(handles[0]), 1)


if __name__ == "__main__":
    unittest.main()
