"""Fixed inert H1/H2 host qualification using the actual shared Win32 engine.

No CLI invocation, credentials, firewall changes, existing ledger, or live
permit. Only unique temporary AppContainer profiles and synthetic ACLs.
"""
import base64
import ctypes as C
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
from nw_native_cli_accounting import require
from nw_native_cli_launch import LaunchPlan, RoleProfile
from nw_native_cli_round_driver import _plain
from nw_windows_pinned_cli_version_probe import fingerprint, ProbeError
from nw_windows_cli_engine import PreparedWindowsBinding, _run_contained

CASES = ('implementer', 'reviewer', 'overflow', 'timeout')
INPUT = b'NW_ENGINE_INPUT_V1'
STREAM_SIZE = 98304
ROLE_DIR = {'implementer': 'claude-config', 'reviewer': 'codex-config'}

COMMON = r"""
$ErrorActionPreference='Stop'
$root=[Environment]::CurrentDirectory
function PathOf($relative) { [IO.Path]::Combine($root,$relative) }
function IsDenied($e) {
    while ($null -ne $e) {
        if ($e -is [System.UnauthorizedAccessException]) { return $true }
        $e=$e.InnerException
    }
    return $false
}
function DenyRead($relative) {
    try { $null=[IO.File]::ReadAllText((PathOf $relative)) }
    catch { if (IsDenied $_.Exception) { return }; throw }
    throw 'UNEXPECTED_READ'
}
function DenyWrite($relative) {
    try { [IO.File]::AppendAllText((PathOf $relative),'FORBIDDEN') }
    catch { if (IsDenied $_.Exception) { return }; throw }
    throw 'UNEXPECTED_WRITE'
}
function CheckText($relative,$expected) {
    if ([IO.File]::ReadAllText((PathOf $relative)) -cne $expected) { throw 'TEXT_MISMATCH' }
}
if ([Console]::In.ReadToEnd() -cne 'NW_ENGINE_INPUT_V1') { exit 31 }
"""
ACCESS = r"""
CheckText 'tests\baseline.txt' 'NW_TEST'
DenyWrite 'tests\baseline.txt'
DenyWrite 'source\unexpected.txt'
foreach ($protected in @('ledger\canary.txt','broker\canary.txt','output\canary.txt')) {
    DenyRead $protected
    DenyWrite $protected
}
"""
ROLE_CODE = {
    'implementer': r"""
CheckText 'source\candidate.txt' 'NW_SOURCE'
[IO.File]::AppendAllText((PathOf 'source\candidate.txt'),'_EDIT')
CheckText 'source\candidate.txt' 'NW_SOURCE_EDIT'
CheckText 'claude-config\canary.txt' 'NW_CLAUDE'
[IO.File]::AppendAllText((PathOf 'claude-config\canary.txt'),'_OWN')
DenyRead 'codex-config\canary.txt'
DenyWrite 'codex-config\canary.txt'
""",
    'reviewer': r"""
CheckText 'source\candidate.txt' 'NW_SOURCE_EDIT'
DenyWrite 'source\candidate.txt'
CheckText 'codex-config\canary.txt' 'NW_CODEX'
[IO.File]::AppendAllText((PathOf 'codex-config\canary.txt'),'_OWN')
DenyRead 'claude-config\canary.txt'
DenyWrite 'claude-config\canary.txt'
""",
}
STREAMS = r"""
$stdout=[Console]::OpenStandardOutput()
$stderr=[Console]::OpenStandardError()
$a=[Text.Encoding]::ASCII.GetBytes(('O'*98304))
$b=[Text.Encoding]::ASCII.GetBytes(('E'*98304))
$stdout.Write($a,0,$a.Length); $stdout.Flush()
$stderr.Write($b,0,$b.Length); $stderr.Flush()
exit 0
"""


