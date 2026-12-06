#!/usr/bin/env python3
"""Night Watch IPC external-lab binding/probe. NO PROVIDER DISPATCH.

Reads a pinned workspace and saved Codex FAIL evidence. Does not execute
agent-authored Python, invoke models, run tests, modify Git, or release code.
This bridge is NOT the frozen Native Self-Heal runner and cannot grant approval.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile

API = 'noemaforge.nw-ipc-external-lab-probe/v1'
GIT_HEAD = '899b5dfc55f1911aa4a8094db9cff6f5e60fce54'
NATIVE_GIT_BASE = 'a3c172f5d60113876f0c103010de411fc30b8c38'
CONTROLLER_REPO_HEAD = '8331186ec118b44503cee1d030efb288e920cf44'  # DIFFERENT repo
SOURCE = 'noemaforge/src/windows_toolproxy_ipc.py'
TEST = 'noemaforge/tests/test_windows_native_toolproxy_ipc.py'
FILE_HASHES = {
    SOURCE: 'a326f28fde113d64592c8456a92861650341349f79456a033229d54d833ead7a',
    TEST: '5d1eafe4747091da072692ff652b14c25015d94df613711fade2abd59ef7dfa3',
}
SESSION = 'turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35'
SAVED_SHA = {
    'state.json': 'e552f648ca7ce572975ca75fb2eaef2dc41e26872d065c58df6b867bd8235bb4',
    'start-from-partial-turn-limit-inventory.json': '44de32a15ce6dd9635148ac295b3231f7f2b88c7d02ceca6311bfb42ecfde58d',
    'round-04-review-partial/verdict.md': 'da77c989f4fef5c1a457c664f1a4c7758293b01e96f277488fb812d303f42924',
    'round-04-review-partial/codex.log': '6f3c6609bf9778127c3e0c4866d3b34c024c6460d7fd8c0588f13e5ba9419be8',
}
SHA256 = re.compile(r'^[a-f0-9]{64}$')
SHA1 = re.compile(r'^[a-f0-9]{40}$')
MAX_ZIP = 500_000
MAX_UNCOMPRESSED = 1_000_000
MAX_WORKTREE_FILES = 5_000
MAX_WORKTREE_BYTES = 1_000_000_000


class IPCProbeError(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise IPCProbeError(code)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def read_plain(path, max_size=MAX_ZIP):
    path = Path(path)
    require(path.is_file() and not path.is_symlink() and
            not getattr(path, 'is_junction', lambda: False)(), 'INPUT_NOT_PLAIN_FILE')
    require(path.stat().st_size <= max_size, 'INPUT_TOO_LARGE')
    return path.read_bytes()


def read_evidence_zip(archive):
    """Strictly check known archived historical FAIL; never parse model log text."""
    raw = read_plain(archive)
    data = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        infos = z.infolist()
        require(len(infos) <= 16, 'ZIP_TOO_MANY_MEMBERS')
        require(sum(x.file_size for x in infos) <= MAX_UNCOMPRESSED, 'ZIP_UNCOMPRESSED_LIMIT')
        require(len({x.filename for x in infos}) == len(infos), 'ZIP_DUPLICATE_MEMBER')
        for info in infos:
            require(not (info.external_attr >> 16 & 0o170000) == 0o120000, 'ZIP_SYMLINK')
            require('\\' not in info.filename and not info.filename.startswith('/') and
                    all(x not in ('', '.', '..') for x in info.filename.rstrip('/').split('/')),
                    'ZIP_BAD_NAME')
            require(info.filename.startswith(SESSION + '/'), 'ZIP_SESSION_MISMATCH')
            if info.is_dir():
                continue
            rel = info.filename[len(SESSION)+1:]
            require(rel in SAVED_SHA, 'ZIP_UNEXPECTED_MEMBER')
            b = z.read(info)
            require(sha(b) == SAVED_SHA[rel], 'ZIP_EVIDENCE_SHA_MISMATCH')
            data[rel] = b
    require(set(data) == set(SAVED_SHA), 'ZIP_MISSING_EVIDENCE')
    state = json.loads(data['state.json'].decode('utf-8'), parse_constant=lambda _: (_ for _ in ()).throw(IPCProbeError('NONFINITE_JSON')))
    require(isinstance(state, dict) and state.get('apiVersion') == 'noemaforge.external-turn-limit-salvage/v1'
            and state.get('session_id') == SESSION and state.get('status') == 'BLOCKED_SALVAGE'
            and state.get('blocker') == 'REVIEW_MISSING_DISPOSITION_B1'
            and state.get('source_sha') == GIT_HEAD, 'ZIP_STATE_MISMATCH')
    require(state.get('claude_calls_attempted_in_salvage') == 0 and
            state.get('codex_calls_attempted_in_salvage') == 1 and
            state.get('remaining_claude_calls') == 1 and
            state.get('release') == 'BLOCKED' and
            state.get('generated_tests_executed') is False and
            state.get('nf_model_calls_authorized') == 0, 'ZIP_AUTHORITY_DRIFT')
    inventory = json.loads(data['start-from-partial-turn-limit-inventory.json'].decode('utf-8'),
                           parse_constant=lambda _: (_ for _ in ()).throw(IPCProbeError('NONFINITE_JSON')))
    require(isinstance(inventory, dict) and isinstance(inventory.get('entries'), dict) and
            len(inventory['entries']) <= MAX_WORKTREE_FILES, 'INVENTORY_BAD_SCHEMA')
    require(len(inventory['entries']) > 0 and all(
            type(name) is str and type(digest) is str and
            len(name) <= 512 and SHA256.fullmatch(digest) is not None
            for name,digest in inventory['entries'].items()), 'INVENTORY_BAD_ENTRY')
    require(all(inventory['entries'].get(k) == v for k,v in FILE_HASHES.items()),
            'INVENTORY_CODE_SHA_MISMATCH')
    # Explicitly classify the saved advisory FAIL without reformatting raw text.
    v = data['round-04-review-partial/verdict.md'].decode('utf-8-sig')
    require(re.search(r'^Verdict:\s*FAIL\s*$', v, re.M | re.I) is not None, 'REVIEW_NOT_FAIL')
    for number in range(1, 5):
        pattern = rf'^\s*[-*]\s*\*\*B{number}:\s*blocking\.[^\n]*\*\*'
        require(re.search(pattern, v, re.M | re.I) is not None, 'REVIEW_BLOCKER_MISSING')
    require(re.search(r'^GLOBAL_DECISION:\s*NOT_REQUIRED\s*$', v, re.M) is not None,
            'REVIEW_GLOBAL_DECISION_INVALID')
    return {
        'saved_session': SESSION,
        'saved_state_sha256': SAVED_SHA['state.json'],
        'saved_verdict_sha256': SAVED_SHA['round-04-review-partial/verdict.md'],
        'saved_verdict': 'FAIL_B1_B2_B3_B4',
        'saved_codex_calls_consumed': 1,
        'saved_claude_calls_consumed': 1,  # pre-salvage partial TURN_LIMIT
        'remaining_calls_legacy_owner_authorization': {'claude': 1, 'codex': 1},
        '_expected_inventory': inventory['entries'],  # private; stripped from CLI result
    }


def _status_paths(raw):
    """Git porcelain -z status. Never silently parse rename/copy continuation."""
    records = raw.split(b'\0')
    if records and not records[-1]:
        records.pop()
    result = []
    for record in records:
        require(len(record) >= 4 and record[2:3] == b' ', 'BAD_GIT_STATUS_RECORD')
        require(record[:2] in (b' M', b'??'), 'UNSUPPORTED_GIT_STATUS')
        try:
            path = record[3:].decode('utf-8')
        except UnicodeDecodeError as e:
            raise IPCProbeError('GIT_PATH_NON_UTF8') from e
        require(path in FILE_HASHES, 'OUT_OF_SCOPE_GIT_CHANGE')
        require(path not in result, 'DUPLICATE_GIT_RECORD')
        result.append(path)
    return result


def _run_git(workspace, args):
    try:
        cp = subprocess.run(['git', '-C', str(workspace), *args], stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise IPCProbeError('GIT_CHECK_UNAVAILABLE') from e
    require(cp.returncode == 0 and len(cp.stdout) <= 500_000, 'GIT_CHECK_FAILED')
    return cp.stdout


def inventory_exact(root, expected):
    """Compare the FULL prior snapshot (including ignored files); no Git-only shortcut."""
    found = {}
    count = 0
    cumulative = 0
    for directory, dirs, files in os.walk(root, topdown=True, followlinks=False):
        parent = Path(directory)
        dirs[:] = sorted(d for d in dirs if d != '.git')
        require(all(not getattr((parent/d), 'is_junction', lambda: False)()
                    for d in dirs), 'WORKTREE_JUNCTION_FORBIDDEN')
        for name in sorted(files + [d for d in dirs if (parent / d).is_symlink()]):
            file = parent / name
            require(not file.is_symlink() and not getattr(file,'is_junction',lambda:False)(),
                    'WORKTREE_SYMLINK_OR_JUNCTION')
            require(file.is_file(), 'WORKTREE_UNEXPECTED_ENTRY_TYPE')
            relative = file.relative_to(root).as_posix()
            require(relative in expected, 'UNEXPECTED_WORKTREE_ENTRY')
            count += 1
            require(count <= MAX_WORKTREE_FILES, 'WORKTREE_FILE_LIMIT')
            size = file.stat().st_size
            cumulative += size
            require(cumulative <= MAX_WORKTREE_BYTES, 'WORKTREE_BYTE_LIMIT')
            h = hashlib.sha256()
            with file.open('rb') as f:
                for chunk in iter(lambda: f.read(1024*1024), b''):
                    h.update(chunk)
            require(h.hexdigest() == expected[relative], 'WORKTREE_INVENTORY_SHA_MISMATCH')
            found[relative] = h.hexdigest()
        dirs[:] = [d for d in dirs if not (parent / d).is_symlink()]
    require(set(found) == set(expected), 'WORKTREE_INVENTORY_MISSING_FILES')
    return len(found)


def probe_workspace(workspace, runner=_run_git, expected_inventory=None):
    root = Path(workspace)
    require(root.is_dir() and not root.is_symlink() and
            not getattr(root, 'is_junction', lambda: False)(), 'WORKSPACE_MISSING_OR_LINK')
    root = root.resolve()
    actual = runner(root, ['rev-parse', '--show-toplevel']).decode('utf-8').strip()
    require(Path(actual).resolve() == root, 'GIT_ROOT_MISMATCH')
    head = runner(root, ['rev-parse', 'HEAD']).decode('ascii').strip()
    require(SHA1.fullmatch(head) and head == GIT_HEAD, 'PINNED_GIT_HEAD_MISMATCH')
    changes = _status_paths(runner(root, ['status', '--porcelain=v1', '-z', '--untracked-files=all',
                                         '--ignore-submodules=none']))
    require(set(changes) == set(FILE_HASHES), 'EXPECTED_PARTIAL_PATCH_NOT_PRESENT')
    for name, expected in FILE_HASHES.items():
        part = root
        for component in name.split('/'):
            part = part / component
            require(not part.is_symlink() and
                    not getattr(part, 'is_junction', lambda: False)(), 'SOURCE_SYMLINK_OR_JUNCTION')
        require(part.is_file() and part.stat().st_size < 2_000_000, 'SOURCE_NOT_PLAIN_FILE')
        require(sha(part.read_bytes()) == expected, 'SOURCE_SHA_MISMATCH')
    verified_inventory = (inventory_exact(root, expected_inventory)
                          if expected_inventory is not None else None)
    return {'git_head_sha1': head, 'verified_worktree_inventory_files': verified_inventory,
            'observed_source_sha256': FILE_HASHES[SOURCE],
            'observed_test_sha256': FILE_HASHES[TEST], 'modified_paths': sorted(changes)}


def probe(workspace, archive):
    evidence = read_evidence_zip(archive)
    expected_inventory = evidence.pop('_expected_inventory')
    workspace_result = probe_workspace(workspace, expected_inventory=expected_inventory)
    return {
        'apiVersion': API, 'status': 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH',
        'native_sealed_git_base_sha1': NATIVE_GIT_BASE,
        'native_runner_compatible': False,
        'workspace': workspace_result, 'evidence': evidence,
        'generated_tests_executed_by_probe': False,
        'provider_execution_authorized': False,
        'provider_calls_executed_by_probe': 0,
        'nf_native_calls_authorized': 0,
        'release': 'BLOCKED',
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description='Night Watch IPC read-only scope/evidence probe')
    parser.add_argument('--workspace', type=Path, required=True)
    parser.add_argument('--evidence-zip', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = probe(args.workspace, args.evidence_zip)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (IPCProbeError, OSError, ValueError, UnicodeError, zipfile.BadZipFile,
            json.JSONDecodeError) as err:
        code = str(err) if isinstance(err, IPCProbeError) else 'INVALID_EVIDENCE_OR_WORKSPACE'
        print('FAIL_CLOSED=' + code, file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
