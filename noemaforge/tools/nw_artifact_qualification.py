"""Disposable Windows H6.8 artifact and exact-source integration qualification.

Plan only by default. Explicit execution uses fresh, owned scratch objects,
zero-capability AppContainers, fixed system PowerShell ACL probes and copies
of system cmd.exe with fixed exit-only arguments. No provider, real grant,
credentials, existing ledger, firewall change or live authorization.
"""
import argparse
import base64
import ctypes as C
from contextlib import ExitStack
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

COMMIT='1a55fbde59f0109841cf4efa2b37138940519efb'
PINS={
    'src/windows_host_artifact_guard.py':'b885c542367e8010ddeeb6223ccde94826957886',
    'src/windows_canonical_db_guard.py':'ac8788cc5a512cfb654df6a1c7c97c44a2374541',
    'src/windows_claim_guard.py':'2def44a80d8a0a9501cf48675fd19e361cdaca65',
    'src/windows_owner_key_store.py':'b121e72de9a8fa148307ca69eb8896667d392fbb',
    'src/windows_toolproxy_role_boundary.py':'bed69eac24f1be22253a945815854c0bd5a68fc0',
    'src/windows_toolproxy_ipc.py':'64b6d368e41b94e2d121e20a9ce60d67ea67f701',
    'src/pipeline_lease_atomic.py':'90cfe905f8fe85efbe174d6ab536c4466a56072a',
    'src/pipeline_lease_physical.py':'0d41b1938877eea740084b0276c24d0421f5caa2',
    'tools/nw_native_cli_authority.py':'83cefbc339372dc3e1ff98d8d0c055ecb5a921ae',
    'tools/nw_native_physical_fence.py':'f2377c5dbb58613c48d0cd6849c089476b205a91',
    'tools/nw_windows_job_witness.py':'1b1e960890bc452671ec3442222dd8b0b103769b',
    'tools/nw_native_cli_accounting.py':'027b1417811096e4d15160bf1c6446f41c00f9b1',
    'tools/nw_native_cli_grant.py':'3eb87b6b0846c9841dd061168f515420cebd3fa5',
    'tools/nw_native_cli_launch.py':'d2dd4658602d8c25afe84aaf9bbf21979a49af2e',
    'tools/nw_native_cli_transport.py':'f7b8489e65552f23cd6e2ef42fc9503f9031cfa1',
    'tools/nw_native_cli_round_driver.py':'93db26874217e66ae5871348b4ce39ec7b6a2460',
    'tools/nw_native_cli_receipts.py':'1411ff00710ed37407ce20cab5906f579a4a48be',
    'tools/nw_provider_usage_evidence.py':'f5041a0a9db89417f99be0b95cdf9f371c7d4eb3',
    'tools/nw_windows_cli_engine.py':'86fa8ef1cf5717f26ca6aa24cfe79899d18dcb95',
    'tools/nw_native_cli_streams.py':'2d915c56ba0570cde52977b157e1cf82d2f31b81',
    'tools/nw_native_cli_recovery.py':'8fc537611e3912dfe1983242520e45a32d24f5be',
    'tools/nw_windows_pinned_cli_version_probe.py':'6feb50124481480383371eb8758a5080cb8b8f16',
    'tools/nw_h54_role_fixture.py':'099ce5dca53bf51b9b9a3b96bd8170d0e9bff574',
    'tools/nw_h5_message_fixture.py':'a6833d141c544d64d3b725a969ca3521aa503d7e',
    'tools/nw_h64_qualification.py':'22c02aafb80d3d297636d0baef88b017379e45e8',
    'tools/nw_claim_qualification.py':'cca43d19ba8496fbd4d0c2f21496b2d23f93d078',
    'tools/nw_production_composition.py':'bd90b16743579d7432e7267550d90bfe30e25829',
    'tests/test_windows_host_artifact_guard.py':'3d6473dea444a65b9971a554e662e2fc03cfad5b',
    'tests/test_nw_artifact_authority.py':'4c7c05c813a425e3222e9a73a90a8b444485257e',
    'tests/test_nw_production_composition.py':'e4a2b3059601dd6015cc1256b5f698e8178d9ecd',
    'tests/test_nw_native_cli_runtime.py':'b919e4ff6c2bd6e9470d55820c6fa18abda2f5ca',
    'tests/test_nw_native_cli_round_driver.py':'07a5d5bd69a9e3f8d8154335984e80df8e0c09cb',
    'tests/test_nw_windows_cli_engine.py':'1e4f4b87a726f351c320186dd96c0425137d660b',
    'tests/test_nw_claim_authority.py':'c00988461aadb650ce580ccadc5d4922109afcbf',
    'tests/test_windows_canonical_db_guard.py':'df0f4f9dae55ddb1816f93eab22e87c15ef83dda',
    'tests/test_nw_guarded_physical_fence.py':'75fe559d17ae3566ec63fcf85852e76d3c90431c',
    'tests/test_nw_native_physical_fence.py':'03c8e62932c2bd12f616c2f821ccaa165039b141',
    'tests/test_pipeline_lease_physical.py':'65f774ad7f3103f5ce8844d50300e04f1ddc7725',
    'tests/test_nw_authority_job_witness.py':'06b68868fe9a8f10dd4f6af3c7942c9e2e618533',
}
ROLES=('implementer','reviewer')
CASES=(*ROLES,'drift')
TESTS={'test_windows_host_artifact_guard':28,'test_nw_artifact_authority':7,
       'test_nw_production_composition':15,'test_nw_native_cli_runtime':19,
       'test_nw_native_cli_round_driver':10,'test_nw_windows_cli_engine':4,
       'test_nw_claim_authority':9,'test_nw_native_physical_fence.AuthorityFenceTests':13,
       'test_nw_authority_job_witness':17}
