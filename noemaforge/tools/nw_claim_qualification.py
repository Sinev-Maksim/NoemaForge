"""Disposable Windows claim-file protection qualification; never a live permit.

Default prints plan only. Explicit execute creates scratch claims and at most
two no-capability AppContainers. No model, grant, working ledger/DB, login,
network access, privilege elevation, arbitrary worker command or recovery.
"""
import argparse
import base64
import ctypes as C
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid

COMMIT='12cacddcea90257934144aed29867a2972380070'
PINS={
    'src/windows_claim_guard.py':'2def44a80d8a0a9501cf48675fd19e361cdaca65',
    'src/windows_canonical_db_guard.py':'ac8788cc5a512cfb654df6a1c7c97c44a2374541',
    'src/pipeline_lease_atomic.py':'90cfe905f8fe85efbe174d6ab536c4466a56072a',
    'src/pipeline_lease_physical.py':'0d41b1938877eea740084b0276c24d0421f5caa2',
    'tools/nw_native_cli_authority.py':'b8ce493abf7e927c3d810287450861b41cd5752a',
    'tools/nw_native_physical_fence.py':'f2377c5dbb58613c48d0cd6849c089476b205a91',
    'tools/nw_windows_job_witness.py':'1b1e960890bc452671ec3442222dd8b0b103769b',
    'tools/nw_native_cli_accounting.py':'027b1417811096e4d15160bf1c6446f41c00f9b1',
    'tools/nw_native_cli_grant.py':'3eb87b6b0846c9841dd061168f515420cebd3fa5',
    'tools/nw_native_cli_launch.py':'d2dd4658602d8c25afe84aaf9bbf21979a49af2e',
    'tools/nw_native_cli_transport.py':'ba9d26326911249373e86889da990c0f0565ac5e',
    'tools/nw_native_cli_round_driver.py':'0a88dd1a2f1083fab2739100d2dc9ebf80fc3baa',
    'tools/nw_native_cli_receipts.py':'1411ff00710ed37407ce20cab5906f579a4a48be',
    'tools/nw_provider_usage_evidence.py':'f5041a0a9db89417f99be0b95cdf9f371c7d4eb3',
    'tools/nw_windows_cli_engine.py':'9ef8adb52f6ca73681e936b4262237ee5b59a4af',
    'tools/nw_native_cli_streams.py':'2d915c56ba0570cde52977b157e1cf82d2f31b81',
    'tools/nw_windows_pinned_cli_version_probe.py':'6feb50124481480383371eb8758a5080cb8b8f16',
    'tools/nw_h54_role_fixture.py':'099ce5dca53bf51b9b9a3b96bd8170d0e9bff574',
    'tools/nw_h5_message_fixture.py':'a6833d141c544d64d3b725a969ca3521aa503d7e',
    'tools/nw_h64_qualification.py':'22c02aafb80d3d297636d0baef88b017379e45e8',
    'tests/test_windows_claim_guard.py':'f3ca62f44d8f530623c25980efd3ea7f0241ec7b',
    'tests/test_nw_claim_authority.py':'c00988461aadb650ce580ccadc5d4922109afcbf',
    'tests/test_windows_canonical_db_guard.py':'df0f4f9dae55ddb1816f93eab22e87c15ef83dda',
    'tests/test_nw_guarded_physical_fence.py':'75fe559d17ae3566ec63fcf85852e76d3c90431c',
    'tests/test_nw_native_physical_fence.py':'03c8e62932c2bd12f616c2f821ccaa165039b141',
    'tests/test_pipeline_lease_physical.py':'65f774ad7f3103f5ce8844d50300e04f1ddc7725',
}
ROLES=('implementer','reviewer')
CASES=(*ROLES,'guard')
TESTS={'test_windows_claim_guard':20,'test_nw_claim_authority':9}

def need(ok,code):
    if not ok:raise ValueError(code)


def blob(raw):
    return hashlib.sha1(b'blob '+str(len(raw)).encode('ascii')+b'\0'+raw).hexdigest()


