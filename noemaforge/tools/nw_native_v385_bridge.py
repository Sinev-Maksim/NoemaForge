#!/usr/bin/env python3
"""Read-only trust boundary between NW Continuous Supervisor and sealed Native NW 3.8.5.

This never dispatches native NW or models, executes code from ZIPs, or grants
acceptance. Frozen sealed v3.8.5 is bound to an exact Git base; incompatible
work items receive a typed block, NOT an automatic base override.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import zipfile

from nw_sealed_runner_inventory import (
    EXACT_BASE, INNER_PATH, MAX_OUTER, OUTER_SHA256, PREFIX,
    VerificationError, inspect_bytes, secure_members,
)

API = 'noemaforge.nw-native-v385-bridge/v1'
SHA1 = re.compile(r'^[0-9a-f]{40}$')
SHA256 = re.compile(r'^[0-9a-f]{64}$')
WORK_ID = re.compile(r'^[A-Za-z0-9._-]{1,80}$')
SAFE_REL = re.compile(r'^noemaforge/(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+$')
REPORT_API = 'noemaforge.night-watch-agent-self-heal/v3.8.5'
MAX_REPORT_BYTES = 2_000_000


def require(truth, code):
    if not truth:
        raise VerificationError(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def plain_file(path: Path, limit: int, code='SOURCE_NOT_PLAIN_FILE') -> bytes:
    require(path.is_file() and not path.is_symlink(), code)
    require(path.stat().st_size <= limit, 'SOURCE_TOO_LARGE')
    return path.read_bytes()


def task_contract(task: dict) -> dict:
    """Schema intentionally ties to real git SHA1, not supervisor's candidate SHA256."""
    require(type(task) is dict and set(task) == {
        'id', 'git_base_sha1', 'allowed_paths', 'immutable_tests', 'required_gates',
    }, 'TASK_BINDING_SCHEMA')
    require(type(task['id']) is str and WORK_ID.fullmatch(task['id']) is not None, 'TASK_ID')
    require(type(task['git_base_sha1']) is str and SHA1.fullmatch(task['git_base_sha1']) is not None, 'BASE_SHA1')
    paths = task['allowed_paths']
    require(type(paths) is list and bool(paths) and len(paths) <= 64 and
            len(paths) == len(set(paths)) and
            len(paths) == len({x.casefold() for x in paths if type(x) is str}),
            'BAD_SCOPE')
    for path in paths:
        require(type(path) is str and SAFE_REL.fullmatch(path) is not None and
                all(part not in ('.', '..') for part in path.split('/')), 'BAD_SCOPE')
        require(not path.lower().startswith('noemaforge/tests/'), 'NATIVE_IMMUTABLE_TESTS')
    gates = task['required_gates']
    require(type(gates) is list and bool(gates) and len(gates) <= 256 and len(gates) == len(set(gates)) and
            all(type(g) is str and WORK_ID.fullmatch(g) for g in gates), 'BAD_GATES')
    require(task['immutable_tests'] is True, 'NATIVE_TEST_IMMUTABILITY_REQUIRED')
    return task


def loaded_release(archive: Path):
    raw = plain_file(archive, MAX_OUTER)
    inspect_bytes(raw)  # checks pinned outer AND sealed inner and 34/34 closure
    with zipfile.ZipFile(io.BytesIO(raw)) as outer:
        with zipfile.ZipFile(io.BytesIO(outer.read(INNER_PATH))) as inner:
            entries = {name: inner.read(name) for name in inner.namelist()}
    return entries


def verify_installed_release(entries: dict, installed_root: Path) -> dict:
    """No code execution. Exact installed package bytes, no executable overlays."""
    root = installed_root.absolute()
    require(root.is_dir() and not root.is_symlink(), 'INSTALL_ROOT_MISSING_OR_SYMLINK')
    names = set(entries)
    require(names and 'RUN_AGENT_SELF_HEAL.ps1' in names and 'SHA256SUMS.json' in names,
            'SEALED_RELEASE_INCOMPLETE')
    existing = set()
    scanned = 0
    for path in root.rglob('*'):
        scanned += 1
        require(scanned <= 128 and len(path.relative_to(root).parts) <= 8,
                'INSTALL_INVENTORY_LIMIT')
        require(not path.is_symlink(), 'INSTALL_SYMLINK_FORBIDDEN')
        if path.is_file():
            rel = path.relative_to(root).as_posix()
            require(rel in names, 'INSTALL_EXTRA_FILE')
            existing.add(rel)
        else:
            require(path.is_dir(), 'INSTALL_NON_FILE_MEMBER')
    require(existing == names, 'INSTALL_MISSING_FILE')
    for rel, expected in entries.items():
        disk = root.joinpath(*rel.split('/'))
        require(disk.is_file() and not disk.is_symlink(), 'INSTALL_MISSING_OR_LINK')
        require(disk.stat().st_size == len(expected), 'INSTALL_CONTENT_MISMATCH')
        require(sha(disk.read_bytes()) == sha(expected), 'INSTALL_CONTENT_MISMATCH')
    return {'installed_members_verified': len(names), 'installed_runner_sha256': sha(entries['RUN_AGENT_SELF_HEAL.ps1'])}