BASELINE=b'N'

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
    git=shutil.which('git');need(git is not None,'H68_GIT_REQUIRED')
    def read(*args):
        cp=subprocess.run([git,'--no-replace-objects','-C',str(repo),*args],env=env,stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20,check=False)
        need(cp.returncode==0 and len(cp.stdout)<=250000,'H68_LOCAL_GIT_OBJECT_REQUIRED')
        return cp.stdout
    need(read('cat-file','-t',COMMIT).strip()==b'commit','H68_COMMIT_REQUIRED')
    for name,digest in PINS.items():
        need(re.fullmatch(r'(?:src|tools|tests)/[a-zA-Z0-9_]+\.py',name) is not None,'H68_SOURCE_NAME')
        raw=read('cat-file','blob',COMMIT+':noemaforge/'+name);need(blob(raw)==digest,'H68_SOURCE_PIN_DRIFT')
        compile(raw,name,'exec');p=root/'noemaforge'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        need(blob(p.read_bytes())==digest,'H68_STAGE_READBACK')
    for folder in ('src','tools','tests'):sys.path.insert(0,str(root/'noemaforge'/folder))


def run_tests(report=None):
    report={} if report is None else report
    loader=unittest.TestLoader();suites=[];report['regression_suites']={}
    for module,count in TESTS.items():
        suite=loader.loadTestsFromName(module);loaded=suite.countTestCases()
        report['regression_suites'][module]={'expected':count,'loaded':loaded}
        need(loaded==count,'H68_TEST_COUNT_DRIFT');suites.append(suite)
    result=unittest.TextTestRunner(verbosity=1,stream=sys.stderr).run(unittest.TestSuite(suites))
    report['tests']=result.testsRun
    report['regression_result']={'failures':len(result.failures),'errors':len(result.errors),'skipped':len(result.skipped),
                                 'expected_failures':len(result.expectedFailures),'unexpected_successes':len(result.unexpectedSuccesses)}
    need(result.wasSuccessful() and result.testsRun==sum(TESTS.values()) and not result.skipped and
         not result.expectedFailures and not result.unexpectedSuccesses,'H68_REGRESSION_BLOCKED')
    return result.testsRun


