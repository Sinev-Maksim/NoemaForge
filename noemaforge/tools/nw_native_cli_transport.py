"""Internal native CLI transport boundary for Option A.

No installed host verifier or approved live engine is supplied. The transport
consumes an authenticated per-call host lease, never raw credential material.
The current supervisor's disabled policy is checked before any host interaction.
"""
from dataclasses import dataclass
from pathlib import Path
import hashlib
from typing import Protocol, ContextManager
from nw_native_cli_accounting import require, sha
from nw_native_cli_launch import build_plan, LaunchPlan
from nw_native_cli_round_driver import TransportResult, _plain, _read_stdout


@dataclass(frozen=True)
class HostLaunchLease:
    role: str
    call_id: str
    launch_sha256: str
    owner_grant_sha256: str
    host_epoch: str
    profile_sid: str
    # Opaque lease capability, not a file, JSON boolean or serialized secret.
    capability: object


class HostAuthority(Protocol):
    def acquire(self, *, plan: LaunchPlan, reservation: dict, grant: dict,
                workspace: Path, output_dir: Path) -> ContextManager[HostLaunchLease]: ...
    def check(self, lease: HostLaunchLease, *, plan: LaunchPlan, phase: str) -> None: ...


class ContainedEngine(Protocol):
    def execute(self, *, plan: LaunchPlan, lease: HostLaunchLease, authority: HostAuthority,
                cwd: Path, stdout: Path, stderr: Path) -> TransportResult: ...


class NativeTransport:
    """Use actual ledger reservation and the same authenticated lease at resume/exit.

    A qualified engine must call authority.check immediately before process
    resume, and enforce the approved ACL, egress, native auth and Job Object
    boundary. Python protocol typing does not prove that implementation exists.
    No default engine, permit, environment inheritance, shell or fallback.
    """
    def __init__(self, supervisor, *, models, authority=None, engine=None, max_turns=15):
        require(type(models) is dict and set(models) == {'implementer', 'reviewer'}, 'LAB_EXPLICIT_MODELS_REQUIRED')
        self.s = supervisor
        self.models = dict(models)
        self.authority = authority
        self.engine = engine
        self.max_turns = max_turns

    def call(self, *, role, call_id, prompt, cwd, stdout, stderr, timeout_sec, claude_estimate_cap_usd):
        state = self.s.state(); policy = state['policy']
        require(policy['provider_execution_enabled'] is True and
                policy['trusted_native_adapter_attested'] is True and
                policy['native_nf_model_calls_authorized'] == 0, 'PROVIDER_DISPATCH_POLICY_DISABLED')
        require(self.authority is not None and self.engine is not None, 'LAB_VERIFIED_HOST_ENGINE_REQUIRED')
        # Policy flags alone cannot turn synthetic protocol objects into a live host.
        from nw_production_composition import require_live_transport
        require_live_transport(self,supervisor=self.s)
        lab = state['lab_accounting']
        require(role in self.models and call_id in lab['calls'], 'LAB_TRANSPORT_RESERVATION_REQUIRED')
        reservation = lab['calls'][call_id]
        grant = lab['grants'][reservation['grant_id']]
        require(reservation['role'] == role and reservation['outcome'] == 'UNKNOWN_RESERVED' and
                reservation['claude_estimate_cap_usd'] == claude_estimate_cap_usd and
                grant['pending_' + role + '_call_id'] == call_id, 'LAB_TRANSPORT_RESERVATION_MISMATCH')
        plan = build_plan(role=role, call_id=call_id, model=self.models[role], prompt=prompt,
                          timeout_sec=timeout_sec, claude_estimate_cap_usd=claude_estimate_cap_usd,
                          max_turns=self.max_turns)
        require(reservation['exe_sha256'] == plan.exe_sha256, 'LAB_TRANSPORT_PIN_DRIFT')
        cwd, stdout, stderr = map(Path, (cwd, stdout, stderr))
        _plain(cwd, directory=True); _plain(stdout.parent, directory=True)
        require(stdout.parent == stderr.parent and stdout != stderr and not stdout.exists() and
                not stderr.exists() and not stdout.is_symlink() and not stderr.is_symlink(), 'LAB_TRANSPORT_OUTPUT_PATH')
        with self.authority.acquire(plan=plan, reservation=reservation, grant=grant,
                                    workspace=cwd, output_dir=stdout.parent) as lease:
            require(type(lease) is HostLaunchLease and lease.role == role and lease.call_id == call_id and
                    lease.launch_sha256 == plan.digest() and lease.owner_grant_sha256 == grant['owner_grant_sha256'] and
                    lease.capability is not None, 'LAB_HOST_LEASE_SCOPE')
            sha(lease.host_epoch)
            self.authority.check(lease, plan=plan, phase='before_launch')
            result = self.engine.execute(plan=plan, lease=lease, authority=self.authority, cwd=cwd,
                                         stdout=stdout, stderr=stderr)
            self.authority.check(lease, plan=plan, phase='after_exit')
            require(type(result) is TransportResult and result.role == role and result.call_id == call_id and
                    result.exe_sha256 == plan.exe_sha256 and type(result.exit_code) is int and
                    type(result.timed_out) is bool, 'LAB_ENGINE_RESULT_SCOPE')
            data = _read_stdout(stdout)
            require(hashlib.sha256(data).hexdigest() == result.stdout_sha256, 'LAB_ENGINE_STDOUT_DRIFT')
            _plain(stderr)
            return result
