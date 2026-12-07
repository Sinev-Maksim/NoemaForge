#!/usr/bin/env python3
"""Night Watch IPC provider round driver, source-review implementation.

This is NOT a host-approved execution entrypoint. It is an internal adapter
behind the persistent manually started supervisor. Dispatching requires a
separately independently qualified OS sandbox plus a signed owner-spend grant.
Neither attestation exists yet, so the public supervisor cannot instantiate a
trusted permit service. No shell is used. It never executes generated tests.

Test doubles can exercise the *code path* offline, not certify a Windows host.
"""
from __future__ import annotations

from dataclasses import dataclass
import contextlib
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import stat
import tempfile
import time
from typing import Protocol

from nw_continuous_supervisor import as_money, require, valid_id, valid_sha

API = 'noemaforge.nw-ipc-provider-round/v1'
EXPECTED_BLOCKERS = frozenset({'B1', 'B2', 'B3', 'B4'})
MAX_PROMPT_BYTES = 100_000
MAX_LOG_BYTES = 4_000_000
# Bounded streaming executable identity, independent of worktree resource limits.
MAX_PROVIDER_EXE_BYTES = 512 * 1024 * 1024


class ProviderBackend(Protocol):
    def call(self, *, role: str, prompt: str, cwd: Path, output: Path, timeout_sec: int) -> 'ProviderReceipt': ...


@dataclass(frozen=True)
class ProviderReceipt:
    role: str
    output_sha256: str
    estimated_usd: str | None
    timed_out: bool
    exit_code: int


class UnattestedHost(Exception):
    """Host/owner authority is missing. No model invocation is allowed."""


class DenyByDefaultPermits:
    """Production default: NEVER trust an unsigned JSON boolean or historical grant."""
    def check(self, **kw):
        raise UnattestedHost('HOST_SANDBOX_AND_OWNER_GRANT_NOT_ATTESTED')


class PinnedSubprocessBackend:
    """Real CLI transport implementation; MUST sit behind trusted host+budget gates.

    This class does not attest or sandbox anything. On Windows, process-group
    termination is deliberately not attempted; a timeout becomes UNKNOWN and
    must be handled by the external sandbox lifecycle, never retried blindly.
    """
    def __init__(self, *, argv_by_role, pinned_exe_sha256):
        self.argv = argv_by_role
        self.exe_hashes = pinned_exe_sha256
        require(set(self.argv) == {'implementer', 'reviewer'} and
                set(self.exe_hashes) == set(self.argv), 'CLI_ROLE_SET')
        for role, argv in self.argv.items():
            require(isinstance(argv, tuple) and len(argv) >= 2 and
                    all(isinstance(x, str) and 0 < len(x) < 400 and
                        not any(c in x for c in ('\x00', '\r', '\n')) for x in argv) and
                    Path(argv[0]).is_absolute(), 'CLI_ARGV_NOT_FIXED')
            require(valid_sha(self.exe_hashes[role]), 'CLI_HASH_INVALID')

    def call(self, *, role, prompt, cwd, output, timeout_sec):
        require(role in self.argv, 'BAD_ROLE')
        require(0 < timeout_sec <= 3600 and type(timeout_sec) is int, 'BAD_TIMEOUT')
        require(len(prompt.encode('utf-8')) <= MAX_PROMPT_BYTES, 'PROMPT_TOO_LARGE')
        exe = Path(self.argv[role][0]); require(exe.is_file() and not exe.is_symlink(), 'CLI_EXE_MISSING')
        # Hash pinned provider binaries with the bounded regular-file probe:
        # never allocate executable-size buffers in process memory.
        actual_exe_sha, _ = bounded_regular_hash(exe, MAX_PROVIDER_EXE_BYTES)
        require(actual_exe_sha == self.exe_hashes[role], 'CLI_EXE_HASH_CHANGED')
        require(output.parent.is_dir() and not output.parent.is_symlink() and
                not output.exists() and not output.is_symlink(), 'CLI_LOG_PATH_NOT_FRESH')
        require(cwd.is_dir() and not cwd.is_symlink(), 'CLI_WORKSPACE_NOT_PLAIN_DIR')
        # The trusted broker must establish the sandbox before reaching here.
        # No shell=True, no string command, no credentials in argv.
        timed = False; exit_code = -1
        # Bounded by OS-level guest disk quota: never collect untrusted stdout
        # into Python RAM. A future trusted runner must cap/monitor the guest
        # output volume during execution, not just at the end of the call.
        with output.open('xb') as f:
            try:
                p = subprocess.run(self.argv[role], input=prompt.encode('utf-8'),
                                   stdout=f, stderr=subprocess.STDOUT,
                                   cwd=str(cwd), timeout=timeout_sec, check=False,
                                   shell=False)
                exit_code = p.returncode
            except subprocess.TimeoutExpired:
                timed = True
            f.flush(); os.fsync(f.fileno())
        require(output.stat().st_size <= MAX_LOG_BYTES, 'CLI_OUTPUT_TOO_LARGE')
        hasher = sha256()
        with output.open('rb') as f:
            for block in iter(lambda: f.read(65536), b''):
                hasher.update(block)
        # Billing must come from an independent, trusted usage classifier.
        # No CLI '0' cost is invented and no model PASS inferred from exit(0).
        return ProviderReceipt(role, hasher.hexdigest(), None, timed, exit_code)