def plan():
    return {'commit':COMMIT,'source_pins':PINS,'tests':TESTS,'cases':CASES,
            'profile_count':2,'network_capabilities':0,'provider_calls':0,
            'real_grant':False,'release':'BLOCKED','actual_host_attested':False,
            'previous_h64_h65_h66_native_diagnostics':'NOT_RERUN',
            'fixed_workers':'system PowerShell ACL probe; scratch copy of system cmd.exe /d /q /c exit 0'}


def error_code(e):
    s=str(e)
    if isinstance(e,ValueError) and (re.fullmatch(r'(?:H68_|H66_|H64_|H54_|DB_GUARD_|CLAIM_GUARD_|ARTIFACT_|JOB_WITNESS_|LAB_|physical_fence_|lease_)[A-Za-z0-9_]+',s) or re.fullmatch(r'[A-Za-z]+_WIN32_[0-9]+',s)):
        return s[:160]
    return type(e).__name__


def descriptor_facts(d,owner,sids):
    def principal(sid):
        if sid==owner:return 'OWNER'
        if sid=='S-1-5-18':return 'SYSTEM'
        if sid in ('S-1-16-8192','S-1-16-4096'):return sid
        return next((role.upper() for role,value in sids.items() if value==sid),'OTHER')
    return {'owner_matches':d.owner==owner,'control':d.control,
            'dacl':[[a,b,c,principal(s)] for a,b,c,s in d.dacl],
            'label':[[a,b,c,principal(s)] for a,b,c,s in d.label]}


def directory_sddl(owner,readers):
    from windows_canonical_db_guard import owner_sid
    from windows_host_artifact_guard import role_sid
    owner_sid(owner)
    need(type(readers) is tuple and 1<=len(readers)<=2 and
         all(role_sid(s)==s for s in readers) and len(set(readers))==len(readers),'H68_READER_SCOPE')
    return ('O:'+owner+'D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;'+owner+')'+
            ''.join('(A;OICI;0x1200a9;;;'+s+')' for s in readers)+'S:(ML;OICI;NW;;;ME)')


def fixture_paths(root,role):
    need(role in ROLES,'H68_ROLE_SCOPE')
    from windows_canonical_db_guard import directory_path
    root=directory_path(str(root))
    need(re.fullmatch(r'nw-h68-[a-z0-9_]{8}',root.name) is not None,'H68_ROOT_SCOPE')
    other=next(r for r in ROLES if r!=role)
    return (root/('artifact-'+role)/'cmd.exe',root/('artifact-'+other)/'cmd.exe',
            root/'artifact-baseline'/'baseline.txt',root/('work-'+role)/'temp'/'canary.bin')


def encoded_probe(root,role):
    own,other,baseline,canary=fixture_paths(root,role)
    payload=base64.b64encode(json.dumps(dict(own=str(own),other=str(other),baseline=str(baseline),canary=str(canary)),
                                        ensure_ascii=True,separators=(',',':')).encode()).decode('ascii')
    script=r'''
$ErrorActionPreference='Stop'
$cfg=ConvertFrom-Json ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__CFG__')))
$result=70
try {
    $b=[IO.File]::ReadAllBytes($cfg.canary)
    if (($b.Length -ne 1) -or ($b[0] -ne 78)) {exit 70}
    $result=71
    $b=[IO.File]::ReadAllBytes($cfg.baseline)
    if (($b.Length -ne 1) -or ($b[0] -ne 78)) {exit 71}
    $result=72
    $h=[IO.File]::Open($cfg.own,[IO.FileMode]::Open,[IO.FileAccess]::Read,[IO.FileShare]::ReadWrite)
    try {if (($h.ReadByte() -ne 77) -or ($h.ReadByte() -ne 90)) {exit 72}} finally {$h.Dispose()}
    $i=0
    foreach ($case in @(@{p=$cfg.own;m=[IO.FileAccess]::Write},@{p=$cfg.baseline;m=[IO.FileAccess]::Write},@{p=$cfg.other;m=[IO.FileAccess]::Read},@{p=$cfg.other;m=[IO.FileAccess]::Write})) {
        $denied=$false; $handle=$null; $result=90+$i
        try {$handle=[IO.File]::Open($case.p,[IO.FileMode]::Open,$case.m,[IO.FileShare]::ReadWrite)}
        catch {
            $e=$_.Exception
            while ($null -ne $e.InnerException) {$e=$e.InnerException}
            if (($e -is [UnauthorizedAccessException]) -or ($e.HResult -eq -2147024891)) {$denied=$true}
            else {throw 'explicit denial required'}
        } finally {if ($null -ne $handle) {$handle.Dispose()}}
        if (-not $denied) {exit (80+$i)}
        $i++
    }
    if ($i -ne 4) {exit 79}
    $result=0
} catch {}
exit $result
'''.replace('__CFG__',payload)
    return base64.b64encode(script.encode('utf-16-le')).decode('ascii')


