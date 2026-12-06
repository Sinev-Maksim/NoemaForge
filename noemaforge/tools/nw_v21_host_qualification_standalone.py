#!/usr/bin/env python3
"""One-shot Windows V21 handoff/foreground qualification. No provider dispatch.

Uses embedded exact V21 Git blobs and the existing Stage4 ledger. Never
creates a work item, modifies the IPC worktree, starts a service, executes
agent-authored tests, grants models or releases code. --record-handoff
explicitly permits ONE existing supervisor IPC_HANDOFF and two safe ticks.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
import zipfile

API = 'noemaforge.nw-v21-host-qualification/v1'
V21_HEAD = '0acdb3205569efe8546bbeaf4fa09e6d0ff47eec'
V21_ZIP_SHA = '44f7f138a10d968609c750e8a3a2f88d88a6de0f6a581b7f981f94b51d984209'
# Exact UTF-8 source snapshots from V21_HEAD; never execute before checking all Git blob IDs.
PINNED_SOURCES = {"nw_continuous_supervisor.py":"#!/usr/bin/env python3\n\"\"\"Night Watch durable 24/7 supervisor core (external-lab, provider DISABLED).\n\nNo imports of agent-written code, model calls, test execution, git mutation,\nor product code mutation. Native Night Watch adapter is a separate, gated task.\n\"\"\"\nfrom __future__ import annotations\n\nimport argparse\nimport contextlib\nfrom datetime import datetime, timezone\nfrom decimal import Decimal, InvalidOperation\nimport hashlib\nimport json\nimport os\nfrom pathlib import Path\nimport re\nimport socket\nimport sys\nimport time\nimport uuid\n\nAPI = 'noemaforge.nw-continuous-supervisor/v1'\nSHA = re.compile(r'^[a-f0-9]{64}
EVIDENCE_SHA = '2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb'
SEQ2_HEAD = 'e6590f3ef07475a80a705b250529d8aede180eb82854496566b6045d9d85f1d1'
TASK = 'nw-ipc-afpipe'
BLOBS = {
    'nw_continuous_supervisor.py': '85771f793898fc9db183aa89b0841e7982ef6588',
    'nw_ipc_execution_bridge.py': '9a9a8e63011d3346e584f93ca3d95bb311261d9d',
    'nw_ipc_execution_gate.py': '6cfac3db9082a48804c01939ef149d42b8190325',
}
LIMIT = 20_000_000
HEX = re.compile(r'[a-f0-9]{64}\Z')

class Blocked(ValueError):
    pass

def need(ok, code):
    if not ok:
        raise Blocked(code)

def plain(path, is_dir=False):
    path = Path(path).absolute()
    # Windows reparse points include junctions and symlinks; reject every
    # existing ancestor rather than following an aliased worktree/ledger.
    for p in (path, *path.parents):
        st = p.lstat()
        need(not stat.S_ISLNK(st.st_mode) and not
             (getattr(st, 'st_file_attributes', 0) & 0x400), 'REPARSE_PATH_BLOCKED')
    need(path.is_dir() if is_dir else path.is_file(), 'PATH_TYPE_MISMATCH')
    return path

def read(path, cap=LIMIT):
    p = plain(path)
    need(p.stat().st_size <= cap, 'INPUT_TOO_LARGE')
    with p.open('rb') as f:
        data = f.read(cap + 1)
    need(len(data) <= cap, 'INPUT_TOO_LARGE')
    return data

def git_blob(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()

def extract_pinned(data, target):
    # Archive identity is checked before invoking this function. Do not extract
    # arbitrary archive paths or copy any snapshots other than exact V21 blobs.
    import io
    matches = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        need(len(z.infolist()) <= 200, 'V21_ARCHIVE_MEMBER_COUNT')
        for entry in z.infolist():
            name = PurePosixPath(entry.filename).name
            if entry.is_dir() or name not in BLOBS:
                continue
            need(entry.file_size <= 200_000, 'V21_MODULE_TOO_LARGE')
            raw = z.read(entry)
            if git_blob(raw) == BLOBS[name]:
                matches[name] = raw
    need(set(matches) == set(BLOBS), 'V21_PINNED_MODULES_MISSING')
    for name, raw in matches.items():
        (target / name).write_bytes(raw)
    return matches

def extract_embedded(target):
    need(set(PINNED_SOURCES) == set(BLOBS), 'EMBEDDED_MODULE_SET_DRIFT')
    raw_sources = {name: content.encode('utf-8') for name, content in PINNED_SOURCES.items()}
    for name, raw in raw_sources.items():
        need(len(raw) <= 200_000 and git_blob(raw) == BLOBS[name], 'EMBEDDED_SOURCE_SHA_MISMATCH_' + name.upper().replace('.', '_'))
    for name, raw in raw_sources.items():
        (target / name).write_bytes(raw)
    return raw_sources

def required_path(path, label, is_dir=False):
    try:
        return plain(path, is_dir)
    except FileNotFoundError as e:
        raise Blocked(label + '_MISSING') from e

def locate_evidence(path, downloads, allow_search):
    # Exact evidence SHA only. Search only duplicate-download names in Downloads.
    if path.exists() or path.is_symlink():
        return required_path(path, 'SAVED_EVIDENCE_ZIP')
    if allow_search:
        candidates = sorted(downloads.glob(path.stem + ' (*.zip'))
        need(len(candidates) <= 30, 'TOO_MANY_EVIDENCE_CANDIDATES')
        for candidate in candidates:
            try:
                raw = read(candidate, 500_000)
            except (OSError, Blocked):
                continue
            if hashlib.sha256(raw).hexdigest() == EVIDENCE_SHA:
                return candidate
    raise Blocked('SAVED_EVIDENCE_ZIP_MISSING')

def verify_status(status, allowed=(2, 3)):
    need(status.get('status') == 'CHAIN_VERIFIED_NO_MODEL_CALLS', 'LEDGER_VERIFY_FAILED')
    seq = status.get('seq')
    need(type(seq) is int and seq in allowed, 'UNEXPECTED_LEDGER_SEQUENCE_NO_REPLAY')
    need(isinstance(status.get('head'), str) and HEX.fullmatch(status['head']), 'BAD_LEDGER_HEAD')
    need(status.get('tasks') == {TASK: 'PENDING'} or
         status.get('tasks') == {TASK: 'PAUSED_RESOURCE'}, 'TASK_STATE_DRIFT')
    pol = status.get('policy', {})
    need(pol.get('provider_execution_enabled') is False and
         pol.get('trusted_native_adapter_attested') is False and
         type(pol.get('native_nf_model_calls_authorized')) is int and
         pol['native_nf_model_calls_authorized'] == 0 and pol.get('release') == 'BLOCKED',
         'MODEL_OR_RELEASE_POLICY_DRIFT')
    if seq == 2:
        need(status['head'] == SEQ2_HEAD, 'STAGE4_LEDGER_HEAD_DRIFT')
    return seq

def verify_handoff(raw, status):
    need(verify_status(status, (3,)) == 3, 'HANDOFF_SEQUENCE')
    rows = [json.loads(x) for x in raw.splitlines()]
    need(len(rows) == 3 and rows[1]['hash'] == SEQ2_HEAD, 'STAGE4_PREFIX_DRIFT')
    last = rows[-1]; p = last['payload']
    need(last['kind'] == 'IPC_HANDOFF' and last['prev'] == SEQ2_HEAD and
         last['hash'] == status['head'] and p['id'] == TASK and
         p['stage'] == 'HANDOFF_ONLY_NO_DISPATCH' and
         p['archive_sha256'] == EVIDENCE_SHA and
         p['ready_for_provider_dispatch'] is False and
         type(p['new_model_calls_authorized']) is int and p['new_model_calls_authorized'] == 0 and
         p['generated_tests_executed'] is False and p['release'] == 'BLOCKED',
         'HANDOFF_CONTENT_DRIFT')

def verify_heartbeat(row, status):
    need(row.get('status') == 'PAUSED_RESOURCE' and
         row.get('reason') == 'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL' and
         row.get('ledger_seq') == status['seq'] and row.get('ledger_head') == status['head'] and
         type(row.get('provider_calls_executed_by_supervisor')) is int and
         row['provider_calls_executed_by_supervisor'] == 0 and row.get('release') == 'BLOCKED',
         'FOREGROUND_HEARTBEAT_DRIFT')

# Isolated interpreter: only freshly extracted, pinned V21 sources are imported.
RUN = ('import runpy,sys; p=sys.argv[1]; sys.path.insert(0,p); '
       'sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name="__main__")')

def call(target, module, args, timeout=300):
    need(module in BLOBS, 'MODULE_NOT_PINNED')
    env = os.environ.copy()
    env['GIT_OPTIONAL_LOCKS'] = '0'
    # Disable optional fsmonitor commands and external Git maintenance side effects.
    for k in list(env):
        if k.startswith('GIT_CONFIG_') or k in ('GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE'):
            env.pop(k, None)
    env.update(GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.fsmonitor', GIT_CONFIG_VALUE_0='false',
               GIT_CONFIG_KEY_1='gc.auto', GIT_CONFIG_VALUE_1='0')
    try:
        cp = subprocess.run([sys.executable, '-I', '-B', '-c', RUN, str(target),
                            str(target/module), *map(str,args)], cwd=target, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            check=False)
    except subprocess.TimeoutExpired as e:
        raise Blocked('V21_TIMEOUT_INSPECT_EXISTING_LEDGER_NO_BLIND_RETRY') from e
    if cp.returncode:
        # Never disclose raw paths/transcripts in stdout/stderr.
        match = re.fullmatch(rb'FAIL_CLOSED=([A-Z][A-Z0-9_]{2,100})\s*', cp.stderr)
        raise Blocked('V21_' + match.group(1).decode() if match else 'V21_COMMAND_FAILED_CHECK_LEDGER')
    need(len(cp.stdout) <= 200_000, 'V21_OUTPUT_TOO_LARGE')
    try:
        rows = [json.loads(x) for x in cp.stdout.splitlines() if x.strip()]
    except (ValueError, UnicodeError) as e:
        raise Blocked('V21_OUTPUT_INVALID') from e
    need(bool(rows) and all(isinstance(x, dict) for x in rows), 'V21_OUTPUT_INVALID')
    return rows

def qualify(target, root, workspace, evidence, record, invoke=call):
    ledger = root / 'events.jsonl'
    read(ledger, 500_000)  # Existing ledger only; never initialize an empty root.
    supervisor = 'nw_continuous_supervisor.py'
    def run(command, *args):
        return invoke(target, supervisor, [command, '--root', root, *args])
    initial = run('verify')[0]; seq = verify_status(initial)
    if seq == 3:
        verify_handoff(read(ledger, 500_000), initial)
    if not record or seq == 3:
        p = invoke(target, 'nw_ipc_execution_bridge.py', ['--workspace',workspace,'--evidence-zip',evidence])[0]
        need(p.get('status') == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH' and
             p.get('provider_execution_authorized') is False and
             p.get('workspace',{}).get('verified_worktree_inventory_files') == 2376 and
             p.get('release') == 'BLOCKED', 'IPC_PROBE_FAILED')
        if not record:
            return {'status': 'EXISTING_HANDOFF_VERIFIED_NO_DISPATCH' if seq == 3 else 'READY_FOR_HANDOFF_NO_DISPATCH',
                    'seq': seq, 'ledger_head': initial['head'], 'foreground_ticks': 0, 'handoff_appended': False}
    if seq == 2:
        h = run('ipc-handoff','--task-id',TASK,'--workspace',workspace,'--evidence-zip',evidence)[0]
        need(h.get('status') == 'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH' and
             h.get('real_provider_dispatch') is False and h.get('ledger_seq') == 3 and
             h.get('release') == 'BLOCKED', 'HANDOFF_RESULT_INVALID_INSPECT_LEDGER')
    current = run('verify')[0]
    verify_handoff(read(ledger, 500_000), current)
    before = read(ledger, 500_000)
    ticks = run('serve','--max-ticks','2','--poll-seconds','1')
    need(len(ticks) == 2, 'EXPECTED_TWO_FOREGROUND_TICKS')
    for tick in ticks:
        verify_heartbeat(tick, current)
    after = run('verify')[0]
    need(after == current and read(ledger, 500_000) == before, 'LEDGER_CHANGED_DURING_FOREGROUND_PROBE')
    return {'status':'WINDOWS_V21_HANDOFF_AND_FOREGROUND_VERIFIED_NO_DISPATCH',
            'seq':3,'ledger_head':current['head'],'foreground_ticks':2,'handoff_appended':seq == 2}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    home=Path.home(); downloads=home/'Downloads'
    p.add_argument('--v21-zip',type=Path,default=None,help='Optional historical archive; embedded V21 sources used by default')
    p.add_argument('--evidence-zip',type=Path,default=None)
    p.add_argument('--workspace',type=Path,default=home/'.noemaforge'/'nw-agent-20261204T183722')
    p.add_argument('--root',type=Path,default=Path(os.environ.get('LOCALAPPDATA', str(home/'AppData'/'Local')))/'NoemaForge'/'nw-continuous-stage4')
    p.add_argument('--record-handoff',action='store_true')
    a=p.parse_args(argv)
    try:
        need(os.name == 'nt', 'NATIVE_WINDOWS_REQUIRED')
        need(sys.version_info >= (3,10), 'PYTHON_310_REQUIRED')
        root=required_path(a.root,'STAGE4_LEDGER_ROOT',True); workspace=required_path(a.workspace,'IPC_WORKTREE',True)
        required_path(root/'events.jsonl','STAGE4_LEDGER')
        need(root != workspace and workspace not in root.parents and root not in workspace.parents,'ROOT_WORKSPACE_OVERLAP')
        for name in ('events.jsonl','supervisor.lock','heartbeat.json'):
            path=root/name
            if path.exists() or path.is_symlink():
                plain(path)
        evidence=locate_evidence(a.evidence_zip or downloads/'turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip', downloads, a.evidence_zip is None)
        need(hashlib.sha256(read(evidence,500_000)).hexdigest()==EVIDENCE_SHA,'SAVED_EVIDENCE_ZIP_SHA_MISMATCH')
        data=None
        if a.v21_zip is not None:
            data=read(required_path(a.v21_zip,'V21_ZIP'))
            need(hashlib.sha256(data).hexdigest()==V21_ZIP_SHA,'V21_ZIP_SHA_MISMATCH')
        with tempfile.TemporaryDirectory(prefix='nw-v21-qualification-') as d:
            target=Path(d)
            if data is None:
                extract_embedded(target)
            else:
                extract_pinned(data,target)
            result=qualify(target,root,workspace,evidence,a.record_handoff)
        result.update(apiVersion=API, v21_head=V21_HEAD, verified_source_blobs=len(BLOBS), v21_source_origin='PINNED_GIT_BLOBS' if data is None else 'HISTORICAL_ZIP',
                      provider_calls=0, native_nf_model_calls_authorized=0, sandbox_attested=False,
                      toolproxy_epoch_lease_attested=False, release='BLOCKED')
        print(json.dumps(result,sort_keys=True)); return 0
    except (Blocked,OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as e:
        code=str(e) if isinstance(e,Blocked) else ('REQUIRED_LOCAL_FILE_MISSING' if isinstance(e,FileNotFoundError) else 'HOST_QUALIFICATION_FAILED_INSPECT_LEDGER')
        print('FAIL_CLOSED='+code, file=sys.stderr); return 2

if __name__ == '__main__':
    raise SystemExit(main())
)\nID = re.compile(r'^[A-Za-z0-9._-]{1,80}
EVIDENCE_SHA = '2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb'
SEQ2_HEAD = 'e6590f3ef07475a80a705b250529d8aede180eb82854496566b6045d9d85f1d1'
TASK = 'nw-ipc-afpipe'
BLOBS = {
    'nw_continuous_supervisor.py': '85771f793898fc9db183aa89b0841e7982ef6588',
    'nw_ipc_execution_bridge.py': '9a9a8e63011d3346e584f93ca3d95bb311261d9d',
    'nw_ipc_execution_gate.py': '6cfac3db9082a48804c01939ef149d42b8190325',
}
LIMIT = 20_000_000
HEX = re.compile(r'[a-f0-9]{64}\Z')

class Blocked(ValueError):
    pass

def need(ok, code):
    if not ok:
        raise Blocked(code)

def plain(path, is_dir=False):
    path = Path(path).absolute()
    # Windows reparse points include junctions and symlinks; reject every
    # existing ancestor rather than following an aliased worktree/ledger.
    for p in (path, *path.parents):
        st = p.lstat()
        need(not stat.S_ISLNK(st.st_mode) and not
             (getattr(st, 'st_file_attributes', 0) & 0x400), 'REPARSE_PATH_BLOCKED')
    need(path.is_dir() if is_dir else path.is_file(), 'PATH_TYPE_MISMATCH')
    return path

def read(path, cap=LIMIT):
    p = plain(path)
    need(p.stat().st_size <= cap, 'INPUT_TOO_LARGE')
    with p.open('rb') as f:
        data = f.read(cap + 1)
    need(len(data) <= cap, 'INPUT_TOO_LARGE')
    return data

def git_blob(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()

def extract_pinned(data, target):
    # Archive identity is checked before invoking this function. Do not extract
    # arbitrary archive paths or copy any snapshots other than exact V21 blobs.
    import io
    matches = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        need(len(z.infolist()) <= 200, 'V21_ARCHIVE_MEMBER_COUNT')
        for entry in z.infolist():
            name = PurePosixPath(entry.filename).name
            if entry.is_dir() or name not in BLOBS:
                continue
            need(entry.file_size <= 200_000, 'V21_MODULE_TOO_LARGE')
            raw = z.read(entry)
            if git_blob(raw) == BLOBS[name]:
                matches[name] = raw
    need(set(matches) == set(BLOBS), 'V21_PINNED_MODULES_MISSING')
    for name, raw in matches.items():
        (target / name).write_bytes(raw)
    return matches

def verify_status(status, allowed=(2, 3)):
    need(status.get('status') == 'CHAIN_VERIFIED_NO_MODEL_CALLS', 'LEDGER_VERIFY_FAILED')
    seq = status.get('seq')
    need(type(seq) is int and seq in allowed, 'UNEXPECTED_LEDGER_SEQUENCE_NO_REPLAY')
    need(isinstance(status.get('head'), str) and HEX.fullmatch(status['head']), 'BAD_LEDGER_HEAD')
    need(status.get('tasks') == {TASK: 'PENDING'} or
         status.get('tasks') == {TASK: 'PAUSED_RESOURCE'}, 'TASK_STATE_DRIFT')
    pol = status.get('policy', {})
    need(pol.get('provider_execution_enabled') is False and
         pol.get('trusted_native_adapter_attested') is False and
         type(pol.get('native_nf_model_calls_authorized')) is int and
         pol['native_nf_model_calls_authorized'] == 0 and pol.get('release') == 'BLOCKED',
         'MODEL_OR_RELEASE_POLICY_DRIFT')
    if seq == 2:
        need(status['head'] == SEQ2_HEAD, 'STAGE4_LEDGER_HEAD_DRIFT')
    return seq

def verify_handoff(raw, status):
    need(verify_status(status, (3,)) == 3, 'HANDOFF_SEQUENCE')
    rows = [json.loads(x) for x in raw.splitlines()]
    need(len(rows) == 3 and rows[1]['hash'] == SEQ2_HEAD, 'STAGE4_PREFIX_DRIFT')
    last = rows[-1]; p = last['payload']
    need(last['kind'] == 'IPC_HANDOFF' and last['prev'] == SEQ2_HEAD and
         last['hash'] == status['head'] and p['id'] == TASK and
         p['stage'] == 'HANDOFF_ONLY_NO_DISPATCH' and
         p['archive_sha256'] == EVIDENCE_SHA and
         p['ready_for_provider_dispatch'] is False and
         type(p['new_model_calls_authorized']) is int and p['new_model_calls_authorized'] == 0 and
         p['generated_tests_executed'] is False and p['release'] == 'BLOCKED',
         'HANDOFF_CONTENT_DRIFT')

def verify_heartbeat(row, status):
    need(row.get('status') == 'PAUSED_RESOURCE' and
         row.get('reason') == 'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL' and
         row.get('ledger_seq') == status['seq'] and row.get('ledger_head') == status['head'] and
         type(row.get('provider_calls_executed_by_supervisor')) is int and
         row['provider_calls_executed_by_supervisor'] == 0 and row.get('release') == 'BLOCKED',
         'FOREGROUND_HEARTBEAT_DRIFT')

# Isolated interpreter: only freshly extracted, pinned V21 sources are imported.
RUN = ('import runpy,sys; p=sys.argv[1]; sys.path.insert(0,p); '
       'sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name="__main__")')

def call(target, module, args, timeout=300):
    need(module in BLOBS, 'MODULE_NOT_PINNED')
    env = os.environ.copy()
    env['GIT_OPTIONAL_LOCKS'] = '0'
    # Disable optional fsmonitor commands and external Git maintenance side effects.
    for k in list(env):
        if k.startswith('GIT_CONFIG_') or k in ('GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE'):
            env.pop(k, None)
    env.update(GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.fsmonitor', GIT_CONFIG_VALUE_0='false',
               GIT_CONFIG_KEY_1='gc.auto', GIT_CONFIG_VALUE_1='0')
    try:
        cp = subprocess.run([sys.executable, '-I', '-B', '-c', RUN, str(target),
                            str(target/module), *map(str,args)], cwd=target, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            check=False)
    except subprocess.TimeoutExpired as e:
        raise Blocked('V21_TIMEOUT_INSPECT_EXISTING_LEDGER_NO_BLIND_RETRY') from e
    if cp.returncode:
        # Never disclose raw paths/transcripts in stdout/stderr.
        match = re.fullmatch(rb'FAIL_CLOSED=([A-Z][A-Z0-9_]{2,100})\s*', cp.stderr)
        raise Blocked('V21_' + match.group(1).decode() if match else 'V21_COMMAND_FAILED_CHECK_LEDGER')
    need(len(cp.stdout) <= 200_000, 'V21_OUTPUT_TOO_LARGE')
    try:
        rows = [json.loads(x) for x in cp.stdout.splitlines() if x.strip()]
    except (ValueError, UnicodeError) as e:
        raise Blocked('V21_OUTPUT_INVALID') from e
    need(bool(rows) and all(isinstance(x, dict) for x in rows), 'V21_OUTPUT_INVALID')
    return rows

def qualify(target, root, workspace, evidence, record, invoke=call):
    ledger = root / 'events.jsonl'
    read(ledger, 500_000)  # Existing ledger only; never initialize an empty root.
    supervisor = 'nw_continuous_supervisor.py'
    def run(command, *args):
        return invoke(target, supervisor, [command, '--root', root, *args])
    initial = run('verify')[0]; seq = verify_status(initial)
    if seq == 3:
        verify_handoff(read(ledger, 500_000), initial)
    if not record or seq == 3:
        p = invoke(target, 'nw_ipc_execution_bridge.py', ['--workspace',workspace,'--evidence-zip',evidence])[0]
        need(p.get('status') == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH' and
             p.get('provider_execution_authorized') is False and
             p.get('workspace',{}).get('verified_worktree_inventory_files') == 2376 and
             p.get('release') == 'BLOCKED', 'IPC_PROBE_FAILED')
        if not record:
            return {'status': 'EXISTING_HANDOFF_VERIFIED_NO_DISPATCH' if seq == 3 else 'READY_FOR_HANDOFF_NO_DISPATCH',
                    'seq': seq, 'ledger_head': initial['head'], 'foreground_ticks': 0, 'handoff_appended': False}
    if seq == 2:
        h = run('ipc-handoff','--task-id',TASK,'--workspace',workspace,'--evidence-zip',evidence)[0]
        need(h.get('status') == 'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH' and
             h.get('real_provider_dispatch') is False and h.get('ledger_seq') == 3 and
             h.get('release') == 'BLOCKED', 'HANDOFF_RESULT_INVALID_INSPECT_LEDGER')
    current = run('verify')[0]
    verify_handoff(read(ledger, 500_000), current)
    before = read(ledger, 500_000)
    ticks = run('serve','--max-ticks','2','--poll-seconds','1')
    need(len(ticks) == 2, 'EXPECTED_TWO_FOREGROUND_TICKS')
    for tick in ticks:
        verify_heartbeat(tick, current)
    after = run('verify')[0]
    need(after == current and read(ledger, 500_000) == before, 'LEDGER_CHANGED_DURING_FOREGROUND_PROBE')
    return {'status':'WINDOWS_V21_HANDOFF_AND_FOREGROUND_VERIFIED_NO_DISPATCH',
            'seq':3,'ledger_head':current['head'],'foreground_ticks':2,'handoff_appended':seq == 2}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    home=Path.home(); downloads=home/'Downloads'
    p.add_argument('--v21-zip',type=Path,default=downloads/'NW-Continuous-Supervisor-V15-V21.zip')
    p.add_argument('--evidence-zip',type=Path,default=downloads/'turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip')
    p.add_argument('--workspace',type=Path,default=home/'.noemaforge'/'nw-agent-20261204T183722')
    p.add_argument('--root',type=Path,default=Path(os.environ.get('LOCALAPPDATA', str(home/'AppData'/'Local')))/'NoemaForge'/'nw-continuous-stage4')
    p.add_argument('--record-handoff',action='store_true')
    a=p.parse_args(argv)
    try:
        need(os.name == 'nt', 'NATIVE_WINDOWS_REQUIRED')
        need(sys.version_info >= (3,10), 'PYTHON_310_REQUIRED')
        root=plain(a.root,True); workspace=plain(a.workspace,True)
        need(root != workspace and workspace not in root.parents and root not in workspace.parents,'ROOT_WORKSPACE_OVERLAP')
        for name in ('events.jsonl','supervisor.lock','heartbeat.json'):
            path=root/name
            if path.exists() or path.is_symlink():
                plain(path)
        evidence=plain(a.evidence_zip)
        need(hashlib.sha256(read(evidence,500_000)).hexdigest()==EVIDENCE_SHA,'SAVED_EVIDENCE_ZIP_SHA_MISMATCH')
        data=read(a.v21_zip)
        need(hashlib.sha256(data).hexdigest()==V21_ZIP_SHA,'V21_ZIP_SHA_MISMATCH')
        with tempfile.TemporaryDirectory(prefix='nw-v21-qualification-') as d:
            target=Path(d); extract_pinned(data,target)
            result=qualify(target,root,workspace,evidence,a.record_handoff)
        result.update(apiVersion=API, v21_head=V21_HEAD, verified_source_blobs=len(BLOBS),
                      provider_calls=0, native_nf_model_calls_authorized=0, sandbox_attested=False,
                      toolproxy_epoch_lease_attested=False, release='BLOCKED')
        print(json.dumps(result,sort_keys=True)); return 0
    except (Blocked,OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as e:
        code=str(e) if isinstance(e,Blocked) else ('REQUIRED_LOCAL_FILE_MISSING' if isinstance(e,FileNotFoundError) else 'HOST_QUALIFICATION_FAILED_INSPECT_LEDGER')
        print('FAIL_CLOSED='+code, file=sys.stderr); return 2

if __name__ == '__main__':
    raise SystemExit(main())
)\nPOLICY = {'checkpoint_interval': 3, 'stagnation_limit_per_product_task': 2,\n          'control_recovery_limit': 4, 'provider_execution_enabled': False, 'trusted_native_adapter_attested': False,\n          'native_nf_model_calls_authorized': 0, 'release': 'BLOCKED'}\nNONTERMINAL = {'PENDING', 'RUNNING', 'PROGRESS_EVIDENCED', 'PAUSED_RESOURCE',\n               'TECHNICAL_RECOVERY', 'CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED'}\nEND_TASK = {'STOPPED_RECURSION', 'BLOCKED_INTEGRITY', 'BLOCKED_GLOBAL_DECISION',\n            'READY_FOR_FINAL_ACCEPTANCE'}\n\n\ndef canonical(obj):\n    return json.dumps(obj, sort_keys=True, ensure_ascii=True,\n                      separators=(',', ':'), allow_nan=False).encode('ascii')\n\n\ndef digest(obj):\n    return hashlib.sha256(canonical(obj)).hexdigest()\n\n\ndef require(condition, message):\n    if not condition:\n        raise ValueError(message)\n\n\ndef valid_id(s):\n    require(isinstance(s, str) and ID.fullmatch(s), 'BAD_ID')\n    return s\n\n\ndef valid_sha(s):\n    require(isinstance(s, str) and SHA.fullmatch(s), 'BAD_SHA256')\n    return s\n\n\ndef utc():\n    return datetime.now(timezone.utc).isoformat(timespec='seconds')\n\n\ndef atomic_json(path, value):\n    path = Path(path)\n    require(not path.is_symlink(), 'SYMLINK_TARGET_FORBIDDEN')\n    data = canonical(value) + b'\\n'\n    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')\n    with open(tmp, 'xb') as f:\n        f.write(data)\n        f.flush()\n        os.fsync(f.fileno())\n    try:\n        os.replace(tmp, path)\n    finally:\n        if tmp.exists():\n            tmp.unlink()\n\n\nclass ExclusiveHostLease:\n    \"\"\"OS-released exclusive file lock; no stale PID deletion or lease stealing.\"\"\"\n    def __init__(self, path):\n        self.path = Path(path)\n        self.file = None\n\n    def __enter__(self):\n        require(not self.path.is_symlink(), 'SYMLINK_LEASE_FORBIDDEN')\n        self.file = open(self.path, 'a+b')\n        try:\n            self.file.seek(0)\n            if not self.file.read(1):\n                self.file.seek(0)\n                self.file.write(b'1')\n                self.file.flush()\n            self.file.seek(0)\n            if os.name == 'nt':\n                import msvcrt\n                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)\n            else:\n                import fcntl\n                fcntl.flock(self.file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)\n        except (OSError, IOError, ValueError):\n            self.file.close()\n            self.file = None\n            raise RuntimeError('ANOTHER_SUPERVISOR_ACTIVE_OR_LOCK_UNAVAILABLE') from None\n        return self\n\n    def __exit__(self, *exc):\n        if self.file is not None:\n            try:\n                self.file.seek(0)\n                if os.name == 'nt':\n                    import msvcrt\n                    msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)\n                else:\n                    import fcntl\n                    fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)\n            finally:\n                self.file.close()\n                self.file = None\n\n\nclass Ledger:\n    \"\"\"Append-only SHA-256 chain; no automatic recovery of ambiguous/torn writes.\"\"\"\n    def __init__(self, root):\n        raw_root = Path(root).absolute()\n        require(not raw_root.is_symlink(), 'ROOT_SYMLINK_FORBIDDEN')\n        self.root = raw_root.resolve()\n        self.root.mkdir(parents=True, exist_ok=True)\n        self.path = self.root / 'events.jsonl'\n        self.lock_path = self.root / 'supervisor.lock'\n        self.heartbeat = self.root / 'heartbeat.json'\n        require(not self.path.is_symlink(), 'LEDGER_SYMLINK_FORBIDDEN')\n\n    def read(self):\n        if not self.path.exists():\n            return []\n        require(not self.path.is_symlink(), 'LEDGER_SYMLINK_FORBIDDEN')\n        data = self.path.read_bytes()\n        require(not data or data.endswith(b'\\n'), 'TORN_LEDGER_LAST_LINE')\n        previous = '0' * 64\n        rows = []\n        for lineno, raw in enumerate(data.splitlines(), start=1):\n            require(len(raw) < 100_000, 'LEDGER_RECORD_TOO_LARGE')\n            try:\n                entry = json.loads(raw.decode('ascii'))\n                require(isinstance(entry, dict), 'LEDGER_NOT_OBJECT')\n                require(set(entry) == {'seq', 'prev', 'time', 'kind', 'payload', 'hash'}, 'LEDGER_SCHEMA')\n                require(entry['seq'] == lineno and type(entry['seq']) is int, 'LEDGER_SEQUENCE')\n                require(entry['prev'] == previous, 'LEDGER_CHAIN_PREV')\n                h = entry['hash']\n                require(valid_sha(h) == digest({k: v for k, v in entry.items() if k != 'hash'}), 'LEDGER_CHAIN_HASH')\n                previous = h\n                rows.append(entry)\n            except (ValueError, TypeError, UnicodeDecodeError, KeyError) as err:\n                raise ValueError('LEDGER_TAMPER_OR_CORRUPTION_LINE_' + str(lineno)) from err\n        return rows\n\n    def append(self, kind, payload):\n        require(kind in {'REGISTER', 'GRANT', 'RESERVE', 'SETTLE', 'ROUND', 'PAUSE', 'RESUME', 'NATIVE_BIND', 'IPC_BIND', 'IPC_HANDOFF'}, 'BAD_EVENT_KIND')\n        rows = self.read()\n        event = {'seq': len(rows) + 1, 'prev': rows[-1]['hash'] if rows else '0' * 64,\n                 'time': utc(), 'kind': kind, 'payload': payload}\n        event['hash'] = digest(event)\n        line = canonical(event) + b'\\n'\n        # Cross-process writes are serialized by the mandatory OS lock in public operations.\n        with open(self.path, 'ab') as f:\n            f.write(line)\n            f.flush()\n            os.fsync(f.fileno())\n        return event\n\n    @contextlib.contextmanager\n    def lease(self):\n        with ExclusiveHostLease(self.lock_path):\n            yield\n\n\ndef as_money(v):\n    require(isinstance(v, str) and re.fullmatch(r'\\d{1,8}(?:\\.\\d{1,6})?', v), 'BAD_MONEY')\n    try:\n        return Decimal(v)\n    except InvalidOperation as e:\n        raise ValueError('BAD_MONEY') from e\n\n\nclass Supervisor:\n    \"\"\"Pure evidence-based decisions plus durable event/single-host administration.\"\"\"\n    def __init__(self, root):\n        self.ledger = Ledger(root)\n\n    def state(self):\n        rows = self.ledger.read()\n        tasks = {}\n        grants = {}\n        calls = {}\n        for entry in rows:\n            kind, p = entry['kind'], entry['payload']\n            require(isinstance(p, dict), 'BAD_PAYLOAD')\n            if kind == 'REGISTER':\n                i = valid_id(p['id'])\n                require(i not in tasks, 'DUPLICATE_TASK')\n                tasks[i] = {'id': i, 'base_sha256': valid_sha(p['base_sha256']),\n                            'allow_paths': p['allow_paths'], 'required_gates': p['required_gates'],\n                            'immutable_tests': p['immutable_tests'], 'rounds': [],\n                            'status': 'PENDING', 'stagnation': 0, 'checkpoints': [],\n                            'native_bindings': [], 'ipc_bindings': [], 'ipc_handoffs': []}\n            elif kind == 'GRANT':\n                i = valid_id(p['id'])\n                require(i not in grants, 'DUPLICATE_GRANT')\n                grants[i] = {**p, 'calls_used': {'implementer': 0, 'reviewer': 0},\n                             'estimated_usd_used': '0', 'calls_reserved': []}\n            elif kind == 'RESERVE':\n                i = valid_id(p['id'])\n                require(i not in calls, 'REPLAY_CALL_ID')\n                g = grants[p['grant_id']]\n                require(p['role'] in ('implementer', 'reviewer'), 'BAD_ROLE')\n                g['calls_used'][p['role']] += 1\n                g['calls_reserved'].append(i)\n                calls[i] = {**p, 'outcome': 'UNKNOWN_RESERVED'}\n            elif kind == 'SETTLE':\n                c = calls[p['id']]\n                require(c['outcome'] == 'UNKNOWN_RESERVED', 'DUPLICATE_SETTLEMENT')\n                c['outcome'] = p['outcome']\n                c['estimate_usd'] = p['estimated_usd']\n                g = grants[c['grant_id']]\n                g['estimated_usd_used'] = str(as_money(g['estimated_usd_used']) + as_money(p['estimated_usd']))\n            elif kind == 'ROUND':\n                t = tasks[p['id']]\n                require(t['status'] not in END_TASK, 'ROUND_AFTER_TERMINAL')\n                decision = self._apply_round(t, p)\n                t['last_decision'] = decision\n            elif kind == 'NATIVE_BIND':\n                i = valid_id(p['id'])\n                require(i in tasks, 'NATIVE_BIND_UNKNOWN_TASK')\n                require(set(p) == {'id', 'task_sha256', 'archive_sha256', 'git_base_sha1',\n                                   'native_git_base_sha1', 'status', 'installed_verified',\n                                   'report_sha256'}, 'NATIVE_BIND_SCHEMA')\n                for name in ('task_sha256', 'archive_sha256'):\n                    valid_sha(p[name])\n                require(p['native_git_base_sha1'] ==\n                        'a3c172f5d60113876f0c103010de411fc30b8c38',\n                        'NATIVE_BASE_DRIFT')\n                require(isinstance(p['git_base_sha1'], str) and\n                        re.fullmatch(r'[0-9a-f]{40}', p['git_base_sha1']), 'NATIVE_TASK_BASE_INVALID')\n                require(p['status'] in {'NATIVE_BASE_MATCH_REQUIRES_HOST_AND_OWNER_GATE',\n                                        'NATIVE_EXACT_BASE_MISMATCH_BLOCKED'}, 'NATIVE_STATUS_INVALID')\n                require(type(p['installed_verified']) is bool, 'NATIVE_INSTALL_ATTESTATION_BAD')\n                require(p['report_sha256'] is None or valid_sha(p['report_sha256']), 'NATIVE_REPORT_SHA_BAD')\n                require(not any(old['task_sha256'] == p['task_sha256'] and\n                                old['archive_sha256'] == p['archive_sha256'] and\n                                old['report_sha256'] == p['report_sha256']\n                                for old in tasks[i]['native_bindings']), 'NATIVE_BIND_DUPLICATE')\n                tasks[i]['native_bindings'].append(p)\n            elif kind == 'IPC_BIND':\n                from nw_ipc_execution_bridge import (API as IPC_API, GIT_HEAD as IPC_HEAD,\n                    FILE_HASHES, SOURCE as IPC_SOURCE, TEST as IPC_TEST, SAVED_SHA)\n                i = valid_id(p['id'])\n                require(i in tasks, 'IPC_BIND_UNKNOWN_TASK')\n                require(set(p) == {'id', 'apiVersion', 'status', 'git_head_sha1',\n                                   'source_sha256', 'test_sha256', 'review_sha256',\n                                   'evidence_state_sha256', 'native_compatible',\n                                   'execution_authorized'}, 'IPC_BIND_SCHEMA')\n                require(p['apiVersion'] == IPC_API and\n                        p['status'] == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH' and\n                        p['git_head_sha1'] == IPC_HEAD and\n                        p['source_sha256'] == FILE_HASHES[IPC_SOURCE] and\n                        p['test_sha256'] == FILE_HASHES[IPC_TEST] and\n                        p['review_sha256'] == SAVED_SHA['round-04-review-partial/verdict.md'] and\n                        p['evidence_state_sha256'] == SAVED_SHA['state.json'] and\n                        p['native_compatible'] is False and\n                        p['execution_authorized'] is False, 'IPC_BIND_UNTRUSTED')\n                require(not tasks[i]['ipc_bindings'], 'IPC_BIND_DUPLICATE')\n                tasks[i]['ipc_bindings'].append(p)\n            elif kind == 'IPC_HANDOFF':\n                # Historical source/review handoff is never a paid-call approval.\n                from nw_ipc_execution_gate import (API as HANDOFF_API,\n                    BLOCKERS as HANDOFF_BLOCKERS, B1_B4 as HANDOFF_B1_B4)\n                from nw_ipc_execution_bridge import (GIT_HEAD as IPC_HEAD,\n                    FILE_HASHES, SOURCE as IPC_SOURCE, TEST as IPC_TEST, SAVED_SHA)\n                i = valid_id(p['id'])\n                require(i in tasks, 'IPC_HANDOFF_UNKNOWN_TASK')\n                t = tasks[i]\n                require(len(t['ipc_bindings']) == 1 and not t['ipc_handoffs'],\n                        'IPC_HANDOFF_MISSING_BIND_OR_REPLAY')\n                require(set(p) == {'id', 'apiVersion', 'stage', 'prior_ledger_head',\n                                   'git_head_sha1', 'source_sha256', 'test_sha256',\n                                   'review_sha256', 'evidence_state_sha256', 'archive_sha256',\n                                   'unresolved_stable_blockers', 'legacy_calls_consumed',\n                                   'legacy_calls_remaining_at_snapshot',\n                                   'ready_for_provider_dispatch', 'new_model_calls_authorized',\n                                   'generated_tests_executed', 'pending_gates', 'release'},\n                        'IPC_HANDOFF_SCHEMA')\n                require(p['apiVersion'] == HANDOFF_API and\n                        p['stage'] == 'HANDOFF_ONLY_NO_DISPATCH' and\n                        p['prior_ledger_head'] == entry['prev'] and\n                        p['git_head_sha1'] == IPC_HEAD and\n                        p['source_sha256'] == FILE_HASHES[IPC_SOURCE] and\n                        p['test_sha256'] == FILE_HASHES[IPC_TEST] and\n                        p['review_sha256'] == SAVED_SHA['round-04-review-partial/verdict.md'] and\n                        p['evidence_state_sha256'] == SAVED_SHA['state.json'] and\n                        valid_sha(p['archive_sha256']) and\n                        p['unresolved_stable_blockers'] == list(HANDOFF_B1_B4) and\n                        p['legacy_calls_consumed'] == {'implementer': 1, 'reviewer': 1} and\n                        p['legacy_calls_remaining_at_snapshot'] == {'implementer': 1, 'reviewer': 1} and\n                        p['ready_for_provider_dispatch'] is False and\n                        type(p['new_model_calls_authorized']) is int and\n                        p['new_model_calls_authorized'] == 0 and\n                        p['generated_tests_executed'] is False and\n                        p['pending_gates'] == list(HANDOFF_BLOCKERS) and\n                        p['release'] == 'BLOCKED',\n                        'IPC_HANDOFF_CANNOT_AUTHORIZE_EXECUTION')\n                t['ipc_handoffs'].append(p)\n            elif kind == 'PAUSE':\n                t = tasks[p['id']]\n                require(t['status'] not in END_TASK, 'PAUSE_AFTER_TERMINAL')\n                t['status'] = 'PAUSED_RESOURCE'\n                t['reason'] = p['reason']\n            elif kind == 'RESUME':\n                t = tasks[p['id']]\n                require(t['status'] == 'PAUSED_RESOURCE', 'BAD_RESUME_STATE')\n                t['status'] = 'PENDING'\n            else:\n                raise ValueError('BAD_KIND')\n        return {'tasks': tasks, 'grants': grants, 'calls': calls,\n                'event_count': len(rows), 'head_hash': rows[-1]['hash'] if rows else '0' * 64,\n                'policy': POLICY}\n\n    @staticmethod\n    def _apply_round(t, p):\n        require(isinstance(p['blockers'], list) and all(valid_id(x) for x in p['blockers']) and\n                len(set(p['blockers'])) == len(p['blockers']), 'BAD_BLOCKERS')\n        require(isinstance(p['passed_gates'], list) and all(valid_id(x) for x in p['passed_gates']) and\n                len(set(p['passed_gates'])) == len(p['passed_gates']), 'BAD_GATE_IDS')\n        require(p['round'] == len(t['rounds']) + 1 and type(p['round']) is int, 'ROUND_OUT_OF_ORDER')\n        valid_sha(p['candidate_sha256'])\n        valid_sha(p['review_sha256'])\n        require(p['verdict'] in ('PASS', 'FAIL'), 'BAD_VERDICT')\n        require(type(p['independent']) is bool and p['independent'], 'INDEPENDENT_REVIEW_MISSING')\n        require(valid_id(p['implementer']) != valid_id(p['reviewer']), 'SELF_REVIEW_FORBIDDEN')\n        require(p['global_decision'] in ('NOT_REQUIRED', 'REQUIRED'), 'BAD_GLOBAL_DECISION')\n        require(p['scope_verified'] is True, 'SCOPE_NOT_VERIFIED')\n        require(p['immutable_tests_unchanged'] is True, 'IMMUTABLE_TESTS_CHANGED')\n        require(not (set(p['blockers']) & set(p['passed_gates'])), 'CONTRADICTORY_GATES')\n        if p['verdict'] == 'PASS':\n            require(not p['blockers'], 'CONTRADICTORY_REVIEW_PASS')\n        if p['verdict'] == 'FAIL':\n            require(p['blockers'], 'FAIL_WITHOUT_BLOCKERS')\n        prior = t['rounds'][-1] if t['rounds'] else None\n        # Any source/review replay proves no fresh independent candidate/review.\n        if any(p['candidate_sha256'] == old['candidate_sha256'] or\n               p['review_sha256'] == old['review_sha256'] for old in t['rounds']):\n            status, reason = 'STOPPED_RECURSION', 'REPEATED_SOURCE_OR_REVIEW_SHA'\n        elif p['global_decision'] == 'REQUIRED':\n            status, reason = 'BLOCKED_GLOBAL_DECISION', 'GLOBAL_DECISION_REQUIRED'\n        else:\n            prev = set(prior['blockers']) if prior else set(p['blockers'])\n            cur = set(p['blockers'])\n            # Progress is a strict subset and must not introduce new failures;\n            # when no prior round, this is only an observed baseline.\n            improved = prior is not None and cur < prev and set(prior['passed_gates']) <= set(p['passed_gates'])\n            t['stagnation'] = 0 if improved else (t['stagnation'] + 1 if prior else 0)\n            if t['stagnation'] >= POLICY['stagnation_limit_per_product_task']:\n                status, reason = 'STOPPED_RECURSION', 'STABLE_TASK_STAGNATION_LIMIT'\n            elif p['verdict'] == 'PASS':\n                # This module has NO trusted Native NW attestation adapter.\n                # Self-reported booleans, even all True, cannot grant acceptance.\n                status = 'CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED'\n                reason = 'TRUSTED_NATIVE_ADAPTER_NOT_YET_ATTESTED'\n            else:\n                status, reason = ('PROGRESS_EVIDENCED', 'BLOCKERS_STRICTLY_DECREASED') if improved else ('RUNNING', 'NEEDS_FURTHER_PROGRESS')\n        t['rounds'].append(p)\n        n = len(t['rounds'])\n        if n % POLICY['checkpoint_interval'] == 0:\n            window = t['rounds'][-POLICY['checkpoint_interval']:]\n            # At checkpoint require at least one independently evidenced blocker reduction\n            # across this window; count decreases alone never mark DONE.\n            progressing = any(set(window[i]['blockers']) < set(window[i-1]['blockers'])\n                              for i in range(1, len(window)))\n            t['checkpoints'].append({'round': n, 'progress': progressing,\n                                     'source_sha256': p['candidate_sha256'],\n                                     'review_sha256': p['review_sha256']})\n            if not progressing and status not in END_TASK:\n                status, reason = 'STOPPED_RECURSION', 'CHECKPOINT_NO_VERIFIED_PROGRESS'\n        t['status'] = status\n        t['reason'] = reason\n        return {'status': status, 'reason': reason, 'round': n}\n\n    def register(self, task):\n        require(set(task) == {'id', 'base_sha256', 'allow_paths', 'required_gates', 'immutable_tests'}, 'TASK_SCHEMA')\n        valid_id(task['id'])\n        valid_sha(task['base_sha256'])\n        require(isinstance(task['allow_paths'], list) and bool(task['allow_paths']) and\n                all(isinstance(x, str) and x.startswith('noemaforge/') and '..' not in x.split('/')\n                    and not x.startswith('noemaforge/tests/') for x in task['allow_paths']), 'BAD_SCOPE')\n        require(isinstance(task['required_gates'], list) and task['required_gates'] and\n                all(valid_id(x) for x in task['required_gates']), 'BAD_REQUIRED_GATES')\n        require(task['immutable_tests'] is True, 'TEST_TREE_NOT_IMMUTABLE')\n        with self.ledger.lease():\n            require(task['id'] not in self.state()['tasks'], 'DUPLICATE_TASK')\n            self.ledger.append('REGISTER', task)\n        return self.state()\n\n    def attest_round(self, evidence):\n        # External attestation ingestion is deliberately unexposed through the CLI\n        # until Native Night Watch producer cryptographic identity is integrated.\n        required = {'id', 'round', 'candidate_sha256', 'review_sha256', 'blockers',\n                    'passed_gates', 'verdict', 'implementer', 'reviewer', 'independent',\n                    'global_decision', 'scope_verified', 'immutable_tests_unchanged',\n                    'sandbox_attested', 'windows_native_tests_attested', 'regression_attested'}\n        require(set(evidence) == required, 'ROUND_EVIDENCE_SCHEMA')\n        with self.ledger.lease():\n            st = self.state()\n            require(evidence['id'] in st['tasks'], 'UNKNOWN_TASK')\n            import copy\n            t = copy.deepcopy(st['tasks'][evidence['id']])\n            self._apply_round(t, evidence)  # validate before durable append\n            self.ledger.append('ROUND', evidence)\n        return self.state()['tasks'][evidence['id']]['last_decision']\n\n    def grant(self, grant, *, owner_confirm=False):\n        require(owner_confirm, 'OWNER_GRANT_REQUIRED')\n        require(set(grant) == {'id', 'work_item_id', 'max_implementer_calls',\n                               'max_reviewer_calls', 'max_estimated_usd'}, 'GRANT_SCHEMA')\n        valid_id(grant['id']); valid_id(grant['work_item_id'])\n        for k in ('max_implementer_calls', 'max_reviewer_calls'):\n            require(type(grant[k]) is int and 0 <= grant[k] <= 100000, 'BAD_CALL_LIMIT')\n        as_money(grant['max_estimated_usd'])\n        with self.ledger.lease():\n            st = self.state()\n            require(grant['work_item_id'] in st['tasks'], 'GRANT_UNKNOWN_TASK')\n            require(grant['id'] not in st['grants'], 'DUPLICATE_GRANT')\n            self.ledger.append('GRANT', grant)\n\n    def reserve(self, *, grant_id, call_id, role, estimated_max_usd):\n        valid_id(call_id)\n        cap = as_money(estimated_max_usd)\n        with self.ledger.lease():\n            s = self.state()\n            require(grant_id in s['grants'], 'UNKNOWN_GRANT')\n            grant = s['grants'][grant_id]\n            require(role in ('implementer', 'reviewer'), 'BAD_ROLE')\n            require(call_id not in s['calls'], 'REPLAY_CALL_ID')\n            require(not any(c['outcome'] == 'UNKNOWN_RESERVED' for c in s['calls'].values()),\n                    'AMBIGUOUS_PREVIOUS_PROVIDER_CALL')\n            field = 'max_implementer_calls' if role == 'implementer' else 'max_reviewer_calls'\n            require(grant['calls_used'][role] < grant[field], 'CALL_BUDGET_EXHAUSTED')\n            require(as_money(grant['estimated_usd_used']) + cap <= as_money(grant['max_estimated_usd']),\n                    'USD_BUDGET_EXHAUSTED')\n            # Reservation has no provider dispatch: future attested adapter must\n            # invoke dispatch only after fsync and independent trust checks.\n            self.ledger.append('RESERVE', {'id': call_id, 'grant_id': grant_id,\n                                           'role': role, 'estimated_max_usd': estimated_max_usd})\n        return 'RESERVED_NOT_DISPATCHED'\n\n    def settle(self, *, call_id, outcome, estimated_usd):\n        require(outcome in ('COMPLETE', 'ERROR', 'UNKNOWN'), 'BAD_CALL_OUTCOME')\n        amount = as_money(estimated_usd)\n        with self.ledger.lease():\n            s = self.state()\n            require(call_id in s['calls'] and s['calls'][call_id]['outcome'] == 'UNKNOWN_RESERVED',\n                    'CALL_NOT_SETTLEABLE')\n            require(amount <= as_money(s['calls'][call_id]['estimated_max_usd']), 'CALL_ESTIMATE_OVERSHOOT')\n            self.ledger.append('SETTLE', {'id': call_id, 'outcome': outcome,\n                                          'estimated_usd': estimated_usd})\n\n    def native_bind(self, *, archive, task_file, installed_root=None, saved_report=None):\n        \"\"\"Record validated sealed native eligibility as a NON-AUTHORIZING observation.\n\n        Does not run the archived runner, touch product workspace, or grant models.\n        Any saved native report is deliberately only a local observation, not PASS.\n        \"\"\"\n        from nw_native_v385_bridge import (plain_file, qualify, inspect_native_report)\n        raw = plain_file(Path(task_file), 100_000)\n        task = json.loads(raw.decode('utf-8-sig'))\n        qualification = qualify(Path(archive), task,\n                                Path(installed_root) if installed_root is not None else None)\n        report = (inspect_native_report(Path(saved_report))\n                  if saved_report is not None else None)\n        binding = {\n            'id': task['id'], 'task_sha256': hashlib.sha256(raw).hexdigest(),\n            'archive_sha256': qualification['outer_sha256'],\n            'git_base_sha1': task['git_base_sha1'],\n            'native_git_base_sha1': qualification['native_sealed_git_base_sha1'],\n            'status': qualification['status'],\n            'installed_verified': qualification['installed'] is not None,\n            'report_sha256': report['report_sha256'] if report is not None else None,\n        }\n        with self.ledger.lease():\n            st = self.state()\n            require(binding['id'] in st['tasks'], 'NATIVE_BIND_UNKNOWN_TASK')\n            registered = st['tasks'][binding['id']]\n            require(set(task['allowed_paths']) == set(registered['allow_paths']) and\n                    set(task['required_gates']) == set(registered['required_gates']) and\n                    registered['immutable_tests'] is True, 'NATIVE_BIND_SCOPE_MISMATCH')\n            require(not any(old['task_sha256'] == binding['task_sha256'] and\n                            old['archive_sha256'] == binding['archive_sha256'] and\n                            old['report_sha256'] == binding['report_sha256']\n                            for old in registered['native_bindings']), 'NATIVE_BIND_DUPLICATE')\n            self.ledger.append('NATIVE_BIND', binding)\n            # Ledger append must be replay-valid before reporting success.\n            self.state()\n        return {'status': qualification['status'], 'binding_recorded': True,\n                'installed_verified': binding['installed_verified'],\n                'model_calls': 0, 'native_runner_executed': False, 'release': 'BLOCKED'}\n\n    def ipc_bind(self, *, id, workspace, evidence_zip):\n        \"\"\"Read-only IPC host/evidence probe; append an immutable NON-AUTHORIZING fact.\"\"\"\n        from nw_ipc_execution_bridge import probe, API as IPC_API, SOURCE, FILE_HASHES\n        valid_id(id)\n        qualified = probe(workspace, evidence_zip)\n        p = {\n            'id': id, 'apiVersion': IPC_API,\n            'status': qualified['status'],\n            'git_head_sha1': qualified['workspace']['git_head_sha1'],\n            'source_sha256': qualified['workspace']['observed_source_sha256'],\n            'test_sha256': qualified['workspace']['observed_test_sha256'],\n            'review_sha256': qualified['evidence']['saved_verdict_sha256'],\n            'evidence_state_sha256': qualified['evidence']['saved_state_sha256'],\n            'native_compatible': False, 'execution_authorized': False,\n        }\n        with self.ledger.lease():\n            state = self.state()\n            require(id in state['tasks'], 'IPC_BIND_UNKNOWN_TASK')\n            t = state['tasks'][id]\n            require(t['base_sha256'] == FILE_HASHES[SOURCE] and\n                    t['allow_paths'] == [SOURCE] and\n                    set(t['required_gates']) == {'B1', 'B2', 'B3', 'B4'} and\n                    t['immutable_tests'] is True, 'IPC_BIND_TASK_CONTRACT_MISMATCH')\n            require(not t['ipc_bindings'], 'IPC_BIND_DUPLICATE')\n            self.ledger.append('IPC_BIND', p)\n            self.state()  # ensure authoritative full replay before reporting success\n        return {'status': 'IPC_BIND_RECORDED_NO_DISPATCH',\n                'source_sha256': p['source_sha256'],\n                'review_sha256': p['review_sha256'],\n                'native_runner_executed': False, 'provider_calls': 0,\n                'release': 'BLOCKED'}\n\n    def ipc_handoff(self, *, id, workspace, evidence_zip):\n        \"\"\"Record an exact saved-FAIL execution handoff, never dispatch providers.\"\"\"\n        from nw_ipc_execution_gate import prepare\n        return prepare(self, task_id=id, workspace=workspace,\n                       evidence_zip=evidence_zip)\n\n    def _tick_locked(self):\n        state = self.state()\n        status = 'PAUSED_RESOURCE'\n        reason = 'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL'\n        if any(c['outcome'] in ('UNKNOWN_RESERVED', 'UNKNOWN') for c in state['calls'].values()):\n            status, reason = 'STOPPED_INTEGRITY', 'UNRECONCILED_PROVIDER_CALL'\n        elif state['tasks'] and all(t['status'] in END_TASK for t in state['tasks'].values()):\n            status, reason = 'WAITING_OWNER_OR_NEXT_TASK', 'NO_ELIGIBLE_TASKS'\n        heartbeat = {'apiVersion': API, 'time': utc(), 'pid': os.getpid(),\n                     'hostname': socket.gethostname(), 'status': status, 'reason': reason,\n                     'ledger_seq': state['event_count'], 'ledger_head': state['head_hash'],\n                     'provider_calls_executed_by_supervisor': 0, 'release': 'BLOCKED'}\n        atomic_json(self.ledger.heartbeat, heartbeat)\n        return heartbeat\n\n    def tick(self):\n        with self.ledger.lease():\n            return self._tick_locked()\n\n    def serve(self, *, poll_seconds=30, max_ticks=None, trusted_round_hook=None):\n        \"\"\"One manually started foreground loop with optional *internal* worker.\n\n        The CLI cannot specify or dynamically import a worker. Enabling one\n        requires a separately reviewed, hash-pinned trusted adapter and owner\n        cost/sandbox grant. No autostart, service, scheduler or watchdog.\n        \"\"\"\n        require(type(poll_seconds) is int and 1 <= poll_seconds <= 3600, 'BAD_POLL_INTERVAL')\n        require(max_ticks is None or type(max_ticks) is int and max_ticks > 0, 'BAD_MAX_TICKS')\n        if trusted_round_hook is not None:\n            require(POLICY['provider_execution_enabled'] is True and\n                    POLICY['trusted_native_adapter_attested'] is True,\n                    'TRUSTED_IPC_ROUND_HOOK_NOT_ENABLED')\n        # Exclusive OS lock is held for the ENTIRE foreground session, including calls.\n        with self.ledger.lease():\n            count = 0\n            while True:\n                # Never invoke a worker on a task that has already reached a\n                # terminal goal/recursion/global-decision state, including on\n                # manual restart from the saved append-only ledger.\n                pre = self.state()\n                if pre['tasks'] and all(t['status'] in END_TASK for t in pre['tasks'].values()):\n                    print(json.dumps(self._tick_locked(), sort_keys=True), flush=True)\n                    break\n                if trusted_round_hook is not None:\n                    # No remote dispatch can be triggered from CLI flags. A\n                    # production hook must attest host+spend on EVERY call.\n                    trusted_round_hook(self)\n                heartbeat = self._tick_locked()\n                print(json.dumps(heartbeat, sort_keys=True), flush=True)\n                count += 1\n                if heartbeat['status'] == 'WAITING_OWNER_OR_NEXT_TASK':\n                    break\n                if max_ticks is not None and count >= max_ticks:\n                    break\n                time.sleep(poll_seconds)\n\n\ndef main(argv=None):\n    p = argparse.ArgumentParser(description='Night Watch persistent supervisor, NO PROVIDER ADAPTER')\n    sub = p.add_subparsers(dest='command', required=True)\n    for name in ('init', 'status', 'verify', 'tick', 'serve', 'native-bind', 'ipc-bind', 'ipc-handoff'):\n        cmd = sub.add_parser(name)\n        cmd.add_argument('--root', type=Path, required=True)\n        if name == 'init':\n            cmd.add_argument('--task-file', type=Path, required=True)\n        if name == 'native-bind':\n            cmd.add_argument('--task-file', required=True, type=Path)\n            cmd.add_argument('--archive', required=True, type=Path)\n            cmd.add_argument('--installed-root', type=Path)\n            cmd.add_argument('--saved-report', type=Path)\n        if name == 'ipc-bind':\n            cmd.add_argument('--workspace', type=Path, required=True)\n            cmd.add_argument('--evidence-zip', type=Path, required=True)\n            cmd.add_argument('--task-id', required=True)\n        if name == 'ipc-handoff':\n            cmd.add_argument('--workspace', type=Path, required=True)\n            cmd.add_argument('--evidence-zip', type=Path, required=True)\n            cmd.add_argument('--task-id', required=True)\n        if name == 'serve':\n            cmd.add_argument('--poll-seconds', type=int, default=30)\n            cmd.add_argument('--max-ticks', type=int)\n    args = p.parse_args(argv)\n    try:\n        supervisor = Supervisor(args.root)\n        if args.command == 'init':\n            require(args.task_file.is_file() and not args.task_file.is_symlink(), 'TASK_FILE_MISSING')\n            task = json.loads(args.task_file.read_text(encoding='utf-8'))\n            state = supervisor.register(task)\n            result = {'status': 'REGISTERED_NO_MODEL_CALLS', 'tasks': list(state['tasks'])}\n        elif args.command == 'native-bind':\n            result = supervisor.native_bind(archive=args.archive,\n                                            task_file=args.task_file,\n                                            installed_root=args.installed_root,\n                                            saved_report=args.saved_report)\n        elif args.command == 'ipc-bind':\n            result = supervisor.ipc_bind(id=args.task_id, workspace=args.workspace,\n                                         evidence_zip=args.evidence_zip)\n        elif args.command == 'ipc-handoff':\n            result = supervisor.ipc_handoff(id=args.task_id,\n                                            workspace=args.workspace,\n                                            evidence_zip=args.evidence_zip)\n        elif args.command in ('status', 'verify'):\n            state = supervisor.state()\n            result = {'status': 'CHAIN_VERIFIED_NO_MODEL_CALLS', 'seq': state['event_count'],\n                      'head': state['head_hash'], 'tasks': {k: v['status'] for k, v in state['tasks'].items()},\n                      'policy': state['policy']}\n        elif args.command == 'tick':\n            result = supervisor.tick()\n        else:\n            supervisor.serve(poll_seconds=args.poll_seconds, max_ticks=args.max_ticks)\n            return 0\n        print(json.dumps(result, sort_keys=True))\n        return 0\n    except (ValueError, RuntimeError, OSError, KeyError, TypeError, json.JSONDecodeError) as err:\n        print('FAIL_CLOSED=' + str(err), file=sys.stderr)\n        return 2\n\n\nif __name__ == '__main__':\n    raise SystemExit(main())\n","nw_ipc_execution_bridge.py":"#!/usr/bin/env python3\n\"\"\"Night Watch IPC external-lab binding/probe. NO PROVIDER DISPATCH.\n\nReads a pinned workspace and saved Codex FAIL evidence. Does not execute\nagent-authored Python, invoke models, run tests, modify Git, or release code.\nThis bridge is NOT the frozen Native Self-Heal runner and cannot grant approval.\n\"\"\"\nfrom __future__ import annotations\n\nimport argparse\nimport hashlib\nimport io\nimport os\nimport json\nfrom pathlib import Path\nimport re\nimport subprocess\nimport sys\nimport zipfile\n\nAPI = 'noemaforge.nw-ipc-external-lab-probe/v1'\nGIT_HEAD = '899b5dfc55f1911aa4a8094db9cff6f5e60fce54'\nNATIVE_GIT_BASE = 'a3c172f5d60113876f0c103010de411fc30b8c38'\nCONTROLLER_REPO_HEAD = '8331186ec118b44503cee1d030efb288e920cf44'  # DIFFERENT repo\nSOURCE = 'noemaforge/src/windows_toolproxy_ipc.py'\nTEST = 'noemaforge/tests/test_windows_native_toolproxy_ipc.py'\nFILE_HASHES = {\n    SOURCE: 'a326f28fde113d64592c8456a92861650341349f79456a033229d54d833ead7a',\n    TEST: '5d1eafe4747091da072692ff652b14c25015d94df613711fade2abd59ef7dfa3',\n}\nSESSION = 'turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35'\nSAVED_SHA = {\n    'state.json': 'e552f648ca7ce572975ca75fb2eaef2dc41e26872d065c58df6b867bd8235bb4',\n    'start-from-partial-turn-limit-inventory.json': '44de32a15ce6dd9635148ac295b3231f7f2b88c7d02ceca6311bfb42ecfde58d',\n    'round-04-review-partial/verdict.md': 'da77c989f4fef5c1a457c664f1a4c7758293b01e96f277488fb812d303f42924',\n    'round-04-review-partial/codex.log': '6f3c6609bf9778127c3e0c4866d3b34c024c6460d7fd8c0588f13e5ba9419be8',\n}\nSHA256 = re.compile(r'^[a-f0-9]{64}
EVIDENCE_SHA = '2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb'
SEQ2_HEAD = 'e6590f3ef07475a80a705b250529d8aede180eb82854496566b6045d9d85f1d1'
TASK = 'nw-ipc-afpipe'
BLOBS = {
    'nw_continuous_supervisor.py': '85771f793898fc9db183aa89b0841e7982ef6588',
    'nw_ipc_execution_bridge.py': '9a9a8e63011d3346e584f93ca3d95bb311261d9d',
    'nw_ipc_execution_gate.py': '6cfac3db9082a48804c01939ef149d42b8190325',
}
LIMIT = 20_000_000
HEX = re.compile(r'[a-f0-9]{64}\Z')

class Blocked(ValueError):
    pass

def need(ok, code):
    if not ok:
        raise Blocked(code)

def plain(path, is_dir=False):
    path = Path(path).absolute()
    # Windows reparse points include junctions and symlinks; reject every
    # existing ancestor rather than following an aliased worktree/ledger.
    for p in (path, *path.parents):
        st = p.lstat()
        need(not stat.S_ISLNK(st.st_mode) and not
             (getattr(st, 'st_file_attributes', 0) & 0x400), 'REPARSE_PATH_BLOCKED')
    need(path.is_dir() if is_dir else path.is_file(), 'PATH_TYPE_MISMATCH')
    return path

def read(path, cap=LIMIT):
    p = plain(path)
    need(p.stat().st_size <= cap, 'INPUT_TOO_LARGE')
    with p.open('rb') as f:
        data = f.read(cap + 1)
    need(len(data) <= cap, 'INPUT_TOO_LARGE')
    return data

def git_blob(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()

def extract_pinned(data, target):
    # Archive identity is checked before invoking this function. Do not extract
    # arbitrary archive paths or copy any snapshots other than exact V21 blobs.
    import io
    matches = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        need(len(z.infolist()) <= 200, 'V21_ARCHIVE_MEMBER_COUNT')
        for entry in z.infolist():
            name = PurePosixPath(entry.filename).name
            if entry.is_dir() or name not in BLOBS:
                continue
            need(entry.file_size <= 200_000, 'V21_MODULE_TOO_LARGE')
            raw = z.read(entry)
            if git_blob(raw) == BLOBS[name]:
                matches[name] = raw
    need(set(matches) == set(BLOBS), 'V21_PINNED_MODULES_MISSING')
    for name, raw in matches.items():
        (target / name).write_bytes(raw)
    return matches

def verify_status(status, allowed=(2, 3)):
    need(status.get('status') == 'CHAIN_VERIFIED_NO_MODEL_CALLS', 'LEDGER_VERIFY_FAILED')
    seq = status.get('seq')
    need(type(seq) is int and seq in allowed, 'UNEXPECTED_LEDGER_SEQUENCE_NO_REPLAY')
    need(isinstance(status.get('head'), str) and HEX.fullmatch(status['head']), 'BAD_LEDGER_HEAD')
    need(status.get('tasks') == {TASK: 'PENDING'} or
         status.get('tasks') == {TASK: 'PAUSED_RESOURCE'}, 'TASK_STATE_DRIFT')
    pol = status.get('policy', {})
    need(pol.get('provider_execution_enabled') is False and
         pol.get('trusted_native_adapter_attested') is False and
         type(pol.get('native_nf_model_calls_authorized')) is int and
         pol['native_nf_model_calls_authorized'] == 0 and pol.get('release') == 'BLOCKED',
         'MODEL_OR_RELEASE_POLICY_DRIFT')
    if seq == 2:
        need(status['head'] == SEQ2_HEAD, 'STAGE4_LEDGER_HEAD_DRIFT')
    return seq

def verify_handoff(raw, status):
    need(verify_status(status, (3,)) == 3, 'HANDOFF_SEQUENCE')
    rows = [json.loads(x) for x in raw.splitlines()]
    need(len(rows) == 3 and rows[1]['hash'] == SEQ2_HEAD, 'STAGE4_PREFIX_DRIFT')
    last = rows[-1]; p = last['payload']
    need(last['kind'] == 'IPC_HANDOFF' and last['prev'] == SEQ2_HEAD and
         last['hash'] == status['head'] and p['id'] == TASK and
         p['stage'] == 'HANDOFF_ONLY_NO_DISPATCH' and
         p['archive_sha256'] == EVIDENCE_SHA and
         p['ready_for_provider_dispatch'] is False and
         type(p['new_model_calls_authorized']) is int and p['new_model_calls_authorized'] == 0 and
         p['generated_tests_executed'] is False and p['release'] == 'BLOCKED',
         'HANDOFF_CONTENT_DRIFT')

def verify_heartbeat(row, status):
    need(row.get('status') == 'PAUSED_RESOURCE' and
         row.get('reason') == 'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL' and
         row.get('ledger_seq') == status['seq'] and row.get('ledger_head') == status['head'] and
         type(row.get('provider_calls_executed_by_supervisor')) is int and
         row['provider_calls_executed_by_supervisor'] == 0 and row.get('release') == 'BLOCKED',
         'FOREGROUND_HEARTBEAT_DRIFT')

# Isolated interpreter: only freshly extracted, pinned V21 sources are imported.
RUN = ('import runpy,sys; p=sys.argv[1]; sys.path.insert(0,p); '
       'sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name="__main__")')

def call(target, module, args, timeout=300):
    need(module in BLOBS, 'MODULE_NOT_PINNED')
    env = os.environ.copy()
    env['GIT_OPTIONAL_LOCKS'] = '0'
    # Disable optional fsmonitor commands and external Git maintenance side effects.
    for k in list(env):
        if k.startswith('GIT_CONFIG_') or k in ('GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE'):
            env.pop(k, None)
    env.update(GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.fsmonitor', GIT_CONFIG_VALUE_0='false',
               GIT_CONFIG_KEY_1='gc.auto', GIT_CONFIG_VALUE_1='0')
    try:
        cp = subprocess.run([sys.executable, '-I', '-B', '-c', RUN, str(target),
                            str(target/module), *map(str,args)], cwd=target, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            check=False)
    except subprocess.TimeoutExpired as e:
        raise Blocked('V21_TIMEOUT_INSPECT_EXISTING_LEDGER_NO_BLIND_RETRY') from e
    if cp.returncode:
        # Never disclose raw paths/transcripts in stdout/stderr.
        match = re.fullmatch(rb'FAIL_CLOSED=([A-Z][A-Z0-9_]{2,100})\s*', cp.stderr)
        raise Blocked('V21_' + match.group(1).decode() if match else 'V21_COMMAND_FAILED_CHECK_LEDGER')
    need(len(cp.stdout) <= 200_000, 'V21_OUTPUT_TOO_LARGE')
    try:
        rows = [json.loads(x) for x in cp.stdout.splitlines() if x.strip()]
    except (ValueError, UnicodeError) as e:
        raise Blocked('V21_OUTPUT_INVALID') from e
    need(bool(rows) and all(isinstance(x, dict) for x in rows), 'V21_OUTPUT_INVALID')
    return rows

def qualify(target, root, workspace, evidence, record, invoke=call):
    ledger = root / 'events.jsonl'
    read(ledger, 500_000)  # Existing ledger only; never initialize an empty root.
    supervisor = 'nw_continuous_supervisor.py'
    def run(command, *args):
        return invoke(target, supervisor, [command, '--root', root, *args])
    initial = run('verify')[0]; seq = verify_status(initial)
    if seq == 3:
        verify_handoff(read(ledger, 500_000), initial)
    if not record or seq == 3:
        p = invoke(target, 'nw_ipc_execution_bridge.py', ['--workspace',workspace,'--evidence-zip',evidence])[0]
        need(p.get('status') == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH' and
             p.get('provider_execution_authorized') is False and
             p.get('workspace',{}).get('verified_worktree_inventory_files') == 2376 and
             p.get('release') == 'BLOCKED', 'IPC_PROBE_FAILED')
        if not record:
            return {'status': 'EXISTING_HANDOFF_VERIFIED_NO_DISPATCH' if seq == 3 else 'READY_FOR_HANDOFF_NO_DISPATCH',
                    'seq': seq, 'ledger_head': initial['head'], 'foreground_ticks': 0, 'handoff_appended': False}
    if seq == 2:
        h = run('ipc-handoff','--task-id',TASK,'--workspace',workspace,'--evidence-zip',evidence)[0]
        need(h.get('status') == 'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH' and
             h.get('real_provider_dispatch') is False and h.get('ledger_seq') == 3 and
             h.get('release') == 'BLOCKED', 'HANDOFF_RESULT_INVALID_INSPECT_LEDGER')
    current = run('verify')[0]
    verify_handoff(read(ledger, 500_000), current)
    before = read(ledger, 500_000)
    ticks = run('serve','--max-ticks','2','--poll-seconds','1')
    need(len(ticks) == 2, 'EXPECTED_TWO_FOREGROUND_TICKS')
    for tick in ticks:
        verify_heartbeat(tick, current)
    after = run('verify')[0]
    need(after == current and read(ledger, 500_000) == before, 'LEDGER_CHANGED_DURING_FOREGROUND_PROBE')
    return {'status':'WINDOWS_V21_HANDOFF_AND_FOREGROUND_VERIFIED_NO_DISPATCH',
            'seq':3,'ledger_head':current['head'],'foreground_ticks':2,'handoff_appended':seq == 2}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    home=Path.home(); downloads=home/'Downloads'
    p.add_argument('--v21-zip',type=Path,default=downloads/'NW-Continuous-Supervisor-V15-V21.zip')
    p.add_argument('--evidence-zip',type=Path,default=downloads/'turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip')
    p.add_argument('--workspace',type=Path,default=home/'.noemaforge'/'nw-agent-20261204T183722')
    p.add_argument('--root',type=Path,default=Path(os.environ.get('LOCALAPPDATA', str(home/'AppData'/'Local')))/'NoemaForge'/'nw-continuous-stage4')
    p.add_argument('--record-handoff',action='store_true')
    a=p.parse_args(argv)
    try:
        need(os.name == 'nt', 'NATIVE_WINDOWS_REQUIRED')
        need(sys.version_info >= (3,10), 'PYTHON_310_REQUIRED')
        root=plain(a.root,True); workspace=plain(a.workspace,True)
        need(root != workspace and workspace not in root.parents and root not in workspace.parents,'ROOT_WORKSPACE_OVERLAP')
        for name in ('events.jsonl','supervisor.lock','heartbeat.json'):
            path=root/name
            if path.exists() or path.is_symlink():
                plain(path)
        evidence=plain(a.evidence_zip)
        need(hashlib.sha256(read(evidence,500_000)).hexdigest()==EVIDENCE_SHA,'SAVED_EVIDENCE_ZIP_SHA_MISMATCH')
        data=read(a.v21_zip)
        need(hashlib.sha256(data).hexdigest()==V21_ZIP_SHA,'V21_ZIP_SHA_MISMATCH')
        with tempfile.TemporaryDirectory(prefix='nw-v21-qualification-') as d:
            target=Path(d); extract_pinned(data,target)
            result=qualify(target,root,workspace,evidence,a.record_handoff)
        result.update(apiVersion=API, v21_head=V21_HEAD, verified_source_blobs=len(BLOBS),
                      provider_calls=0, native_nf_model_calls_authorized=0, sandbox_attested=False,
                      toolproxy_epoch_lease_attested=False, release='BLOCKED')
        print(json.dumps(result,sort_keys=True)); return 0
    except (Blocked,OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as e:
        code=str(e) if isinstance(e,Blocked) else ('REQUIRED_LOCAL_FILE_MISSING' if isinstance(e,FileNotFoundError) else 'HOST_QUALIFICATION_FAILED_INSPECT_LEDGER')
        print('FAIL_CLOSED='+code, file=sys.stderr); return 2

if __name__ == '__main__':
    raise SystemExit(main())
)\nSHA1 = re.compile(r'^[a-f0-9]{40}
EVIDENCE_SHA = '2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb'
SEQ2_HEAD = 'e6590f3ef07475a80a705b250529d8aede180eb82854496566b6045d9d85f1d1'
TASK = 'nw-ipc-afpipe'
BLOBS = {
    'nw_continuous_supervisor.py': '85771f793898fc9db183aa89b0841e7982ef6588',
    'nw_ipc_execution_bridge.py': '9a9a8e63011d3346e584f93ca3d95bb311261d9d',
    'nw_ipc_execution_gate.py': '6cfac3db9082a48804c01939ef149d42b8190325',
}
LIMIT = 20_000_000
HEX = re.compile(r'[a-f0-9]{64}\Z')

class Blocked(ValueError):
    pass

def need(ok, code):
    if not ok:
        raise Blocked(code)

def plain(path, is_dir=False):
    path = Path(path).absolute()
    # Windows reparse points include junctions and symlinks; reject every
    # existing ancestor rather than following an aliased worktree/ledger.
    for p in (path, *path.parents):
        st = p.lstat()
        need(not stat.S_ISLNK(st.st_mode) and not
             (getattr(st, 'st_file_attributes', 0) & 0x400), 'REPARSE_PATH_BLOCKED')
    need(path.is_dir() if is_dir else path.is_file(), 'PATH_TYPE_MISMATCH')
    return path

def read(path, cap=LIMIT):
    p = plain(path)
    need(p.stat().st_size <= cap, 'INPUT_TOO_LARGE')
    with p.open('rb') as f:
        data = f.read(cap + 1)
    need(len(data) <= cap, 'INPUT_TOO_LARGE')
    return data

def git_blob(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()

def extract_pinned(data, target):
    # Archive identity is checked before invoking this function. Do not extract
    # arbitrary archive paths or copy any snapshots other than exact V21 blobs.
    import io
    matches = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        need(len(z.infolist()) <= 200, 'V21_ARCHIVE_MEMBER_COUNT')
        for entry in z.infolist():
            name = PurePosixPath(entry.filename).name
            if entry.is_dir() or name not in BLOBS:
                continue
            need(entry.file_size <= 200_000, 'V21_MODULE_TOO_LARGE')
            raw = z.read(entry)
            if git_blob(raw) == BLOBS[name]:
                matches[name] = raw
    need(set(matches) == set(BLOBS), 'V21_PINNED_MODULES_MISSING')
    for name, raw in matches.items():
        (target / name).write_bytes(raw)
    return matches

def verify_status(status, allowed=(2, 3)):
    need(status.get('status') == 'CHAIN_VERIFIED_NO_MODEL_CALLS', 'LEDGER_VERIFY_FAILED')
    seq = status.get('seq')
    need(type(seq) is int and seq in allowed, 'UNEXPECTED_LEDGER_SEQUENCE_NO_REPLAY')
    need(isinstance(status.get('head'), str) and HEX.fullmatch(status['head']), 'BAD_LEDGER_HEAD')
    need(status.get('tasks') == {TASK: 'PENDING'} or
         status.get('tasks') == {TASK: 'PAUSED_RESOURCE'}, 'TASK_STATE_DRIFT')
    pol = status.get('policy', {})
    need(pol.get('provider_execution_enabled') is False and
         pol.get('trusted_native_adapter_attested') is False and
         type(pol.get('native_nf_model_calls_authorized')) is int and
         pol['native_nf_model_calls_authorized'] == 0 and pol.get('release') == 'BLOCKED',
         'MODEL_OR_RELEASE_POLICY_DRIFT')
    if seq == 2:
        need(status['head'] == SEQ2_HEAD, 'STAGE4_LEDGER_HEAD_DRIFT')
    return seq

def verify_handoff(raw, status):
    need(verify_status(status, (3,)) == 3, 'HANDOFF_SEQUENCE')
    rows = [json.loads(x) for x in raw.splitlines()]
    need(len(rows) == 3 and rows[1]['hash'] == SEQ2_HEAD, 'STAGE4_PREFIX_DRIFT')
    last = rows[-1]; p = last['payload']
    need(last['kind'] == 'IPC_HANDOFF' and last['prev'] == SEQ2_HEAD and
         last['hash'] == status['head'] and p['id'] == TASK and
         p['stage'] == 'HANDOFF_ONLY_NO_DISPATCH' and
         p['archive_sha256'] == EVIDENCE_SHA and
         p['ready_for_provider_dispatch'] is False and
         type(p['new_model_calls_authorized']) is int and p['new_model_calls_authorized'] == 0 and
         p['generated_tests_executed'] is False and p['release'] == 'BLOCKED',
         'HANDOFF_CONTENT_DRIFT')

def verify_heartbeat(row, status):
    need(row.get('status') == 'PAUSED_RESOURCE' and
         row.get('reason') == 'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL' and
         row.get('ledger_seq') == status['seq'] and row.get('ledger_head') == status['head'] and
         type(row.get('provider_calls_executed_by_supervisor')) is int and
         row['provider_calls_executed_by_supervisor'] == 0 and row.get('release') == 'BLOCKED',
         'FOREGROUND_HEARTBEAT_DRIFT')

# Isolated interpreter: only freshly extracted, pinned V21 sources are imported.
RUN = ('import runpy,sys; p=sys.argv[1]; sys.path.insert(0,p); '
       'sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name="__main__")')

def call(target, module, args, timeout=300):
    need(module in BLOBS, 'MODULE_NOT_PINNED')
    env = os.environ.copy()
    env['GIT_OPTIONAL_LOCKS'] = '0'
    # Disable optional fsmonitor commands and external Git maintenance side effects.
    for k in list(env):
        if k.startswith('GIT_CONFIG_') or k in ('GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE'):
            env.pop(k, None)
    env.update(GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.fsmonitor', GIT_CONFIG_VALUE_0='false',
               GIT_CONFIG_KEY_1='gc.auto', GIT_CONFIG_VALUE_1='0')
    try:
        cp = subprocess.run([sys.executable, '-I', '-B', '-c', RUN, str(target),
                            str(target/module), *map(str,args)], cwd=target, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            check=False)
    except subprocess.TimeoutExpired as e:
        raise Blocked('V21_TIMEOUT_INSPECT_EXISTING_LEDGER_NO_BLIND_RETRY') from e
    if cp.returncode:
        # Never disclose raw paths/transcripts in stdout/stderr.
        match = re.fullmatch(rb'FAIL_CLOSED=([A-Z][A-Z0-9_]{2,100})\s*', cp.stderr)
        raise Blocked('V21_' + match.group(1).decode() if match else 'V21_COMMAND_FAILED_CHECK_LEDGER')
    need(len(cp.stdout) <= 200_000, 'V21_OUTPUT_TOO_LARGE')
    try:
        rows = [json.loads(x) for x in cp.stdout.splitlines() if x.strip()]
    except (ValueError, UnicodeError) as e:
        raise Blocked('V21_OUTPUT_INVALID') from e
    need(bool(rows) and all(isinstance(x, dict) for x in rows), 'V21_OUTPUT_INVALID')
    return rows

def qualify(target, root, workspace, evidence, record, invoke=call):
    ledger = root / 'events.jsonl'
    read(ledger, 500_000)  # Existing ledger only; never initialize an empty root.
    supervisor = 'nw_continuous_supervisor.py'
    def run(command, *args):
        return invoke(target, supervisor, [command, '--root', root, *args])
    initial = run('verify')[0]; seq = verify_status(initial)
    if seq == 3:
        verify_handoff(read(ledger, 500_000), initial)
    if not record or seq == 3:
        p = invoke(target, 'nw_ipc_execution_bridge.py', ['--workspace',workspace,'--evidence-zip',evidence])[0]
        need(p.get('status') == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH' and
             p.get('provider_execution_authorized') is False and
             p.get('workspace',{}).get('verified_worktree_inventory_files') == 2376 and
             p.get('release') == 'BLOCKED', 'IPC_PROBE_FAILED')
        if not record:
            return {'status': 'EXISTING_HANDOFF_VERIFIED_NO_DISPATCH' if seq == 3 else 'READY_FOR_HANDOFF_NO_DISPATCH',
                    'seq': seq, 'ledger_head': initial['head'], 'foreground_ticks': 0, 'handoff_appended': False}
    if seq == 2:
        h = run('ipc-handoff','--task-id',TASK,'--workspace',workspace,'--evidence-zip',evidence)[0]
        need(h.get('status') == 'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH' and
             h.get('real_provider_dispatch') is False and h.get('ledger_seq') == 3 and
             h.get('release') == 'BLOCKED', 'HANDOFF_RESULT_INVALID_INSPECT_LEDGER')
    current = run('verify')[0]
    verify_handoff(read(ledger, 500_000), current)
    before = read(ledger, 500_000)
    ticks = run('serve','--max-ticks','2','--poll-seconds','1')
    need(len(ticks) == 2, 'EXPECTED_TWO_FOREGROUND_TICKS')
    for tick in ticks:
        verify_heartbeat(tick, current)
    after = run('verify')[0]
    need(after == current and read(ledger, 500_000) == before, 'LEDGER_CHANGED_DURING_FOREGROUND_PROBE')
    return {'status':'WINDOWS_V21_HANDOFF_AND_FOREGROUND_VERIFIED_NO_DISPATCH',
            'seq':3,'ledger_head':current['head'],'foreground_ticks':2,'handoff_appended':seq == 2}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    home=Path.home(); downloads=home/'Downloads'
    p.add_argument('--v21-zip',type=Path,default=downloads/'NW-Continuous-Supervisor-V15-V21.zip')
    p.add_argument('--evidence-zip',type=Path,default=downloads/'turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip')
    p.add_argument('--workspace',type=Path,default=home/'.noemaforge'/'nw-agent-20261204T183722')
    p.add_argument('--root',type=Path,default=Path(os.environ.get('LOCALAPPDATA', str(home/'AppData'/'Local')))/'NoemaForge'/'nw-continuous-stage4')
    p.add_argument('--record-handoff',action='store_true')
    a=p.parse_args(argv)
    try:
        need(os.name == 'nt', 'NATIVE_WINDOWS_REQUIRED')
        need(sys.version_info >= (3,10), 'PYTHON_310_REQUIRED')
        root=plain(a.root,True); workspace=plain(a.workspace,True)
        need(root != workspace and workspace not in root.parents and root not in workspace.parents,'ROOT_WORKSPACE_OVERLAP')
        for name in ('events.jsonl','supervisor.lock','heartbeat.json'):
            path=root/name
            if path.exists() or path.is_symlink():
                plain(path)
        evidence=plain(a.evidence_zip)
        need(hashlib.sha256(read(evidence,500_000)).hexdigest()==EVIDENCE_SHA,'SAVED_EVIDENCE_ZIP_SHA_MISMATCH')
        data=read(a.v21_zip)
        need(hashlib.sha256(data).hexdigest()==V21_ZIP_SHA,'V21_ZIP_SHA_MISMATCH')
        with tempfile.TemporaryDirectory(prefix='nw-v21-qualification-') as d:
            target=Path(d); extract_pinned(data,target)
            result=qualify(target,root,workspace,evidence,a.record_handoff)
        result.update(apiVersion=API, v21_head=V21_HEAD, verified_source_blobs=len(BLOBS),
                      provider_calls=0, native_nf_model_calls_authorized=0, sandbox_attested=False,
                      toolproxy_epoch_lease_attested=False, release='BLOCKED')
        print(json.dumps(result,sort_keys=True)); return 0
    except (Blocked,OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as e:
        code=str(e) if isinstance(e,Blocked) else ('REQUIRED_LOCAL_FILE_MISSING' if isinstance(e,FileNotFoundError) else 'HOST_QUALIFICATION_FAILED_INSPECT_LEDGER')
        print('FAIL_CLOSED='+code, file=sys.stderr); return 2

if __name__ == '__main__':
    raise SystemExit(main())
)\nMAX_ZIP = 500_000\nMAX_UNCOMPRESSED = 1_000_000\nMAX_WORKTREE_FILES = 5_000\nMAX_WORKTREE_BYTES = 1_000_000_000\n\n\nclass IPCProbeError(ValueError):\n    pass\n\n\ndef require(ok, code):\n    if not ok:\n        raise IPCProbeError(code)\n\n\ndef sha(raw: bytes) -> str:\n    return hashlib.sha256(raw).hexdigest()\n\n\ndef read_plain(path, max_size=MAX_ZIP):\n    path = Path(path)\n    require(path.is_file() and not path.is_symlink() and\n            not getattr(path, 'is_junction', lambda: False)(), 'INPUT_NOT_PLAIN_FILE')\n    require(path.stat().st_size <= max_size, 'INPUT_TOO_LARGE')\n    return path.read_bytes()\n\n\ndef read_evidence_zip(archive):\n    \"\"\"Strictly check known archived historical FAIL; never parse model log text.\"\"\"\n    raw = read_plain(archive)\n    data = {}\n    with zipfile.ZipFile(io.BytesIO(raw)) as z:\n        infos = z.infolist()\n        require(len(infos) <= 16, 'ZIP_TOO_MANY_MEMBERS')\n        require(sum(x.file_size for x in infos) <= MAX_UNCOMPRESSED, 'ZIP_UNCOMPRESSED_LIMIT')\n        require(len({x.filename for x in infos}) == len(infos), 'ZIP_DUPLICATE_MEMBER')\n        for info in infos:\n            require(not (info.external_attr >> 16 & 0o170000) == 0o120000, 'ZIP_SYMLINK')\n            require('\\\\' not in info.filename and not info.filename.startswith('/') and\n                    all(x not in ('', '.', '..') for x in info.filename.rstrip('/').split('/')),\n                    'ZIP_BAD_NAME')\n            require(info.filename.startswith(SESSION + '/'), 'ZIP_SESSION_MISMATCH')\n            if info.is_dir():\n                continue\n            rel = info.filename[len(SESSION)+1:]\n            require(rel in SAVED_SHA, 'ZIP_UNEXPECTED_MEMBER')\n            b = z.read(info)\n            require(sha(b) == SAVED_SHA[rel], 'ZIP_EVIDENCE_SHA_MISMATCH')\n            data[rel] = b\n    require(set(data) == set(SAVED_SHA), 'ZIP_MISSING_EVIDENCE')\n    state = json.loads(data['state.json'].decode('utf-8'), parse_constant=lambda _: (_ for _ in ()).throw(IPCProbeError('NONFINITE_JSON')))\n    require(isinstance(state, dict) and state.get('apiVersion') == 'noemaforge.external-turn-limit-salvage/v1'\n            and state.get('session_id') == SESSION and state.get('status') == 'BLOCKED_SALVAGE'\n            and state.get('blocker') == 'REVIEW_MISSING_DISPOSITION_B1'\n            and state.get('source_sha') == GIT_HEAD, 'ZIP_STATE_MISMATCH')\n    require(state.get('claude_calls_attempted_in_salvage') == 0 and\n            state.get('codex_calls_attempted_in_salvage') == 1 and\n            state.get('remaining_claude_calls') == 1 and\n            state.get('release') == 'BLOCKED' and\n            state.get('generated_tests_executed') is False and\n            state.get('nf_model_calls_authorized') == 0, 'ZIP_AUTHORITY_DRIFT')\n    inventory = json.loads(data['start-from-partial-turn-limit-inventory.json'].decode('utf-8'),\n                           parse_constant=lambda _: (_ for _ in ()).throw(IPCProbeError('NONFINITE_JSON')))\n    require(isinstance(inventory, dict) and isinstance(inventory.get('entries'), dict) and\n            len(inventory['entries']) <= MAX_WORKTREE_FILES, 'INVENTORY_BAD_SCHEMA')\n    require(len(inventory['entries']) > 0 and all(\n            type(name) is str and type(digest) is str and\n            len(name) <= 512 and SHA256.fullmatch(digest) is not None\n            for name,digest in inventory['entries'].items()), 'INVENTORY_BAD_ENTRY')\n    require(all(inventory['entries'].get(k) == v for k,v in FILE_HASHES.items()),\n            'INVENTORY_CODE_SHA_MISMATCH')\n    # Explicitly classify the saved advisory FAIL without reformatting raw text.\n    v = data['round-04-review-partial/verdict.md'].decode('utf-8-sig')\n    require(re.search(r'^Verdict:\\s*FAIL\\s*
EVIDENCE_SHA = '2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb'
SEQ2_HEAD = 'e6590f3ef07475a80a705b250529d8aede180eb82854496566b6045d9d85f1d1'
TASK = 'nw-ipc-afpipe'
BLOBS = {
    'nw_continuous_supervisor.py': '85771f793898fc9db183aa89b0841e7982ef6588',
    'nw_ipc_execution_bridge.py': '9a9a8e63011d3346e584f93ca3d95bb311261d9d',
    'nw_ipc_execution_gate.py': '6cfac3db9082a48804c01939ef149d42b8190325',
}
LIMIT = 20_000_000
HEX = re.compile(r'[a-f0-9]{64}\Z')

class Blocked(ValueError):
    pass

def need(ok, code):
    if not ok:
        raise Blocked(code)

def plain(path, is_dir=False):
    path = Path(path).absolute()
    # Windows reparse points include junctions and symlinks; reject every
    # existing ancestor rather than following an aliased worktree/ledger.
    for p in (path, *path.parents):
        st = p.lstat()
        need(not stat.S_ISLNK(st.st_mode) and not
             (getattr(st, 'st_file_attributes', 0) & 0x400), 'REPARSE_PATH_BLOCKED')
    need(path.is_dir() if is_dir else path.is_file(), 'PATH_TYPE_MISMATCH')
    return path

def read(path, cap=LIMIT):
    p = plain(path)
    need(p.stat().st_size <= cap, 'INPUT_TOO_LARGE')
    with p.open('rb') as f:
        data = f.read(cap + 1)
    need(len(data) <= cap, 'INPUT_TOO_LARGE')
    return data

def git_blob(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()

def extract_pinned(data, target):
    # Archive identity is checked before invoking this function. Do not extract
    # arbitrary archive paths or copy any snapshots other than exact V21 blobs.
    import io
    matches = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        need(len(z.infolist()) <= 200, 'V21_ARCHIVE_MEMBER_COUNT')
        for entry in z.infolist():
            name = PurePosixPath(entry.filename).name
            if entry.is_dir() or name not in BLOBS:
                continue
            need(entry.file_size <= 200_000, 'V21_MODULE_TOO_LARGE')
            raw = z.read(entry)
            if git_blob(raw) == BLOBS[name]:
                matches[name] = raw
    need(set(matches) == set(BLOBS), 'V21_PINNED_MODULES_MISSING')
    for name, raw in matches.items():
        (target / name).write_bytes(raw)
    return matches

def verify_status(status, allowed=(2, 3)):
    need(status.get('status') == 'CHAIN_VERIFIED_NO_MODEL_CALLS', 'LEDGER_VERIFY_FAILED')
    seq = status.get('seq')
    need(type(seq) is int and seq in allowed, 'UNEXPECTED_LEDGER_SEQUENCE_NO_REPLAY')
    need(isinstance(status.get('head'), str) and HEX.fullmatch(status['head']), 'BAD_LEDGER_HEAD')
    need(status.get('tasks') == {TASK: 'PENDING'} or
         status.get('tasks') == {TASK: 'PAUSED_RESOURCE'}, 'TASK_STATE_DRIFT')
    pol = status.get('policy', {})
    need(pol.get('provider_execution_enabled') is False and
         pol.get('trusted_native_adapter_attested') is False and
         type(pol.get('native_nf_model_calls_authorized')) is int and
         pol['native_nf_model_calls_authorized'] == 0 and pol.get('release') == 'BLOCKED',
         'MODEL_OR_RELEASE_POLICY_DRIFT')
    if seq == 2:
        need(status['head'] == SEQ2_HEAD, 'STAGE4_LEDGER_HEAD_DRIFT')
    return seq

def verify_handoff(raw, status):
    need(verify_status(status, (3,)) == 3, 'HANDOFF_SEQUENCE')
    rows = [json.loads(x) for x in raw.splitlines()]
    need(len(rows) == 3 and rows[1]['hash'] == SEQ2_HEAD, 'STAGE4_PREFIX_DRIFT')
    last = rows[-1]; p = last['payload']
    need(last['kind'] == 'IPC_HANDOFF' and last['prev'] == SEQ2_HEAD and
         last['hash'] == status['head'] and p['id'] == TASK and
         p['stage'] == 'HANDOFF_ONLY_NO_DISPATCH' and
         p['archive_sha256'] == EVIDENCE_SHA and
         p['ready_for_provider_dispatch'] is False and
         type(p['new_model_calls_authorized']) is int and p['new_model_calls_authorized'] == 0 and
         p['generated_tests_executed'] is False and p['release'] == 'BLOCKED',
         'HANDOFF_CONTENT_DRIFT')

def verify_heartbeat(row, status):
    need(row.get('status') == 'PAUSED_RESOURCE' and
         row.get('reason') == 'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL' and
         row.get('ledger_seq') == status['seq'] and row.get('ledger_head') == status['head'] and
         type(row.get('provider_calls_executed_by_supervisor')) is int and
         row['provider_calls_executed_by_supervisor'] == 0 and row.get('release') == 'BLOCKED',
         'FOREGROUND_HEARTBEAT_DRIFT')

# Isolated interpreter: only freshly extracted, pinned V21 sources are imported.
RUN = ('import runpy,sys; p=sys.argv[1]; sys.path.insert(0,p); '
       'sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name="__main__")')

def call(target, module, args, timeout=300):
    need(module in BLOBS, 'MODULE_NOT_PINNED')
    env = os.environ.copy()
    env['GIT_OPTIONAL_LOCKS'] = '0'
    # Disable optional fsmonitor commands and external Git maintenance side effects.
    for k in list(env):
        if k.startswith('GIT_CONFIG_') or k in ('GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE'):
            env.pop(k, None)
    env.update(GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.fsmonitor', GIT_CONFIG_VALUE_0='false',
               GIT_CONFIG_KEY_1='gc.auto', GIT_CONFIG_VALUE_1='0')
    try:
        cp = subprocess.run([sys.executable, '-I', '-B', '-c', RUN, str(target),
                            str(target/module), *map(str,args)], cwd=target, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            check=False)
    except subprocess.TimeoutExpired as e:
        raise Blocked('V21_TIMEOUT_INSPECT_EXISTING_LEDGER_NO_BLIND_RETRY') from e
    if cp.returncode:
        # Never disclose raw paths/transcripts in stdout/stderr.
        match = re.fullmatch(rb'FAIL_CLOSED=([A-Z][A-Z0-9_]{2,100})\s*', cp.stderr)
        raise Blocked('V21_' + match.group(1).decode() if match else 'V21_COMMAND_FAILED_CHECK_LEDGER')
    need(len(cp.stdout) <= 200_000, 'V21_OUTPUT_TOO_LARGE')
    try:
        rows = [json.loads(x) for x in cp.stdout.splitlines() if x.strip()]
    except (ValueError, UnicodeError) as e:
        raise Blocked('V21_OUTPUT_INVALID') from e
    need(bool(rows) and all(isinstance(x, dict) for x in rows), 'V21_OUTPUT_INVALID')
    return rows

def qualify(target, root, workspace, evidence, record, invoke=call):
    ledger = root / 'events.jsonl'
    read(ledger, 500_000)  # Existing ledger only; never initialize an empty root.
    supervisor = 'nw_continuous_supervisor.py'
    def run(command, *args):
        return invoke(target, supervisor, [command, '--root', root, *args])
    initial = run('verify')[0]; seq = verify_status(initial)
    if seq == 3:
        verify_handoff(read(ledger, 500_000), initial)
    if not record or seq == 3:
        p = invoke(target, 'nw_ipc_execution_bridge.py', ['--workspace',workspace,'--evidence-zip',evidence])[0]
        need(p.get('status') == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH' and
             p.get('provider_execution_authorized') is False and
             p.get('workspace',{}).get('verified_worktree_inventory_files') == 2376 and
             p.get('release') == 'BLOCKED', 'IPC_PROBE_FAILED')
        if not record:
            return {'status': 'EXISTING_HANDOFF_VERIFIED_NO_DISPATCH' if seq == 3 else 'READY_FOR_HANDOFF_NO_DISPATCH',
                    'seq': seq, 'ledger_head': initial['head'], 'foreground_ticks': 0, 'handoff_appended': False}
    if seq == 2:
        h = run('ipc-handoff','--task-id',TASK,'--workspace',workspace,'--evidence-zip',evidence)[0]
        need(h.get('status') == 'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH' and
             h.get('real_provider_dispatch') is False and h.get('ledger_seq') == 3 and
             h.get('release') == 'BLOCKED', 'HANDOFF_RESULT_INVALID_INSPECT_LEDGER')
    current = run('verify')[0]
    verify_handoff(read(ledger, 500_000), current)
    before = read(ledger, 500_000)
    ticks = run('serve','--max-ticks','2','--poll-seconds','1')
    need(len(ticks) == 2, 'EXPECTED_TWO_FOREGROUND_TICKS')
    for tick in ticks:
        verify_heartbeat(tick, current)
    after = run('verify')[0]
    need(after == current and read(ledger, 500_000) == before, 'LEDGER_CHANGED_DURING_FOREGROUND_PROBE')
    return {'status':'WINDOWS_V21_HANDOFF_AND_FOREGROUND_VERIFIED_NO_DISPATCH',
            'seq':3,'ledger_head':current['head'],'foreground_ticks':2,'handoff_appended':seq == 2}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    home=Path.home(); downloads=home/'Downloads'
    p.add_argument('--v21-zip',type=Path,default=downloads/'NW-Continuous-Supervisor-V15-V21.zip')
    p.add_argument('--evidence-zip',type=Path,default=downloads/'turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip')
    p.add_argument('--workspace',type=Path,default=home/'.noemaforge'/'nw-agent-20261204T183722')
    p.add_argument('--root',type=Path,default=Path(os.environ.get('LOCALAPPDATA', str(home/'AppData'/'Local')))/'NoemaForge'/'nw-continuous-stage4')
    p.add_argument('--record-handoff',action='store_true')
    a=p.parse_args(argv)
    try:
        need(os.name == 'nt', 'NATIVE_WINDOWS_REQUIRED')
        need(sys.version_info >= (3,10), 'PYTHON_310_REQUIRED')
        root=plain(a.root,True); workspace=plain(a.workspace,True)
        need(root != workspace and workspace not in root.parents and root not in workspace.parents,'ROOT_WORKSPACE_OVERLAP')
        for name in ('events.jsonl','supervisor.lock','heartbeat.json'):
            path=root/name
            if path.exists() or path.is_symlink():
                plain(path)
        evidence=plain(a.evidence_zip)
        need(hashlib.sha256(read(evidence,500_000)).hexdigest()==EVIDENCE_SHA,'SAVED_EVIDENCE_ZIP_SHA_MISMATCH')
        data=read(a.v21_zip)
        need(hashlib.sha256(data).hexdigest()==V21_ZIP_SHA,'V21_ZIP_SHA_MISMATCH')
        with tempfile.TemporaryDirectory(prefix='nw-v21-qualification-') as d:
            target=Path(d); extract_pinned(data,target)
            result=qualify(target,root,workspace,evidence,a.record_handoff)
        result.update(apiVersion=API, v21_head=V21_HEAD, verified_source_blobs=len(BLOBS),
                      provider_calls=0, native_nf_model_calls_authorized=0, sandbox_attested=False,
                      toolproxy_epoch_lease_attested=False, release='BLOCKED')
        print(json.dumps(result,sort_keys=True)); return 0
    except (Blocked,OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as e:
        code=str(e) if isinstance(e,Blocked) else ('REQUIRED_LOCAL_FILE_MISSING' if isinstance(e,FileNotFoundError) else 'HOST_QUALIFICATION_FAILED_INSPECT_LEDGER')
        print('FAIL_CLOSED='+code, file=sys.stderr); return 2

if __name__ == '__main__':
    raise SystemExit(main())
, v, re.M | re.I) is not None, 'REVIEW_NOT_FAIL')\n    for number in range(1, 5):\n        pattern = rf'^\\s*[-*]\\s*\\*\\*B{number}:\\s*blocking\\.[^\\n]*\\*\\*'\n        require(re.search(pattern, v, re.M | re.I) is not None, 'REVIEW_BLOCKER_MISSING')\n    require(re.search(r'^GLOBAL_DECISION:\\s*NOT_REQUIRED\\s*
EVIDENCE_SHA = '2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb'
SEQ2_HEAD = 'e6590f3ef07475a80a705b250529d8aede180eb82854496566b6045d9d85f1d1'
TASK = 'nw-ipc-afpipe'
BLOBS = {
    'nw_continuous_supervisor.py': '85771f793898fc9db183aa89b0841e7982ef6588',
    'nw_ipc_execution_bridge.py': '9a9a8e63011d3346e584f93ca3d95bb311261d9d',
    'nw_ipc_execution_gate.py': '6cfac3db9082a48804c01939ef149d42b8190325',
}
LIMIT = 20_000_000
HEX = re.compile(r'[a-f0-9]{64}\Z')

class Blocked(ValueError):
    pass

def need(ok, code):
    if not ok:
        raise Blocked(code)

def plain(path, is_dir=False):
    path = Path(path).absolute()
    # Windows reparse points include junctions and symlinks; reject every
    # existing ancestor rather than following an aliased worktree/ledger.
    for p in (path, *path.parents):
        st = p.lstat()
        need(not stat.S_ISLNK(st.st_mode) and not
             (getattr(st, 'st_file_attributes', 0) & 0x400), 'REPARSE_PATH_BLOCKED')
    need(path.is_dir() if is_dir else path.is_file(), 'PATH_TYPE_MISMATCH')
    return path

def read(path, cap=LIMIT):
    p = plain(path)
    need(p.stat().st_size <= cap, 'INPUT_TOO_LARGE')
    with p.open('rb') as f:
        data = f.read(cap + 1)
    need(len(data) <= cap, 'INPUT_TOO_LARGE')
    return data

def git_blob(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()

def extract_pinned(data, target):
    # Archive identity is checked before invoking this function. Do not extract
    # arbitrary archive paths or copy any snapshots other than exact V21 blobs.
    import io
    matches = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        need(len(z.infolist()) <= 200, 'V21_ARCHIVE_MEMBER_COUNT')
        for entry in z.infolist():
            name = PurePosixPath(entry.filename).name
            if entry.is_dir() or name not in BLOBS:
                continue
            need(entry.file_size <= 200_000, 'V21_MODULE_TOO_LARGE')
            raw = z.read(entry)
            if git_blob(raw) == BLOBS[name]:
                matches[name] = raw
    need(set(matches) == set(BLOBS), 'V21_PINNED_MODULES_MISSING')
    for name, raw in matches.items():
        (target / name).write_bytes(raw)
    return matches

def verify_status(status, allowed=(2, 3)):
    need(status.get('status') == 'CHAIN_VERIFIED_NO_MODEL_CALLS', 'LEDGER_VERIFY_FAILED')
    seq = status.get('seq')
    need(type(seq) is int and seq in allowed, 'UNEXPECTED_LEDGER_SEQUENCE_NO_REPLAY')
    need(isinstance(status.get('head'), str) and HEX.fullmatch(status['head']), 'BAD_LEDGER_HEAD')
    need(status.get('tasks') == {TASK: 'PENDING'} or
         status.get('tasks') == {TASK: 'PAUSED_RESOURCE'}, 'TASK_STATE_DRIFT')
    pol = status.get('policy', {})
    need(pol.get('provider_execution_enabled') is False and
         pol.get('trusted_native_adapter_attested') is False and
         type(pol.get('native_nf_model_calls_authorized')) is int and
         pol['native_nf_model_calls_authorized'] == 0 and pol.get('release') == 'BLOCKED',
         'MODEL_OR_RELEASE_POLICY_DRIFT')
    if seq == 2:
        need(status['head'] == SEQ2_HEAD, 'STAGE4_LEDGER_HEAD_DRIFT')
    return seq

def verify_handoff(raw, status):
    need(verify_status(status, (3,)) == 3, 'HANDOFF_SEQUENCE')
    rows = [json.loads(x) for x in raw.splitlines()]
    need(len(rows) == 3 and rows[1]['hash'] == SEQ2_HEAD, 'STAGE4_PREFIX_DRIFT')
    last = rows[-1]; p = last['payload']
    need(last['kind'] == 'IPC_HANDOFF' and last['prev'] == SEQ2_HEAD and
         last['hash'] == status['head'] and p['id'] == TASK and
         p['stage'] == 'HANDOFF_ONLY_NO_DISPATCH' and
         p['archive_sha256'] == EVIDENCE_SHA and
         p['ready_for_provider_dispatch'] is False and
         type(p['new_model_calls_authorized']) is int and p['new_model_calls_authorized'] == 0 and
         p['generated_tests_executed'] is False and p['release'] == 'BLOCKED',
         'HANDOFF_CONTENT_DRIFT')

def verify_heartbeat(row, status):
    need(row.get('status') == 'PAUSED_RESOURCE' and
         row.get('reason') == 'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL' and
         row.get('ledger_seq') == status['seq'] and row.get('ledger_head') == status['head'] and
         type(row.get('provider_calls_executed_by_supervisor')) is int and
         row['provider_calls_executed_by_supervisor'] == 0 and row.get('release') == 'BLOCKED',
         'FOREGROUND_HEARTBEAT_DRIFT')

# Isolated interpreter: only freshly extracted, pinned V21 sources are imported.
RUN = ('import runpy,sys; p=sys.argv[1]; sys.path.insert(0,p); '
       'sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name="__main__")')

def call(target, module, args, timeout=300):
    need(module in BLOBS, 'MODULE_NOT_PINNED')
    env = os.environ.copy()
    env['GIT_OPTIONAL_LOCKS'] = '0'
    # Disable optional fsmonitor commands and external Git maintenance side effects.
    for k in list(env):
        if k.startswith('GIT_CONFIG_') or k in ('GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE'):
            env.pop(k, None)
    env.update(GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.fsmonitor', GIT_CONFIG_VALUE_0='false',
               GIT_CONFIG_KEY_1='gc.auto', GIT_CONFIG_VALUE_1='0')
    try:
        cp = subprocess.run([sys.executable, '-I', '-B', '-c', RUN, str(target),
                            str(target/module), *map(str,args)], cwd=target, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            check=False)
    except subprocess.TimeoutExpired as e:
        raise Blocked('V21_TIMEOUT_INSPECT_EXISTING_LEDGER_NO_BLIND_RETRY') from e
    if cp.returncode:
        # Never disclose raw paths/transcripts in stdout/stderr.
        match = re.fullmatch(rb'FAIL_CLOSED=([A-Z][A-Z0-9_]{2,100})\s*', cp.stderr)
        raise Blocked('V21_' + match.group(1).decode() if match else 'V21_COMMAND_FAILED_CHECK_LEDGER')
    need(len(cp.stdout) <= 200_000, 'V21_OUTPUT_TOO_LARGE')
    try:
        rows = [json.loads(x) for x in cp.stdout.splitlines() if x.strip()]
    except (ValueError, UnicodeError) as e:
        raise Blocked('V21_OUTPUT_INVALID') from e
    need(bool(rows) and all(isinstance(x, dict) for x in rows), 'V21_OUTPUT_INVALID')
    return rows

def qualify(target, root, workspace, evidence, record, invoke=call):
    ledger = root / 'events.jsonl'
    read(ledger, 500_000)  # Existing ledger only; never initialize an empty root.
    supervisor = 'nw_continuous_supervisor.py'
    def run(command, *args):
        return invoke(target, supervisor, [command, '--root', root, *args])
    initial = run('verify')[0]; seq = verify_status(initial)
    if seq == 3:
        verify_handoff(read(ledger, 500_000), initial)
    if not record or seq == 3:
        p = invoke(target, 'nw_ipc_execution_bridge.py', ['--workspace',workspace,'--evidence-zip',evidence])[0]
        need(p.get('status') == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH' and
             p.get('provider_execution_authorized') is False and
             p.get('workspace',{}).get('verified_worktree_inventory_files') == 2376 and
             p.get('release') == 'BLOCKED', 'IPC_PROBE_FAILED')
        if not record:
            return {'status': 'EXISTING_HANDOFF_VERIFIED_NO_DISPATCH' if seq == 3 else 'READY_FOR_HANDOFF_NO_DISPATCH',
                    'seq': seq, 'ledger_head': initial['head'], 'foreground_ticks': 0, 'handoff_appended': False}
    if seq == 2:
        h = run('ipc-handoff','--task-id',TASK,'--workspace',workspace,'--evidence-zip',evidence)[0]
        need(h.get('status') == 'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH' and
             h.get('real_provider_dispatch') is False and h.get('ledger_seq') == 3 and
             h.get('release') == 'BLOCKED', 'HANDOFF_RESULT_INVALID_INSPECT_LEDGER')
    current = run('verify')[0]
    verify_handoff(read(ledger, 500_000), current)
    before = read(ledger, 500_000)
    ticks = run('serve','--max-ticks','2','--poll-seconds','1')
    need(len(ticks) == 2, 'EXPECTED_TWO_FOREGROUND_TICKS')
    for tick in ticks:
        verify_heartbeat(tick, current)
    after = run('verify')[0]
    need(after == current and read(ledger, 500_000) == before, 'LEDGER_CHANGED_DURING_FOREGROUND_PROBE')
    return {'status':'WINDOWS_V21_HANDOFF_AND_FOREGROUND_VERIFIED_NO_DISPATCH',
            'seq':3,'ledger_head':current['head'],'foreground_ticks':2,'handoff_appended':seq == 2}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    home=Path.home(); downloads=home/'Downloads'
    p.add_argument('--v21-zip',type=Path,default=downloads/'NW-Continuous-Supervisor-V15-V21.zip')
    p.add_argument('--evidence-zip',type=Path,default=downloads/'turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip')
    p.add_argument('--workspace',type=Path,default=home/'.noemaforge'/'nw-agent-20261204T183722')
    p.add_argument('--root',type=Path,default=Path(os.environ.get('LOCALAPPDATA', str(home/'AppData'/'Local')))/'NoemaForge'/'nw-continuous-stage4')
    p.add_argument('--record-handoff',action='store_true')
    a=p.parse_args(argv)
    try:
        need(os.name == 'nt', 'NATIVE_WINDOWS_REQUIRED')
        need(sys.version_info >= (3,10), 'PYTHON_310_REQUIRED')
        root=plain(a.root,True); workspace=plain(a.workspace,True)
        need(root != workspace and workspace not in root.parents and root not in workspace.parents,'ROOT_WORKSPACE_OVERLAP')
        for name in ('events.jsonl','supervisor.lock','heartbeat.json'):
            path=root/name
            if path.exists() or path.is_symlink():
                plain(path)
        evidence=plain(a.evidence_zip)
        need(hashlib.sha256(read(evidence,500_000)).hexdigest()==EVIDENCE_SHA,'SAVED_EVIDENCE_ZIP_SHA_MISMATCH')
        data=read(a.v21_zip)
        need(hashlib.sha256(data).hexdigest()==V21_ZIP_SHA,'V21_ZIP_SHA_MISMATCH')
        with tempfile.TemporaryDirectory(prefix='nw-v21-qualification-') as d:
            target=Path(d); extract_pinned(data,target)
            result=qualify(target,root,workspace,evidence,a.record_handoff)
        result.update(apiVersion=API, v21_head=V21_HEAD, verified_source_blobs=len(BLOBS),
                      provider_calls=0, native_nf_model_calls_authorized=0, sandbox_attested=False,
                      toolproxy_epoch_lease_attested=False, release='BLOCKED')
        print(json.dumps(result,sort_keys=True)); return 0
    except (Blocked,OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as e:
        code=str(e) if isinstance(e,Blocked) else ('REQUIRED_LOCAL_FILE_MISSING' if isinstance(e,FileNotFoundError) else 'HOST_QUALIFICATION_FAILED_INSPECT_LEDGER')
        print('FAIL_CLOSED='+code, file=sys.stderr); return 2

if __name__ == '__main__':
    raise SystemExit(main())
, v, re.M) is not None,\n            'REVIEW_GLOBAL_DECISION_INVALID')\n    return {\n        'saved_session': SESSION,\n        'saved_state_sha256': SAVED_SHA['state.json'],\n        'saved_verdict_sha256': SAVED_SHA['round-04-review-partial/verdict.md'],\n        'saved_verdict': 'FAIL_B1_B2_B3_B4',\n        'saved_codex_calls_consumed': 1,\n        'saved_claude_calls_consumed': 1,  # pre-salvage partial TURN_LIMIT\n        'remaining_calls_legacy_owner_authorization': {'claude': 1, 'codex': 1},\n        '_expected_inventory': inventory['entries'],  # private; stripped from CLI result\n    }\n\n\ndef _status_paths(raw):\n    \"\"\"Git porcelain -z status. Never silently parse rename/copy continuation.\"\"\"\n    records = raw.split(b'\\0')\n    if records and not records[-1]:\n        records.pop()\n    result = []\n    for record in records:\n        require(len(record) >= 4 and record[2:3] == b' ', 'BAD_GIT_STATUS_RECORD')\n        require(record[:2] in (b' M', b'??'), 'UNSUPPORTED_GIT_STATUS')\n        try:\n            path = record[3:].decode('utf-8')\n        except UnicodeDecodeError as e:\n            raise IPCProbeError('GIT_PATH_NON_UTF8') from e\n        require(path in FILE_HASHES, 'OUT_OF_SCOPE_GIT_CHANGE')\n        require(path not in result, 'DUPLICATE_GIT_RECORD')\n        result.append(path)\n    return result\n\n\ndef _run_git(workspace, args):\n    try:\n        cp = subprocess.run(['git', '-C', str(workspace), *args], stdout=subprocess.PIPE,\n                            stderr=subprocess.DEVNULL, timeout=15, check=False)\n    except (OSError, subprocess.TimeoutExpired) as e:\n        raise IPCProbeError('GIT_CHECK_UNAVAILABLE') from e\n    require(cp.returncode == 0 and len(cp.stdout) <= 500_000, 'GIT_CHECK_FAILED')\n    return cp.stdout\n\n\ndef inventory_exact(root, expected):\n    \"\"\"Compare the FULL prior snapshot (including ignored files); no Git-only shortcut.\"\"\"\n    found = {}\n    count = 0\n    cumulative = 0\n    for directory, dirs, files in os.walk(root, topdown=True, followlinks=False):\n        parent = Path(directory)\n        dirs[:] = sorted(d for d in dirs if d != '.git')\n        require(all(not getattr((parent/d), 'is_junction', lambda: False)()\n                    for d in dirs), 'WORKTREE_JUNCTION_FORBIDDEN')\n        for name in sorted(files + [d for d in dirs if (parent / d).is_symlink()]):\n            file = parent / name\n            require(not file.is_symlink() and not getattr(file,'is_junction',lambda:False)(),\n                    'WORKTREE_SYMLINK_OR_JUNCTION')\n            require(file.is_file(), 'WORKTREE_UNEXPECTED_ENTRY_TYPE')\n            relative = file.relative_to(root).as_posix()\n            require(relative in expected, 'UNEXPECTED_WORKTREE_ENTRY')\n            count += 1\n            require(count <= MAX_WORKTREE_FILES, 'WORKTREE_FILE_LIMIT')\n            size = file.stat().st_size\n            cumulative += size\n            require(cumulative <= MAX_WORKTREE_BYTES, 'WORKTREE_BYTE_LIMIT')\n            h = hashlib.sha256()\n            with file.open('rb') as f:\n                for chunk in iter(lambda: f.read(1024*1024), b''):\n                    h.update(chunk)\n            require(h.hexdigest() == expected[relative], 'WORKTREE_INVENTORY_SHA_MISMATCH')\n            found[relative] = h.hexdigest()\n        dirs[:] = [d for d in dirs if not (parent / d).is_symlink()]\n    require(set(found) == set(expected), 'WORKTREE_INVENTORY_MISSING_FILES')\n    return len(found)\n\n\ndef probe_workspace(workspace, runner=_run_git, expected_inventory=None):\n    root = Path(workspace)\n    require(root.is_dir() and not root.is_symlink() and\n            not getattr(root, 'is_junction', lambda: False)(), 'WORKSPACE_MISSING_OR_LINK')\n    root = root.resolve()\n    actual = runner(root, ['rev-parse', '--show-toplevel']).decode('utf-8').strip()\n    require(Path(actual).resolve() == root, 'GIT_ROOT_MISMATCH')\n    head = runner(root, ['rev-parse', 'HEAD']).decode('ascii').strip()\n    require(SHA1.fullmatch(head) and head == GIT_HEAD, 'PINNED_GIT_HEAD_MISMATCH')\n    changes = _status_paths(runner(root, ['status', '--porcelain=v1', '-z', '--untracked-files=all',\n                                         '--ignore-submodules=none']))\n    require(set(changes) == set(FILE_HASHES), 'EXPECTED_PARTIAL_PATCH_NOT_PRESENT')\n    for name, expected in FILE_HASHES.items():\n        part = root\n        for component in name.split('/'):\n            part = part / component\n            require(not part.is_symlink() and\n                    not getattr(part, 'is_junction', lambda: False)(), 'SOURCE_SYMLINK_OR_JUNCTION')\n        require(part.is_file() and part.stat().st_size < 2_000_000, 'SOURCE_NOT_PLAIN_FILE')\n        require(sha(part.read_bytes()) == expected, 'SOURCE_SHA_MISMATCH')\n    verified_inventory = (inventory_exact(root, expected_inventory)\n                          if expected_inventory is not None else None)\n    return {'git_head_sha1': head, 'verified_worktree_inventory_files': verified_inventory,\n            'observed_source_sha256': FILE_HASHES[SOURCE],\n            'observed_test_sha256': FILE_HASHES[TEST], 'modified_paths': sorted(changes)}\n\n\ndef probe(workspace, archive):\n    evidence = read_evidence_zip(archive)\n    expected_inventory = evidence.pop('_expected_inventory')\n    workspace_result = probe_workspace(workspace, expected_inventory=expected_inventory)\n    return {\n        'apiVersion': API, 'status': 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH',\n        'native_sealed_git_base_sha1': NATIVE_GIT_BASE,\n        'native_runner_compatible': False,\n        'workspace': workspace_result, 'evidence': evidence,\n        'generated_tests_executed_by_probe': False,\n        'provider_execution_authorized': False,\n        'provider_calls_executed_by_probe': 0,\n        'nf_native_calls_authorized': 0,\n        'release': 'BLOCKED',\n    }\n\n\ndef main(argv=None):\n    parser = argparse.ArgumentParser(description='Night Watch IPC read-only scope/evidence probe')\n    parser.add_argument('--workspace', type=Path, required=True)\n    parser.add_argument('--evidence-zip', type=Path, required=True)\n    args = parser.parse_args(argv)\n    try:\n        result = probe(args.workspace, args.evidence_zip)\n        print(json.dumps(result, sort_keys=True))\n        return 0\n    except (IPCProbeError, OSError, ValueError, UnicodeError, zipfile.BadZipFile,\n            json.JSONDecodeError) as err:\n        code = str(err) if isinstance(err, IPCProbeError) else 'INVALID_EVIDENCE_OR_WORKSPACE'\n        print('FAIL_CLOSED=' + code, file=sys.stderr)\n        return 2\n\n\nif __name__ == '__main__':\n    raise SystemExit(main())\n","nw_ipc_execution_gate.py":"#!/usr/bin/env python3\n\"\"\"Night Watch IPC execution handoff gate, **no provider dispatch**.\n\nThis component moves the verified Stage4 IPC source/review into an immutable,\nreplay-checked supervisor handoff.  It DOES NOT qualify a Windows sandbox,\ninstall a service, execute generated code/tests, or use Claude/Codex.\n\nA real transport belongs in a later independently attested implementation;\nnever treat any JSON field or a previous finite owner authorization as a new\nexecution capability.  All CLI paths are intentionally read-only except the\nexplicit one-time local ledger handoff event, under the supervisor's lease.\n\"\"\"\nfrom __future__ import annotations\n\nimport hashlib\nfrom pathlib import Path\n\nimport nw_ipc_execution_bridge as ipc\n\nAPI = 'noemaforge.nw-ipc-execution-gate/v1'\nB1_B4 = ('B1', 'B2', 'B3', 'B4')\nBLOCKERS = ('TRUSTED_IPC_EXECUTOR_NOT_ATTESTED',\n            'WINDOWS_SANDBOX_NOT_ATTESTED',\n            'ROLLING_PROVIDER_BUDGET_NOT_AUTHORIZED')\n\n\nclass ExecutionGateError(ValueError):\n    pass\n\n\ndef require(ok: bool, code: str) -> None:\n    if not ok:\n        raise ExecutionGateError(code)\n\n\ndef no_dispatch(*args, **kwargs):\n    \"\"\"Explicit production dispatch barrier. Fake test runners cannot change it.\"\"\"\n    raise ExecutionGateError('REAL_PROVIDER_DISPATCH_NOT_IMPLEMENTED_OR_AUTHORIZED')\n\n\ndef strictly_verify_bound_state(state, task_id: str, report: dict) -> dict:\n    \"\"\"Verify historical IPC_BIND and ledger status without trusting report flags.\"\"\"\n    require(isinstance(state, dict) and isinstance(state.get('tasks'), dict),\n            'SUPERVISOR_STATE_INVALID')\n    require(task_id in state['tasks'], 'IPC_WORK_ITEM_NOT_REGISTERED')\n    t = state['tasks'][task_id]\n    require(t['status'] in {'PENDING', 'PAUSED_RESOURCE'}, 'TASK_NOT_ELIGIBLE_FOR_HANDOFF')\n    require(t['base_sha256'] == ipc.FILE_HASHES[ipc.SOURCE]\n            and t['allow_paths'] == [ipc.SOURCE]\n            and set(t['required_gates']) == set(B1_B4)\n            and t['immutable_tests'] is True, 'WORK_ITEM_SCOPE_CONTRACT_DRIFT')\n    require(not any(c.get('outcome') in ('UNKNOWN_RESERVED', 'UNKNOWN')\n                    for c in state.get('calls', {}).values()),\n            'PROVIDER_CALL_OUTCOME_UNRECONCILED')\n    bindings = t.get('ipc_bindings')\n    require(isinstance(bindings, list) and len(bindings) == 1,\n            'EXACTLY_ONE_IPC_BIND_REQUIRED')\n    b = bindings[0]\n    require(report.get('status') == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH'\n            and report.get('provider_execution_authorized') is False\n            and report.get('native_runner_compatible') is False\n            and report.get('provider_calls_executed_by_probe') == 0\n            and report.get('generated_tests_executed_by_probe') is False\n            and report.get('nf_native_calls_authorized') == 0\n            and report.get('release') == 'BLOCKED',\n            'IPC_PROBE_AUTHORITY_DRIFT')\n    workspace = report['workspace']\n    evidence = report['evidence']\n    require(workspace['git_head_sha1'] == ipc.GIT_HEAD\n            and workspace['observed_source_sha256'] == ipc.FILE_HASHES[ipc.SOURCE]\n            and workspace['observed_test_sha256'] == ipc.FILE_HASHES[ipc.TEST]\n            and workspace['verified_worktree_inventory_files'] == 2376\n            and set(workspace['modified_paths']) == {ipc.SOURCE, ipc.TEST},\n            'IPC_WORKTREE_NOT_EXACTLY_ATTESTED')\n    require(evidence['saved_verdict'] == 'FAIL_B1_B2_B3_B4'\n            and evidence['saved_verdict_sha256'] == ipc.SAVED_SHA['round-04-review-partial/verdict.md']\n            and evidence['saved_state_sha256'] == ipc.SAVED_SHA['state.json']\n            and evidence['saved_claude_calls_consumed'] == 1\n            and evidence['saved_codex_calls_consumed'] == 1\n            and evidence['remaining_calls_legacy_owner_authorization'] == {'claude': 1, 'codex': 1},\n            'IPC_PREVIOUS_REVIEW_OR_BUDGET_DRIFT')\n    require(b == {\n        'id': task_id, 'apiVersion': ipc.API,\n        'status': 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH',\n        'git_head_sha1': ipc.GIT_HEAD,\n        'source_sha256': ipc.FILE_HASHES[ipc.SOURCE],\n        'test_sha256': ipc.FILE_HASHES[ipc.TEST],\n        'review_sha256': ipc.SAVED_SHA['round-04-review-partial/verdict.md'],\n        'evidence_state_sha256': ipc.SAVED_SHA['state.json'],\n        'native_compatible': False, 'execution_authorized': False,\n    }, 'IPC_BIND_OR_SOURCE_MISMATCH')\n    policy = state['policy']\n    require(policy['provider_execution_enabled'] is False\n            and policy['trusted_native_adapter_attested'] is False\n            and policy['native_nf_model_calls_authorized'] == 0\n            and policy['release'] == 'BLOCKED',\n            'SUPERVISOR_AUTHORITY_UNEXPECTED')\n    require(isinstance(t.get('ipc_handoffs'), list) and not t['ipc_handoffs'],\n            'IPC_HANDOFF_ALREADY_RECORDED')\n    require(state.get('event_count', 0) >= 2 and isinstance(state.get('head_hash'), str)\n            and len(state['head_hash']) == 64,\n            'SUPERVISOR_LEDGER_NOT_BOUND')\n    return b\n\n\ndef construct_handoff(state: dict, task_id: str, report: dict,\n                      *, zip_sha256: str) -> dict:\n    \"\"\"Only a non-authorizing, exact-evidence handoff; never a model call grant.\"\"\"\n    strictly_verify_bound_state(state, task_id, report)\n    require(ipc.SHA256.fullmatch(zip_sha256) is not None, 'BAD_ARCHIVE_SHA')\n    return {\n        'id': task_id,\n        'apiVersion': API,\n        'stage': 'HANDOFF_ONLY_NO_DISPATCH',\n        'prior_ledger_head': state['head_hash'],\n        'git_head_sha1': ipc.GIT_HEAD,\n        'source_sha256': ipc.FILE_HASHES[ipc.SOURCE],\n        'test_sha256': ipc.FILE_HASHES[ipc.TEST],\n        'review_sha256': ipc.SAVED_SHA['round-04-review-partial/verdict.md'],\n        'evidence_state_sha256': ipc.SAVED_SHA['state.json'],\n        'archive_sha256': zip_sha256,\n        'unresolved_stable_blockers': list(B1_B4),\n        'legacy_calls_consumed': {'implementer': 1, 'reviewer': 1},\n        'legacy_calls_remaining_at_snapshot': {'implementer': 1, 'reviewer': 1},\n        'ready_for_provider_dispatch': False,\n        'new_model_calls_authorized': 0,\n        'generated_tests_executed': False,\n        'pending_gates': list(BLOCKERS),\n        'release': 'BLOCKED',\n    }\n\n\ndef prepare(supervisor, *, task_id: str, workspace: Path, evidence_zip: Path) -> dict:\n    \"\"\"One host-probe and a single durable handoff event; no model/test execution.\n\n    This is not a trusted pre-dispatch proof: future adapter must re-attest the\n    filesystem after acquiring its independent process/sandbox lock.\n    \"\"\"\n    from nw_continuous_supervisor import valid_id\n\n    valid_id(task_id)\n    report = ipc.probe(workspace, evidence_zip)\n    raw_zip = ipc.read_plain(evidence_zip)\n    zip_sha256 = hashlib.sha256(raw_zip).hexdigest()\n    with supervisor.ledger.lease():\n        state = supervisor.state()  # rejects truncated/forged chain\n        proposal = construct_handoff(state, task_id, report, zip_sha256=zip_sha256)\n        supervisor.ledger.append('IPC_HANDOFF', proposal)\n        post = supervisor.state()  # replay validates the precise event before success\n        require(post['event_count'] == state['event_count'] + 1 and\n                post['tasks'][task_id]['ipc_handoffs'] == [proposal],\n                'IPC_HANDOFF_REPLAY_FAILED')\n    return {\n        'status': 'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH',\n        'work_item': task_id,\n        'ledger_head': post['head_hash'],\n        'ledger_seq': post['event_count'],\n        'prior_source_sha256': proposal['source_sha256'],\n        'review_sha256': proposal['review_sha256'],\n        'legacy_budget_is_new_authorization': False,\n        'real_provider_dispatch': False,\n        'pending_gates': list(BLOCKERS),\n        'release': 'BLOCKED',\n    }\n\n\n# Internal helper only: invoke through nw_continuous_supervisor.py ipc-handoff.\n"}
EVIDENCE_SHA = '2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb'
SEQ2_HEAD = 'e6590f3ef07475a80a705b250529d8aede180eb82854496566b6045d9d85f1d1'
TASK = 'nw-ipc-afpipe'
BLOBS = {
    'nw_continuous_supervisor.py': '85771f793898fc9db183aa89b0841e7982ef6588',
    'nw_ipc_execution_bridge.py': '9a9a8e63011d3346e584f93ca3d95bb311261d9d',
    'nw_ipc_execution_gate.py': '6cfac3db9082a48804c01939ef149d42b8190325',
}
LIMIT = 20_000_000
HEX = re.compile(r'[a-f0-9]{64}\Z')

class Blocked(ValueError):
    pass

def need(ok, code):
    if not ok:
        raise Blocked(code)

def plain(path, is_dir=False):
    path = Path(path).absolute()
    # Windows reparse points include junctions and symlinks; reject every
    # existing ancestor rather than following an aliased worktree/ledger.
    for p in (path, *path.parents):
        st = p.lstat()
        need(not stat.S_ISLNK(st.st_mode) and not
             (getattr(st, 'st_file_attributes', 0) & 0x400), 'REPARSE_PATH_BLOCKED')
    need(path.is_dir() if is_dir else path.is_file(), 'PATH_TYPE_MISMATCH')
    return path

def read(path, cap=LIMIT):
    p = plain(path)
    need(p.stat().st_size <= cap, 'INPUT_TOO_LARGE')
    with p.open('rb') as f:
        data = f.read(cap + 1)
    need(len(data) <= cap, 'INPUT_TOO_LARGE')
    return data

def git_blob(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest()

def extract_pinned(data, target):
    # Archive identity is checked before invoking this function. Do not extract
    # arbitrary archive paths or copy any snapshots other than exact V21 blobs.
    import io
    matches = {}
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        need(len(z.infolist()) <= 200, 'V21_ARCHIVE_MEMBER_COUNT')
        for entry in z.infolist():
            name = PurePosixPath(entry.filename).name
            if entry.is_dir() or name not in BLOBS:
                continue
            need(entry.file_size <= 200_000, 'V21_MODULE_TOO_LARGE')
            raw = z.read(entry)
            if git_blob(raw) == BLOBS[name]:
                matches[name] = raw
    need(set(matches) == set(BLOBS), 'V21_PINNED_MODULES_MISSING')
    for name, raw in matches.items():
        (target / name).write_bytes(raw)
    return matches

def verify_status(status, allowed=(2, 3)):
    need(status.get('status') == 'CHAIN_VERIFIED_NO_MODEL_CALLS', 'LEDGER_VERIFY_FAILED')
    seq = status.get('seq')
    need(type(seq) is int and seq in allowed, 'UNEXPECTED_LEDGER_SEQUENCE_NO_REPLAY')
    need(isinstance(status.get('head'), str) and HEX.fullmatch(status['head']), 'BAD_LEDGER_HEAD')
    need(status.get('tasks') == {TASK: 'PENDING'} or
         status.get('tasks') == {TASK: 'PAUSED_RESOURCE'}, 'TASK_STATE_DRIFT')
    pol = status.get('policy', {})
    need(pol.get('provider_execution_enabled') is False and
         pol.get('trusted_native_adapter_attested') is False and
         type(pol.get('native_nf_model_calls_authorized')) is int and
         pol['native_nf_model_calls_authorized'] == 0 and pol.get('release') == 'BLOCKED',
         'MODEL_OR_RELEASE_POLICY_DRIFT')
    if seq == 2:
        need(status['head'] == SEQ2_HEAD, 'STAGE4_LEDGER_HEAD_DRIFT')
    return seq

def verify_handoff(raw, status):
    need(verify_status(status, (3,)) == 3, 'HANDOFF_SEQUENCE')
    rows = [json.loads(x) for x in raw.splitlines()]
    need(len(rows) == 3 and rows[1]['hash'] == SEQ2_HEAD, 'STAGE4_PREFIX_DRIFT')
    last = rows[-1]; p = last['payload']
    need(last['kind'] == 'IPC_HANDOFF' and last['prev'] == SEQ2_HEAD and
         last['hash'] == status['head'] and p['id'] == TASK and
         p['stage'] == 'HANDOFF_ONLY_NO_DISPATCH' and
         p['archive_sha256'] == EVIDENCE_SHA and
         p['ready_for_provider_dispatch'] is False and
         type(p['new_model_calls_authorized']) is int and p['new_model_calls_authorized'] == 0 and
         p['generated_tests_executed'] is False and p['release'] == 'BLOCKED',
         'HANDOFF_CONTENT_DRIFT')

def verify_heartbeat(row, status):
    need(row.get('status') == 'PAUSED_RESOURCE' and
         row.get('reason') == 'NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL' and
         row.get('ledger_seq') == status['seq'] and row.get('ledger_head') == status['head'] and
         type(row.get('provider_calls_executed_by_supervisor')) is int and
         row['provider_calls_executed_by_supervisor'] == 0 and row.get('release') == 'BLOCKED',
         'FOREGROUND_HEARTBEAT_DRIFT')

# Isolated interpreter: only freshly extracted, pinned V21 sources are imported.
RUN = ('import runpy,sys; p=sys.argv[1]; sys.path.insert(0,p); '
       'sys.argv=sys.argv[2:]; runpy.run_path(sys.argv[0],run_name="__main__")')

def call(target, module, args, timeout=300):
    need(module in BLOBS, 'MODULE_NOT_PINNED')
    env = os.environ.copy()
    env['GIT_OPTIONAL_LOCKS'] = '0'
    # Disable optional fsmonitor commands and external Git maintenance side effects.
    for k in list(env):
        if k.startswith('GIT_CONFIG_') or k in ('GIT_DIR','GIT_WORK_TREE','GIT_INDEX_FILE'):
            env.pop(k, None)
    env.update(GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0='core.fsmonitor', GIT_CONFIG_VALUE_0='false',
               GIT_CONFIG_KEY_1='gc.auto', GIT_CONFIG_VALUE_1='0')
    try:
        cp = subprocess.run([sys.executable, '-I', '-B', '-c', RUN, str(target),
                            str(target/module), *map(str,args)], cwd=target, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout,
                            check=False)
    except subprocess.TimeoutExpired as e:
        raise Blocked('V21_TIMEOUT_INSPECT_EXISTING_LEDGER_NO_BLIND_RETRY') from e
    if cp.returncode:
        # Never disclose raw paths/transcripts in stdout/stderr.
        match = re.fullmatch(rb'FAIL_CLOSED=([A-Z][A-Z0-9_]{2,100})\s*', cp.stderr)
        raise Blocked('V21_' + match.group(1).decode() if match else 'V21_COMMAND_FAILED_CHECK_LEDGER')
    need(len(cp.stdout) <= 200_000, 'V21_OUTPUT_TOO_LARGE')
    try:
        rows = [json.loads(x) for x in cp.stdout.splitlines() if x.strip()]
    except (ValueError, UnicodeError) as e:
        raise Blocked('V21_OUTPUT_INVALID') from e
    need(bool(rows) and all(isinstance(x, dict) for x in rows), 'V21_OUTPUT_INVALID')
    return rows

def qualify(target, root, workspace, evidence, record, invoke=call):
    ledger = root / 'events.jsonl'
    read(ledger, 500_000)  # Existing ledger only; never initialize an empty root.
    supervisor = 'nw_continuous_supervisor.py'
    def run(command, *args):
        return invoke(target, supervisor, [command, '--root', root, *args])
    initial = run('verify')[0]; seq = verify_status(initial)
    if seq == 3:
        verify_handoff(read(ledger, 500_000), initial)
    if not record or seq == 3:
        p = invoke(target, 'nw_ipc_execution_bridge.py', ['--workspace',workspace,'--evidence-zip',evidence])[0]
        need(p.get('status') == 'IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH' and
             p.get('provider_execution_authorized') is False and
             p.get('workspace',{}).get('verified_worktree_inventory_files') == 2376 and
             p.get('release') == 'BLOCKED', 'IPC_PROBE_FAILED')
        if not record:
            return {'status': 'EXISTING_HANDOFF_VERIFIED_NO_DISPATCH' if seq == 3 else 'READY_FOR_HANDOFF_NO_DISPATCH',
                    'seq': seq, 'ledger_head': initial['head'], 'foreground_ticks': 0, 'handoff_appended': False}
    if seq == 2:
        h = run('ipc-handoff','--task-id',TASK,'--workspace',workspace,'--evidence-zip',evidence)[0]
        need(h.get('status') == 'IPC_HANDOFF_DURABLY_RECORDED_NO_DISPATCH' and
             h.get('real_provider_dispatch') is False and h.get('ledger_seq') == 3 and
             h.get('release') == 'BLOCKED', 'HANDOFF_RESULT_INVALID_INSPECT_LEDGER')
    current = run('verify')[0]
    verify_handoff(read(ledger, 500_000), current)
    before = read(ledger, 500_000)
    ticks = run('serve','--max-ticks','2','--poll-seconds','1')
    need(len(ticks) == 2, 'EXPECTED_TWO_FOREGROUND_TICKS')
    for tick in ticks:
        verify_heartbeat(tick, current)
    after = run('verify')[0]
    need(after == current and read(ledger, 500_000) == before, 'LEDGER_CHANGED_DURING_FOREGROUND_PROBE')
    return {'status':'WINDOWS_V21_HANDOFF_AND_FOREGROUND_VERIFIED_NO_DISPATCH',
            'seq':3,'ledger_head':current['head'],'foreground_ticks':2,'handoff_appended':seq == 2}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    home=Path.home(); downloads=home/'Downloads'
    p.add_argument('--v21-zip',type=Path,default=downloads/'NW-Continuous-Supervisor-V15-V21.zip')
    p.add_argument('--evidence-zip',type=Path,default=downloads/'turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip')
    p.add_argument('--workspace',type=Path,default=home/'.noemaforge'/'nw-agent-20261204T183722')
    p.add_argument('--root',type=Path,default=Path(os.environ.get('LOCALAPPDATA', str(home/'AppData'/'Local')))/'NoemaForge'/'nw-continuous-stage4')
    p.add_argument('--record-handoff',action='store_true')
    a=p.parse_args(argv)
    try:
        need(os.name == 'nt', 'NATIVE_WINDOWS_REQUIRED')
        need(sys.version_info >= (3,10), 'PYTHON_310_REQUIRED')
        root=plain(a.root,True); workspace=plain(a.workspace,True)
        need(root != workspace and workspace not in root.parents and root not in workspace.parents,'ROOT_WORKSPACE_OVERLAP')
        for name in ('events.jsonl','supervisor.lock','heartbeat.json'):
            path=root/name
            if path.exists() or path.is_symlink():
                plain(path)
        evidence=plain(a.evidence_zip)
        need(hashlib.sha256(read(evidence,500_000)).hexdigest()==EVIDENCE_SHA,'SAVED_EVIDENCE_ZIP_SHA_MISMATCH')
        data=read(a.v21_zip)
        need(hashlib.sha256(data).hexdigest()==V21_ZIP_SHA,'V21_ZIP_SHA_MISMATCH')
        with tempfile.TemporaryDirectory(prefix='nw-v21-qualification-') as d:
            target=Path(d); extract_pinned(data,target)
            result=qualify(target,root,workspace,evidence,a.record_handoff)
        result.update(apiVersion=API, v21_head=V21_HEAD, verified_source_blobs=len(BLOBS),
                      provider_calls=0, native_nf_model_calls_authorized=0, sandbox_attested=False,
                      toolproxy_epoch_lease_attested=False, release='BLOCKED')
        print(json.dumps(result,sort_keys=True)); return 0
    except (Blocked,OSError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as e:
        code=str(e) if isinstance(e,Blocked) else ('REQUIRED_LOCAL_FILE_MISSING' if isinstance(e,FileNotFoundError) else 'HOST_QUALIFICATION_FAILED_INSPECT_LEDGER')
        print('FAIL_CLOSED='+code, file=sys.stderr); return 2

if __name__ == '__main__':
    raise SystemExit(main())