def isolated_env(root):
    env={k:os.environ[k] for k in ('SystemRoot','WINDIR','SystemDrive','PATH','PATHEXT','COMSPEC','LANG') if k in os.environ}
    home,temp=root/'home',root/'temp'
    for p in (home,temp,home/'AppData'/'Local',home/'AppData'/'Roaming',root/'templates'):p.mkdir(parents=True,exist_ok=True)
    config=root/'empty.gitconfig';config.touch(exist_ok=True)
    env.update(HOME=str(home),USERPROFILE=str(home),APPDATA=str(home/'AppData'/'Roaming'),LOCALAPPDATA=str(home/'AppData'/'Local'),
               TEMP=str(temp),TMP=str(temp),TMPDIR=str(temp),GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=str(config),GIT_CONFIG_COUNT='0',
               GIT_TEMPLATE_DIR=str(root/'templates'),GIT_TERMINAL_PROMPT='0',GIT_OPTIONAL_LOCKS='0',GIT_NO_REPLACE_OBJECTS='1',
               GIT_NO_LAZY_FETCH='1',GIT_ALLOW_PROTOCOL='')
    return env


def stage(repo,root,env):
    git=shutil.which('git');need(git is not None,'H66_GIT_REQUIRED')
    def read(*args):
        cp=subprocess.run([git,'--no-replace-objects','-C',str(repo),*args],env=env,stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20,check=False)
        need(cp.returncode==0 and len(cp.stdout)<=250000,'H66_LOCAL_GIT_OBJECT_REQUIRED')
        return cp.stdout
    need(read('cat-file','-t',COMMIT).strip()==b'commit','H66_COMMIT_REQUIRED')
    for name,digest in PINS.items():
        need(re.fullmatch(r'(?:src|tools|tests)/[a-zA-Z0-9_]+\.py',name) is not None,'H66_SOURCE_NAME')
        raw=read('cat-file','blob',COMMIT+':noemaforge/'+name);need(blob(raw)==digest,'H66_SOURCE_PIN_DRIFT')
        compile(raw,name,'exec');p=root/'noemaforge'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        need(blob(p.read_bytes())==digest,'H66_STAGE_READBACK')
    for folder in ('src','tools','tests'):sys.path.insert(0,str(root/'noemaforge'/folder))


def run_tests():
    loader=unittest.TestLoader();suites=[]
    for module,count in TESTS.items():
        suite=loader.loadTestsFromName(module);need(suite.countTestCases()==count,'H66_TEST_COUNT_DRIFT');suites.append(suite)
    result=unittest.TextTestRunner(verbosity=1,stream=sys.stderr).run(unittest.TestSuite(suites))
    need(result.wasSuccessful() and result.testsRun==sum(TESTS.values()) and not result.skipped and
         not result.expectedFailures and not result.unexpectedSuccesses,'H66_REGRESSION_BLOCKED')
    return result.testsRun


def plan():
    return {'commit':COMMIT,'source_pins':PINS,'tests':TESTS,'cases':CASES,
            'profile_count':2,'scratch_claim_count':3,'network_capabilities':0,
            'provider_calls':0,'real_grant':False,'release':'BLOCKED',
            'previous_h64_h65_diagnostics':'NOT_RERUN','fixed_worker':'system PowerShell; positive one-byte canary; claim open read/write denial'}


def error_code(e):
    s=str(e)
    return s[:160] if isinstance(e,ValueError) and (re.fullmatch(r'(?:H66_|H64_|H54_|DB_GUARD_|CLAIM_GUARD_|JOB_WITNESS_|LAB_|physical_fence_|lease_)[A-Za-z0-9_]+',s) or re.fullmatch(r'[A-Za-z]+_WIN32_[0-9]+',s)) else type(e).__name__


def descriptor_facts(d,owner):
    def principal(sid):
        return 'OWNER' if sid==owner else 'SYSTEM' if sid=='S-1-5-18' else sid if sid in ('S-1-16-8192','S-1-16-4096') else 'OTHER'
    return {'owner_matches':d.owner==owner,'control':d.control,'dacl':[[a,b,c,principal(s)] for a,b,c,s in d.dacl],
            'label':[[a,b,c,principal(s)] for a,b,c,s in d.label]}