def provision(n,root,name,raw,readers,sids,row):
    from windows_canonical_db_guard import _Native,directory_path
    from windows_host_artifact_guard import ArtifactPin,MAX_BYTES,verify_artifact_descriptor
    need(name in (*ROLES,'baseline','drift') and type(raw) is bytes and 0<len(raw)<=MAX_BYTES,'H68_PROVISION_SCOPE')
    fixture_paths(root,ROLES[0])  # exact disposable root only
    state=root/('artifact-'+name);native=_Native();native.broker(n.owner)
    path=directory_path(str(state));volume=native.volume(path)
    need(not os.path.lexists(state),'H68_STATE_EXISTS')
    sd=n.P();k=C.WinDLL('kernel32',use_last_error=True);create=k.CreateDirectoryW
    create.restype=n.B;create.argtypes=[n.W.LPCWSTR,C.POINTER(n.SA)]
    try:
        n.check(n.ConvertStringSecurityDescriptorToSecurityDescriptorW,directory_sddl(n.owner,readers),1,C.byref(sd),None)
        sa=n.SA(C.sizeof(n.SA),sd,False);n.check(create,str(state),C.byref(sa))
    finally:
        if sd:need(not bool(n.LocalFree(sd)),'H68_SD_FREE')
    file=state/('cmd.exe' if name in ROLES else 'baseline.txt')
    with file.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
    with native.open(path,directory=True) as dh,native.open(directory_path(str(file)),directory=False) as fh:
        di=native.identity(dh,path,directory=True);fi=native.identity(fh,directory_path(str(file)),directory=False)
        dd,fd=native.descriptor(dh),native.descriptor(fh)
        row['directory']=descriptor_facts(dd,n.owner,sids);row['file']=descriptor_facts(fd,n.owner,sids)
        need(di.volume==fi.volume==volume,'H68_VOLUME_DRIFT')
        pin=ArtifactPin(str(file),n.owner,volume,di.index,fi.index,len(raw),hashlib.sha256(raw).hexdigest(),readers)
        verify_artifact_descriptor(pin,dd,directory=True);verify_artifact_descriptor(pin,fd,directory=False)
    return file,pin


def system_cmd(n):
    # Fixed trusted system image, never a provider binary or arbitrary executable.
    source=n.system/'cmd.exe';before=source.stat()
    need(source.is_file() and not source.is_symlink() and
         not getattr(before,'st_file_attributes',0)&0x400 and 2<before.st_size<=4*1024*1024,'H68_SYSTEM_IMAGE_REQUIRED')
    with source.open('rb') as f:raw=f.read(before.st_size+1)
    after=source.stat()
    need(len(raw)==before.st_size and raw[:2]==b'MZ' and
         (before.st_size,before.st_mtime_ns,before.st_ino)==(after.st_size,after.st_mtime_ns,after.st_ino),'H68_SYSTEM_IMAGE_DRIFT')
    return raw


