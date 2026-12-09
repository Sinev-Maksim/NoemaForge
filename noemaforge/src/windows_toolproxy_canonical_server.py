"""Opt-in broker integration of qualified role IPC and canonical diagnostic claim.

All responses remain DENY, including a successful claim. Only a trusted host
may construct this server with protected paths, token and retained handles.
This is not a provider launcher, ToolProxy permit or live host attestation.
"""
from windows_toolproxy_role_boundary import RoleBoundDenyServer, RolePipeBoundary
from windows_toolproxy_preflight import BoundScope, READ_ONLY_ACTIONS
from windows_toolproxy_session import BoundDenySession, MATCH


class CanonicalRoleDenyServer(RoleBoundDenyServer):
    """Bind one broker-selected diagnostic scope to the actual HMAC handler."""

    def __init__(self, *, boundary, scope, token, tokens_dir, contracts_root,
                 lease_db, **kwargs):
        if (type(boundary) is not RolePipeBoundary or type(scope) is not BoundScope
                or type(scope.action) is not str or scope.action not in READ_ONLY_ACTIONS
                or scope.role != boundary._role):
            raise ValueError('CANONICAL_SERVER_BINDING_REQUIRED')
        super().__init__(boundary=boundary, **kwargs)
        self._session_binding = dict(scope=scope, token=token, tokens_dir=tokens_dir,
                                     contracts_root=contracts_root, lease_db=lease_db)

    def _observe_authenticated_deny(self, conn, frame, trace_id):
        # Called synchronously by the actual base HMAC handler, never by a
        # worker-supplied callback. The accepted handle remains server-owned.
        with self._lock:
            active = self._active_conn is conn and not self._stop.is_set()
        if not active or self._boundary._address != self.address:
            self._record('deny', 'SESSION_CONNECTION_NOT_CURRENT', trace_id)
            return
        session = BoundDenySession(boundary=self._boundary, connection=conn,
                                   **self._session_binding)
        status = session.consume_after_handshake(frame)
        # Do not expose arbitrary errors, credentials or state to the client.
        # Only the trusted local audit gets a fixed diagnostic outcome.
        self._record('deny', MATCH if status == MATCH else 'SESSION_REJECTED_NO_DISPATCH',
                     trace_id)
