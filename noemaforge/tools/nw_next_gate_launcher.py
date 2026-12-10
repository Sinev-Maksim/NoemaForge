"""Night Watch next gate: pinned local Git source, disposable Windows qualification.

No network fetching, checkout, merge, model invocation, billing, provider login,
production grant, or mutation of the user's repository/working state.
"""
import argparse
import ast
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile

COMMIT='bce9ea63d40636288a7aaa500dd0a49323394bc4'
BASELINE='edb761b7335c698f5e92260956fd5f49860b6ac3'
BASELINE_RUNNER='noemaforge/tools/nw_option_a_full_regression.py'
BASELINE_RUNNER_SHA='504d3437dc54a0f1a39b9636836f24442d4a0e6c'
RUNTIME='noemaforge/src/pipeline_runtime.py'
PATCH='noemaforge/tools/nw_pipeline_lease_atomic.patch'
PATCHED_RUNTIME='41e3a8b25cfcc6fa566901850e21893019bd1f43'
CURRENT={
 'noemaforge/src/noemaforge_version.py':'500380729435b8f8de90977fa03b46a2ad041d99',
 'noemaforge/src/caps.py':'f9cff7429e6c4fcdc9e603f91179c3dace6f5b81',
 'noemaforge/src/epoch.py':'68d4303b353ac158a01cd0594bf721ce10551002',
 RUNTIME:'919c911d672e36bfd77079c9a5a9fd81e5cce32a',
 'noemaforge/src/pipeline_lease_atomic.py':'69ae465a1aeba95a31f4b783ef0ac8239b701092',
 'noemaforge/src/windows_toolproxy_preflight.py':'347dcdd7cc7d8dc1019d7561e49aaa5e3796ecea',
 'noemaforge/src/windows_toolproxy_session.py':'2f38ce86d396bd416a8204e5d3a6ba2eb786ed4f',
 'noemaforge/src/windows_toolproxy_ipc.py':'64b6d368e41b94e2d121e20a9ce60d67ea67f701',
 'noemaforge/src/windows_toolproxy_role_boundary.py':'bed69eac24f1be22253a945815854c0bd5a68fc0',
 'noemaforge/src/windows_toolproxy_canonical_server.py':'f985c4f167a68f8cdb193681345ba399247354bc',
 'noemaforge/src/windows_owner_key_store.py':'b121e72de9a8fa148307ca69eb8896667d392fbb',
 'noemaforge/src/production_ai_contracts.py':'4356433fd232b1c6c24d3761ea060ba527b83796',
 'noemaforge/src/selection_refresh_runtime.py':'d6a65601f879fd86c6f7c7344c109b7c1fb786df',
 'noemaforge/src/platform_paths.py':'ff1f32c740de1906e9aa18a5b042294ea4db4fa3',
 'noemaforge/tests/test_windows_toolproxy_canonical_server.py':'7c0eeeb7be10b508011b1ca2398d2808d297b20b',
 'noemaforge/tests/test_nw_protected_authority.py':'2b06c16b65a69c4265245e3eb3cf994958894d9c',
 PATCH:'b7cb4514dcb109f924e3f527e3bc277c50fbea25',
 'noemaforge/tools/nw_native_cli_authority.py':'673262ca61fb1e0cdfc204bb6cc4dc9830bd4367',
 'noemaforge/tools/nw_h55_product_fixture.py':'16a0dfdd062fc241f64735809fbed40aff7ed316',
 'noemaforge/tools/nw_h54_role_fixture.py':'099ce5dca53bf51b9b9a3b96bd8170d0e9bff574',
 'noemaforge/tools/nw_h5_message_fixture.py':'a6833d141c544d64d3b725a969ca3521aa503d7e',
 'noemaforge/tools/nw_h62_store_qualification.py':'1a12100e9c96a78e2138748b7b9b99fdaa95c213',
 'noemaforge/tests/test_windows_native_toolproxy_ipc.py':'9599c33106b80d18cb1cb934b62ae12f0f043272',
 'noemaforge/tests/test_windows_toolproxy_ipc_h5_hardening.py':'2b59de08dff7b58fd5d922d093064011716dc152',
 'noemaforge/tests/test_windows_toolproxy_role_boundary.py':'708ec4d2c8c22379ce7c2821605e5bf3a714b94e',
}
HELPERS={'nw_next_gate_checks.py': 'bef588961393de5b720aecaf84318d350696801d0623ed34e3053c726fe1ebee', 'nw_next_gate_native.py': 'a87f48eed707eea159d722089b79d5a06981d1d8e63c7a1d1eacd2634460d84e'}
TESTS=['test_nw_protected_authority','test_nw_native_cli_authority','test_windows_toolproxy_canonical_server',
       'test_windows_native_toolproxy_ipc','test_windows_toolproxy_ipc_h5_hardening','test_windows_toolproxy_role_boundary','nw_next_gate_checks']
