#!/usr/bin/env python3
"""Windows-native ToolProxy IPC adapter (first bounded slice). Stdlib only.

Scope of this slice:
  * bounded, versioned framing for ToolProxy request/response envelopes;
  * hard maximum request size (checked before send and before parse);
  * timeouts on handshake and on every receive; one caller deadline for the
    whole client exchange; ``stop()`` bounded by one deadline;
  * client accepts only a valid typed fail-closed deny (``validate_response``);
  * server-generated trace IDs only (client ``meta.trace_id`` never echoed);
  * mutual HMAC-SHA256 challenge with a fresh per-server random key;
  * clean, idempotent server shutdown;
  * typed fail-closed authorization state;
  * client opens the pipe with SECURITY_SQOS_PRESENT|SECURITY_IDENTIFICATION
    (server cannot impersonate the client beyond identification level);
  * server pipe instances are created with PIPE_REJECT_REMOTE_CLIENTS;
  * the client validates the envelope locally and transmits only the fields
    the typed deny depends on (``action`` and stream_id presence); ``token``,
    ``args`` and every other ``meta`` value never leave the process (peer
    identity unattested);
  * request size is bounded before any copy/escape/int conversion of large
    values; the authkey length is checked before it is copied; the caller
    deadline starts before any preprocessing;
  * the client binds every response variant to the action and stream_id
    marker it actually transmitted (a malformed_request reply to a locally
    validated request is rejected);
  * encode and decode share one JSON policy (finite numbers only, bounded
    int digits, bounded nesting);
  * ``accept()`` is cancellable (polled overlapped connect), so ``stop()``
    needs no wake client and can be retried after a timeout; the listener is
    closed only by the accept owner (or after it is gone) and every
    dequeued pipe handle has exactly one owner;
  * one per-connection deadline on the server (watchdog closes the connection)
    and per-connection error isolation in the serving loop.

What this slice does NOT do (fail closed by construction):
  * it never imports or binds the privileged NF ``toolproxy.Handler``;
  * it never verifies or issues capability tokens and never dispatches tools;
  * ``exec.run`` and every other action are always denied;
  * it never reads or changes the Contract Epoch;
  * the default diagnostic listener is not role-bound. A trusted host may
    supply a role-bound listener, but this never changes authorization. HMAC
    proves key possession only; no permit is derived from it.

``AuthorizationState`` has no allow member: every request receives a typed deny.
"""
from __future__ import annotations

import enum
import hashlib
import hmac
import json
import math
import re
import secrets
import struct
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Deque, Dict, List, Optional, Tuple

API_VERSION = "noemaforge.windows-toolproxy-ipc/v1"
MODE = "WIN32_NAMED_PIPE_TOOLPROXY_IPC_FAIL_CLOSED"

# --- Framing -----------------------------------------------------------------
FRAME_MAGIC = b"NFTP"
FRAME_VERSION = 1
FRAME_FLAGS = 0
_FRAME_HEADER = struct.Struct(">4sBBI")  # magic, version, flags, payload length
FRAME_HEADER_LEN = _FRAME_HEADER.size  # 10 bytes

# Mirrors core toolproxy limits.max_request_bytes default (1 MiB) as a hard cap.
HARD_MAX_REQUEST_BYTES = 1_048_576
MIN_REQUEST_BYTES = 256
DEFAULT_MAX_REQUEST_BYTES = 65_536
DEFAULT_MAX_RESPONSE_BYTES = 65_536

# --- Timeouts ----------------------------------------------------------------
DEFAULT_IO_TIMEOUT = 5.0
DEFAULT_HANDSHAKE_TIMEOUT = 5.0
MAX_TIMEOUT = 60.0

# --- Handshake ---------------------------------------------------------------
AUTHKEY_BYTES = 32
_NONCE_BYTES = 32
_MAC_BYTES = 32
_HS_CHALLENGE = b"NFTP-CH1"
_HS_RESPONSE = b"NFTP-RS1"
_HS_CONFIRM = b"NFTP-OK1"
_HS_MAX_MESSAGE = 128

# --- Addressing --------------------------------------------------------------
PIPE_PREFIX = "\\\\.\\pipe\\NoemaForge_ToolProxyIpc_"
# All patterns are applied with fullmatch (``$`` alone would accept a trailing newline).
_PIPE_RE = re.compile(r"\\\\\.\\pipe\\NoemaForge_ToolProxyIpc_[0-9a-f]{32}")
# Win32 flags not exported by _winapi (values from winbase.h).
_PIPE_REJECT_REMOTE_CLIENTS = 0x00000008
# Qualified H5.4 mask: read data/attributes, write data/attributes, READ_CONTROL,
# SYNCHRONIZE; deliberately no FILE_CREATE_PIPE_INSTANCE (0x4).
_PIPE_CLIENT_ACCESS = 0x0012018B
_SECURITY_SQOS_PRESENT = 0x00100000
_SECURITY_IDENTIFICATION = 0x00010000  # SecurityIdentification << 16
_CONNECT_POLL_MS = 50
_ACCEPT_POLL_MS = 50
# Windows PipeConnection asserts on partial overlapped writes.
_SEND_ERRORS = (OSError, ValueError, AssertionError)

# --- Envelope ----------------------------------------------------------------
_ENVELOPE_KEYS = frozenset({"token", "action", "args", "meta"})
_ACTION_RE = re.compile(r"[a-z][a-z0-9_]{0,31}(\.[a-z0-9_]{1,32}){0,3}")
# Response/audit trace IDs are server-generated uuid4 only; client-supplied
# meta.trace_id is never echoed (it could carry a bearer token by mistake).
_SERVER_TRACE_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_RESPONSE_KEYS = frozenset({
    "apiVersion", "ok", "trace_id", "error", "error_class", "code",
    "authorization_state", "authorized", "blockers",
})
_AUDIT_MAX = 256
_MAX_JSON_DEPTH = 100
# Hard cap on JSON integer digits (encode and decode alike), independent of
# sys.set_int_max_str_digits(); equals CPython's default conversion limit.
_MAX_INT_DIGITS = 4300
# Placeholder sent instead of the caller's stream_id: the server only needs presence.
_STREAM_ID_PRESENT = "present"


# =============================================================================
# Typed errors
# =============================================================================
class WindowsToolProxyIpcError(Exception):
    """Base error. ``code`` is a stable machine-readable reason."""

    code = "IPC_ERROR"

    def __init__(self, code: Optional[str] = None, detail: str = "") -> None:
        if code:
            self.code = code
        super().__init__(f"{self.code}{': ' + detail if detail else ''}")


class WindowsIpcUnavailable(WindowsToolProxyIpcError):
    code = "NATIVE_WINDOWS_REQUIRED"


class IpcConfigError(WindowsToolProxyIpcError):
    code = "IPC_CONFIG_INVALID"


class FrameError(WindowsToolProxyIpcError):
    code = "FRAME_INVALID"


class FrameTooLarge(FrameError):
    code = "FRAME_TOO_LARGE"


class IpcTimeout(WindowsToolProxyIpcError):
    code = "IPC_TIMEOUT"


class TransportClosed(WindowsToolProxyIpcError):
    code = "TRANSPORT_CLOSED"