def parse_review(text: str) -> tuple[str, str, list[str]]:
    """Parse strict explicit independent reviewer dispositions (not LLM scoring)."""
    require(isinstance(text, str) and len(text.encode('utf-8')) < 100_000, 'REVIEW_SIZE_INVALID')
    lines = text.replace('\r\n', '\n').splitlines()
    require(bool(lines), 'REVIEW_EMPTY')
    m = re.fullmatch(r'Verdict: (PASS|FAIL)', lines[0].strip())
    require(m is not None, 'REVIEW_VERDICT_MISSING')
    verdict = m.group(1)
    globals_ = [x.group(1) for ln in lines if (x := re.fullmatch(r'GLOBAL_DECISION:\s*(NOT_REQUIRED|REQUIRED)\s*', ln))]
    require(len(globals_) == 1, 'REVIEW_GLOBAL_DECISION_INVALID')
    # The final nonempty line must be the one and only global decision.
    # Otherwise an adversarial report could bury a valid marker and finish
    # with a contradictory or unreviewed decision after the apparent verdict.
    require(lines[-1].strip() == 'GLOBAL_DECISION: ' + globals_[0],
            'REVIEW_GLOBAL_DECISION_NOT_FINAL')
    d = {}
    pattern = re.compile(r'^\s*(?:[-*]\s*)?(?:\*\*)?(B[1-4]):\s*(blocking|resolved|untested)(?=\s|[.*;]|$)', re.I)
    plausible = re.compile(r'^\s*(?:[-*]\s*)?(?:\*\*)?B[1-4]:', re.I)
    for ln in lines:
        x = pattern.match(ln)
        if x:
            name, disposition = x.group(1).upper(), x.group(2).lower()
            # Never silently interpret a malformed/contradictory disposition
            # as a successful review. Prose with a repeated disposition is
            # also ambiguous and must be revised by the reviewer.
            suffix = ln[x.end():]
            require(re.search(r'\bB[1-4]:\s*(blocking|resolved|untested)\b', suffix, re.I) is None,
                    'REVIEW_CONTRADICTORY_DISPOSITION_TEXT')
            require(name not in d, 'DUPLICATE_REVIEW_DISPOSITION')
            d[name] = disposition
        elif plausible.match(ln):
            # Unrecognized dispositions remain missing under the original
            # REVIEW_MISSING_BLOCKERS typed contract.
            continue
    require(set(d) == EXPECTED_BLOCKERS, 'REVIEW_MISSING_BLOCKERS')
    blockers = sorted(x for x, val in d.items() if val != 'resolved')
    if verdict == 'PASS':
        require(not blockers and globals_[0] == 'NOT_REQUIRED', 'FALSE_REVIEW_PASS')
    else:
        require(blockers, 'FALSE_REVIEW_FAIL')
    return verdict, globals_[0], blockers


