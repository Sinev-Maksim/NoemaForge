"""Join signed owner consent, one-use claims and independently verified host leases.

No OS attestor, key provisioning or grant issuer is installed here. The
attestor must be trusted code running outside both provider containers. The
existing hard-disabled supervisor/engine policy remains unchanged. The
protected-store mode reloads its pinned key for every grant verification.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
import threading
import re
from typing import Protocol, ContextManager
from nw_native_cli_accounting import require, sha
from nw_native_cli_grant import verify_recorded_grant, claim_launch
from nw_native_cli_launch import LaunchPlan, build_plan
from nw_native_cli_transport import HostLaunchLease
from nw_windows_cli_engine import PreparedWindowsBinding, validate_binding

PHASES = ('before_launch', 'before_prepare', 'before_create', 'before_resume', 'after_exit')


@dataclass(frozen=True)
class HostFacts:
    host_epoch: str
    scope_sha256: str
    owner_home: str
    binding: PreparedWindowsBinding


class OsAttestor(Protocol):
    def acquire(self, *, plan, workspace, output_dir, claim_root) -> ContextManager[HostFacts]: ...
    def verify_current(self, facts, *, plan, phase) -> None: ...
    def verify_suspended_process(self, facts, *, plan, pid, process_handle, job_handle) -> None: ...


@dataclass(frozen=True)
class ProtectedOwnerKey:
    """Trusted broker configuration, never supplied by a worker or grant."""
    root: str
    owner_sid: str
    ciphertext_sha256: str

    def __post_init__(self):
        require(type(self.root) is str and 4 <= len(self.root) <= 240 and
                type(self.owner_sid) is str and re.fullmatch(r'S-1-5-21(?:-[0-9]+){4}', self.owner_sid) is not None and
                type(self.ciphertext_sha256) is str and re.fullmatch(r'[0-9a-f]{64}', self.ciphertext_sha256) is not None,
                'LAB_AUTHORITY_PROTECTED_KEY_PIN_REQUIRED')


class NativeHostAuthority:
    """Strictly ordered, one-use host session; no default attestor or key loader."""
    def __init__(self, supervisor, *, trusted_key=None, protected_key=None, load_grant, attestor, claim_root,
                 native_job_witness=False, physical_lease=None, protected_db_pin=None, protected_claim_pin=None,
                 protected_artifact_pins=None, witnessed_writers=None):
        raw_mode = type(trusted_key) is bytes and len(trusted_key) >= 32 and protected_key is None
        store_mode = trusted_key is None and type(protected_key) is ProtectedOwnerKey
        require((raw_mode or store_mode) and callable(load_grant) and
                attestor is not None, 'LAB_AUTHORITY_DEPENDENCIES_REQUIRED')
        require(type(native_job_witness) is bool and (not native_job_witness or store_mode),
                'LAB_AUTHORITY_NATIVE_JOB_REQUIRES_PROTECTED_KEY')
        if physical_lease is not None:
            from nw_native_physical_fence import PhysicalLeasePin
            require(type(physical_lease) is PhysicalLeasePin and native_job_witness and store_mode,
                    'LAB_AUTHORITY_PHYSICAL_FENCE_REQUIRES_NATIVE_WITNESS')
        if protected_db_pin is not None:
            from nw_native_physical_fence import _guard_matches
            from windows_canonical_db_guard import DbPin
            require(physical_lease is not None and store_mode and
                    type(protected_db_pin) is DbPin and protected_db_pin.owner == protected_key.owner_sid and
                    _guard_matches(protected_db_pin, Path(physical_lease.database)),
                    'LAB_AUTHORITY_PROTECTED_DB_SCOPE')
        if protected_claim_pin is not None:
            from windows_claim_guard import ClaimPin, disjoint_claim_root
            require(type(protected_claim_pin) is ClaimPin and protected_db_pin is not None and
                    protected_claim_pin.owner == protected_key.owner_sid and
                    Path(protected_claim_pin.directory) == Path(claim_root) and
                    disjoint_claim_root(protected_claim_pin, protected_db_pin.directory, protected_key.root),
                    'LAB_AUTHORITY_PROTECTED_CLAIM_SCOPE')
        if protected_artifact_pins is not None:
            from windows_host_artifact_guard import RuntimeArtifactPins
            require(type(protected_artifact_pins) is RuntimeArtifactPins and protected_claim_pin is not None and
                    protected_artifact_pins.owner == protected_key.owner_sid,
                    'LAB_AUTHORITY_PROTECTED_ARTIFACT_SCOPE')
            protected_artifact_pins.check_protected_roots(protected_key.root, protected_db_pin.directory,
                                                          protected_claim_pin.directory)
        from nw_witnessed_writers import WitnessedWriters, _LedgerView
        if witnessed_writers is not None:
            require(type(witnessed_writers) is WitnessedWriters and protected_artifact_pins is not None,
                    'LAB_AUTHORITY_WITNESSED_WRITERS_SCOPE')
            witnessed_writers.require_bound(supervisor=supervisor,database=physical_lease.database,
                                             claim_root=claim_root)
        else:
            require(type(getattr(supervisor,'ledger',None)) is not _LedgerView,
                    'LAB_AUTHORITY_WITNESSED_WRITERS_REQUIRED')
        self._witnessed_writers = witnessed_writers
        self._protected_artifact_pins = protected_artifact_pins
        self._artifact_cleanup_pending = None
        self._protected_claim_pin = protected_claim_pin
        self._claim_cleanup_pending = None
        self._physical_lease = physical_lease
        self._protected_db_pin = protected_db_pin
        self._db_cleanup_pending = None
        # Raw-key injection remains for explicit synthetic/legacy callers only.
        # Protected mode has no cached key, env lookup or fallback.
        self.s = supervisor; self.key = trusted_key; self.load_grant = load_grant
        self._protected_key = protected_key
        self.attestor = attestor; self.claim_root = Path(claim_root)
        self._lock = threading.Lock(); self._active = None
        # Explicit candidate mode. Legacy fixtures are not real host attestations.
        self._native_job_witness = native_job_witness
        self._native_job_faulted = False
        self._job_cleanup_pending = None

    def _check_writers_binding(self):
        from nw_witnessed_writers import _LedgerView
        writers = self._witnessed_writers
        if writers is None:
            require(type(getattr(self.s,'ledger',None)) is not _LedgerView,
                    'LAB_AUTHORITY_WITNESSED_WRITERS_REQUIRED')
        else:
            writers.require_bound(supervisor=self.s,database=self._physical_lease.database,
                                  claim_root=self.claim_root)
            writers.require_lease()

    def _verify_grant(self, plan, reservation, facts, envelope):
        pin = self._protected_key
        if pin is not None:
            from windows_owner_key_store import load_owner_key
            key = load_owner_key(root=pin.root, expected_owner_sid=pin.owner_sid,
                                 expected_blob_sha256=pin.ciphertext_sha256)
            require(type(key) is bytes and len(key) == 32 and any(key), 'LAB_AUTHORITY_PROTECTED_KEY_INVALID')
        else:
            key = self.key
        try:
            return verify_recorded_grant(self.s, envelope, trusted_key=key,
                        expected_host_epoch=facts.host_epoch, expected_scope_sha256=facts.scope_sha256,
                        reservation=reservation, plan=plan)
        finally:
            # Drop this reference; Python cannot guarantee byte zeroization.
            del key

    @contextmanager
    def acquire(self, *, plan, reservation, grant, workspace, output_dir):
        self._check_writers_binding()
        require(self._lock.acquire(blocking=False), 'LAB_AUTHORITY_LEASE_ALREADY_ACTIVE')
        fence = None
        claim_guard = None
        artifact_guard = None
        fully_completed = False
        try:
            require(not self._native_job_faulted, 'LAB_AUTHORITY_NATIVE_JOB_FAULTED')
            policy = self.s.state()['policy']
            require(policy['provider_execution_enabled'] is True and policy['trusted_native_adapter_attested'] is True and
                    policy['native_nf_model_calls_authorized'] == 0, 'PROVIDER_DISPATCH_POLICY_DISABLED')
            # Direct callers must pass the same fail-closed boundary as the
            # transport and engine, before loading a grant or touching host state.
            from nw_production_composition import require_live_authority
            require_live_authority(self, supervisor=self.s)
            require(type(plan) is LaunchPlan and plan.call_id == reservation['id'], 'LAB_AUTHORITY_PLAN_SCOPE')
            # The launcher must use the exact fixed plan; a custom argv cannot
            # be smuggled in via a manually constructed LaunchPlan.
            turns = (int(plan.argv[plan.argv.index('--max-turns')+1]) if plan.role == 'implementer' else 15)
            require(plan == build_plan(role=plan.role, call_id=plan.call_id, model=plan.model,
                        prompt=plan.stdin.decode('utf-8'), timeout_sec=plan.timeout_sec,
                        claude_estimate_cap_usd=reservation['claude_estimate_cap_usd'], max_turns=turns), 'LAB_AUTHORITY_CUSTOM_ARGV_BLOCKED')
            envelope = self.load_grant(reservation['grant_id'])
            with self.attestor.acquire(plan=plan, workspace=workspace, output_dir=output_dir, claim_root=self.claim_root) as facts:
                require(type(facts) is HostFacts, 'LAB_HOST_FACTS_REQUIRED')
                sha(facts.host_epoch); sha(facts.scope_sha256)
                signed = self._verify_grant(plan, reservation, facts, envelope)
                require(signed['owner_grant_sha256'] == grant['owner_grant_sha256'], 'LAB_AUTHORITY_GRANT_DRIFT')
                require(type(facts.binding) is PreparedWindowsBinding and
                        facts.binding.acl_policy_sha256 == envelope['payload']['acl_policy_sha256'] and
                        facts.binding.egress_policy_sha256 == envelope['payload']['egress_policy_sha256'], 'LAB_AUTHORITY_POLICY_DRIFT')
                if self._witnessed_writers is not None:
                    self._witnessed_writers.require_bound(ledger_root=facts.binding.ledger_root)
                profile = next(p for p in facts.binding.profiles if p.role == plan.role)
                lease = HostLaunchLease(plan.role, plan.call_id, plan.digest(), signed['owner_grant_sha256'],
                                        facts.host_epoch, profile.sid, object())
                validate_binding(facts.binding, plan, lease, cwd=workspace, output_dir=output_dir, owner_home=facts.owner_home)
                # Actual OS verifier must prove ACLs, credentials, egress,
                # ToolProxy and claims directory access. Facts alone don't suffice.
                self.attestor.verify_current(facts, plan=plan, phase='before_claim')
                if self._protected_key is not None:
                    require(self._verify_grant(plan, reservation, facts, envelope) == signed,
                            'LAB_AUTHORITY_GRANT_DRIFT')
                if self._protected_artifact_pins is not None:
                    from windows_host_artifact_guard import retain_runtime_artifacts
                    from nw_production_composition import protected_pins
                    protected_pins(self).check_runtime_scope(
                        workspace=str(workspace), output_dir=str(output_dir), ledger_root=facts.binding.ledger_root,
                        scratch_dir=facts.binding.scratch_dir, executable_root=str(PureWindowsPath(facts.binding.staged_exe).parent),
                        profile_roots=tuple(p.config_dir for p in facts.binding.profiles), owner_home=facts.owner_home)
                    artifact_guard = retain_runtime_artifacts(self._protected_artifact_pins,
                        role=plan.role, exe_path=facts.binding.staged_exe, exe_size=plan.exe_bytes,
                        exe_sha256=plan.exe_sha256,
                        profiles=tuple((p.role,p.sid,p.config_dir) for p in facts.binding.profiles),
                        workspace=str(workspace), output_dir=str(output_dir), ledger_root=facts.binding.ledger_root,
                        scratch_dir=facts.binding.scratch_dir, owner_home=facts.owner_home)
                if self._protected_claim_pin is not None:
                    from windows_claim_guard import retain_claim_guard, disjoint_claim_root
                    require(disjoint_claim_root(self._protected_claim_pin, str(workspace), str(output_dir),
                            facts.binding.ledger_root, facts.binding.scratch_dir,
                            str(PureWindowsPath(facts.binding.staged_exe).parent),
                            *(p.config_dir for p in facts.binding.profiles)), 'LAB_AUTHORITY_CLAIM_SCOPE_OVERLAP')
                    claim_guard = retain_claim_guard(self._protected_claim_pin)
                if self._physical_lease is not None:
                    from pipeline_lease_physical import FenceScope
                    from nw_native_physical_fence import BrokerPhysicalFence
                    pin = self._physical_lease
                    require(envelope['payload']['task_id'] == pin.task_id,
                            'LAB_AUTHORITY_PHYSICAL_TASK_SCOPE')
                    scope = FenceScope(pin.lease_id, pin.owner, pin.task_id, plan.call_id,
                                       plan.role, facts.host_epoch, facts.scope_sha256, plan.digest())
                    # Reserve before claim or any possible native process creation.
                    if self._protected_db_pin is None:
                        # Explicit legacy/diagnostic configuration, not a live attestation.
                        fence = BrokerPhysicalFence(pin=pin, scope=scope)
                    else:
                        if self._witnessed_writers is not None:
                            fence = BrokerPhysicalFence(pin=pin, scope=scope, guard_pin=self._protected_db_pin,
                                                        transition_client=self._witnessed_writers._client)
                        else:
                            fence = BrokerPhysicalFence(pin=pin, scope=scope, guard_pin=self._protected_db_pin)
                claim_args = dict(call_id=plan.call_id, launch_sha256=plan.digest(),
                                  owner_grant_sha256=signed['owner_grant_sha256'], host_epoch=facts.host_epoch)
                if artifact_guard is not None: artifact_guard.verify()
                if claim_guard is not None: claim_guard.verify()
                if self._witnessed_writers is not None:
                    def checkpoint():
                        fence._check_path()
                        claim_guard.verify()
                        artifact_guard.verify()
                    self._witnessed_writers.claim(ticket=fence._ticket,
                        owner_grant_sha256=signed['owner_grant_sha256'], checkpoint=checkpoint,
                        retain=claim_guard.retain_claim)
                else:
                    claim_launch(self.claim_root, **claim_args)
                    if claim_guard is not None: claim_guard.retain_claim(**claim_args)
                self._active = dict(lease=lease, plan=plan, reservation=reservation, facts=facts,
                                    envelope=envelope, workspace=workspace, output_dir=output_dir,
                                    index=0, suspended_verified=False, job_witness=None, job_drain=None,
                                    physical_fence=fence, claim_guard=claim_guard, artifact_guard=artifact_guard)
                try:
                    yield lease
                    require(self._active['index'] == len(PHASES), 'LAB_AUTHORITY_PHASES_INCOMPLETE')
                finally:
                    if self._native_job_witness:
                        # Keep the independent Job/process duplicates until the
                        # engine has returned or unwound. Finish inside the
                        # attestor's host-lease context, before its teardown.
                        self._finish_native_job(self._active)
                fully_completed = True
            # Only a normal exit of ALL phases, witness close and host teardown
            # reaches completion. Any uncertain error leaves a durable block.
            if artifact_guard is not None:
                require(fully_completed, 'LAB_AUTHORITY_ARTIFACT_COMPLETION_UNPROVEN')
                artifact_guard.verify()
                try:
                    artifact_guard.close()
                except BaseException:
                    self._native_job_faulted = True
                    self._artifact_cleanup_pending = artifact_guard
                    artifact_guard = None
                    raise
                artifact_guard = None
            if claim_guard is not None:
                require(fully_completed, 'LAB_AUTHORITY_CLAIM_COMPLETION_UNPROVEN')
                claim_guard.verify()
                # Close after host teardown and drain, before fence completion.
                # An uncertain close must never clear the durable fence.
                try:
                    claim_guard.close()
                except BaseException:
                    self._native_job_faulted = True
                    self._claim_cleanup_pending = claim_guard
                    claim_guard = None
                    raise
                claim_guard = None
            if fence is not None:
                require(fully_completed, 'LAB_AUTHORITY_PHYSICAL_COMPLETION_UNPROVEN')
                self._check_writers_binding()
                fence.complete(self._active['job_drain'])
        finally:
            try:
                if fence is not None:
                    try:
                        fence.close()
                    except BaseException:
                        self._native_job_faulted = True
                        self._db_cleanup_pending = fence
                        raise
            finally:
                try:
                    if claim_guard is not None:
                        try: claim_guard.close()
                        except BaseException:
                            self._native_job_faulted = True
                            self._claim_cleanup_pending = claim_guard
                            raise
                finally:
                    try:
                        if artifact_guard is not None:
                            try: artifact_guard.close()
                            except BaseException:
                                self._native_job_faulted = True
                                self._artifact_cleanup_pending = artifact_guard
                                raise
                    finally:
                        self._active = None; self._lock.release()

    def _finish_native_job(self, active):
        """An uncertain creation/drain poisons this authority instance.

        Not a cross-process fence: restart/recovery and durable exclusivity
        must be independently enforced by the trusted host attestor.
        """
        witness = active['job_witness']
        if witness is None:
            if active['index'] >= 3:
                self._native_job_faulted = True
                raise ValueError('LAB_AUTHORITY_NATIVE_JOB_CREATION_UNCERTAIN')
            return
        try:
            if active['job_drain'] is None:
                active['job_drain'] = witness.observe_drained()
        except BaseException:
            self._native_job_faulted = True
            raise
        finally:
            try:
                witness.close()
            except BaseException:
                self._native_job_faulted = True
                # Retain reference for explicit broker recovery; never turn a
                # failed CloseHandle into permission for another launch.
                self._job_cleanup_pending = witness
                raise

    def _session(self, lease, plan):
        self._check_writers_binding()
        a = self._active
        require(a is not None and a['lease'] is lease and a['plan'] == plan, 'LAB_AUTHORITY_LEASE_INVALID')
        return a

    def check(self, lease, *, plan, phase):
        a = self._session(lease, plan)
        require(a['index'] < len(PHASES) and PHASES[a['index']] == phase, 'LAB_AUTHORITY_PHASE_ORDER')
        if phase == 'before_resume':
            require(a['suspended_verified'], 'LAB_ACTUAL_SUSPENDED_PROCESS_PROOF_REQUIRED')
        if self._native_job_witness and phase in ('before_resume', 'after_exit'):
            require(a['job_witness'] is not None, 'LAB_AUTHORITY_NATIVE_JOB_WITNESS_REQUIRED')
            if phase == 'after_exit' and a['job_drain'] is None:
                # Observe physical completion even if grant/key verification
                # then fails; the phase still cannot succeed on that failure.
                a['job_drain'] = a['job_witness'].observe_drained()
        self._verify_grant(plan, a['reservation'], a['facts'], a['envelope'])
        self.attestor.verify_current(a['facts'], plan=plan, phase=phase)
        if self._protected_key is not None:
            self._verify_grant(plan, a['reservation'], a['facts'], a['envelope'])
        if self._native_job_witness and phase == 'before_resume':
            a['job_witness'].observe_before_resume()
        fence = a.get('physical_fence')
        if fence is not None and phase != 'after_exit':
            fence.verify(bound=phase == 'before_resume')
        artifact_guard = a.get('artifact_guard')
        if artifact_guard is not None: artifact_guard.verify()
        claim_guard = a.get('claim_guard')
        if claim_guard is not None: claim_guard.verify()
        a['index'] += 1

    def windows_binding(self, lease, *, plan, cwd, output_dir):
        a = self._session(lease, plan)
        require(a['index'] == 2 and a['workspace'] == cwd and a['output_dir'] == output_dir, 'LAB_AUTHORITY_BINDING_SCOPE')
        return a['facts'].binding

    def verify_suspended_process(self, lease, *, plan, pid, process_handle, job_handle, binding):
        a = self._session(lease, plan)
        require(a['index'] == 3 and not a['suspended_verified'] and binding is a['facts'].binding and
                type(pid) is int and pid > 0 and bool(process_handle) and bool(job_handle), 'LAB_SUSPENDED_PROCESS_SCOPE')
        if self._native_job_witness:
            require(a['job_witness'] is None, 'LAB_AUTHORITY_NATIVE_JOB_WITNESS_EXISTS')
            from nw_windows_cli_engine import MAX_JOB_PROCESSES, MAX_JOB_MEMORY
            from nw_windows_job_witness import ExpectedRoot, INTERNET, retain_root_job
            profile = next(p for p in binding.profiles if p.role == plan.role)
            expected = ExpectedRoot(pid, self._protected_key.owner_sid, profile.sid,
                                    binding.staged_exe, INTERNET, MAX_JOB_PROCESSES, MAX_JOB_MEMORY)
            a['job_witness'] = retain_root_job(expected=expected, process_handle=process_handle,
                                                job_handle=job_handle)
            fence = a.get('physical_fence')
            if fence is not None:
                fence.bind_root(a['job_witness'].observe_before_resume())
        self.attestor.verify_suspended_process(a['facts'], plan=plan, pid=pid,
                                               process_handle=process_handle, job_handle=job_handle)
        artifact_guard = a.get('artifact_guard')
        if artifact_guard is not None: artifact_guard.verify()
        claim_guard = a.get('claim_guard')
        if claim_guard is not None: claim_guard.verify()
        a['suspended_verified'] = True