class HandshakeFailed(WindowsToolProxyIpcError):
    code = "HANDSHAKE_FAILED"


class ResponseRejected(WindowsToolProxyIpcError):
    """Peer response is not a valid typed fail-closed deny (protocol error)."""

    code = "RESPONSE_REJECTED"


# =============================================================================
# Limit validation
# =============================================================================
def validate_max_bytes(value: Any, *, name: str = "max_request_bytes") -> int:
    if type(value) is not int:
        raise IpcConfigError(detail=f"{name} must be int")
    if value < MIN_REQUEST_BYTES or value > HARD_MAX_REQUEST_BYTES:
        raise IpcConfigError(detail=f"{name} out of range [{MIN_REQUEST_BYTES},{HARD_MAX_REQUEST_BYTES}]")
    return value


def validate_timeout(value: Any, *, name: str = "timeout") -> float:
    if type(value) not in (int, float):
        raise IpcConfigError(detail=f"{name} must be a number")
    # Range-check integers before converting: huge ints must not leak OverflowError.
    if not 0 < value <= MAX_TIMEOUT:
        raise IpcConfigError(detail=f"{name} out of range (0,{MAX_TIMEOUT}]")
    return float(value)


# =============================================================================
# Framing
# =============================================================================
def encode_frame(obj: Dict[str, Any], *, max_payload_bytes: int = DEFAULT_MAX_REQUEST_BYTES) -> bytes:
    """Encode a JSON object into one bounded frame. Oversize never leaves the caller.

    Serialization is incremental and aborts as soon as the byte budget is
    exceeded, so an oversize object is never fully serialized.
    """
    max_payload_bytes = validate_max_bytes(max_payload_bytes, name="max_payload_bytes")
    if not isinstance(obj, dict):
        raise FrameError("FRAME_NOT_OBJECT")
    # Bounded pre-check: a single huge string/key is rejected from its length
    # before iterencode would escape it as one chunk.
    _bounded_json_size(obj, max_payload_bytes)
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    parts: List[bytes] = []
    total = 0
    try:
        for chunk in encoder.iterencode(obj):
            # UTF-8 length >= code-point length: reject before encoding the chunk.
            if total + len(chunk) > max_payload_bytes:
                raise FrameTooLarge(detail=f">{max_payload_bytes}")
            data = chunk.encode("utf-8")
            total += len(data)
            if total > max_payload_bytes:
                raise FrameTooLarge(detail=f">{max_payload_bytes}")
            parts.append(data)
    except (TypeError, ValueError, RecursionError) as exc:
        raise FrameError("FRAME_BAD_JSON", type(exc).__name__) from None
    payload = b"".join(parts)
    return _FRAME_HEADER.pack(FRAME_MAGIC, FRAME_VERSION, FRAME_FLAGS, len(payload)) + payload


def _int_min_decimal_digits(bits: int) -> int:
    """Lower bound on the decimal digits of an int with ``bits`` bits (no conversion).

    2**(bits-1) <= |n|  =>  digits >= floor((bits-1) * log10(2)) + 1, and
    0.30102 < log10(2), so the bound never overestimates.
    """
    return 1 if bits <= 1 else ((bits - 1) * 30102) // 100000 + 1


def _json_string_size(value: str, budget: int, deadline: Optional[float]) -> int:
    """Count compact ensure_ascii=False JSON bytes without materializing escapes."""
    if str.__len__(value) + 2 > budget:
        raise FrameTooLarge(detail=f">{budget}")
    if type(value) is not str:
        raise FrameError("FRAME_BAD_JSON", "string subclass")
    size = 2
    for i, char in enumerate(value):
        if deadline is not None and i % 256 == 0 and time.monotonic() >= deadline:
            raise IpcTimeout(detail="preprocessing deadline exceeded")
        code = ord(char)
        if char in '"\\' or code in (8, 9, 10, 12, 13):
            size += 2
        elif code < 32:
            size += 6
        elif code < 128:
            size += 1
        elif code < 2048:
            size += 2
        elif 0xD800 <= code <= 0xDFFF:
            raise FrameError("FRAME_BAD_JSON", "unpaired surrogate")
        elif code < 65536:
            size += 3
        else:
            size += 4
        if size > budget:
            raise FrameTooLarge(detail=f">{budget}")
    return size


def _bounded_json_size(obj: Any, budget: int, _depth: int = 0, *, deadline: Optional[float] = None) -> int:
    """Compact UTF-8 JSON size of ``obj`` with work bounded by ``budget``.

    Raises ``FrameTooLarge`` as soon as the size exceeds ``budget``. Every
    rejection that can be decided from O(1) metadata happens BEFORE any
    allocation or conversion:
      * a string whose code-point length exceeds the budget is never escaped;
      * an int is bounded via ``int.bit_length()`` before decimal conversion
        (also capped at ``_MAX_INT_DIGITS`` regardless of the interpreter's
        int/str limit);
      * a container whose minimal encoding (len-based) exceeds the budget is
        never iterated.
    Base-type lengths are checked before rejecting subclasses; no overridden
    iteration, conversion or serialization hooks are accepted.
    ``deadline`` (time.monotonic) bounds wall time of the whole walk.
    """
    if _depth > _MAX_JSON_DEPTH:
        raise FrameError("FRAME_BAD_JSON", "nesting")
    if deadline is not None and time.monotonic() > deadline:
        raise IpcTimeout(detail="preprocessing deadline exceeded")
    if isinstance(obj, str):
        size = _json_string_size(obj, budget, deadline)
    elif obj is None or obj is True:
        size = 4
    elif obj is False:
        size = 5
    elif isinstance(obj, int):
        neg = 1 if int.__lt__(obj, 0) else 0
        min_digits = _int_min_decimal_digits(int.bit_length(obj))
        if neg + min_digits > budget:
            raise FrameTooLarge(detail=f">{budget}")
        if type(obj) is not int:
            raise FrameError("FRAME_BAD_JSON", "int subclass")
        if min_digits > _MAX_INT_DIGITS:
            raise FrameError("FRAME_BAD_JSON", "int digits")
        try:
            text = int.__repr__(obj)
        except ValueError:
            raise FrameError("FRAME_BAD_JSON", "int") from None
        if len(text) - neg > _MAX_INT_DIGITS:
            raise FrameError("FRAME_BAD_JSON", "int digits")
        size = len(text)
    elif isinstance(obj, float):
        if type(obj) is not float or not math.isfinite(obj):
            raise FrameError("FRAME_BAD_JSON", "non-finite")
        size = len(float.__repr__(obj))
    elif isinstance(obj, dict):
        count = dict.__len__(obj)
        # Each member costs >= 4 bytes ('"":0') plus a separating ','.
        if 2 + max(0, 5 * count - 1) > budget:
            raise FrameTooLarge(detail=f">{budget}")
        if type(obj) is not dict:
            raise FrameError("FRAME_BAD_JSON", "dict subclass")
        size = 2
        for i, (key, value) in enumerate(dict.items(obj)):
            if not isinstance(key, str):
                raise FrameError("FRAME_BAD_JSON", "key type")
            size += (1 if i else 0) + 1  # ',' and ':'
            size += _bounded_json_size(key, max(0, budget - size), _depth + 1, deadline=deadline)
            size += _bounded_json_size(value, max(0, budget - size), _depth + 1, deadline=deadline)
            if size > budget:
                raise FrameTooLarge(detail=f">{budget}")
    elif isinstance(obj, (list, tuple)):
        base = list if isinstance(obj, list) else tuple
        count = base.__len__(obj)
        # Each element costs >= 1 byte plus a separating ','.
        if 2 + max(0, 2 * count - 1) > budget:
            raise FrameTooLarge(detail=f">{budget}")
        if type(obj) is not base:
            raise FrameError("FRAME_BAD_JSON", "sequence subclass")
        size = 2
        for i, value in enumerate(base.__iter__(obj)):
            size += 1 if i else 0
            size += _bounded_json_size(value, max(0, budget - size), _depth + 1, deadline=deadline)
            if size > budget:
                raise FrameTooLarge(detail=f">{budget}")
    else:
        raise FrameError("FRAME_BAD_JSON", type(obj).__name__)
    if size > budget:
        raise FrameTooLarge(detail=f">{budget}")
    return size