def qualify(archive: Path, task: dict, installed_root: Path | None = None):
    task_contract(task)
    entries = loaded_release(archive)
    installation = verify_installed_release(entries, installed_root) if installed_root is not None else None
    eligible_base = task['git_base_sha1'] == EXACT_BASE
    return {
        'apiVersion': API,
        'work_item_id': task['id'],
        'status': 'NATIVE_BASE_MATCH_REQUIRES_HOST_AND_OWNER_GATE' if eligible_base else 'NATIVE_EXACT_BASE_MISMATCH_BLOCKED',
        'task_git_base_sha1': task['git_base_sha1'],
        'native_sealed_git_base_sha1': EXACT_BASE,
        'outer_sha256': OUTER_SHA256,
        'installed': installation,
        'readonly_native_review_only': True,
        'provider_execution_authorized': False,
        'acceptance_attested': False,
        'model_calls': 0,
        'release': 'BLOCKED',
    }


def inspect_native_report(report_file: Path, *, expected_base=EXACT_BASE):
    """Strictly project a saved Native report as an OBSERVATION, never as acceptance."""
    raw = plain_file(report_file, MAX_REPORT_BYTES, 'REPORT_NOT_PLAIN_FILE')
    try:
        obj = json.loads(raw.decode('utf-8-sig'),
                         parse_constant=lambda _: (_ for _ in ()).throw(ValueError('NON_FINITE_JSON')))
    except (ValueError, UnicodeError) as err:
        raise VerificationError('REPORT_INVALID_JSON') from err
    require(type(obj) is dict, 'REPORT_NOT_OBJECT')
    require(obj.get('apiVersion') == REPORT_API, 'REPORT_API_MISMATCH')
    require(obj.get('exactBase') == expected_base, 'REPORT_BASE_MISMATCH')
    require(type(obj.get('terminalReason')) is str and bool(obj['terminalReason']) and
            WORK_ID.fullmatch(obj['terminalReason']), 'REPORT_TERMINAL_REASON')
    require(type(obj.get('localGatePassed')) is bool, 'REPORT_GATE_FLAG_MISSING')
    for key in ('remoteIndependentReviewRequired', 'codeRabbitRequiredForCodeChange'):
        require(obj.get(key) is True, 'REPORT_SEPARATION_OF_DUTIES_MISSING')
    for key in ('githubWrites', 'gcpWrites', 'mergePerformed', 'mainUatComplete'):
        require(obj.get(key) is False, 'REPORT_UNEXPECTED_PRIVILEGE_OR_ACCEPTANCE')
    patch_sha = obj.get('finalPatchSha256')
    require(type(patch_sha) is str and SHA256.fullmatch(patch_sha), 'REPORT_PATCH_SHA')
    policy = obj.get('policy')
    require(type(policy) is dict and policy.get('stagnationLimitPerTask') == 2 and
            type(policy['stagnationLimitPerTask']) is int, 'REPORT_POLICY_DRIFT')
    require(policy.get('globalIterationLimit') == 0 and type(policy['globalIterationLimit']) is int,
            'REPORT_POLICY_DRIFT')
    return {
        'apiVersion': API,
        'status': 'NATIVE_REPORT_OBSERVATION_ONLY',
        'report_sha256': sha(raw),
        'native_git_base_sha1': expected_base,
        'terminal_reason': obj['terminalReason'],
        'candidate_patch_sha256': patch_sha,
        'local_gate_passed': obj['localGatePassed'],
        'independent_acceptance': False,
        'nf_native_acceptance': 'BLOCKED',
        'model_calls': 0,
        'release': 'BLOCKED',
    }


def main(argv=None):
    p = argparse.ArgumentParser(description='Native NW v3.8.5 exact-base read-only binding gate')
    p.add_argument('--archive', required=True, type=Path)
    p.add_argument('--task', required=True, type=Path)
    p.add_argument('--installed-root', type=Path)
    p.add_argument('--saved-report', type=Path)
    args = p.parse_args(argv)
    try:
        task = json.loads(plain_file(args.task, 100000).decode('utf-8'))
        result = qualify(args.archive, task, args.installed_root)
        if args.saved_report is not None:
            result['saved_report'] = inspect_native_report(args.saved_report)
        print(json.dumps(result, sort_keys=True))
        return 0 if result['status'].startswith('NATIVE_BASE_MATCH') else 2
    except (VerificationError, OSError, UnicodeError, ValueError, zipfile.BadZipFile, KeyError) as err:
        # Avoid echoing raw exception payloads, private paths or untrusted strings.
        code = str(err) if isinstance(err, VerificationError) else 'UNTRUSTED_OR_INVALID_SOURCE'
        print('FAIL_CLOSED=' + code, file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