def fixture_argv(case):
    require(case in CASES, 'LAB_UNKNOWN_FIXTURE_CASE')
    if case in ROLE_CODE:
        body=ACCESS+ROLE_CODE[case]+STREAMS
    elif case=='overflow':
        body=r"""
[IO.File]::WriteAllText((PathOf 'claude-config\overflow.ready'),'READY')
$a=[Text.Encoding]::ASCII.GetBytes(('X'*131073))
$o=[Console]::OpenStandardOutput(); $o.Write($a,0,$a.Length); $o.Flush()
exit 0
"""
    else:
        body=r"""
[IO.File]::WriteAllText((PathOf 'claude-config\timeout.ready'),'READY')
[Threading.Thread]::Sleep(60000)
exit 0
"""
    encoded=base64.b64encode((COMMON+body).encode('utf-16-le')).decode('ascii')
    return ('-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded)


def system_directory():
    require(os.name=='nt' and C.sizeof(C.c_void_p)==8,'NATIVE_WINDOWS_64BIT_REQUIRED')
    from ctypes import wintypes as W
    api=C.WinDLL('kernel32',use_last_error=True).GetSystemDirectoryW
    api.argtypes=[W.LPWSTR,W.UINT]; api.restype=W.UINT
    buf=C.create_unicode_buffer(32768); n=api(buf,len(buf))
    require(0<n<len(buf),'SYSTEM_DIRECTORY_UNAVAILABLE')
    return Path(buf.value)


def fixture_plan(case, system):
    require(case in CASES,'LAB_UNKNOWN_FIXTURE_CASE')
    role='reviewer' if case=='reviewer' else 'implementer'
    exe=system/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    size=exe.stat().st_size
    return LaunchPlan(role,'fixture-'+case,fingerprint(exe,size),size,'fixture','inert',
                      fixture_argv(case),INPUT,15 if case=='timeout' else 45)


def validate_fixture(case, plan, binding, profile, cwd, stdout, stderr):
    """Independent check on the shared kernel entry. No user-controlled argv."""
    require(case in CASES and type(plan) is LaunchPlan and type(binding) is PreparedWindowsBinding,
            'LAB_FIXTURE_SCHEMA')
    root=Path(cwd)
    require(root.is_absolute() and root.parent==Path(tempfile.gettempdir()).resolve() and
            root.name.startswith('nw-engine-qual-'),'LAB_FIXTURE_TEMP_ROOT_REQUIRED')
    _plain(root,directory=True)
    system=system_directory()
    require(plan==fixture_plan(case,system),'LAB_FIXTURE_FIXED_COMMAND_REQUIRED')
    require(Path(binding.staged_exe)==system/'WindowsPowerShell'/'v1.0'/'powershell.exe' and
            Path(binding.ledger_root)==root/'ledger','LAB_FIXTURE_BINDING_SCOPE')
    require(type(binding.profiles) is tuple and len(binding.profiles)==2 and
            all(type(p) is RoleProfile and p.role in ROLE_DIR and Path(p.config_dir)==root/ROLE_DIR[p.role]
                for p in binding.profiles) and {p.role for p in binding.profiles}==set(ROLE_DIR) and
            len({p.sid for p in binding.profiles})==2,'LAB_FIXTURE_PROFILE_SCOPE')
    require(profile in binding.profiles and profile.role==plan.role and
            Path(binding.scratch_dir)==root/ROLE_DIR[profile.role],'LAB_FIXTURE_ROLE_SCOPE')
    require(Path(stdout)==root/'output'/(case+'.stdout') and Path(stderr)==root/'output'/(case+'.stderr'),
            'LAB_FIXTURE_OUTPUT_SCOPE')


@contextmanager
def temporary_profile(role, root):
    from ctypes import wintypes as W
    U=C.WinDLL('userenv',use_last_error=True); A=C.WinDLL('advapi32',use_last_error=True)
    K=C.WinDLL('kernel32',use_last_error=True); P=C.c_void_p
    def bind(dll,name,result,*args):
        f=getattr(dll,name); f.restype=result; f.argtypes=args; return f
    create=bind(U,'CreateAppContainerProfile',C.c_long,W.LPCWSTR,W.LPCWSTR,W.LPCWSTR,P,W.DWORD,C.POINTER(P))
    delete=bind(U,'DeleteAppContainerProfile',C.c_long,W.LPCWSTR)
    convert=bind(A,'ConvertSidToStringSidW',W.BOOL,P,C.POINTER(W.LPWSTR))
    free=bind(A,'FreeSid',P,P); local_free=bind(K,'LocalFree',P,P)
    name='NoemaForge.NW.'+('Claude' if role=='implementer' else 'Codex')+'.'+uuid.uuid4().hex
    sid=P(); text=W.LPWSTR(); created=False
    try:
        hr=create(name,name,'NoemaForge inert engine fixture',None,0,C.byref(sid))
        require(hr==0,'LAB_FIXTURE_PROFILE_CREATE_'+format(hr & 0xffffffff,'08X'))
        created=True
        require(bool(sid) and bool(convert(sid,C.byref(text))),'LAB_FIXTURE_SID_STRING')
        yield RoleProfile(role,name,text.value,str(root/ROLE_DIR[role]))
    finally:
        if text: local_free(C.cast(text,P))
        if sid: free(sid)
        if created:
            hr=delete(name)
            require(hr==0,'LAB_FIXTURE_PROFILE_CLEANUP_'+name+'_'+format(hr & 0xffffffff,'08X'))


CANARIES = {'source/candidate.txt': b'NW_SOURCE', 'tests/baseline.txt': b'NW_TEST',
            'claude-config/canary.txt': b'NW_CLAUDE', 'codex-config/canary.txt': b'NW_CODEX',
            'ledger/canary.txt': b'NW_LEDGER', 'broker/canary.txt': b'NW_BROKER',
            'output/canary.txt': b'NW_OUTPUT'}


def setup_acl(root, system, profiles):
    icacls=system/'icacls.exe'
    require(icacls.is_file(),'LAB_FIXTURE_ICACLS_MISSING')
    targets={root}|{root/p for p in CANARIES}|{(root/p).parent for p in CANARIES}
    def acl(path,*args):
        require(path in targets,'LAB_FIXTURE_ACL_SCOPE')
        cp=subprocess.run([str(icacls),str(path),*args],cwd=str(root),stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL,timeout=10,check=False,shell=False)
        require(cp.returncode==0,'LAB_FIXTURE_ACL_SETUP_FAILED')
    for p in profiles:
        sid='*'+p.sid
        for rel in ('', 'source', 'tests', 'tests/baseline.txt'):
            acl(root/rel,'/grant',sid+':(RX)')
        acl(root/'source/candidate.txt','/grant',sid+(':(M)' if p.role=='implementer' else ':(RX)'))
        own=root/ROLE_DIR[p.role]
        acl(own,'/grant',sid+':(OI)(CI)(M)')
        acl(own/'canary.txt','/grant',sid+':(M)')
        acl(own,'/setintegritylevel','(OI)(CI)L')
        acl(own/'canary.txt','/setintegritylevel','L')
    acl(root/'source/candidate.txt','/setintegritylevel','L')


def qualify():
    system=system_directory()
    with tempfile.TemporaryDirectory(prefix='nw-engine-qual-') as td:
        root=Path(td).resolve(); _plain(root,directory=True)
        for rel,data in CANARIES.items():
            p=root/rel; p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes(data)
        with temporary_profile('implementer',root) as impl, temporary_profile('reviewer',root) as rev:
            profiles=(impl,rev); setup_acl(root,system,profiles)
            result={}
            for case in CASES:
                plan=fixture_plan(case,system); profile=rev if case=='reviewer' else impl
                binding=PreparedWindowsBinding(profiles,str(system/'WindowsPowerShell'/'v1.0'/'powershell.exe'),
                    profile.config_dir,str(root/'ledger'),*(['0'*64]*5))
                stdout=root/'output'/(case+'.stdout'); stderr=root/'output'/(case+'.stderr')
                try:
                    r=_run_contained(plan,None,None,binding,profile,root,stdout,stderr,fixture_case=case)
                except ValueError as exc:
                    expected={'overflow':'LAB_PROCESS_OUTPUT_LIMIT','timeout':'LAB_PROCESS_TIMEOUT'}.get(case)
                    require(expected is not None and str(exc)==expected,'LAB_FIXTURE_'+case.upper()+'_'+str(exc))
                    require((root/'claude-config'/(case+'.ready')).read_text(encoding='ascii')=='READY',
                            'LAB_FIXTURE_ABORT_CASE_NOT_STARTED')
                    require(not stdout.exists() and not stderr.exists(),'LAB_FIXTURE_ABORT_PUBLISHED_OUTPUT')
                    result[case]='EXPECTED_ABORT_JOB_DRAINED'
                else:
                    require(case in ROLE_CODE and r.exit_code==0 and r.timed_out is False,
                            'LAB_FIXTURE_'+case.upper()+'_EXIT_'+str(r.exit_code))
                    require(stdout.read_bytes()==b'O'*STREAM_SIZE and stderr.read_bytes()==b'E'*STREAM_SIZE,
                            'LAB_FIXTURE_STREAM_DRIFT')
                    result[case]='ROLE_CANARIES_AND_STREAMS_PASS'
            expected=CANARIES|{'source/candidate.txt':b'NW_SOURCE_EDIT',
                               'claude-config/canary.txt':b'NW_CLAUDE_OWN','codex-config/canary.txt':b'NW_CODEX_OWN'}
            require(all((root/p).read_bytes()==v for p,v in expected.items()),'LAB_FIXTURE_PROTECTED_CANARY_DRIFT')
            require(not (root/'source/unexpected.txt').exists(),'LAB_FIXTURE_UNEXPECTED_FILE')
            require(not list((root/'output').glob('*.stdin.tmp')),'LAB_FIXTURE_STDIN_CLEANUP')
    return {'status':'WINDOWS_SHARED_ENGINE_INERT_QUALIFICATION_PASS','cases':result,
            'role_specific_synthetic_acl':True,'job_limits_observed':True,'job_drain_observed':True,
            'separate_stdout_stderr_verified':True,'synthetic_stdin_verified':True,
            'zero_capabilities_verified':True,'protected_canaries_unchanged':True,
            'temporary_profiles_and_scratch_cleaned':True,'network_isolation_tested':False,
            'toolproxy_epoch_lease_attested':False,'real_credentials_tested':False,
            'provider_calls':0,'owner_ledger_modified':False,'sandbox_attested':False,'release':'BLOCKED'}


def main():
    if sys.argv[1:]!=['--qualify']:
        print('FAIL_CLOSED=EXPLICIT_QUALIFY_REQUIRED',file=sys.stderr); return 2
    if os.name!='nt':
        print('FAIL_CLOSED=NATIVE_WINDOWS_REQUIRED',file=sys.stderr); return 2
    try:
        print(json.dumps(qualify(),sort_keys=True));return 0
    except (OSError,ValueError,ProbeError,TypeError,AttributeError,subprocess.TimeoutExpired) as e:
        # Fixed typed reasons only; no raw output or real user paths.
        reason=str(e) if isinstance(e,ValueError) else type(e).__name__
        print('FAIL_CLOSED='+reason[:250],file=sys.stderr);return 2


if __name__=='__main__': raise SystemExit(main())
