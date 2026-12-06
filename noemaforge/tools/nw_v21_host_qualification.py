#!/usr/bin/env python3
"""One-shot Windows V21 handoff/foreground qualification. No provider dispatch.

Uses the existing V21 archive, exact Git blobs and Stage4 ledger. Never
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