def _require_plain_source_parents(worktree: Path, rel: Path):
    """Reject symlink/junction ancestors before resolving any code/test path."""
    require(worktree.is_dir() and not worktree.is_symlink() and
            not getattr(worktree, 'is_junction', lambda: False)(),
            'WORKTREE_PATH_ROOT_UNSAFE')
    here = worktree
    for part in rel.parts[:-1]:
        require(part not in ('.', '..') and part, 'WORKTREE_PATH_COMPONENT_INVALID')
        here = here / part
        require(here.is_dir() and not here.is_symlink() and
                not getattr(here, 'is_junction', lambda: False)(),
                'WORKTREE_PATH_COMPONENT_UNSAFE')


def statically_validate(worktree: Path, baseline_test_sha256: str, expected_source: Path,
                        expected_test: Path):
    """Pre/post check: generated tests remain immutable, no unbounded code import."""
    import ast
    _require_plain_source_parents(worktree, expected_source)
    _require_plain_source_parents(worktree, expected_test)
    source = worktree / expected_source
    test = worktree / expected_test
    require(source.is_file() and not source.is_symlink() and
            not getattr(source, 'is_junction', lambda: False)(), 'SOURCE_NOT_PLAIN_FILE')
    require(test.is_file() and not test.is_symlink() and
            not getattr(test, 'is_junction', lambda: False)(), 'TEST_NOT_PLAIN_FILE')
    require(test.stat().st_size < 1_000_000 and source.stat().st_size < 1_000_000,
            'SOURCE_OR_TEST_TOO_LARGE')
    test_data = test.read_bytes()
    require(sha256(test_data).hexdigest() == baseline_test_sha256,
            'IMMUTABLE_TESTS_CHANGED')
    # Parse/hash the SAME bytes. Separate text and binary reads could observe
    # different source revisions across a concurrent in-place edit.
    src_before = source.stat()
    source_data = source.read_bytes()
    src_after = source.stat()
    require((src_before.st_dev, src_before.st_ino, src_before.st_size, src_before.st_mtime_ns) ==
            (src_after.st_dev, src_after.st_ino, src_after.st_size, src_after.st_mtime_ns) and
            len(source_data) == src_before.st_size,
            'SOURCE_CHANGED_DURING_STATIC_VALIDATION')
    ast.parse(source_data.decode('utf-8-sig'))
    return sha256(source_data).hexdigest()


def bounded_regular_hash(target: Path, remaining_bytes: int) -> tuple[str, int]:
    """Stream hash a regular file, bound size, detect replacement during read.

    This is a pre/post integrity canary, NOT a filesystem isolation control.
    """
    info = target.lstat()
    require(stat.S_ISREG(info.st_mode) and not target.is_symlink() and
            not getattr(target, 'is_junction', lambda: False)(),
            'WORKTREE_FILE_NOT_REGULAR')
    require(0 <= info.st_size <= remaining_bytes, 'WORKTREE_RESOURCE_CAP')
    h = sha256(); length = 0
    with target.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        require((opened.st_dev, opened.st_ino, opened.st_size) ==
                (info.st_dev, info.st_ino, info.st_size),
                'WORKTREE_FILE_CHANGED_DURING_OPEN')
        for block in iter(lambda: stream.read(65536), b''):
            length += len(block)
            require(length <= remaining_bytes, 'WORKTREE_RESOURCE_CAP')
            h.update(block)
        after = os.fstat(stream.fileno())
    updated = target.lstat()
    require(length == info.st_size and
            (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns) ==
            (updated.st_dev, updated.st_ino, updated.st_size, updated.st_mtime_ns) and
            (after.st_dev, after.st_ino, after.st_size) ==
            (info.st_dev, info.st_ino, info.st_size),
            'WORKTREE_FILE_CHANGED_DURING_HASH')
    return h.hexdigest(), length