def _reject_duplicates(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate key")
        out[key] = value
    return out


def _reject_constant(name: str) -> Any:
    raise ValueError("non-finite constant")


def _parse_int_bounded(text: str) -> int:
    """Decode-side twin of the encoder int cap: length checked before conversion."""
    if len(text) - (1 if text[:1] == "-" else 0) > _MAX_INT_DIGITS:
        raise ValueError("int too long")
    return int(text)


def _parse_float_finite(text: str) -> float:
    """Reject exponent overflow (e.g. ``1e10000`` -> inf); the encoder forbids non-finite."""
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("non-finite number")
    return value


def _check_decoded_depth(obj: Any) -> None:
    """Validate decoded depth and Unicode scalar values, including object keys."""
    def walk(node: Any, depth: int) -> None:
        if depth > _MAX_JSON_DEPTH:
            raise FrameError("FRAME_BAD_JSON", "nesting")
        if isinstance(node, dict):
            for key, value in node.items():
                walk(key, depth + 1)
                walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                walk(value, depth + 1)
        elif isinstance(node, str) and any(0xD800 <= ord(c) <= 0xDFFF for c in node):
            raise FrameError("FRAME_BAD_JSON", "unpaired surrogate")
    walk(obj, 0)


def _check_wire_nesting(text: str) -> None:
    """Reject deep containers before json.loads, independent of recursion limit."""
    depth = 0
    quoted = escaped = False
    for char in text:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > _MAX_JSON_DEPTH + 1:
                raise FrameError("FRAME_BAD_JSON", "nesting")
        elif char in "]}":
            depth -= 1
            if depth < 0:
                raise FrameError("FRAME_BAD_JSON", "nesting")
    # JSON parser remains responsible for complete syntax validation.


def decode_frame(frame: bytes, *, max_payload_bytes: int = DEFAULT_MAX_REQUEST_BYTES) -> Dict[str, Any]:
    """Strictly decode one frame. The declared length is bounded before parsing."""
    max_payload_bytes = validate_max_bytes(max_payload_bytes, name="max_payload_bytes")
    if type(frame) not in (bytes, bytearray):
        raise FrameError("FRAME_NOT_BYTES")
    if len(frame) < FRAME_HEADER_LEN:
        raise FrameError("FRAME_TRUNCATED")
    magic, version, flags, length = _FRAME_HEADER.unpack_from(frame, 0)
    if magic != FRAME_MAGIC:
        raise FrameError("FRAME_BAD_MAGIC")
    if version != FRAME_VERSION:
        raise FrameError("FRAME_BAD_VERSION")
    if flags != FRAME_FLAGS:
        raise FrameError("FRAME_BAD_FLAGS")
    if length > max_payload_bytes:
        raise FrameTooLarge(detail=f"declared {length}>{max_payload_bytes}")
    if len(frame) - FRAME_HEADER_LEN != length:
        raise FrameError("FRAME_LENGTH_MISMATCH")
    try:
        text = bytes(frame[FRAME_HEADER_LEN:]).decode("utf-8", errors="strict")
    except UnicodeDecodeError:
        raise FrameError("FRAME_BAD_UTF8") from None
    # Symmetric with encode_frame: no NaN/Infinity, no exponent overflow to a
    # non-finite float, ints capped at _MAX_INT_DIGITS, depth <= _MAX_JSON_DEPTH.
    _check_wire_nesting(text)
    try:
        obj = json.loads(
            text,
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
            parse_int=_parse_int_bounded,
            parse_float=_parse_float_finite,
        )
    except (ValueError, RecursionError):
        raise FrameError("FRAME_BAD_JSON") from None
    try:
        _check_decoded_depth(obj)
    except RecursionError:
        raise FrameError("FRAME_BAD_JSON", "nesting") from None
    if not isinstance(obj, dict):
        raise FrameError("FRAME_NOT_OBJECT")
    return obj


# =============================================================================
# Bounded transport helpers (work on any multiprocessing Connection)
# =============================================================================
def recv_bounded(conn: Any, max_bytes: int, timeout: float) -> bytes:
    """Receive one transport message of at most ``max_bytes`` within ``timeout``."""
    timeout = validate_timeout(timeout)
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        raise IpcConfigError(detail="max_bytes must be positive int")
    try:
        ready = conn.poll(timeout)
    except (OSError, EOFError, ValueError):
        raise TransportClosed() from None
    if not ready:
        raise IpcTimeout(detail=f"no data within {timeout}s")
    try:
        data = conn.recv_bytes(max_bytes)
    except EOFError:
        raise TransportClosed() from None
    except OSError as exc:
        if "bad message length" in str(exc):
            raise FrameTooLarge(detail="transport message exceeds bound") from None
        raise TransportClosed(detail=type(exc).__name__) from None
    # Defence in depth: some Connection backends may return short messages
    # without enforcing maxlength (e.g. small Windows pipe reads).
    if len(data) > max_bytes:
        raise FrameTooLarge(detail="transport message exceeds bound")
    return data


def _validate_authkey(authkey: Any) -> bytes:
    """Exact-type, exact-length key check BEFORE any copy.

    Subclasses are refused (an overridden ``__len__`` could under-report), the
    length is checked on the caller's object first, and re-checked on the
    copy in case a shared bytearray was resized concurrently.
    """
    if type(authkey) not in (bytes, bytearray) or len(authkey) != AUTHKEY_BYTES:
        raise IpcConfigError(detail=f"authkey must be exactly {AUTHKEY_BYTES} bytes")
    key = bytes(authkey)
    if len(key) != AUTHKEY_BYTES:
        raise IpcConfigError(detail=f"authkey must be exactly {AUTHKEY_BYTES} bytes")
    return key


def _mac(authkey: bytes, label: bytes, nonce_s: bytes, nonce_c: bytes) -> bytes:
    return hmac.new(authkey, label + b"|" + nonce_s + nonce_c, hashlib.sha256).digest()


def server_handshake(conn: Any, authkey: bytes, timeout: float) -> None:
    """Mutual challenge, server side. Proves shared-secret possession only."""
    authkey = _validate_authkey(authkey)
    nonce_s = secrets.token_bytes(_NONCE_BYTES)
    try:
        conn.send_bytes(_HS_CHALLENGE + nonce_s)
    except _SEND_ERRORS:
        raise HandshakeFailed(detail="send challenge") from None
    try:
        msg = recv_bounded(conn, _HS_MAX_MESSAGE, timeout)
    except FrameTooLarge:
        raise HandshakeFailed(detail="oversized response") from None
    except TransportClosed:
        raise HandshakeFailed(detail="peer closed") from None
    expected_len = len(_HS_RESPONSE) + _MAC_BYTES + _NONCE_BYTES
    if len(msg) != expected_len or not msg.startswith(_HS_RESPONSE):
        raise HandshakeFailed(detail="malformed response")
    off = len(_HS_RESPONSE)
    mac_c = msg[off:off + _MAC_BYTES]
    nonce_c = msg[off + _MAC_BYTES:]
    if not hmac.compare_digest(mac_c, _mac(authkey, b"c2s", nonce_s, nonce_c)):
        raise HandshakeFailed(detail="bad client proof")
    try:
        conn.send_bytes(_HS_CONFIRM + _mac(authkey, b"s2c", nonce_s, nonce_c))
    except _SEND_ERRORS:
        raise HandshakeFailed(detail="send confirm") from None


def client_handshake(conn: Any, authkey: bytes, timeout: float) -> None:
    """Mutual challenge, client side. Rejects a server that cannot prove the key."""
    authkey = _validate_authkey(authkey)
    try:
        msg = recv_bounded(conn, _HS_MAX_MESSAGE, timeout)
    except (FrameTooLarge, TransportClosed):
        raise HandshakeFailed(detail="no valid challenge") from None
    if len(msg) != len(_HS_CHALLENGE) + _NONCE_BYTES or not msg.startswith(_HS_CHALLENGE):
        raise HandshakeFailed(detail="malformed challenge")
    nonce_s = msg[len(_HS_CHALLENGE):]
    nonce_c = secrets.token_bytes(_NONCE_BYTES)
    try:
        conn.send_bytes(_HS_RESPONSE + _mac(authkey, b"c2s", nonce_s, nonce_c) + nonce_c)
    except _SEND_ERRORS:
        raise HandshakeFailed(detail="send response") from None
    try:
        msg = recv_bounded(conn, _HS_MAX_MESSAGE, timeout)
    except (FrameTooLarge, TransportClosed):
        raise HandshakeFailed(detail="server rejected or closed") from None
    if len(msg) != len(_HS_CONFIRM) + _MAC_BYTES or not msg.startswith(_HS_CONFIRM):
        raise HandshakeFailed(detail="malformed confirm")
    if not hmac.compare_digest(msg[len(_HS_CONFIRM):], _mac(authkey, b"s2c", nonce_s, nonce_c)):
        raise HandshakeFailed(detail="bad server proof")


# =============================================================================
# Typed fail-closed authorization
# =============================================================================
class AuthorizationState(str, enum.Enum):
    """Deliberately contains NO allow/authorized member in this slice."""

    BLOCKED = "BLOCKED"


class AuthorizationBlocker(str, enum.Enum):
    NATIVE_WINDOWS_REQUIRED = "NATIVE_WINDOWS_REQUIRED"
    PIPE_DACL_UNATTESTED = "PIPE_DACL_UNATTESTED"
    PEER_IDENTITY_UNATTESTED = "PEER_IDENTITY_UNATTESTED"
    CAPABILITY_TOKEN_UNVERIFIED = "CAPABILITY_TOKEN_UNVERIFIED"
    CONTRACT_EPOCH_UNATTESTED = "CONTRACT_EPOCH_UNATTESTED"
    RESOURCE_LEASE_UNATTESTED = "RESOURCE_LEASE_UNATTESTED"
    SANDBOX_UNATTESTED = "SANDBOX_UNATTESTED"
    EXEC_RUN_DISABLED = "EXEC_RUN_DISABLED"
    PRIVILEGED_BINDING_DISABLED = "PRIVILEGED_BINDING_DISABLED"


@dataclass(frozen=True)
class AuthorizationEvidence:
    """Evidence flags. Only the literal ``True`` counts; defaults are unattested.

    This slice never produces True values itself and the server never accepts
    caller-provided evidence. Even full evidence cannot authorize here.
    """

    native_windows: bool = False
    pipe_dacl_attested: bool = False
    peer_identity_attested: bool = False
    capability_token_verified: bool = False
    contract_epoch_attested: bool = False
    resource_lease_attested: bool = False
    sandbox_attested: bool = False


@dataclass(frozen=True)
class AuthorizationDecision:
    state: AuthorizationState
    blockers: Tuple[AuthorizationBlocker, ...]

    @property
    def authorized(self) -> bool:
        return False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "authorization_state": self.state.value,
            "authorized": False,
            "blockers": [b.value for b in self.blockers],
        }