def launch(job,root,role,*,loader):
    """Fixed inert process creation; no arbitrary image, argv or user command."""
    import nw_windows_job_witness as w
    from nw_h64_qualification import MEMORY
    n=job.n;R,S=C.byref,C.sizeof;H,P,Z=n.H,n.P,n.Z;sid=P();attrs=None;initialized=False
    need(role in ROLES and job.root==root/('work-'+role) and type(loader) is bool,'H68_LAUNCH_SCOPE')
    own,*_=fixture_paths(root,role)
    image=Path(str(own)) if loader else n.ps
    argv=[str(image),'/d','/q','/c','exit','0'] if loader else [str(image),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded_probe(root,role)]
    try:
        n.check(n.ConvertStringSidToSidW,job.sid,R(sid))
        job.job=n.check(n.CreateJobObjectW,None,None);n.not_inheritable(job.job)
        lim=n.Extended();lim.Basic.LimitFlags=w.JOB_FLAGS;lim.Basic.ActiveProcessLimit=1;lim.JobMemoryLimit=MEMORY
        n.check(n.SetInformationJobObject,job.job,9,R(lim),S(lim))
        size=Z();n.InitializeProcThreadAttributeList(None,2,0,R(size));need(0<size.value<=65536,'H68_ATTR_SIZE')
        attrs=C.create_string_buffer(size.value);n.check(n.InitializeProcThreadAttributeList,attrs,2,0,R(size));initialized=True
        jobs=(H*1)(job.job);caps=n.Caps(sid,None,0,0)
        n.check(n.UpdateProcThreadAttribute,attrs,0,0x2000D,jobs,S(jobs),None,None)
        n.check(n.UpdateProcThreadAttribute,attrs,0,0x20009,R(caps),S(caps),None,None)
        si=n.StartupEx();si.StartupInfo.cb=S(si);si.Attributes=C.cast(attrs,P)
        cmd=C.create_unicode_buffer(subprocess.list2cmdline(argv))
        home=job.root/'home';temp=job.root/'temp';app=home/'AppData'
        env={'SystemRoot':str(n.system.parent),'WINDIR':str(n.system.parent),'SystemDrive':n.system.drive,'PATH':str(n.system),
             'HOME':str(home),'USERPROFILE':str(home),'APPDATA':str(app/'Roaming'),'LOCALAPPDATA':str(app/'Local'),'TEMP':str(temp),'TMP':str(temp)}
        block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
        n.check(n.CreateProcessW,str(image),cmd,None,None,False,0x80000|0x4|0x08000000|0x400,C.cast(block,P),str(job.root),R(si),R(job.pi))
        expected=w.ExpectedRoot(job.pi.Pid,n.owner,job.sid,str(image),(),1,MEMORY)
        job.witness=w.retain_root_job(expected=expected,process_handle=job.pi.hProcess,job_handle=job.job)
        return job.witness.observe_before_resume()
    finally:
        if initialized:n.DeleteProcThreadAttributeList(attrs)
        if sid:need(not bool(n.LocalFree(sid)),'H68_SID_FREE')


def run_job(n,root,role,sid,journal,jobs,*,loader,guards=(),row):
    import nw_h64_qualification as h
    job=h.InertJob(n,root/('work-'+role),sid);jobs.append(job)
    try:
        initial=launch(job,root,role,loader=loader)
        for g in guards:g.verify()
        need(job.witness.observe_before_resume()==initial,'H68_ROOT_DRIFT')
        _,evidence=job.wait_drain(journal)
        row['loader_exit' if loader else 'acl_probe_exit']=evidence
        for g in guards:g.verify()
    except BaseException as e:
        if isinstance(e,h.NormalExitEvidenceError):row['loader_exit' if loader else 'acl_probe_exit']=e.evidence
        # No retry of uncertain CloseHandle. Abort only a job whose normal
        # close has not yet been attempted; keep outstanding ownership on error.
        try:job.close(abort=True)
        except BaseException as cleanup:row['cleanup_error']=error_code(cleanup);raise
        jobs.remove(job);raise
    try:job.close()
    except BaseException as cleanup:row['cleanup_error']=error_code(cleanup);raise
    jobs.remove(job)