EXPECTED_TESTS=172
EXPECTED_SKIP=('test_windows_native_toolproxy_ipc.GatingAndStaticTests.test_runtime_platform_mismatch_denied','only meaningful off Windows')
MAX_SOURCE=250000


def need(ok,code):
    if not ok: raise ValueError(code)


def git_blob(raw):
    return hashlib.sha1(b'blob '+str(len(raw)).encode('ascii')+b'\0'+raw).hexdigest()


def path_ok(name):
    return type(name) is str and re.fullmatch(r'noemaforge/(?:src|tools|tests)/[a-zA-Z0-9_]+\.(?:py|patch)',name) is not None


def verify_members():
    with zipfile.ZipFile(sys.argv[0]) as z:
        names=z.namelist();need(len(names)==len(set(names)) and set(names)==set(HELPERS)|{'__main__.py'},'NEXT_ARCHIVE_MEMBERS')
        output={}
        for name,digest in HELPERS.items():
            info=z.getinfo(name);need(info.file_size<=MAX_SOURCE,'NEXT_HELPER_SIZE')
            raw=z.read(name);need(hashlib.sha256(raw).hexdigest()==digest,'NEXT_HELPER_HASH')
            compile(raw,name,'exec');output[name]=raw
        return output


def isolated_env(root):
    home=root/'home';temp=root/'temp';data=root/'data';cfg=root/'empty.ini';gitcfg=root/'empty.gitconfig';templates=root/'empty_git_templates'
    for p in (home,temp,data,templates,home/'AppData'/'Local',home/'AppData'/'Roaming'):p.mkdir(parents=True,exist_ok=True)
    cfg.touch(exist_ok=True);gitcfg.touch(exist_ok=True)
    env={k:os.environ[k] for k in ('SystemRoot','WINDIR','SystemDrive','PATH','PATHEXT','COMSPEC','LANG') if k in os.environ}
    env.update(HOME=str(home),USERPROFILE=str(home),APPDATA=str(home/'AppData'/'Roaming'),LOCALAPPDATA=str(home/'AppData'/'Local'),
               TEMP=str(temp),TMP=str(temp),TMPDIR=str(temp),GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=str(gitcfg),
               GIT_CONFIG_COUNT='0',GIT_TEMPLATE_DIR=str(templates),GIT_TERMINAL_PROMPT='0',GIT_OPTIONAL_LOCKS='0',
               GIT_NO_REPLACE_OBJECTS='1',GIT_NO_LAZY_FETCH='1',NOEMAFORGE_ROOT=str(root/'candidate'/'noemaforge'),
               NOEMAFORGE_DATA_ROOT=str(data),NOEMAFORGE_CONFIG_FILE=str(cfg),NOEMAFORGE_PIPELINE_STATE=str(data/'pipelines'),
               NOEMAFORGE_CONTRACTS_ROOT=str(data/'contracts'))
    return env