def evaluate_authorization(evidence: Optional[AuthorizationEvidence] = None, *, action: str = "") -> AuthorizationDecision:
    ev = evidence if isinstance(evidence, AuthorizationEvidence) else AuthorizationEvidence()
    checks = (
        (ev.native_windows, AuthorizationBlocker.NATIVE_WINDOWS_REQUIRED),
        (ev.pipe_dacl_attested, AuthorizationBlocker.PIPE_DACL_UNATTESTED),
        (ev.peer_identity_attested, AuthorizationBlocker.PEER_IDENTITY_UNATTESTED),
        (ev.capability_token_verified, AuthorizationBlocker.CAPABILITY_TOKEN_UNVERIFIED),
        (ev.contract_epoch_attested, AuthorizationBlocker.CONTRACT_EPOCH_UNATTESTED),
        (ev.resource_lease_attested, AuthorizationBlocker.RESOURCE_LEASE_UNATTESTED),
        (ev.sandbox_attested, AuthorizationBlocker.SANDBOX_UNATTESTED),
    )
    blockers: List[AuthorizationBlocker] = [b for flag, b in checks if flag is not True]
    if action == "exec.run":
        blockers.append(AuthorizationBlocker.EXEC_RUN_DISABLED)
    # Always present in this slice: there is no privileged handler binding.
    blockers.append(AuthorizationBlocker.PRIVILEGED_BINDING_DISABLED)
    return AuthorizationDecision(state=AuthorizationState.BLOCKED, blockers=tuple(blockers))


# =============================================================================
# Envelope validation and fail-closed request handling (pure, testable)
# =============================================================================
def _server_trace_id() -> str:
    """Server-generated correlation ID. Client meta.trace_id is never echoed."""
    return str(uuid.uuid4())


def validate_envelope(req: Dict[str, Any]) -> Optional[str]:
    """Return a typed reason code if malformed, else None. Never inspects token value."""
    if set(req) - _ENVELOPE_KEYS:
        return "ENVELOPE_UNKNOWN_KEY"
    if not isinstance(req.get("token", ""), str):
        return "ENVELOPE_BAD_TOKEN_TYPE"
    action = req.get("action")
    if not isinstance(action, str) or not _ACTION_RE.fullmatch(action):
        return "ENVELOPE_BAD_ACTION"
    if not isinstance(req.get("args", {}), dict):
        return "ENVELOPE_BAD_ARGS"
    meta = req.get("meta", {})
    if not isinstance(meta, dict):
        return "ENVELOPE_BAD_META"
    for key in ("role", "project_id", "run_id", "stream_id", "trace_id"):
        if key in meta and not isinstance(meta[key], str):
            return "ENVELOPE_BAD_META"
    return None