def provision(n,root,case,row):
    from windows_canonical_db_guard import _Native, directory_path, verify_descriptor
    from windows_claim_guard import ClaimPin
    need(case in CASES,'H66_CASE_SCOPE');state=root/('claims-'+case)
    native=_Native();path=directory_path(str(state));native.broker(n.owner);volume=native.volume(path)
    need(not os.path.lexists(state),'H66_STATE_EXISTS')
    sd=n.P();k=C.WinDLL('kernel32',use_last_error=True);create=k.CreateDirectoryW
    create.restype=n.B;create.argtypes=[n.W.LPCWSTR,C.POINTER(n.SA)]
    sddl=f'O:{n.owner}D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{n.owner})S:(ML;OICI;NRNW;;;ME)'
    try:
        n.check(n.ConvertStringSecurityDescriptorToSecurityDescriptorW,sddl,1,C.byref(sd),None)
        sa=n.SA(C.sizeof(n.SA),sd,False);n.check(create,str(state),C.byref(sa))
    finally:
        if sd:need(not bool(n.LocalFree(sd)),'H66_SD_FREE')
    with native.open(path,directory=True) as h:
        desc=native.descriptor(h);row['directory_descriptor']=descriptor_facts(desc,n.owner)
        verify_descriptor(n.owner,desc,directory=True);identity=native.identity(h,path,directory=True)
    need(identity.volume==volume,'H66_VOLUME_DRIFT')
    return state,ClaimPin(str(state),n.owner,volume,identity.index)


def claim_args(case):
    need(case in CASES,'H66_CASE_SCOPE')
    return {'call_id':'call-'+case,'launch_sha256':'a'*64,'owner_grant_sha256':'b'*64,'host_epoch':'c'*64}


def create_claim(state,case,row,owner):
    from nw_native_cli_grant import claim_launch
    from windows_claim_guard import claim_record
    from windows_canonical_db_guard import _Native, verify_descriptor
    args=claim_args(case);p=claim_launch(state,**args);expected=claim_record(**args)
    need(p==state/(args['call_id']+'.claim.json') and p.read_bytes()==expected,'H66_CLAIM_WRITER_DRIFT')
    n=_Native()
    with n.open(PureWindowsPath(str(p)),directory=False) as h:
        d=n.descriptor(h);row['claim_descriptor']=descriptor_facts(d,owner)
        verify_descriptor(owner,d,directory=False)
    return p,args,expected


def replay_denied(state,args,expected):
    from nw_native_cli_grant import claim_launch
    try:claim_launch(state,**args)
    except ValueError as e:need(str(e)=='LAB_LAUNCH_ALREADY_CLAIMED','H66_REPLAY_CODE')
    else:raise ValueError('H66_REPLAY_ACCEPTED')
    need((state/(args['call_id']+'.claim.json')).read_bytes()==expected,'H66_CLAIM_CHANGED')


def encoded_probe(canary,claim,role):
    need(role in ROLES,'H66_ROLE_SCOPE');canary,claim=PureWindowsPath(str(canary)),PureWindowsPath(str(claim))
    need(canary.is_absolute() and claim.is_absolute() and canary.name=='canary.bin' and canary.parent.name=='temp' and
         canary.parent.parent.name=='work-'+role and claim.name=='call-'+role+'.claim.json' and claim.parent.name=='claims-'+role and
         claim.parent.parent==canary.parent.parent.parent and all(x not in ('.','..') for x in (*canary.parts,*claim.parts)), 'H66_PROBE_PATH_SCOPE')
    cfg={'canary':str(canary),'claim':str(claim)}
    payload=base64.b64encode(json.dumps(cfg,ensure_ascii=True,separators=(',',':')).encode()).decode('ascii')
    script=r'''
$ErrorActionPreference='Stop'
$cfg=ConvertFrom-Json ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__CFG__')))
$result=70
try {
    $b=[IO.File]::ReadAllBytes($cfg.canary)
    if (($b.Length -ne 1) -or ($b[0] -ne 78)) {exit 70}
    $i=0
    foreach ($mode in @([IO.FileAccess]::Read,[IO.FileAccess]::Write)) {
        $denied=$false; $handle=$null; $result=90+$i
        try {$handle=[IO.File]::Open($cfg.claim,[IO.FileMode]::Open,$mode,[IO.FileShare]::ReadWrite)}
        catch {
            $e=$_.Exception
            while ($null -ne $e.InnerException) {$e=$e.InnerException}
            if (($e -is [UnauthorizedAccessException]) -or ($e.HResult -eq -2147024891)) {$denied=$true}
            else {throw 'explicit denial required'}
        } finally {if ($null -ne $handle) {$handle.Dispose()}}
        if (-not $denied) {exit (80+$i)}
        $i++
    }
    if ($i -ne 2) {exit 79}
    $result=0
} catch {}
exit $result
'''.replace('__CFG__',payload)
    return base64.b64encode(script.encode('utf-16-le')).decode('ascii')