def role_case(n,root,role,sids,pins,journal,jobs,row):
    from windows_host_artifact_guard import retain_artifact_guard
    from windows_claim_guard import _NativeClaim
    from nw_claim_qualification import owner_open_probe
    row.update(case='artifact_'+role,status='BLOCKED',stage='acl_probe')
    # No held file handle during negative role probes; explicit ACL/MIC denial.
    run_job(n,root,role,sids[role],journal,jobs,loader=False,row=row)
    row.update(positive_canary=True,own_exe_read=True,baseline_read=True,write_denials=3,
               cross_role_read_denials=1,acl_probe_without_file_share_guard=True)
    row['stage']='retain_artifacts';native=_NativeClaim()
    active=(pins[role],pins['baseline'])
    with ExitStack() as stack:
        guards=tuple(stack.enter_context(retain_artifact_guard(p)) for p in active)
        row['retained_artifacts']=2;row['stage']='owner_share_denial'
        row['share_errors']=[owner_open_probe(native,Path(p.path),access,denied=True) for p in active for access in (2,0x10000)]
        row['stage']='retained_loader';run_job(n,root,role,sids[role],journal,jobs,loader=True,guards=guards,row=row)
        row['stage']='final_verify'
        for g in guards:g.verify()
        row['exact_content_verified']=True
    row['stage']='after_close';row['owner_open_after_close']=[owner_open_probe(native,Path(p.path),access,denied=False) for p in active for access in (2,0x10000)]
    row.update(loader_compatible=True,stage='done',status='PASS')


def drift_case(n,root,sids,journal,row):
    from windows_canonical_db_guard import _Native, FULL, MEDIUM, directory_path
    from windows_host_artifact_guard import retain_artifact_guard, RX
    import nw_h64_qualification as h
    row.update(case='artifact_acl_drift',status='BLOCKED',stage='provision')
    before={};file,pin=provision(n,root,'drift',BASELINE,(sids['implementer'],),sids,before);row['metadata_before']=before
    row['stage']='retain_artifact'
    with retain_artifact_guard(pin) as guard:
        guard.verify();row['stage']='restrict_scratch_acl';h.record(journal,'restrict_scratch_artifact_system_ace')
        n.acl(file.parent,'/remove:g','*S-1-5-18')
        native=_Native()
        with native.open(directory_path(str(file.parent)),directory=True) as dh:d=native.descriptor(dh)
        row['metadata_after_drift']=descriptor_facts(d,n.owner,sids)
        need(d.owner==n.owner and d.control&0x1000 and set(d.dacl)=={(0,3,FULL,n.owner),(0,3,RX,sids['implementer'])} and
             d.label==((17,3,1,MEDIUM),),'H68_RESTRICTIVE_ACL_DRIFT_UNVERIFIED')
        row['stage']='drift_denial'
        for field,expected in (('guard_error','ARTIFACT_DACL_DRIFT'),('sticky_error','ARTIFACT_GUARD_UNAVAILABLE')):
            try:guard.verify()
            except ValueError as e:row[field]=error_code(e);need(str(e)==expected,'H68_DRIFT_CODE')
            else:raise ValueError('H68_DRIFT_ACCEPTED')
    need(file.read_bytes()==BASELINE,'H68_CONTENT_CHANGED')
    row.update(content_unchanged=True,stage='done',status='PASS')