def git_read(git,repo,env,*args,limit=MAX_SOURCE):
    # No fetch, no checkout, no shell, no config writes. Missing local objects
    # are an explicit operator prerequisite; run in network-isolated lab.
    cp=subprocess.run([git,'--no-replace-objects','-C',str(repo),*args],env=env,
                      stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20,check=False)
    need(cp.returncode==0,'NEXT_LOCAL_GIT_OBJECT_UNAVAILABLE:'+str(args[-1]))
    need(len(cp.stdout)<=limit,'NEXT_GIT_OUTPUT_LIMIT')
    return cp.stdout


def blob_reader(git,repo,env):
    def read(digest):
        need(type(digest) is str and re.fullmatch('[0-9a-f]{40}',digest) is not None,'NEXT_BLOB_ID')
        raw=git_read(git,repo,env,'cat-file','blob',digest)
        need(git_blob(raw)==digest,'NEXT_BLOB_MISMATCH:'+digest)
        return raw
    return read


def baseline_manifest(raw):
    tree=ast.parse(raw)
    values={}
    for n in tree.body:
        if isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name) and n.targets[0].id in ('SOURCE_COMMIT','EXPECTED_TESTS','MANIFEST'):
            name=n.targets[0].id;need(name not in values,'NEXT_BASELINE_MANIFEST_DUPLICATE');values[name]=ast.literal_eval(n.value)
    need(values.get('SOURCE_COMMIT')==BASELINE and values.get('EXPECTED_TESTS')==205,'NEXT_BASELINE_CONTRACT')
    manifest=values.get('MANIFEST');need(type(manifest) is dict and len(manifest)==44,'NEXT_BASELINE_MANIFEST_SIZE')
    need(all(path_ok(k) and type(v) is str and re.fullmatch('[0-9a-f]{40}',v) for k,v in manifest.items()),'NEXT_BASELINE_MANIFEST_INVALID')
    return manifest


def apply_exact_patch(raw,patch):
    lines=raw.splitlines(keepends=True);diff=patch.splitlines(keepends=True)
    expected=[b'diff --git a/noemaforge/src/pipeline_runtime.py b/noemaforge/src/pipeline_runtime.py\n',
              b'index 919c911d672e..41e3a8b25cfc 100644\n',
              b'--- a/noemaforge/src/pipeline_runtime.py\n',b'+++ b/noemaforge/src/pipeline_runtime.py\n']
    need(diff[:4]==expected,'NEXT_PATCH_HEADER')
    output=[];pos=0;i=4;hunks=0
    while i<len(diff):
        match=re.fullmatch(rb'@@ -(\d+),(\d+) \+(\d+),(\d+) @@\n',diff[i]);need(match is not None,'NEXT_PATCH_HUNK')
        old_start,old_count,new_start,new_count=map(int,match.groups());i+=1;hunks+=1
        start=old_start-1;need(pos<=start<=len(lines),'NEXT_PATCH_POSITION');output.extend(lines[pos:start]);pos=start
        need(len(output)==new_start-1,'NEXT_PATCH_NEW_POSITION')
        old_seen=new_seen=0
        while i<len(diff) and not diff[i].startswith(b'@@ '):
            mark,value=diff[i][:1],diff[i][1:];i+=1
            need(mark in (b' ',b'-',b'+'),'NEXT_PATCH_LINE')
            if mark in (b' ',b'-'):
                need(pos<len(lines) and lines[pos]==value,'NEXT_PATCH_CONTEXT');pos+=1;old_seen+=1
            if mark in (b' ',b'+'):output.append(value);new_seen+=1
        need((old_seen,new_seen)==(old_count,new_count),'NEXT_PATCH_COUNTS')
    need(hunks==2,'NEXT_PATCH_HUNK_COUNT')
    output.extend(lines[pos:]);return b''.join(output)