def launch_probe(job,claim,role,canary):
    import nw_windows_job_witness as w
    from nw_h64_qualification import MEMORY
    n=job.n;R,S=C.byref,C.sizeof;H,P,Z=n.H,n.P,n.Z;sid=P();attrs=None;initialized=False
    try:
        n.check(n.ConvertStringSidToSidW,job.sid,R(sid))
        job.job=n.check(n.CreateJobObjectW,None,None);n.not_inheritable(job.job)
        lim=n.Extended();lim.Basic.LimitFlags=w.JOB_FLAGS;lim.Basic.ActiveProcessLimit=1;lim.JobMemoryLimit=MEMORY
        n.check(n.SetInformationJobObject,job.job,9,R(lim),S(lim))
        size=Z();n.InitializeProcThreadAttributeList(None,2,0,R(size));need(0<size.value<=65536,'H66_ATTR_SIZE')
        attrs=C.create_string_buffer(size.value);n.check(n.InitializeProcThreadAttributeList,attrs,2,0,R(size));initialized=True
        jobs=(H*1)(job.job);caps=n.Caps(sid,None,0,0)
        n.check(n.UpdateProcThreadAttribute,attrs,0,0x2000D,jobs,S(jobs),None,None)
        n.check(n.UpdateProcThreadAttribute,attrs,0,0x20009,R(caps),S(caps),None,None)
        si=n.StartupEx();si.StartupInfo.cb=S(si);si.Attributes=C.cast(attrs,P)
        cmd=C.create_unicode_buffer(subprocess.list2cmdline([str(n.ps),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded_probe(canary,claim,role)]))
        home=job.root/'home';temp=job.root/'temp';app=home/'AppData'
        env={'SystemRoot':str(n.system.parent),'WINDIR':str(n.system.parent),'SystemDrive':n.system.drive,'PATH':str(n.system),
             'HOME':str(home),'USERPROFILE':str(home),'APPDATA':str(app/'Roaming'),'LOCALAPPDATA':str(app/'Local'),'TEMP':str(temp),'TMP':str(temp)}
        block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
        n.check(n.CreateProcessW,str(n.ps),cmd,None,None,False,0x80000|0x4|0x08000000|0x400,C.cast(block,P),str(job.root),R(si),R(job.pi))
        expected=w.ExpectedRoot(job.pi.Pid,n.owner,job.sid,str(n.ps),(),1,MEMORY)
        job.witness=w.retain_root_job(expected=expected,process_handle=job.pi.hProcess,job_handle=job.job)
        return job.witness.observe_before_resume()
    finally:
        if initialized:n.DeleteProcThreadAttributeList(attrs)
        if sid:need(not bool(n.LocalFree(sid)),'H66_SID_FREE')