def _response(trace_id: str, error_class: str, error: str, code: str, decision: AuthorizationDecision) -> Dict[str, Any]:
    resp: Dict[str, Any] = {
        "apiVersion": API_VERSION,
        "ok": False,
        "trace_id": trace_id,
        "error": error,
        "error_class": error_class,
        "code": code,
    }
    resp.update(decision.to_dict())
    return resp


def handle_request_frame(frame: bytes, *, max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES) -> Dict[str, Any]:
    """Decode, validate and DENY. Never dispatches, never echoes token/args."""
    try:
        req = decode_frame(frame, max_payload_bytes=max_request_bytes)
    except FrameError as exc:
        return _response(_server_trace_id(), "error", "malformed_request", exc.code, evaluate_authorization())
    trace_id = _server_trace_id()
    issue = validate_envelope(req)
    if issue:
        return _response(trace_id, "error", "malformed_request", issue, evaluate_authorization())
    action = str(req["action"])
    decision = evaluate_authorization(action=action)
    stream_id = (req.get("meta") or {}).get("stream_id") or ""
    if not stream_id:
        # Same reason string as core ToolProxy require_stream_id deny.
        return _response(trace_id, "deny", "denied", "missing_stream_id", decision)
    return _response(trace_id, "deny", "denied", "WINDOWS_TOOLPROXY_FAIL_CLOSED", decision)


_BLOCKER_VALUES = frozenset(b.value for b in AuthorizationBlocker)
# Exact variants the server produces (it never accepts caller evidence).
_BASE_BLOCKERS = tuple(b.value for b in evaluate_authorization().blockers)
_EXEC_BLOCKERS = tuple(b.value for b in evaluate_authorization(action="exec.run").blockers)
_DENY_CODES = frozenset({"missing_stream_id", "WINDOWS_TOOLPROXY_FAIL_CLOSED"})
_MALFORMED_CODES = frozenset({
    "FRAME_INVALID", "FRAME_TOO_LARGE", "FRAME_TRUNCATED", "FRAME_BAD_MAGIC",
    "FRAME_BAD_VERSION", "FRAME_BAD_FLAGS", "FRAME_LENGTH_MISMATCH", "FRAME_BAD_UTF8",
    "FRAME_BAD_JSON", "FRAME_NOT_OBJECT", "FRAME_NOT_BYTES",
    "ENVELOPE_UNKNOWN_KEY", "ENVELOPE_BAD_TOKEN_TYPE", "ENVELOPE_BAD_ACTION",
    "ENVELOPE_BAD_ARGS", "ENVELOPE_BAD_META",
})


def validate_response(
    resp: Any,
    *,
    action: Optional[str] = None,
    stream_id_sent: Optional[bool] = None,
) -> Dict[str, Any]:
    """Accept only an exact typed fail-closed deny; anything else is a protocol error.

    A peer holding the shared key must not be able to report success/authorization.

    Request binding (the client always binds both):
      * ``action`` — the action actually transmitted. The deny must carry the
        exact blocker list the server derives for it (``exec.run`` requires
        ``EXEC_RUN_DISABLED``; other actions must not carry it).
      * ``stream_id_sent`` — whether a stream_id marker was actually
        transmitted. The deny code must be ``WINDOWS_TOOLPROXY_FAIL_CLOSED``
        if it was and ``missing_stream_id`` if it was not.
      * When bound, an ``error/malformed_request`` reply is rejected outright:
        the transmitted request was locally validated and well-formed, so a
        malformed verdict contradicts it (and would carry blockers that are
        not derived from the sent action, e.g. lacking ``EXEC_RUN_DISABLED``).
    Unbound calls (both ``None``) accept every server-generated variant.
    """
    if action is not None and (not isinstance(action, str) or not _ACTION_RE.fullmatch(action)):
        raise ResponseRejected(detail="bound action invalid")
    if stream_id_sent is not None and not isinstance(stream_id_sent, bool):
        raise ResponseRejected(detail="bound stream_id flag invalid")
    bound = action is not None or stream_id_sent is not None
    if not isinstance(resp, dict) or set(resp) != _RESPONSE_KEYS:
        raise ResponseRejected(detail="unexpected response keys")
    if resp["apiVersion"] != API_VERSION:
        raise ResponseRejected(detail="apiVersion")
    if resp["ok"] is not False:
        raise ResponseRejected(detail="ok must be false")
    if resp["authorized"] is not False:
        raise ResponseRejected(detail="authorized must be false")
    if resp["authorization_state"] != AuthorizationState.BLOCKED.value:
        raise ResponseRejected(detail="authorization_state must be BLOCKED")
    error_class, error, code = resp["error_class"], resp["error"], resp["code"]
    if not isinstance(error, str) or not isinstance(code, str):
        raise ResponseRejected(detail="error/code type")
    # Only the exact (error_class, error, code, blockers) combinations the
    # server generates are accepted; free text or hidden blockers are rejected.
    if error_class == "deny":
        if error != "denied" or code not in _DENY_CODES:
            raise ResponseRejected(detail="deny error/code")
        if stream_id_sent is not None:
            expected_code = "WINDOWS_TOOLPROXY_FAIL_CLOSED" if stream_id_sent else "missing_stream_id"
            if code != expected_code:
                raise ResponseRejected(detail="deny code contradicts transmitted stream_id")
        allowed_blockers: Tuple[Tuple[str, ...], ...]
        if action is None:
            allowed_blockers = (_BASE_BLOCKERS, _EXEC_BLOCKERS)
        elif action == "exec.run":
            allowed_blockers = (_EXEC_BLOCKERS,)
        else:
            allowed_blockers = (_BASE_BLOCKERS,)
    elif error_class == "error":
        if bound:
            raise ResponseRejected(detail="malformed_request contradicts the validated transmitted request")
        if error != "malformed_request" or code not in _MALFORMED_CODES:
            raise ResponseRejected(detail="error error/code")
        allowed_blockers = (_BASE_BLOCKERS,)
    else:
        raise ResponseRejected(detail="error_class")
    if not isinstance(resp["trace_id"], str) or not _SERVER_TRACE_RE.fullmatch(resp["trace_id"]):
        raise ResponseRejected(detail="trace_id")
    blockers = resp["blockers"]
    if (
        not isinstance(blockers, list)
        or not all(isinstance(b, str) and b in _BLOCKER_VALUES for b in blockers)
        or tuple(blockers) not in allowed_blockers
    ):
        raise ResponseRejected(detail="blockers")
    return resp


# =============================================================================
# Platform / address helpers
# =============================================================================
def _is_windows_runtime() -> bool:
    return sys.platform == "win32"


def _require_windows(platform: Optional[str]) -> None:
    reported = sys.platform if platform is None else platform
    if reported != "win32" or not _is_windows_runtime():
        raise WindowsIpcUnavailable()