def materialize(root,manifest,read):
    for name,digest in manifest.items():
        need(path_ok(name),'NEXT_SOURCE_PATH')
        raw=read(digest)
        if name.endswith('.py'):compile(raw,name,'exec')
        target=root/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
        need(git_blob(target.read_bytes())==digest,'NEXT_SOURCE_READBACK')


def run_json(cmd,*,cwd,env,timeout):
    cp=subprocess.run(cmd,cwd=str(cwd),env=env,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=timeout,check=False)
    need(len(cp.stdout)<=400000 and len(cp.stderr)<=400000,'NEXT_CHILD_OUTPUT_LIMIT')
    lines=cp.stdout.decode('utf-8',errors='strict').splitlines()
    if not lines:
        return {'status':'CHILD_RESULT_MISSING','exit_code':cp.returncode,'stderr_tail':cp.stderr.decode('utf-8',errors='replace')[-600:]}
    try:out=json.loads(lines[-1])
    except (ValueError,TypeError):return {'status':'CHILD_RESULT_INVALID','exit_code':cp.returncode,'stderr_tail':cp.stderr.decode('utf-8',errors='replace')[-600:]}
    need(type(out) is dict,'NEXT_CHILD_RESULT_TYPE');out['exit_code']=cp.returncode;return out


def candidate_tests(root,env):
    child="""import json,sys,unittest,io
from pathlib import Path
root=Path(sys.argv[1]);sys.path[:0]=[str(root/'noemaforge'/d) for d in ('src','tools','tests')]+[str(root)]
suite=unittest.defaultTestLoader.loadTestsFromNames(json.loads(sys.argv[2]))
r=unittest.TextTestRunner(stream=io.StringIO(),verbosity=0).run(suite)
print(json.dumps({'tests':r.testsRun,'failures':[(t.id(),s[-700:]) for t,s in r.failures],'errors':[(t.id(),s[-700:]) for t,s in r.errors],'skips':[(t.id(),s) for t,s in r.skipped]},sort_keys=True))
sys.exit(0 if r.wasSuccessful() else 2)
"""
    result=run_json([sys.executable,'-I','-B','-c',child,str(root),json.dumps(TESTS)],cwd=root,env=env,timeout=180)
    result['status']='NEXT_EXACT_CANDIDATE_TESTS_PASS' if (result.get('exit_code')==0 and result.get('tests')==EXPECTED_TESTS and not result.get('failures') and not result.get('errors') and result.get('skips')==[list(EXPECTED_SKIP)]) else 'NEXT_EXACT_CANDIDATE_TESTS_BLOCKED'
    return result


def native_run(root,env,run_id,approval):
    child="""import json,sys
from pathlib import Path
root=Path(sys.argv[1]);sys.path[:0]=[str(root/'noemaforge'/d) for d in ('src','tools','tests')]+[str(root)]
import nw_next_gate_native as q
r=q.qualify(run_id=sys.argv[2],approval=sys.argv[3]);print(json.dumps(r,sort_keys=True))
sys.exit(0 if r['status']=='NW_COMBINED_NATIVE_DIAGNOSTIC_PASS' else 2)
"""
    return run_json([sys.executable,'-I','-B','-c',child,str(root),run_id,approval],cwd=root,env=env,timeout=150)