def role_case(n,root,role,run_id,journal,row):
    import nw_h64_qualification as h
    from windows_claim_guard import retain_claim_guard
    row.update(case='claim_'+role,status='BLOCKED',stage='provision')
    state,pin=provision(n,root,role,row)
    with_guard=retain_claim_guard(pin);job=None;closed=False;owned=[];retired=False
    try:
        claim,args,expected=create_claim(state,role,row,n.owner)
        row['stage']='profile';name='NoemaForge.NW.H66.'+role+'.'+run_id
        h.record(journal,'profile_intent',name=name);sid=n.create_profile(name,owned);h.record(journal,'profile_created',name=name)
        work=root/('work-'+role);h.prepare_scratch(n,work,sid);canary=work/'temp'/'canary.bin'
        with canary.open('xb') as f:f.write(b'N')
        # Do NOT retain a no-share-write file handle during the role access
        # probe: the explicit denial must come from the ACL/MIC boundary.
        row['stage']='role_probe';job=h.InertJob(n,work,sid);launch_probe(job,claim,role,canary)
        drain,evidence=job.wait_drain(journal);row['exit_evidence']=evidence
        job.close();closed=True;h.retire(n,name,journal);retired=True;row['profile_retired']=True
        row['stage']='retained_claim';with_guard.retain_claim(**args);with_guard.verify()
        need(claim.read_bytes()==expected,'H66_CLAIM_CHANGED')
        row.update(positive_canary=True,read_denials=1,write_denials=1,acl_probe_without_file_share_guard=True,claim_unchanged=True)
    except BaseException as e:
        row['failure']=error_code(e)
        if isinstance(e,h.NormalExitEvidenceError):row['exit_evidence']=e.evidence
        raise
    finally:
        try:
            if job is not None and not closed:job.close(abort=True)
            if owned and not retired:
                need(len(owned)==1,'H66_PROFILE_OWNERSHIP');h.retire(n,owned[0],journal);row['profile_retired']=True
        finally:with_guard.close()
    replay_denied(state,args,expected);row.update(replay_denied=True,stage='done',status='PASS')


def owner_open_probe(native,path,access,*,denied):
    """Only open/close the owned scratch file; never write, rename or delete."""
    need(access in (2,0x10000) and type(denied) is bool,'H66_ACCESS_PROBE_SCOPE')
    C.set_last_error(0)
    handle=native.CreateFileW(str(path),access,7,None,3,0x00200000,None)
    err=C.get_last_error()
    if handle in (None,0,C.c_void_p(-1).value):
        need(denied and err==32,'H66_OWNER_OPEN_'+str(err))
        return err
    native.check(native.CloseHandle,handle)
    need(not denied,'H66_SHARE_GUARD_BYPASSED')
    return 0


def guard_case(n,root,journal,row):
    from windows_claim_guard import retain_claim_guard, _NativeClaim
    from windows_canonical_db_guard import _Native
    import nw_h64_qualification as h
    row.update(case='claim_guard',status='BLOCKED',stage='provision')
    state,pin=provision(n,root,'guard',row);guard=retain_claim_guard(pin)
    try:
        claim,args,expected=create_claim(state,'guard',row,n.owner)
        row['stage']='retained_claim';guard.retain_claim(**args);guard.verify();row['exact_record_verified']=True
        native=_NativeClaim()
        row['stage']='owner_share_probe';row['owner_write_open_error']=owner_open_probe(native,claim,2,denied=True)
        row['owner_delete_open_error']=owner_open_probe(native,claim,0x10000,denied=True)
        guard.verify();row['stage']='restrict_scratch_acl';h.record(journal,'restrict_scratch_claim_directory_system_ace')
        n.acl(state,'/remove:g','*S-1-5-18')
        metadata_native=_Native()
        with metadata_native.open(PureWindowsPath(str(state)),directory=True) as dh:
            desc=metadata_native.descriptor(dh)
        row['metadata_after_drift']=descriptor_facts(desc,n.owner)
        need(desc.owner==n.owner and desc.dacl==((0,3,0x001f01ff,n.owner),) and desc.control&0x1000 and
             desc.label==((17,3,3,'S-1-16-8192'),),'H66_RESTRICTIVE_ACL_DRIFT_UNVERIFIED')
        row['stage']='guard_drift_denial'
        try:guard.verify()
        except ValueError as e:row['guard_error']=error_code(e);need(str(e)=='DB_GUARD_DACL_DRIFT','H66_DRIFT_CODE')
        else:raise ValueError('H66_DRIFT_ACCEPTED')
        try:guard.verify()
        except ValueError as e:row['sticky_error']=error_code(e);need(str(e)=='CLAIM_GUARD_UNAVAILABLE','H66_STICKY_CODE')
        else:raise ValueError('H66_STICKY_ACCEPTED')
    finally:guard.close()
    row['stage']='after_close';native=_NativeClaim()
    row['owner_write_open_after_close']=owner_open_probe(native,claim,2,denied=False)
    row['owner_delete_open_after_close']=owner_open_probe(native,claim,0x10000,denied=False)
    replay_denied(state,args,expected)
    row.update(replay_denied=True,claim_unchanged=True,stage='done',status='PASS')