def new_pipe_address() -> str:
    """Generated only; no caller-supplied pipe names are accepted."""
    return PIPE_PREFIX + uuid.uuid4().hex


def validate_pipe_address(address: Any) -> str:
    if (
        type(address) is not str
        or len(address) != len(PIPE_PREFIX) + 32
        or not _PIPE_RE.fullmatch(address)
    ):
        raise IpcConfigError("PIPE_ADDRESS_REJECTED")
    return address


def _make_pipe_listener(address: str, *, boundary: Optional[Any] = None) -> Any:
    """stdlib PipeListener whose instances also set PIPE_REJECT_REMOTE_CLIENTS.

    Handle ownership (exactly one owner at any time):
      * queued (not yet accepting) instances belong to the listener; only
        ``close()`` closes them;
      * ``accept()`` moves the oldest instance out of the queue under
        ``_nf_lock`` (the same lock ``close()`` takes), so a concurrent
        ``close()`` can neither mutate the queue mid-append/pop nor reach the
        dequeued handle;
      * the dequeued handle is closed exactly once by ``accept()`` on every
        failure path (including exceptions from ``GetOverlappedResult``) and
        otherwise transferred to the returned ``PipeConnection``;
      * after ``close()`` no new instance is created.
    ``accept(cancelled)`` polls the overlapped ConnectNamedPipe in short
    slices and cancels it once ``cancelled`` is set.

    Default mode remains diagnostic. A trusted host-only boundary creates and
    checks every instance; errors are fatal, never a fallback to default ACLs.
    The peer is checked while accept still exclusively owns the handle.
    """
    import _winapi
    from multiprocessing.connection import BUFSIZE, PipeConnection, PipeListener

    def _close_handle_quietly(handle: Any) -> None:
        try:
            _winapi.CloseHandle(handle)
        except OSError:
            pass

    class _LocalOnlyPipeListener(PipeListener):  # type: ignore[misc, valid-type]
        def __init__(self, address: str) -> None:
            self._nf_lock = threading.Lock()
            self._nf_closed = False
            super().__init__(address)
            # stdlib installs ``close`` as an instance-level Finalize over the
            # queue list; route it through the ownership lock (runs once).
            self._nf_finalize = self.close
            self.close = self._nf_close

        def _nf_close(self) -> None:
            with self._nf_lock:
                if self._nf_closed:
                    return
                self._nf_closed = True
                self._nf_finalize()

        def accept(self, cancelled: Optional[threading.Event] = None) -> Any:
            if cancelled is None:
                # Never use the unlocked stdlib queue path.
                cancelled = threading.Event()
            with self._nf_lock:
                if self._nf_closed or cancelled.is_set():
                    raise TransportClosed(detail="accept cancelled")
                # Keep one spare listening instance queued (listener-owned) and
                # take exclusive ownership of the oldest one.
                self._handle_queue.append(self._new_handle())
                handle = self._handle_queue.pop(0)
            conn = None
            try:
                conn = self._nf_connect(handle, cancelled)
            finally:
                if conn is None:
                    _close_handle_quietly(handle)  # the single close of an unowned handle
            return conn

        def _nf_connect(self, handle: Any, cancelled: threading.Event) -> Any:
            """Connect ``handle``; never closes it (the caller owns it)."""
            try:
                ov = _winapi.ConnectNamedPipe(handle, overlapped=True)
            except OSError as exc:
                if getattr(exc, "winerror", None) != _winapi.ERROR_NO_DATA:
                    raise
                if boundary is not None:
                    raise TransportClosed(detail="peer left before verification") from None
                return PipeConnection(handle)  # diagnostic stdlib parity
            completed = False
            try:
                while _winapi.WaitForMultipleObjects([ov.event], False, _ACCEPT_POLL_MS) != _winapi.WAIT_OBJECT_0:
                    if cancelled.is_set():
                        raise TransportClosed(detail="accept cancelled")
                _, err = ov.GetOverlappedResult(True)
                completed = True
            finally:
                if not completed:
                    # Settle the overlapped op before the caller closes the handle.
                    try:
                        ov.cancel()
                    except Exception:  # noqa: BLE001 - best-effort cancel
                        pass
                    try:
                        ov.GetOverlappedResult(True)
                    except Exception:  # noqa: BLE001 - already failing; handle still closed once
                        pass
            if err != 0:
                raise TransportClosed(detail="accept failed")
            if boundary is not None:
                if cancelled.is_set():
                    raise TransportClosed(detail="accept cancelled")
                if boundary.verify_connected(handle) is not True:
                    raise TransportClosed(detail="role peer verification failed")
            return PipeConnection(handle)

        def _new_handle(self, first: bool = False) -> Any:
            if boundary is not None:
                return boundary.create_instance(self._address, first=first, buffer_bytes=BUFSIZE)
            flags = _winapi.PIPE_ACCESS_DUPLEX | _winapi.FILE_FLAG_OVERLAPPED
            if first:
                flags |= _winapi.FILE_FLAG_FIRST_PIPE_INSTANCE
            return _winapi.CreateNamedPipe(
                self._address, flags,
                _winapi.PIPE_TYPE_MESSAGE | _winapi.PIPE_READMODE_MESSAGE
                | _winapi.PIPE_WAIT | _PIPE_REJECT_REMOTE_CLIENTS,
                _winapi.PIPE_UNLIMITED_INSTANCES, BUFSIZE, BUFSIZE,
                _winapi.NMPWAIT_WAIT_FOREVER, _winapi.NULL,
            )

    return _LocalOnlyPipeListener(validate_pipe_address(address))


def _pipe_connect(address: str, deadline: float, cancelled: Optional[threading.Event] = None) -> Any:
    """Deadline-bounded, cancellable client connect (replaces stdlib ``Client``).

    Opens with SECURITY_SQOS_PRESENT|SECURITY_IDENTIFICATION so the server
    can at most identify, never impersonate, the client. Busy-pipe waits are
    sliced into short ``WaitNamedPipe`` calls so the caller deadline and
    ``cancelled`` are honoured; no connect outlives the deadline by more
    than one slice.
    """
    import _winapi
    from multiprocessing.connection import PipeConnection

    address = validate_pipe_address(address)
    while True:
        left = deadline - time.monotonic()
        if left <= 0 or (cancelled is not None and cancelled.is_set()):
            raise IpcTimeout(detail="connect deadline exceeded")
        try:
            handle = _winapi.CreateFile(
                address, _PIPE_CLIENT_ACCESS, 0, _winapi.NULL,
                _winapi.OPEN_EXISTING,
                _winapi.FILE_FLAG_OVERLAPPED | _SECURITY_SQOS_PRESENT | _SECURITY_IDENTIFICATION,
                _winapi.NULL,
            )
        except OSError as exc:
            if getattr(exc, "winerror", None) != _winapi.ERROR_PIPE_BUSY:
                raise TransportClosed(detail=type(exc).__name__) from None
            try:
                _winapi.WaitNamedPipe(address, max(1, min(_CONNECT_POLL_MS, int(left * 1000))))
            except OSError as wexc:
                if getattr(wexc, "winerror", None) not in (_winapi.ERROR_SEM_TIMEOUT, _winapi.ERROR_PIPE_BUSY):
                    raise TransportClosed(detail=type(wexc).__name__) from None
            continue
        break
    try:
        _winapi.SetNamedPipeHandleState(handle, _winapi.PIPE_READMODE_MESSAGE, None, None)
    except OSError:
        _winapi.CloseHandle(handle)
        raise TransportClosed(detail="SetNamedPipeHandleState") from None
    return PipeConnection(handle)