def exact_inventory(root: Path) -> dict[str, str]:
    """Independent whole-worktree hash snapshot, including ignored files.

    Streaming and stat checks avoid unbounded read_bytes allocations.
    This is not a security sandbox: it detects unauthorized mutations AFTER
    they happened, so it must run inside independently attested containment.
    """
    require(root.is_dir() and not root.is_symlink(), 'WORKTREE_NOT_PLAIN_DIR')
    result = {}
    total_bytes = 0
    for folder, dirs, files in os.walk(root, topdown=True, followlinks=False):
        parent = Path(folder)
        # Only the actual root .git administration directory is excluded.
        # Silently skipping a nested .git would let a provider hide mutations
        # outside the exact worktree inventory without raising an error.
        require(not (parent != root and '.git' in dirs), 'NESTED_GIT_DIRECTORY_FORBIDDEN')
        dirs[:] = sorted(d for d in dirs if not (parent == root and d == '.git'))
        for d in dirs:
            require(not (parent / d).is_symlink() and
                    not getattr((parent / d), 'is_junction', lambda: False)(),
                    'WORKTREE_DIRECTORY_LINK')
        for file in sorted(files):
            target = parent / file
            require(len(result) < 12000, 'WORKTREE_RESOURCE_CAP')
            fingerprint, read_len = bounded_regular_hash(target, 500_000_000 - total_bytes)
            total_bytes += read_len
            result[target.relative_to(root).as_posix()] = fingerprint
    return result


def require_source_only_delta(before: dict, after: dict, source_rel: Path):
    path = source_rel.as_posix()
    require(set(before) == set(after), 'WORKTREE_NEW_OR_DELETED_FILE')
    require(all(before[p] == after[p] for p in before if p != path),
            'OUT_OF_SCOPE_FILE_MUTATED')
    require(before[path] != after[path], 'IMPLEMENTER_NO_SOURCE_CHANGE')


def exact_git_identity(root: Path) -> tuple[str, bytes]:
    """Record HEAD and porcelain -z including untracked files, without index writes."""
    def go(*args):
        try:
            # Never pipe unbounded git output into memory before measuring it.
            with tempfile.TemporaryFile() as output:
                r = subprocess.run(['git', '-C', str(root), *args], stdout=output,
                                   stderr=subprocess.DEVNULL, check=False, timeout=15, shell=False)
                length = output.tell()
                require(r.returncode == 0 and length <= 500_000, 'GIT_PROVENANCE_FAIL')
                output.seek(0)
                return output.read()
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError('GIT_READONLY_UNAVAILABLE') from exc
    top = go('rev-parse', '--show-toplevel').decode('utf-8').strip()
    require(Path(top).resolve() == root.resolve(), 'GIT_WORKTREE_ROOT_MISMATCH')
    head = go('rev-parse', 'HEAD').decode('ascii').strip()
    require(re.fullmatch(r'[0-9a-f]{40}', head) is not None, 'GIT_HEAD_INVALID')
    status = go('status', '--porcelain=v1', '-z', '--untracked-files=all',
                '--ignore-submodules=none')
    require(not go('diff', '--cached', '--name-only', '-z'), 'STAGED_CHANGES_FORBIDDEN')
    return head, status


