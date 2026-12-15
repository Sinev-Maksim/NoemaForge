"""Fail-closed production composition for the Option A native CLI route.

This is a static preflight, not OS attestation, a grant, or an activation switch.
The real native transport and every live engine entry must pass this boundary.
No concrete host attestor has been qualified; even a complete configuration
cannot pass the live boundary. Synthetic tests may mock it, never a runtime flag.
"""
from dataclasses import dataclass
from pathlib import PureWindowsPath
from itertools import combinations


def require(ok, code):
    if not ok:
        raise ValueError(code)


def _separate(a, b):
    return a != b and a not in b.parents and b not in a.parents


@dataclass(frozen=True)
class ProductionPins:
    owner_key: object
    physical_lease: object
    database: object
    claims: object
    artifacts: object

    def __post_init__(self):
        from nw_native_cli_authority import ProtectedOwnerKey
        from nw_native_physical_fence import PhysicalLeasePin
        from windows_canonical_db_guard import DbPin, DB, directory_path, owner_sid
        from windows_claim_guard import ClaimPin
        from windows_host_artifact_guard import RuntimeArtifactPins
        require(type(self.owner_key) is ProtectedOwnerKey and
                type(self.physical_lease) is PhysicalLeasePin and
                type(self.database) is DbPin and type(self.claims) is ClaimPin and
                type(self.artifacts) is RuntimeArtifactPins,
                'LAB_PRODUCTION_PROTECTED_PINS_REQUIRED')
        require(owner_sid(self.owner_key.owner_sid) == self.database.owner == self.claims.owner == self.artifacts.owner,
                'LAB_PRODUCTION_OWNER_SCOPE')
        require(PureWindowsPath(self.physical_lease.database) == directory_path(self.database.directory)/DB,
                'LAB_PRODUCTION_DB_SCOPE')
        # Require the actual configured DB string to be a canonical local path,
        # not a URI, relative path or alternate data stream.
        require(self.physical_lease.database == self.database.directory + '\\' + DB,
                'LAB_PRODUCTION_DB_SCOPE')
        roots = self.roots()
        require(all(_separate(a, b) for a,b in combinations(roots,2)),
                'LAB_PRODUCTION_PROTECTED_ROOT_OVERLAP')
        self.artifacts.check_protected_roots(*(str(p) for p in roots))

    def roots(self):
        from windows_canonical_db_guard import directory_path
        return tuple(directory_path(p) for p in
                     (self.owner_key.root,self.database.directory,self.claims.directory))

    def check_runtime_scope(self, *, workspace, output_dir, ledger_root, scratch_dir,
                            executable_root, profile_roots, owner_home):
        """Lexical denial only; actual host verifier must prove OS identities/ACLs.

        The interactive owner's home may contain broker-owned subdirectories,
        but its actual authentication roots are never valid protected stores.
        """
        from windows_canonical_db_guard import directory_path
        require(type(profile_roots) is tuple and len(profile_roots)==2,
                'LAB_PRODUCTION_ROLE_ROOTS_REQUIRED')
        paths=tuple(directory_path(p) for p in
                    (workspace,output_dir,ledger_root,scratch_dir,executable_root,*profile_roots))
        home=directory_path(owner_home)
        forbidden=paths+(home/'.claude',home/'.codex',home/'.claude.json')
        require(all(_separate(root,other) for root in self.roots() for other in forbidden) and
                all(root!=home and root not in home.parents for root in self.roots()),
                'LAB_PRODUCTION_RUNTIME_ROOT_OVERLAP')


def protected_pins(authority, *, supervisor=None):
    """Check real class and mandatory configuration without invoking callbacks."""
    from nw_native_cli_authority import NativeHostAuthority
    require(type(authority) is NativeHostAuthority,'LAB_PRODUCTION_AUTHORITY_REQUIRED')
    if supervisor is not None:
        require(authority.s is supervisor,'LAB_PRODUCTION_SUPERVISOR_DRIFT')
    require(authority.key is None and authority._native_job_witness is True,
            'LAB_PRODUCTION_PROTECTED_AUTHORITY_REQUIRED')
    require(not authority._native_job_faulted and
            authority._job_cleanup_pending is None and
            authority._db_cleanup_pending is None and
            authority._claim_cleanup_pending is None and
            authority._artifact_cleanup_pending is None,'LAB_PRODUCTION_AUTHORITY_FAULTED')
    pins=ProductionPins(authority._protected_key,authority._physical_lease,
                        authority._protected_db_pin,authority._protected_claim_pin,authority._protected_artifact_pins)
    require(PureWindowsPath(authority.claim_root)==PureWindowsPath(pins.claims.directory),
            'LAB_PRODUCTION_CLAIM_SCOPE')
    return pins


def _require_integrity_core(authority):
    """Require the actual bound, leased and clean NEC Integrity Core.

    This is still only a local protocol check: the endpoint, retained collector,
    sole-writer exclusion and OS identities require independent host attestation.
    No request-supplied replacement, initialization, recovery or raw fallback.
    """
    from nw_witnessed_writers import WitnessedWriters
    from nw_witnessed_transitions import WitnessedTransitions
    writers = authority._witnessed_writers
    require(type(writers) is WitnessedWriters,
            'LAB_PRODUCTION_INTEGRITY_CORE_REQUIRED')
    require(type(writers._client) is WitnessedTransitions,
            'LAB_PRODUCTION_INTEGRITY_CLIENT_REQUIRED')
    # The existing Authority check enforces exact supervisor, database, claim
    # root and actual current-thread Ledger lease ownership. Keep the same
    # lock order: supervisor lease -> transition barrier -> observation.
    authority._check_writers_binding()
    writers.read()  # clean Witness head, full retained observation and semantic replay


def require_live_authority(authority, *, supervisor=None, baseline_sha256=None, workspace=None):
    pins=protected_pins(authority,supervisor=supervisor)
    if baseline_sha256 is not None or workspace is not None:
        pins.artifacts.check_baseline(workspace=workspace,baseline_sha256=baseline_sha256)
    _require_integrity_core(authority)
    # Deliberately no accepted OsAttestor implementation yet. Do NOT convert
    # this into a boolean, a protocol/type-shape check or report/hash acceptance.
    # A future reviewed concrete attestor must establish real current OS facts.
    raise ValueError('LAB_ACTUAL_HOST_ATTESTOR_UNAVAILABLE')


def require_live_composition(authority, engine, *, supervisor, baseline_sha256=None, workspace=None):
    from nw_windows_cli_engine import WindowsContainedEngine
    require(type(engine) is WindowsContainedEngine,'LAB_PRODUCTION_ENGINE_REQUIRED')
    require_live_authority(authority,supervisor=supervisor,baseline_sha256=baseline_sha256,workspace=workspace)


def require_live_transport(transport, *, supervisor, baseline_sha256=None, workspace=None):
    from nw_native_cli_transport import NativeTransport
    require(type(transport) is NativeTransport,'LAB_PRODUCTION_TRANSPORT_REQUIRED')
    require(transport.s is supervisor,'LAB_PRODUCTION_SUPERVISOR_DRIFT')
    require_live_composition(transport.authority,transport.engine,supervisor=supervisor,
                             baseline_sha256=baseline_sha256,workspace=workspace)
