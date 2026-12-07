"""Option A exact-source regression, no model invocation or existing ledger writes.

--fetch-source retrieves only fixed public repository source from the pinned
Git commit. --source-dir uses an existing local snapshot instead, offline.
All source blobs are verified before any test code is imported or executed.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

SOURCE_COMMIT = 'edb761b7335c698f5e92260956fd5f49860b6ac3'
EXPECTED_TESTS = 205
MANIFEST = {
    'noemaforge/tools/nw_native_cli_accounting.py': '027b1417811096e4d15160bf1c6446f41c00f9b1',
    'noemaforge/tools/nw_native_cli_receipts.py': '1411ff00710ed37407ce20cab5906f579a4a48be',
    'noemaforge/tools/nw_native_cli_round_driver.py': '0a88dd1a2f1083fab2739100d2dc9ebf80fc3baa',
    'noemaforge/tools/nw_provider_usage_evidence.py': 'f5041a0a9db89417f99be0b95cdf9f371c7d4eb3',
    'noemaforge/tools/nw_native_cli_launch.py': 'd2dd4658602d8c25afe84aaf9bbf21979a49af2e',
    'noemaforge/tools/nw_native_cli_recovery.py': '8fc537611e3912dfe1983242520e45a32d24f5be',
    'noemaforge/tools/nw_native_cli_transport.py': 'ba9d26326911249373e86889da990c0f0565ac5e',
    'noemaforge/tools/nw_native_cli_streams.py': '2d915c56ba0570cde52977b157e1cf82d2f31b81',
    'noemaforge/tools/nw_windows_cli_engine.py': '9ef8adb52f6ca73681e936b4262237ee5b59a4af',
    'noemaforge/tools/nw_windows_pinned_cli_version_probe.py': '6feb50124481480383371eb8758a5080cb8b8f16',
    'noemaforge/tools/nw_native_cli_grant.py': '3eb87b6b0846c9841dd061168f515420cebd3fa5',
    'noemaforge/tools/nw_native_cli_authority.py': 'd4679488fd435f834d5e5b5f151011668c1a2e8d',
    'noemaforge/tools/nw_continuous_supervisor.py': 'd404de65e8370658cbf3bfb8ca79c146039849ad',
    'noemaforge/tools/nw_ipc_provider_driver.py': '8e4337b125b76bbc2dd91b9505190d1f7ba7b8d7',
    'noemaforge/tools/nw_ipc_execution_bridge.py': '9a9a8e63011d3346e584f93ca3d95bb311261d9d',
    'noemaforge/tools/nw_ipc_execution_gate.py': '6cfac3db9082a48804c01939ef149d42b8190325',
    'noemaforge/tools/nw_native_v385_bridge.py': '31facc069abfa63f727f70ac6d984da487ced6ca',
    'noemaforge/tools/nw_sealed_runner_inventory.py': '5d00905e798fb93b96ab071121b20e3b32b7ffe9',
    'noemaforge/tests/test_nw_native_cli_accounting.py': '75e9c3eae8d6743e1103e9d73d07227b1a795160',
    'noemaforge/tests/test_nw_native_cli_receipts.py': '2c7fb0d8df49f2ef2d937547ab315f4cdf93d581',
    'noemaforge/tests/test_nw_native_cli_round_driver.py': '648390f3a80c88e7b6868efcf228f10afe88d692',
    'noemaforge/tests/test_nw_provider_usage_evidence.py': '09542f2fc62beae878b5368f2f22910c0bb5cc02',
    'noemaforge/tests/test_nw_native_cli_runtime.py': 'dbb99a9c7874131a47acd26ae2c28aa8c56d917f',
    'noemaforge/tests/test_nw_windows_cli_engine.py': '1e4f4b87a726f351c320186dd96c0425137d660b',
    'noemaforge/tests/test_nw_native_cli_grant.py': '9f9c9052ed1ca1041c8c16eaee00b6809a3c74a4',
    'noemaforge/tests/test_nw_native_cli_authority.py': '930ba8f8bc3a5065c351777fc667ad6bc1e2c9b4',
    'noemaforge/tests/test_nw_continuous_supervisor.py': '88688ee2ebce594394ad23c571edd79d343bff3f',
    'noemaforge/tests/test_nw_ipc_provider_driver.py': 'b1cfe389444af49e5a64117d482622e8a2de3c45',
    'noemaforge/tests/test_nw_native_cli_accounting_replay.py': '47b7955be63904b7c962281b0e37922a862f15f7',
    'noemaforge/tests/test_nw_option_a_actual_ledger.py': '47dd5d38c74640f30a9579fc1aace97476d797a6',
    'noemaforge/tools/nw_windows_engine_qualification.py': '263a0454665abd05ebf0433d88f76c97514b2b8f',
    'noemaforge/tests/test_nw_windows_engine_qualification.py': '21af4f7596b2ba790cd00273f40d23a25eb2c8c8',
    'noemaforge/tests/test_nw_windows_engine_cleanup.py': '051cb50c8d2655dcbdac79d8377005e1be7af6fa',
    'noemaforge/tools/nw_windows_native_auth_preflight.py': 'ef5f00b31f77160bee81d49dfab917ae4b14f785',
    'noemaforge/tools/nw_windows_host_evidence.py': '564057651de7e469b83710b5b16ee18bae8c05f7',
    'noemaforge/tests/test_nw_windows_host_evidence.py': '209d123c52f621a717d8ecc5775d743f7233fdd0',
    'noemaforge/tools/nw_host_policy_preview.py': '6d04b33167e6eb701a37b9283a822423ae0cc763',
    'noemaforge/tests/test_nw_host_policy_preview.py': 'e12d434fe44e034e791ac7af4e3c45263bf74644',
    'noemaforge/tools/nw_wfp_plan.py': 'd3b2996ce5a9541a74632663d73eb90a4bcb5eda',
    'noemaforge/tests/test_nw_h3_next.py': 'a2ae917c1f4c057828dca7e4a09296d5f4c22037',
    'noemaforge/tools/nw_h3_deny_qualification.py': 'fe65c83ec61742e3ddcd343f20a7f2fd675c3c48',
    'noemaforge/tests/test_nw_h3_deny_qualification.py': '7f5a1c435358c20ed6e21e9ef7ddfba83c0493fc',
    'noemaforge/tools/nw_h3_packet_qualification.py': 'a8eabeb3e19bdda9d7c715c9fe8e80cd0de32300',
    'noemaforge/tests/test_nw_h3_packet_qualification.py': '82924c4ca0c42272f7e49ee002d7ab98d0cbff6e',
}
MAX_SOURCE_BYTES = 250000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('SOURCE_REDIRECT_FORBIDDEN')


def source_bytes(name, source_dir):
    if source_dir is not None:
        path = source_dir / name
        for p in (path, *path.parents):
            info = p.lstat()
            if p.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('SOURCE_REPARSE_FORBIDDEN')
        if not path.is_file() or path.stat().st_size > MAX_SOURCE_BYTES:
            raise ValueError('SOURCE_FILE_INVALID')
        with path.open('rb') as f:
            return f.read(MAX_SOURCE_BYTES + 1)
    url = 'https://raw.githubusercontent.com/Sinev-Maksim/NoemaForge/' + SOURCE_COMMIT + '/' + name
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(urllib.request.Request(url, headers={'User-Agent':'NoemaForge-Option-A-Regression'}), timeout=15) as f:
        return f.read(MAX_SOURCE_BYTES + 1)

def git_blob(raw):
    return hashlib.sha1(b'blob '+str(len(raw)).encode('ascii')+b'\0'+raw).hexdigest()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--selftest',action='store_true',required=True)
    src=p.add_mutually_exclusive_group(required=True)
    src.add_argument('--source-dir',type=Path)
    src.add_argument('--fetch-source',action='store_true')
    a=p.parse_args()
    if sys.version_info < (3,10):
        print('FAIL_CLOSED=PYTHON_310_REQUIRED',file=sys.stderr);return 2
    try:
        decoded={}
        for name,expected in MANIFEST.items():
            parts=name.split('/')
            if len(parts)!=3 or parts[0]!='noemaforge' or parts[1] not in ('tools','tests') or not re.fullmatch(r'(?:test_)?nw_[a-z0-9_]+\.py',parts[2]):
                raise ValueError('UNSAFE_SOURCE_PATH')
            try:
                raw=source_bytes(name,a.source_dir.absolute() if a.source_dir is not None else None)
            except (OSError,ValueError,urllib.error.URLError) as exc:
                raise ValueError('SOURCE_UNAVAILABLE:'+name+':'+type(exc).__name__) from exc
            if len(raw)>MAX_SOURCE_BYTES or git_blob(raw)!=expected:raise ValueError('SOURCE_GIT_BLOB_DRIFT:'+name)
            compile(raw,name,'exec');decoded[name]=raw
        with tempfile.TemporaryDirectory(prefix='nw-option-a-regression-') as td:
            root=Path(td).resolve()
            for name,raw in decoded.items():
                target=root/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
            # Never inherit provider credentials, Git config/hooks or Python injection.
            isolated=root/'home';isolated.mkdir(); temp=root/'temp';temp.mkdir(); templates=root/'empty_git_templates';templates.mkdir()
            cfg=root/'empty.gitconfig';cfg.write_text('',encoding='ascii')
            env={k:os.environ[k] for k in ('SystemRoot','WINDIR','SystemDrive','PATH','PATHEXT','COMSPEC','LANG') if k in os.environ}
            env.update(HOME=str(isolated),USERPROFILE=str(isolated),APPDATA=str(isolated),LOCALAPPDATA=str(isolated),
                       TEMP=str(temp),TMP=str(temp),TMPDIR=str(temp),GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=str(cfg),
                       GIT_CONFIG_COUNT='0',GIT_TEMPLATE_DIR=str(templates),GIT_TERMINAL_PROMPT='0')
            child=("import json,sys,unittest,io; from pathlib import Path; root=Path(sys.argv[1]); "
                   "sys.path.insert(0,str(root/'noemaforge'/'tools')); "
                   "suite=unittest.defaultTestLoader.discover(str(root/'noemaforge'/'tests'),pattern='test_*.py'); "
                   "result=unittest.TextTestRunner(stream=io.StringIO(),verbosity=0).run(suite); "
                   "print(json.dumps({'tests':result.testsRun,'failures':[(t.id(),s[-1200:]) for t,s in result.failures],"
                   "'errors':[(t.id(),s[-1200:]) for t,s in result.errors],'skips':[(t.id(),s) for t,s in result.skipped]})); "
                   "sys.exit(0 if result.wasSuccessful() else 2)")
            cp=subprocess.run([sys.executable,'-I','-B','-c',child,str(root)],cwd=str(root),env=env,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=240,check=False)
            if len(cp.stdout)>200000 or len(cp.stderr)>200000:raise ValueError('REGRESSION_OUTPUT_LIMIT')
            lines=cp.stdout.decode('utf-8').splitlines()
            if not lines:raise ValueError('REGRESSION_RESULT_MISSING')
            result=json.loads(lines[-1])
            ok=cp.returncode==0 and result['tests']==EXPECTED_TESTS and not any(result[k] for k in ('failures','errors','skips'))
            report={'status':'OPTION_A_PINNED_REGRESSION_PASS' if ok else 'OPTION_A_PINNED_REGRESSION_BLOCKED',
                    'source_commit':SOURCE_COMMIT,'source_fetch_used':a.fetch_source,'verified_git_blobs':len(decoded),'expected_tests':EXPECTED_TESTS,**result,
                    'synthetic_transports_only':True,'owner_ledger_modified':False,'provider_calls':0,
                    'windows_engine_live_enabled':False,'sandbox_attested':False,'release':'BLOCKED'}
            print(json.dumps(report,sort_keys=True));return 0 if ok else 2
    except (ValueError,OSError,UnicodeError,TypeError,KeyError,subprocess.TimeoutExpired) as e:
        print('FAIL_CLOSED='+type(e).__name__+':'+str(e)[:200],file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