# =============================================================================
# Server
# =============================================================================
@dataclass
class _Stats:
    connections: int = 0
    denied: int = 0
    errors: int = 0
    handshake_failures: int = 0
    timeouts: int = 0
    oversize: int = 0


class WindowsToolProxyIpcServer:
    """Fail-closed AF_PIPE ToolProxy IPC facade. One request per connection,
    connections handled serially, every request denied with a typed reason."""

    def __init__(
        self,
        *,
        max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
        io_timeout: float = DEFAULT_IO_TIMEOUT,
        handshake_timeout: float = DEFAULT_HANDSHAKE_TIMEOUT,
        platform: Optional[str] = None,
    ) -> None:
        self.max_request_bytes = validate_max_bytes(max_request_bytes)
        self.io_timeout = validate_timeout(io_timeout, name="io_timeout")
        self.handshake_timeout = validate_timeout(handshake_timeout, name="handshake_timeout")
        self._platform = platform
        self._address = new_pipe_address()
        self._authkey = secrets.token_bytes(AUTHKEY_BYTES)
        self._listener: Optional[Any] = None
        self._thread: Optional[threading.Thread] = None
        self._active_conn: Optional[Any] = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._stats = _Stats()
        self._audit: Deque[Dict[str, Any]] = deque(maxlen=_AUDIT_MAX)
        self._stopped = False

    # -- public properties --------------------------------------------------
    @property
    def address(self) -> str:
        return self._address

    @property
    def authkey(self) -> bytes:
        return self._authkey

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return dict(self._stats.__dict__)

    def audit_snapshot(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._audit]

    # -- lifecycle -----------------------------------------------------------
    def start(self) -> "WindowsToolProxyIpcServer":
        _require_windows(self._platform)
        if self._thread is not None or self._stopped:
            raise IpcConfigError("SERVER_ALREADY_STARTED")
        # No stdlib authkey: the stdlib challenge has no timeout, so a silent
        # peer could block accept(). Our handshake is bounded.
        self._listener = self._open_listener()
        self._thread = threading.Thread(target=self._serve, name="nf-win-toolproxy-ipc", daemon=True)
        self._thread.start()
        return self

    def _open_listener(self) -> Any:
        """Default diagnostic listener; the trusted host adapter may override."""
        return _make_pipe_listener(self._address)

    def stop(self, join_timeout: Optional[float] = None) -> Dict[str, Any]:
        """Idempotent clean shutdown. Returns a report; never raises for I/O.

        ``join_timeout`` bounds the whole call (abort active connection +
        join) with one monotonic deadline. The default is clamped to
        ``MAX_TIMEOUT`` so every valid configuration can stop. A pending
        ``accept()`` observes ``_stop`` within one poll slice, so no wake
        client is needed; if the deadline expires first, ``clean`` is False
        and calling ``stop()`` again re-aborts and re-joins.

        The listener is never closed while the serving thread (the only
        ``accept()`` caller) is alive: that thread closes it on exit, and
        ``stop()`` closes it only once the thread is gone (or never ran).
        ``clean`` is True only when the thread has finished AND the listener
        is closed.
        """
        if join_timeout is None:
            join_timeout = min(self._connection_budget() + 1.0, MAX_TIMEOUT)
        join_timeout = validate_timeout(join_timeout, name="join_timeout")
        deadline = time.monotonic() + join_timeout
        self._stop.set()
        self._stopped = True
        # Cancel pending I/O of an accepted connection instead of waiting it out.
        self._abort_active()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=max(0.0, deadline - time.monotonic()))
        thread_alive = thread is not None and thread.is_alive()
        if not thread_alive:
            self._close_listener()
        with self._lock:
            listener_closed = self._listener is None
        return {
            "clean": (not thread_alive) and listener_closed,
            "thread_alive": thread_alive,
            "listener_closed": listener_closed,
        }

    def __enter__(self) -> "WindowsToolProxyIpcServer":
        return self.start()

    def __exit__(self, *exc: Any) -> None:
        self.stop()

    # -- internals -----------------------------------------------------------
    def _connection_budget(self) -> float:
        """One deadline per accepted connection: handshake + request recv + response send."""
        return self.handshake_timeout + 2 * self.io_timeout + 0.5

    def _close_listener(self) -> None:
        """Detach and close the listener exactly once (atomic swap under the lock).

        Called only by the serving thread on exit or by ``stop()`` after that
        thread is gone, so it never races an in-progress ``accept()``.
        """
        with self._lock:
            listener, self._listener = self._listener, None
        if listener is not None:
            try:
                listener.close()
            except Exception:  # noqa: BLE001 - best-effort release
                pass

    def _abort_active(self, conn: Any = None) -> None:
        """Close the active connection (cancels its pending I/O). Single closer."""
        with self._lock:
            cur = self._active_conn
            if cur is None or (conn is not None and cur is not conn):
                return
            self._active_conn = None
        try:
            cur.close()
        except Exception:  # noqa: BLE001 - best-effort cancel
            pass

    def _record(self, decision: str, code: str, trace_id: str = "") -> None:
        with self._lock:
            self._audit.append({
                "ts": time.time(),
                "decision": decision,
                "code": code,
                "trace_id": trace_id,
            })

    def _bump(self, name: str) -> None:
        with self._lock:
            setattr(self._stats, name, getattr(self._stats, name) + 1)

    def _serve(self) -> None:
        listener = self._listener
        try:
            while listener is not None and not self._stop.is_set():
                try:
                    conn = listener.accept(self._stop)
                except (OSError, EOFError, ValueError, AssertionError, WindowsToolProxyIpcError):
                    # Fail closed: stop serving instead of spinning on accept errors.
                    if not self._stop.is_set():
                        self._record("error", "ACCEPT_FAILED")
                    break
                with self._lock:
                    self._active_conn = conn
                # Per-connection deadline: closing the connection cancels any
                # pending read/write (including a peer that never reads).
                watchdog = threading.Timer(self._connection_budget(), self._abort_active, args=(conn,))
                watchdog.daemon = True
                watchdog.start()
                try:
                    if self._stop.is_set():
                        break
                    self._bump("connections")
                    self._handle_connection(conn)
                except Exception:  # noqa: BLE001 - isolate one connection's failure
                    self._bump("errors")
                    self._record("error", "CONNECTION_FAILED")
                finally:
                    watchdog.cancel()
                    watchdog.join()
                    self._abort_active(conn)
        finally:
            # The accept owner closes the listener; stop() never does while we run.
            self._close_listener()

    def _observe_authenticated_deny(self, conn: Any, frame: bytes, trace_id: str) -> None:
        """Trusted broker diagnostic hook; cannot select or replace the reply.

        Only called after mutual HMAC, bounded receive and typed DENY validation.
        The default transport deliberately performs no canonical state access.
        """

    def _handle_connection(self, conn: Any) -> None:
        try:
            server_handshake(conn, self._authkey, self.handshake_timeout)
        except IpcTimeout:
            self._bump("timeouts")
            self._bump("handshake_failures")
            self._record("error", "HANDSHAKE_TIMEOUT")
            return
        except HandshakeFailed:
            self._bump("handshake_failures")
            self._record("error", "HANDSHAKE_FAILED")
            return
        try:
            frame = recv_bounded(conn, FRAME_HEADER_LEN + self.max_request_bytes, self.io_timeout)
        except FrameTooLarge:
            # Connection is no longer writable; close without reply.
            self._bump("oversize")
            self._record("error", "FRAME_TOO_LARGE")
            return
        except IpcTimeout:
            self._bump("timeouts")
            self._record("error", "REQUEST_TIMEOUT")
            return
        except TransportClosed:
            self._bump("errors")
            self._record("error", "TRANSPORT_CLOSED")
            return
        resp = handle_request_frame(frame, max_request_bytes=self.max_request_bytes)
        if resp["code"] == "WINDOWS_TOOLPROXY_FAIL_CLOSED":
            try:
                self._observe_authenticated_deny(conn, frame, resp["trace_id"])
            except Exception:
                # Diagnostic failure never changes the already-built typed deny.
                self._record("error", "SESSION_OBSERVATION_FAILED", resp["trace_id"])
        if resp["error_class"] == "deny":
            self._bump("denied")
        else:
            self._bump("errors")
        self._record(resp["error_class"], resp["code"], resp["trace_id"])
        try:
            conn.send_bytes(encode_frame(resp, max_payload_bytes=DEFAULT_MAX_RESPONSE_BYTES))
        except _SEND_ERRORS + (FrameError,):
            self._record("error", "RESPONSE_SEND_FAILED", resp["trace_id"])