def selftest():
    verify_members()
    assert git_blob(b'hello\n')=='ce013625030ba8dba906f756967f9e9ca394464a'
    assert path_ok('noemaforge/src/a.py') and not path_ok('noemaforge/src/../a.py')
    # Two strict patch hunks exercise count, placement, context, line endings.
    original=b'a\nb\nc\nd\n';header=b'diff --git a/noemaforge/src/pipeline_runtime.py b/noemaforge/src/pipeline_runtime.py\nindex 919c911d672e..41e3a8b25cfc 100644\n--- a/noemaforge/src/pipeline_runtime.py\n+++ b/noemaforge/src/pipeline_runtime.py\n'
    patch=header+b'@@ -1,2 +1,2 @@\n a\n-b\n+B\n@@ -3,2 +3,3 @@\n c\n-d\n+D\n+E\n'
    assert apply_exact_patch(original,patch)==b'a\nB\nc\nD\nE\n'
    for broken in (patch.replace(b'-b\n',b'-x\n'),patch.replace(b'+3,3',b'+3,4'),patch.replace(b'@@ -3,2',b'@@ -2,2')):
        try:apply_exact_patch(original,broken)
        except ValueError:pass
        else:raise AssertionError('bad patch accepted')
    with tempfile.TemporaryDirectory() as td:
        root=Path(td).resolve();env=isolated_env(root);git=shutil.which('git')
        need(git is not None,'NEXT_GIT_REQUIRED')
        repo=root/'fixture';repo.mkdir()
        subprocess.run([git,'init','--quiet',str(repo)],env=env,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10)
        raw=b'hello\n';digest=subprocess.run([git,'-C',str(repo),'hash-object','-w','--stdin'],input=raw,env=env,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=10).stdout.decode().strip()
        assert blob_reader(git,repo,env)(digest)==raw
        try:blob_reader(git,repo,env)('0'*40)
        except ValueError:pass
        else:raise AssertionError('unknown object accepted')
        assert 'OPENAI_API_KEY' not in env and 'ANTHROPIC_API_KEY' not in env
    print(json.dumps({'status':'NEXT_GATE_PACKAGING_SELFTEST_PASS','checks':['member_hashes','blob_identity','path_scope','strict_two_hunk_patch','three_bad_patch_refusals','local_git_blob_read','missing_blob_refused','environment_allowlist'],'provider_calls':0,'release':'BLOCKED'},sort_keys=True));return 0