class RoundDriver:
    """One CODE round. A trusted host invokes it *after* verifying sandbox+grant.

    The entire session holds the supervisor's exclusive lease, preventing a
    second call/parallel supervisor. Ledger RESERVE precedes every provider
    attempt and is fsync'd before the backend is invoked. Any ambiguous
    provider failure leaves UNKNOWN_RESERVED, with NO automated retry.
    """
    def __init__(self, supervisor, backend: ProviderBackend, permits=None):
        self.s = supervisor
        self.backend = backend
        self.permits = permits if permits is not None else DenyByDefaultPermits()

    @staticmethod
    def _preflight_full_round_budget(state, *, task_id, grant_id,
                                     implementer_cap, reviewer_cap):
        """Reserve capacity for BOTH calls before spending the first call.

        Conservative planning only: this is not authenticated owner approval.
        The role-specific reservation is still fsync'd immediately before its
        provider call, and a trusted broker must enforce the genuine spend cap.
        """
        require(grant_id in state['grants'], 'UNKNOWN_GRANT')
        grant = state['grants'][grant_id]
        require(grant['work_item_id'] == task_id, 'GRANT_TASK_MISMATCH')
        require(not any(c['outcome'] in ('UNKNOWN_RESERVED', 'UNKNOWN')
                        for c in state['calls'].values()),
                'UNKNOWN_PRIOR_PROVIDER_RESULT')
        require(grant['calls_used']['implementer'] < grant['max_implementer_calls'] and
                grant['calls_used']['reviewer'] < grant['max_reviewer_calls'],
                'ROUND_REQUIRES_BOTH_ROLE_CALLS')
        require(as_money(grant['estimated_usd_used']) + as_money(implementer_cap) +
                as_money(reviewer_cap) <= as_money(grant['max_estimated_usd']),
                'ROUND_COMBINED_USD_BUDGET')

    def _reserve_locked(self, state, *, task_id, grant_id, call_id, role, cap):
        valid_id(call_id)
        require(grant_id in state['grants'], 'UNKNOWN_GRANT')
        grant = state['grants'][grant_id]
        require(grant['work_item_id'] == task_id and task_id in state['tasks'],
                'GRANT_TASK_MISMATCH')
        require(call_id not in state['calls'], 'CALL_ID_REPLAY')
        require(not any(c['outcome'] in ('UNKNOWN_RESERVED', 'UNKNOWN') for c in state['calls'].values()),
                'UNKNOWN_PRIOR_PROVIDER_RESULT')
        kind = 'max_implementer_calls' if role == 'implementer' else 'max_reviewer_calls'
        require(grant['calls_used'][role] < grant[kind], 'CALL_LIMIT')
        require(as_money(grant['estimated_usd_used']) + as_money(cap) <= as_money(grant['max_estimated_usd']),
                'USD_BUDGET_LIMIT')
        self.s.ledger.append('RESERVE', {'id': call_id, 'grant_id': grant_id,
                                         'role': role, 'estimated_max_usd': cap})

    def one_round(self, *, task_id, grant_id, workspace, source_rel, test_rel,
                  base_test_sha, prompt, output_dir, call_ids, timeout_sec=1800, implementer_cap='3', reviewer_cap='3',
                  _lease_already_held=False):
        valid_id(task_id); valid_id(grant_id)
        require(type(timeout_sec) is int and 30 <= timeout_sec <= 3600, 'TIMEOUT_INVALID')
        require(type(call_ids) is tuple and len(call_ids) == 2 and
                all(isinstance(x, str) for x in call_ids), 'CALL_IDS_INVALID')
        require(output_dir.is_dir() and not output_dir.is_symlink(), 'OUTPUT_DIR_UNSAFE')
        require(as_money(implementer_cap) > 0 and as_money(reviewer_cap) > 0, 'EXPLICIT_ROLE_SPEND_CAP_REQUIRED')
        require(output_dir.resolve() != workspace.resolve() and
                workspace.resolve() not in output_dir.resolve().parents,
                'OUTPUT_MUST_BE_OUTSIDE_WORKSPACE')
        require(isinstance(prompt, str) and len(prompt.encode('utf-8')) <= MAX_PROMPT_BYTES,
                'PROMPT_SIZE')
        source_rel, test_rel = Path(source_rel), Path(test_rel)
        require(not source_rel.is_absolute() and not test_rel.is_absolute() and
                '..' not in source_rel.parts and '..' not in test_rel.parts and
                str(source_rel).replace('\\', '/') == 'noemaforge/src/windows_toolproxy_ipc.py' and
                str(test_rel).replace('\\', '/') == 'noemaforge/tests/test_windows_native_toolproxy_ipc.py',
                'SCOPE_MISMATCH')
        with (contextlib.nullcontext() if _lease_already_held else self.s.ledger.lease()):
            before = self.s.state()
            require(task_id in before['tasks'], 'UNKNOWN_TASK')
            task = before['tasks'][task_id]
            # Even a malicious/inadvertently injected permit object cannot
            # override the immutable default production policy. Enabling this
            # requires a separately reviewed, hash-pinned code/config change.
            policy = before['policy']
            require(policy['provider_execution_enabled'] is True and
                    policy['trusted_native_adapter_attested'] is True and
                    policy['native_nf_model_calls_authorized'] == 0,
                    'PROVIDER_DISPATCH_POLICY_DISABLED')
            require(len(task['ipc_bindings']) == 1 and len(task['ipc_handoffs']) == 1,
                    'MISSING_PRIOR_SAVED_HANDOFF')
            require(task['status'] in {'PENDING', 'PAUSED_RESOURCE', 'RUNNING', 'PROGRESS_EVIDENCED'},
                    'TASK_NOT_ELIGIBLE')
            self._preflight_full_round_budget(before, task_id=task_id,
                grant_id=grant_id, implementer_cap=implementer_cap,
                reviewer_cap=reviewer_cap)
            # Genuine host and owner authority MUST be separate from a JSON
            # flag, previous 1+1 authorization, or user-supplied receipt.
            self.permits.check(task_id=task_id, grant_id=grant_id,
                               worktree=workspace, role='implementer')
            self.permits.check(task_id=task_id, grant_id=grant_id,
                               worktree=workspace, role='reviewer')
            source_before = statically_validate(workspace, base_test_sha,
                                                source_rel, test_rel)
            inventory_before = exact_inventory(workspace)
            git_before = exact_git_identity(workspace)
            from nw_ipc_execution_bridge import GIT_HEAD, FILE_HASHES, SOURCE, TEST
            require(git_before[0] == GIT_HEAD, 'IPC_PINNED_GIT_HEAD_CHANGED')
            require(source_before == (task['rounds'][-1]['candidate_sha256'] if task['rounds'] else FILE_HASHES[SOURCE])
                    and base_test_sha == FILE_HASHES[TEST], 'IPC_SOURCE_LINEAGE_OR_TEST_SHA_DRIFT')
            require(not (output_dir / (call_ids[0]+'.log')).exists() and
                    not (output_dir / (call_ids[1]+'.log')).exists(), 'REPLAY_OUTPUT')
            self._reserve_locked(before, task_id=task_id, grant_id=grant_id, call_id=call_ids[0],
                                 role='implementer', cap=implementer_cap)
            # The first network model call can only occur AFTER durable reserve.
            receipt = self.backend.call(role='implementer', prompt=prompt,
                       cwd=workspace, output=output_dir/(call_ids[0]+'.log'), timeout_sec=timeout_sec)
            require(type(receipt) is ProviderReceipt and type(receipt.timed_out) is bool and
                    type(receipt.exit_code) is int, 'IMPLEMENTER_RECEIPT_SCHEMA')
            require(receipt.role == 'implementer' and not receipt.timed_out and receipt.exit_code == 0,
                    'IMPLEMENTER_OUTCOME_UNKNOWN_NO_RETRY')
            impl_log = output_dir/(call_ids[0]+'.log')
            require(impl_log.is_file() and not impl_log.is_symlink() and
                    impl_log.stat().st_size <= MAX_LOG_BYTES, 'IMPLEMENTER_LOG_INVALID_OR_TOO_LARGE')
            require(valid_sha(receipt.output_sha256) == sha256(impl_log.read_bytes()).hexdigest(),
                    'IMPLEMENTER_LOG_SHA_CHANGED')
            require(receipt.estimated_usd is not None, 'IMPLEMENTER_USAGE_UNVERIFIED_NO_RETRY')
            require(as_money(receipt.estimated_usd) <= as_money(implementer_cap), 'IMPLEMENTER_CHARGE_OVER_CAP')
            source_after = statically_validate(workspace, base_test_sha, source_rel, test_rel)
            inventory_after = exact_inventory(workspace)
            require(exact_git_identity(workspace) == git_before, 'IMPLEMENTER_GIT_STATE_CHANGED')
            require_source_only_delta(inventory_before, inventory_after, source_rel)
            self.s.ledger.append('SETTLE', {'id': call_ids[0], 'outcome': 'COMPLETE',
                                            'estimated_usd': receipt.estimated_usd})
            # No generated-code test execution on unattested Windows sandbox.
            state = self.s.state()
            self._reserve_locked(state, task_id=task_id, grant_id=grant_id, call_id=call_ids[1],
                                 role='reviewer', cap=reviewer_cap)
            review_prompt = (
                'Independent security review of EXACT candidate SHA256 ' + source_after +
                '; baseline test SHA256 ' + base_test_sha + '. '
                'Read the source at noemaforge/src/windows_toolproxy_ipc.py. '
                'DO NOT EDIT source, tests, or any workspace file. '
                'For each B1-B4 give a distinct explicit blocking/resolved/untested '
                'disposition with concrete source path:line evidence; an unsupported '
                'resolved claim must be untested. Stable gate descriptions: '
                'B1: pipe listener/accept handle ownership, CPython Finalize races, '
                'explicit close failure and clean stop semantics. '
                'B2: validate-and-send request action and stream ID atomically, '
                'typed deny/error responses and exec.run rejection. '
                'B3: preallocation size caps, mutable bytearray/authkey, '
                'overridden encoder methods and monotonic deadline. '
                'B4: finite/depth-bounded JSON decoder and encoder symmetry for '
                'unpaired Unicode surrogates in strings/keys. '
                'First line must be Verdict: PASS or Verdict: FAIL; final line '
                'must be GLOBAL_DECISION: NOT_REQUIRED or GLOBAL_DECISION: REQUIRED. '
                'Clearly separate unverified Windows-native tests/sandbox from code '
                'review. No reviewer PASS can authorize release.')
            rev = self.backend.call(role='reviewer', prompt=review_prompt,
                    cwd=workspace, output=output_dir/(call_ids[1]+'.log'), timeout_sec=timeout_sec)
            require(type(rev) is ProviderReceipt and type(rev.timed_out) is bool and
                    type(rev.exit_code) is int, 'REVIEWER_RECEIPT_SCHEMA')
            require(rev.role == 'reviewer' and not rev.timed_out and rev.exit_code == 0,
                    'REVIEWER_OUTCOME_UNKNOWN_NO_RETRY')
            review_log = output_dir/(call_ids[1]+'.log')
            require(review_log.is_file() and not review_log.is_symlink() and
                    review_log.stat().st_size <= MAX_LOG_BYTES, 'REVIEWER_LOG_INVALID_OR_TOO_LARGE')
            data = review_log.read_bytes()
            require(valid_sha(rev.output_sha256) == sha256(data).hexdigest(),
                    'REVIEWER_LOG_SHA_CHANGED')
            require(statically_validate(workspace, base_test_sha, source_rel, test_rel) == source_after,
                    'REVIEWER_MUTATED_CODE')
            require(exact_inventory(workspace) == inventory_after, 'REVIEWER_MUTATED_WORKTREE')
            require(exact_git_identity(workspace) == git_before, 'REVIEWER_GIT_STATE_CHANGED')
            verdict, global_decision, blockers = parse_review(data.decode('utf-8-sig'))
            require(rev.estimated_usd is not None, 'REVIEWER_USAGE_UNVERIFIED_NO_RETRY')
            require(as_money(rev.estimated_usd) <= as_money(reviewer_cap),
                    'REVIEWER_COST_CAP_EXCEEDED')
            self.s.ledger.append('SETTLE', {'id': call_ids[1], 'outcome': 'COMPLETE',
                                            'estimated_usd': rev.estimated_usd})
            evidence = {'id': task_id, 'round': len(task['rounds']) + 1,
                        'candidate_sha256': source_after, 'review_sha256': sha256(data).hexdigest(),
                        'blockers': blockers, 'passed_gates': [], 'verdict': verdict,
                        'implementer': 'claude', 'reviewer': 'codex',
                        'independent': True, 'global_decision': global_decision,
                        'scope_verified': True, 'immutable_tests_unchanged': True,
                        'sandbox_attested': False, 'windows_native_tests_attested': False,
                        'regression_attested': False}
            # A reviewer verdict is advisory, NEVER trusted Windows native PASS.
            self.s.ledger.append('ROUND', evidence)
            after = self.s.state()
            return {'apiVersion': API, 'status': after['tasks'][task_id]['status'],
                    'new_source_sha256': source_after, 'review_sha256': sha256(data).hexdigest(),
                    'blockers': blockers, 'round': evidence['round'],
                    'native_acceptance': False, 'release': 'BLOCKED'}


# Real CLI is deliberately NOT exposed as a user-facing command. Public
# supervisor only gains this method after host/sandbox + spend attestation.