# =============================================================================
# Client
# =============================================================================
def client_request(
    address: str,
    authkey: bytes,
    envelope: Dict[str, Any],
    *,
    max_request_bytes: int = DEFAULT_MAX_REQUEST_BYTES,
    max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES,
    timeout: float = DEFAULT_IO_TIMEOUT,
    platform: Optional[str] = None,
) -> Dict[str, Any]:
    """Send one bounded request and return the validated typed (always non-ok) response.

    ``timeout`` is one caller deadline for the whole exchange (connect,
    handshake, send, receive). The exchange runs on a helper thread; on
    deadline the connection is closed and ``IpcTimeout`` is raised. The
    connect itself honours the same deadline (``_pipe_connect``).

    Peer identity and pipe DACL are unattested, so caller data must not leave
    this process: the envelope is size-bounded and validated locally, and only
    ``action`` plus a stream_id *presence* marker are transmitted. ``token``,
    ``args`` and all ``meta`` values (a bearer token may sit anywhere in them)
    are never sent. A malformed envelope raises ``FrameError`` with the
    ``ENVELOPE_*`` code before any connection is opened.
    """
    _require_windows(platform)
    # The caller deadline starts before ANY caller-controlled preprocessing
    # (key copy, size walk, encoding); every step below is O(1) or budget-bounded.
    timeout = validate_timeout(timeout)
    deadline = time.monotonic() + timeout
    address = validate_pipe_address(address)
    authkey = _validate_authkey(authkey)  # exact length checked before the copy
    max_request_bytes = validate_max_bytes(max_request_bytes)
    max_response_bytes = validate_max_bytes(max_response_bytes, name="max_response_bytes")
    if not isinstance(envelope, dict):
        raise FrameError("FRAME_NOT_OBJECT")
    # Oversize requests are rejected before any copy, escape, int conversion
    # or connection.
    _bounded_json_size(envelope, max_request_bytes, deadline=deadline)
    issue = validate_envelope(envelope)
    if issue:
        raise FrameError(issue)
    outbound: Dict[str, Any] = {"action": str(envelope["action"])}
    if (envelope.get("meta") or {}).get("stream_id"):
        outbound["meta"] = {"stream_id": _STREAM_ID_PRESENT}
    frame = encode_frame(outbound, max_payload_bytes=max_request_bytes)
    # Bind response validation to exactly what goes on the wire.
    sent = decode_frame(frame, max_payload_bytes=max_request_bytes)
    sent_action = sent["action"]
    sent_meta = sent.get("meta") or {}
    sent_stream_id = isinstance(sent_meta, dict) and sent_meta.get("stream_id") == _STREAM_ID_PRESENT
    if time.monotonic() >= deadline:
        raise IpcTimeout(detail="client deadline exceeded")
    cancelled = threading.Event()
    box: Dict[str, Any] = {}
    conn_lock = threading.Lock()

    def remaining() -> float:
        left = deadline - time.monotonic()
        if left <= 0 or cancelled.is_set():
            raise IpcTimeout(detail="client deadline exceeded")
        return min(left, MAX_TIMEOUT)

    def close_conn() -> None:
        with conn_lock:
            conn = box.pop("conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001 - best-effort cancel of pending I/O
                pass

    def worker() -> None:
        try:
            try:
                conn = _pipe_connect(address, deadline, cancelled)
            except (OSError, EOFError) as exc:
                raise TransportClosed(detail=type(exc).__name__) from None
            with conn_lock:
                box["conn"] = conn
            if cancelled.is_set():
                close_conn()
                raise IpcTimeout(detail="client deadline exceeded")
            try:
                client_handshake(conn, authkey, remaining())
                try:
                    conn.send_bytes(frame)
                except _SEND_ERRORS:
                    raise TransportClosed(detail="send") from None
                box["data"] = recv_bounded(conn, FRAME_HEADER_LEN + max_response_bytes, remaining())
            finally:
                close_conn()
        except Exception as exc:  # noqa: BLE001 - re-raised on the caller thread
            box["exc"] = exc

    t = threading.Thread(target=worker, name="nf-win-toolproxy-ipc-client", daemon=True)
    t.start()
    t.join(timeout=max(0.0, deadline - time.monotonic()))
    if t.is_alive():
        cancelled.set()
        close_conn()
        raise IpcTimeout(detail="client exchange exceeded deadline")
    if "exc" in box:
        raise box["exc"]
    if "data" not in box:
        raise TransportClosed(detail="no response")
    return validate_response(
        decode_frame(box["data"], max_payload_bytes=max_response_bytes),
        action=sent_action,
        stream_id_sent=sent_stream_id,
    )


# =============================================================================
# Status report (never an acceptance gate)
# =============================================================================
def slice_status() -> Dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "mode": MODE,
        "backend": "AF_PIPE",
        "authorization_state": AuthorizationState.BLOCKED.value,
        "privileged_handler_bound": False,
        "exec_run_enabled": False,
        "tokens_issued": 0,
        "contract_epoch_modified": False,
        "toolproxy_windows_acl_attested": False,
        "peer_identity_attested": False,
        "toolproxy_capability_epoch_lease_attested": False,
        "windows_generated_test_sandbox_attested": False,
        "native_e2e_attested": False,
        "model_calls_authorized": 0,
        "native_runtime_started": False,
        "status": "BLOCKED",
    }