def main():
    parser=argparse.ArgumentParser(description=__doc__);mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--selftest',action='store_true');mode.add_argument('--repo',type=Path,help='Existing local clone containing the pinned commit; no fetch will be attempted')
    args=parser.parse_args()
    if args.selftest:return selftest()
    report={'status':'NW_NEXT_GATE_BLOCKED','candidate_commit':COMMIT,'baseline_commit':BASELINE,'provider_calls':0,'owner_grant_issued':False,'release':'BLOCKED','working_tree_modified':False,'runtime_patch_applied_to_repository':False,'h54':'NOT_REPEATED','h62_store_matrix':'NOT_REPEATED'}
    root=None;clean=False
    try:
        helpers=verify_members();need(sys.platform=='win32' and ctypes.sizeof(ctypes.c_void_p)==8 and not ctypes.windll.shell32.IsUserAnAdmin(),'NEXT_NON_ELEVATED_WINDOWS64_REQUIRED')
        git=shutil.which('git');need(git is not None,'NEXT_GIT_REQUIRED');repo=args.repo.resolve(strict=True);need(repo.is_dir(),'NEXT_REPO_REQUIRED')
        root=Path(tempfile.mkdtemp(prefix='nw-next-gate-')).resolve();env=isolated_env(root)
        need(git_read(git,repo,env,'cat-file','-t',COMMIT,limit=64).strip()==b'commit','NEXT_COMMIT_UNAVAILABLE')
        need(git_read(git,repo,env,'cat-file','-t',BASELINE,limit=64).strip()==b'commit','NEXT_BASELINE_UNAVAILABLE')
        read=blob_reader(git,repo,env);runner=read(BASELINE_RUNNER_SHA);manifest=baseline_manifest(runner)
        baseline=root/'baseline';candidate=root/'candidate';materialize(baseline,manifest,read)
        target=baseline/BASELINE_RUNNER;target.write_bytes(runner);compile(runner,BASELINE_RUNNER,'exec')
        print('BASELINE: 205 pinned tests (no models).',flush=True)
        report['baseline']=run_json([sys.executable,'-I','-B',str(target),'--selftest','--source-dir',str(baseline)],cwd=baseline,env=env,timeout=300)
        # For unchanged dependencies use exact historical pins; overlay only
        # reviewed current blobs, never a working tree or ambient imports.
        merged={**manifest,**CURRENT};materialize(candidate,merged,read)
        patched=apply_exact_patch((candidate/RUNTIME).read_bytes(),(candidate/PATCH).read_bytes())
        need(git_blob(patched)==PATCHED_RUNTIME,'NEXT_PATCH_RESULT_BLOB');compile(patched,RUNTIME,'exec');(candidate/RUNTIME).write_bytes(patched)
        report['patched_runtime']={'blob':git_blob(patched),'compiled':True,'temporary_copy_only':True}
        for name,raw in helpers.items():(candidate/name).write_bytes(raw)
        report['verified_baseline_files']=len(manifest);report['verified_candidate_files']=len(merged)
        print('CANDIDATE: exact authority, canonical IPC and full lease CLI tests.',flush=True)
        report['candidate']=candidate_tests(candidate,env)
        need(report['baseline'].get('status')=='OPTION_A_PINNED_REGRESSION_PASS' and report['baseline'].get('exit_code')==0,'NEXT_BASELINE_BLOCKED')
        need(report['candidate']['status']=='NEXT_EXACT_CANDIDATE_TESTS_PASS','NEXT_CANDIDATE_BLOCKED')
        # One consent for both new native phases. Construct the exact same plan
        # as the pinned fixture without importing unverified code in the parent.
        run_id=uuid.uuid4().hex;roles={r:{'moniker':'NoemaForge.NW.H55.'+r+'.'+run_id,
            'address':'\\\\.\\pipe\\NoemaForge_ToolProxyIpc_'+hashlib.sha256((run_id+':'+r).encode('ascii')).hexdigest()[:32]} for r in ('implementer','reviewer')}
        plan={'operation':'DISPOSABLE_H5_CANONICAL_AND_H6_PROTECTED_AUTHORITY','run_id':run_id,'roles':roles,'lease_count':1,'key_count':1,'synthetic_grant_only':True,'provider_calls':0,'real_grant':False}
        approval=hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode('ascii')).hexdigest()
        print(json.dumps({'plan':plan,'approval_sha256':approval},sort_keys=True),flush=True)
        try:consent=input('Type exactly APPLY '+approval+'\n> ')
        except (EOFError,KeyboardInterrupt):consent=''
        need(consent=='APPLY '+approval,'NEXT_APPROVAL_NOT_GRANTED')
        print('NATIVE: one temporary key, one temporary lease, two disposable roles.',flush=True)
        report['native']=native_run(candidate,env,run_id,approval)
        clean=report['native'].get('scratch_cleanup_verified') is True and isinstance(report['native'].get('h5'),dict) and report['native']['h5'].get('cleanup_verified') is True
        need(report['native'].get('status')=='NW_COMBINED_NATIVE_DIAGNOSTIC_PASS' and report['native'].get('exit_code')==0 and clean,'NEXT_NATIVE_BLOCKED')
        report['status']='NW_NEXT_GATE_PASS'
    except (OSError,ValueError,TypeError,KeyError,UnicodeError,subprocess.TimeoutExpired,zipfile.BadZipFile) as exc:
        report['error']=str(exc)[:240] if isinstance(exc,ValueError) and str(exc).startswith('NEXT_') else type(exc).__name__
    finally:
        # Retain scratch on ANY failed gate; never erase an uncertain profile
        # cleanup journal. The successful path removes only our own new root.
        if root is not None and report['status']=='NW_NEXT_GATE_PASS' and clean:
            try:shutil.rmtree(root);report['scratch_removed']=True
            except OSError:report['status']='NW_NEXT_GATE_BLOCKED';report['error']='NEXT_PARENT_CLEANUP';report['retained_scratch']=str(root)
        elif root is not None:report['retained_scratch']=str(root)
        print(json.dumps(report,sort_keys=True))
    return 0 if report['status']=='NW_NEXT_GATE_PASS' else 2


if __name__=='__main__':raise SystemExit(main())