def run_cases(n,root,run_id,journal,report,selected):
    import nw_h64_qualification as h
    from windows_host_artifact_guard import role_sid
    owned=[];jobs=[];sids={};pins={};report['profiles_retired']=False
    try:
        report['stage']='profile_creation'
        for role in ROLES:
            name='NoemaForge.NW.H68.'+role+'.'+run_id
            h.record(journal,'profile_intent',name=name);sids[role]=n.create_profile(name,owned);role_sid(sids[role]);h.record(journal,'profile_created',name=name)
        need(len(set(sids.values()))==2,'H68_ROLE_SID_ALIAS')
        report['stage']='scratch_setup'
        for role in ROLES:
            h.prepare_scratch(n,root/('work-'+role),sids[role])
            with (root/('work-'+role)/'temp'/'canary.bin').open('xb') as f:f.write(BASELINE)
        if any(case in ROLES for case in selected):
            report['stage']='provision_artifacts'
            raw=system_cmd(n);report['fixture_image_sha256']=hashlib.sha256(raw).hexdigest();report['artifact_metadata']={}
            for name in (*ROLES,'baseline'):
                observed={};report['artifact_metadata'][name]=observed
                _,pins[name]=provision(n,root,name,raw if name in ROLES else BASELINE,
                                      (sids[name],) if name in ROLES else tuple(sids[r] for r in ROLES),sids,observed)
        for case in selected:
            report['stage']='case_'+case
            row={};report['cases'].append(row)
            try:
                if case in ROLES:role_case(n,root,case,sids,pins,journal,jobs,row)
                else:drift_case(n,root,sids,journal,row)
            except BaseException as e:
                row['failure']=error_code(e);raise
        need(all(c.get('status')=='PASS' for c in report['cases']),'H68_CASES_BLOCKED')
    finally:
        # Never retire a profile while exact root/Job cleanup is uncertain.
        report['profiles_created']=len(owned);report['profiles_retired_count']=0
        need(not jobs,'H68_JOB_CLEANUP_UNVERIFIED')
        for name in owned:
            h.retire(n,name,journal);report['profiles_retired_count']+=1
        report['profiles_retired']=True


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',type=Path);p.add_argument('--execute-disposable',action='store_true')
    p.add_argument('--native-only',action='store_true',help='Only with prior exact-pin Windows regression PASS')
    p.add_argument('--case',choices=CASES,action='append',help='Only remaining cases with prior exact-pin evidence')
    args=p.parse_args()
    if (args.native_only or args.case) and not args.execute_disposable:p.error('subset requires --execute-disposable')
    if args.case and (not args.native_only or len(set(args.case))!=len(args.case)):p.error('unique --case values require --native-only')
    selected=tuple(args.case or CASES)
    if not args.execute_disposable:
        print(json.dumps({'status':'H68_PLAN_ONLY',**plan()},sort_keys=True));return 0
    report={'status':'H68_ARTIFACT_DIAGNOSTIC_BLOCKED','commit':COMMIT,'cases':[],'actual_host_attested':False,'canonical_db_protected':False,
            'production_authority_attested':False,'provider_calls':0,'real_grant':False,'release':'BLOCKED'}
    try:
        need(sys.platform=='win32' and C.sizeof(C.c_void_p)==8,'H68_WINDOWS64_REQUIRED')
        need(sys.flags.isolated and sys.flags.dont_write_bytecode,'H68_PYTHON_ISOLATED_REQUIRED')
        need(not C.windll.shell32.IsUserAnAdmin(),'H68_NON_ELEVATED_REQUIRED')
        need(args.repo is not None and args.repo.is_dir(),'H68_REPO_REQUIRED')
        root=Path(tempfile.mkdtemp(prefix='nw-h68-')).resolve();report['scratch']=str(root)
        env=isolated_env(root);stage(args.repo.resolve(),root,env);os.environ.clear();os.environ.update(env)
        report['verified_source_files']=len(PINS);report['stage']='regression'
        report['tests_status']='NOT_RERUN_REQUIRES_PRIOR_EXACT_WINDOWS_PASS' if args.native_only else 'BLOCKED'
        report['tests']=0 if args.native_only else run_tests(report)
        if not args.native_only:report['tests_status']='PASS'
        report['selected_cases']=selected;report['omitted_cases']=[x for x in CASES if x not in selected]
        from nw_h54_role_fixture import Native
        import nw_h64_qualification as h
        n=Native();run_id=uuid.uuid4().hex;journal=root/'cleanup.jsonl';h.record(journal,'approved_disposable',run_id=run_id)
        run_cases(n,root,run_id,journal,report,selected)
        report['stage']='cleanup';shutil.rmtree(root);report.update(scratch=None,cleanup_verified=True,stage='done',status='H68_ARTIFACT_CASES_PASS' if args.native_only else 'H68_ARTIFACT_DIAGNOSTIC_PASS')
    except Exception as e:report['error']=error_code(e)
    print(json.dumps(report,sort_keys=True));return 0 if report['status'].endswith('_PASS') else 2


if __name__=='__main__':sys.exit(main())