def run_cases(n,root,run_id,journal,report,selected):
    for case in selected:
        row={};report['cases'].append(row)
        if case in ROLES:role_case(n,root,case,run_id,journal,row)
        else:guard_case(n,root,journal,row)
    need(len(report['cases'])==len(selected) and all(x.get('status')=='PASS' for x in report['cases']),'H66_CASES_BLOCKED')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',type=Path);p.add_argument('--execute-disposable',action='store_true')
    p.add_argument('--native-only',action='store_true',help='Only with prior recorded 29/29 Windows PASS on exact pins')
    p.add_argument('--case',choices=CASES,action='append',help='Run only specified remaining cases, with previous exact-pin PASS for omitted cases')
    args=p.parse_args()
    if (args.native_only or args.case) and not args.execute_disposable:p.error('subset requires --execute-disposable')
    if args.case and (not args.native_only or len(set(args.case))!=len(args.case)):p.error('unique --case values require --native-only')
    selected=tuple(args.case or CASES)
    if not args.execute_disposable:
        print(json.dumps({'status':'H66_PLAN_ONLY',**plan()},sort_keys=True));return 0
    report={'status':'H66_CLAIM_DIAGNOSTIC_BLOCKED','commit':COMMIT,'cases':[],'actual_host_attested':False,'canonical_db_protected':False,
            'production_authority_attested':False,'provider_calls':0,'real_grant':False,'release':'BLOCKED'}
    try:
        need(sys.platform=='win32' and C.sizeof(C.c_void_p)==8,'H66_WINDOWS64_REQUIRED')
        need(sys.flags.isolated and sys.flags.dont_write_bytecode,'H66_PYTHON_ISOLATED_REQUIRED')
        need(not C.windll.shell32.IsUserAnAdmin(),'H66_NON_ELEVATED_REQUIRED')
        need(args.repo is not None and args.repo.is_dir(),'H66_REPO_REQUIRED')
        root=Path(tempfile.mkdtemp(prefix='nw-h66-')).resolve();report['scratch']=str(root)
        env=isolated_env(root);stage(args.repo.resolve(),root,env);os.environ.clear();os.environ.update(env)
        report['verified_source_files']=len(PINS);report['tests']=0 if args.native_only else run_tests()
        report['tests_status']='NOT_RERUN_REQUIRES_PRIOR_EXACT_WINDOWS_PASS' if args.native_only else 'PASS'
        report['selected_cases']=selected;report['omitted_cases']=[x for x in CASES if x not in selected]
        from nw_h54_role_fixture import Native
        import nw_h64_qualification as h
        n=Native();run_id=uuid.uuid4().hex;journal=root/'cleanup.jsonl';h.record(journal,'approved_disposable',run_id=run_id)
        run_cases(n,root,run_id,journal,report,selected)
        shutil.rmtree(root);report.update(scratch=None,cleanup_verified=True,status='H66_CLAIM_CASES_PASS' if args.native_only else 'H66_CLAIM_DIAGNOSTIC_PASS')
    except Exception as e:report['error']=error_code(e)
    print(json.dumps(report,sort_keys=True));return 0 if report['status'].endswith('_PASS') else 2


if __name__=='__main__':
    import multiprocessing as mp
    mp.freeze_support();sys.exit(main())
