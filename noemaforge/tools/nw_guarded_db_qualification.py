"""Disposable Windows canonical DB ACL + guarded fence diagnostic.

Default prints plan only. --execute-disposable authorizes only fresh scratch
DBs and two no-capability AppContainers, fixed local access canaries, and a
scratch-only restrictive ACL drift case. No provider, real grant, working DB,
login, network fetch, checkout, recovery, privilege elevation or live permit.
"""
import argparse
import base64
from contextlib import closing
import ctypes as C
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid

COMMIT='ab69bbbdd279970f1196b89ea5194f570f4da749'
PINS={
    'src/windows_canonical_db_guard.py':'ac8788cc5a512cfb654df6a1c7c97c44a2374541',
    'src/pipeline_lease_atomic.py':'90cfe905f8fe85efbe174d6ab536c4466a56072a',
    'src/pipeline_lease_physical.py':'0d41b1938877eea740084b0276c24d0421f5caa2',
    'tools/nw_native_physical_fence.py':'f2377c5dbb58613c48d0cd6849c089476b205a91',
    'tools/nw_windows_job_witness.py':'1b1e960890bc452671ec3442222dd8b0b103769b',
    'tools/nw_h54_role_fixture.py':'099ce5dca53bf51b9b9a3b96bd8170d0e9bff574',
    'tools/nw_h5_message_fixture.py':'a6833d141c544d64d3b725a969ca3521aa503d7e',
    'tools/nw_h64_qualification.py':'22c02aafb80d3d297636d0baef88b017379e45e8',
    'tests/test_windows_canonical_db_guard.py':'df0f4f9dae55ddb1816f93eab22e87c15ef83dda',
    'tests/test_pipeline_lease_physical.py':'65f774ad7f3103f5ce8844d50300e04f1ddc7725',
    'tests/test_nw_guarded_physical_fence.py':'75fe559d17ae3566ec63fcf85852e76d3c90431c',
}
ROLES=('implementer','reviewer')
DB='pipeline_registry.sqlite'
FILES=(DB,DB+'-wal',DB+'-shm')
TESTS={'test_windows_canonical_db_guard':30,'test_pipeline_lease_physical':28,'test_nw_guarded_physical_fence':13}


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
    git=shutil.which('git');need(git is not None,'H65_GIT_REQUIRED')
    def read(*args):
        cp=subprocess.run([git,'--no-replace-objects','-C',str(repo),*args],env=env,stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=20,check=False)
        need(cp.returncode==0 and len(cp.stdout)<=250000,'H65_LOCAL_GIT_OBJECT_REQUIRED')
        return cp.stdout
    need(read('cat-file','-t',COMMIT).strip()==b'commit','H65_COMMIT_REQUIRED')
    for name,digest in PINS.items():
        need(re.fullmatch(r'(?:src|tools|tests)/[a-zA-Z0-9_]+\.py',name) is not None,'H65_SOURCE_NAME')
        raw=read('cat-file','blob',COMMIT+':noemaforge/'+name);need(blob(raw)==digest,'H65_SOURCE_PIN_DRIFT')
        compile(raw,name,'exec');p=root/'noemaforge'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        need(blob(p.read_bytes())==digest,'H65_STAGE_READBACK')
    for folder in ('src','tools','tests'):sys.path.insert(0,str(root/'noemaforge'/folder))


def run_tests():
    loader=unittest.TestLoader();suites=[]
    for module,count in TESTS.items():
        suite=loader.loadTestsFromName(module);need(suite.countTestCases()==count,'H65_TEST_COUNT_DRIFT');suites.append(suite)
    result=unittest.TextTestRunner(verbosity=1,stream=sys.stderr).run(unittest.TestSuite(suites))
    need(result.wasSuccessful() and result.testsRun==sum(TESTS.values()) and not result.skipped and
         not result.expectedFailures and not result.unexpectedSuccesses,'H65_REGRESSION_BLOCKED')
    return result.testsRun


def plan():
    return {'commit':COMMIT,'source_pins':PINS,'tests':TESTS,'cases':['guarded_implementer','guarded_reviewer','restrictive_acl_drift'],
            'profile_count':2,'scratch_db_count':3,'network_capabilities':0,'provider_calls':0,'real_grant':False,
            'fixed_worker':'system PowerShell; positive one-byte canary; explicit read/write denial for DB/WAL/SHM',
            'acl_changes':'new scratch directories only; owner/SYSTEM; restrictive drift removes SYSTEM grant only from fresh drift directory',
            'previous_h64_diagnostics':'NOT_RERUN','release':'BLOCKED'}


def descriptor_facts(d,owner):
    # No owner/account/package SID, raw descriptor, path or file content in output.
    def principal(sid):
        return 'OWNER' if sid==owner else 'SYSTEM' if sid=='S-1-5-18' else sid if sid in ('S-1-16-8192','S-1-16-4096') else 'OTHER'
    return {'owner_matches':d.owner==owner,'control':d.control,'dacl':[[a,b,c,principal(s)] for a,b,c,s in d.dacl],
            'label':[[a,b,c,principal(s)] for a,b,c,s in d.label]}


def metadata(g,n,state,owner):
    """Best-effort sanitized readback; diagnostic facts never bypass guard."""
    out={}
    for name in ('directory',*FILES):
        p=state if name=='directory' else state/name
        try:
            with n.open(PureWindowsPath(str(p)),directory=name=='directory',optional=True,sidecar=name!='directory') as h:
                out[name]={'exists':False} if h is None else {'exists':True,**descriptor_facts(n.descriptor(h),owner)}
        except Exception as e:out[name]={'error':error_code(e)}
    return out


def error_code(e):
    s=str(e)
    return s[:160] if isinstance(e,ValueError) and (re.fullmatch(r'(?:H65_|H64_|H54_|DB_GUARD_|JOB_WITNESS_|physical_fence_|lease_)[A-Za-z0-9_]+',s) or re.fullmatch(r'[A-Za-z]+_WIN32_[0-9]+',s)) else type(e).__name__


def provision(n,state,report):
    import windows_canonical_db_guard as g
    import pipeline_lease_atomic as a
    import test_pipeline_lease_physical as t
    owner=g.owner_sid(n.owner);path=g.directory_path(str(state));native=g._Native()
    native.broker(owner);volume=native.volume(path)
    need(not os.path.lexists(state),'H65_STATE_EXISTS')
    sd=n.P();k=C.WinDLL('kernel32',use_last_error=True);create=k.CreateDirectoryW
    create.restype=n.B;create.argtypes=[n.W.LPCWSTR,C.POINTER(n.SA)]
    # Explicit protected directory; children must inherit, not be silently fixed.
    sddl=f'O:{owner}D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{owner})S:(ML;OICI;NRNW;;;ME)'
    try:
        n.check(n.ConvertStringSecurityDescriptorToSecurityDescriptorW,sddl,1,C.byref(sd),None)
        sa=n.SA(C.sizeof(n.SA),sd,False);n.check(create,str(state),C.byref(sa))
    finally:
        if sd:need(not bool(n.LocalFree(sd)),'H65_SD_FREE')
    report['metadata_before_sql']=metadata(g,native,state,owner)
    with native.open(path,directory=True) as h:g.verify_descriptor(owner,native.descriptor(h),directory=True)
    db=state/DB
    with closing(t.connect(db)) as c:
        need(c.execute('PRAGMA journal_mode=WAL').fetchone()==('wal',),'H65_WAL_REQUIRED')
        c.execute(t.LEASE_SCHEMA);c.execute(t.EVENT_SCHEMA);c.commit();a.acquire(c,owner='broker',task_id='task',lease_id='lease-1',ttl_seconds=600)
        # Read actual inherited sidecar descriptors before the last SQLite close.
        # On later guard failure those files may already have disappeared.
        report['metadata_initial_live']=metadata(g,native,state,owner)
    report['metadata_before_guard']=metadata(g,native,state,owner)
    with native.open(path/DB,directory=False) as h:
        identity=native.identity(h,path/DB,directory=False)
        need(identity.volume==volume,'H65_VOLUME_DRIFT')
    return db,g.DbPin(str(state),owner,volume,identity.index)


def encoded_probe(canary,db,role):
    need(role in ROLES,'H65_ROLE_SCOPE')
    canary,db=PureWindowsPath(str(canary)),PureWindowsPath(str(db))
    need(canary.is_absolute() and db.is_absolute() and canary.name=='canary.bin' and canary.parent.name=='temp' and
         canary.parent.parent.name=='work-'+role and db.name==DB and db.parent.name=='state-'+role and
         db.parent.parent==canary.parent.parent.parent and all(x not in ('.','..') for x in (*canary.parts,*db.parts)),
         'H65_PROBE_PATH_SCOPE')
    cfg={'canary':str(canary),'files':[str(db.parent/name) for name in FILES]}
    payload=base64.b64encode(json.dumps(cfg,ensure_ascii=True,separators=(',',':')).encode()).decode('ascii')
    script=r'''
$ErrorActionPreference='Stop'
$cfg=ConvertFrom-Json ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__CFG__')))
$result=70
try {
    $b=[IO.File]::ReadAllBytes($cfg.canary)
    if (($b.Length -ne 1) -or ($b[0] -ne 78)) {exit 70}
    $i=0
    foreach ($path in $cfg.files) {
        foreach ($mode in @([IO.FileAccess]::Read,[IO.FileAccess]::Write)) {
            $denied=$false; $handle=$null; $result=90+$i
            try {
                # OPEN existing only; never write, truncate, create or delete.
                $handle=[IO.File]::Open($path,[IO.FileMode]::Open,$mode,[IO.FileShare]::ReadWrite)
            } catch {
                $e=$_.Exception
                while ($null -ne $e.InnerException) {$e=$e.InnerException}
                if (($e -is [UnauthorizedAccessException]) -or ($e.HResult -eq -2147024891)) {$denied=$true}
                else {throw 'explicit denial required'}
            } finally {if ($null -ne $handle) {$handle.Dispose()}}
            if (-not $denied) {exit (80+$i)}
            $i++
        }
    }
    if ($i -ne 6) {exit 79}
    $result=0
} catch {}
exit $result
'''.replace('__CFG__',payload)
    return base64.b64encode(script.encode('utf-16-le')).decode('ascii')


def launch_probe(job,db,role,canary):
    import nw_windows_job_witness as w
    from nw_h64_qualification import MEMORY
    n=job.n;R,S=C.byref,C.sizeof;H,P,Z=n.H,n.P,n.Z;sid=P();attrs=None;initialized=False
    try:
        n.check(n.ConvertStringSidToSidW,job.sid,R(sid))
        job.job=n.check(n.CreateJobObjectW,None,None);n.not_inheritable(job.job)
        lim=n.Extended();lim.Basic.LimitFlags=w.JOB_FLAGS;lim.Basic.ActiveProcessLimit=1;lim.JobMemoryLimit=MEMORY
        n.check(n.SetInformationJobObject,job.job,9,R(lim),S(lim))
        size=Z();n.InitializeProcThreadAttributeList(None,2,0,R(size));need(0<size.value<=65536,'H65_ATTR_SIZE')
        attrs=C.create_string_buffer(size.value);n.check(n.InitializeProcThreadAttributeList,attrs,2,0,R(size));initialized=True
        jobs=(H*1)(job.job);caps=n.Caps(sid,None,0,0)
        n.check(n.UpdateProcThreadAttribute,attrs,0,0x2000D,jobs,S(jobs),None,None)
        n.check(n.UpdateProcThreadAttribute,attrs,0,0x20009,R(caps),S(caps),None,None)
        si=n.StartupEx();si.StartupInfo.cb=S(si);si.Attributes=C.cast(attrs,P)
        cmd=C.create_unicode_buffer(subprocess.list2cmdline([str(n.ps),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded_probe(canary,db,role)]))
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
        if sid:need(not bool(n.LocalFree(sid)),'H65_SID_FREE')


def role_case(n,root,role,run_id,journal,row):
    import nw_h64_qualification as h
    import windows_canonical_db_guard as g
    import nw_native_physical_fence as b
    import pipeline_lease_physical as f
    import test_pipeline_lease_physical as t
    row.update(case='guarded_'+role,status='BLOCKED',stage='provision')
    db,pin=provision(n,root/('state-'+role),row);scope=replace(t.SCOPE,role=role,call_id='call-'+role)
    row['stage']='guard_reserve';fence=None;job=None;closed=False;owned=[];retired=False
    try:
        fence=b.BrokerPhysicalFence(pin=b.PhysicalLeasePin(str(db),'lease-1','broker','task'),scope=scope,guard_pin=pin)
        fence.verify(bound=False);row['metadata_active']=metadata(g,g._Native(),db.parent,n.owner)
        row['stage']='profile';name='NoemaForge.NW.H65.'+role+'.'+run_id;h.record(journal,'profile_intent',name=name)
        sid=n.create_profile(name,owned);h.record(journal,'profile_created',name=name)
        work=root/('work-'+role);h.prepare_scratch(n,work,sid);canary=work/'temp'/'canary.bin'
        with canary.open('xb') as out:out.write(b'N')
        row['stage']='suspended_probe';job=h.InertJob(n,work,sid);obs=launch_probe(job,db,role,canary)
        fence.bind_root(obs);need(h.check_pending(db,(f.OPEN,f.BOUND))=={'pid':obs.pid,'creation_ticks':obs.creation_ticks},'H65_BIND_DRIFT')
        need(job.witness.observe_before_resume()==obs,'H65_ROOT_DRIFT');fence.verify(bound=True)
        row['stage']='role_access';drain,evidence=job.wait_drain(journal);row['exit_evidence']=evidence
        job.close();closed=True;h.retire(n,name,journal);retired=True;row['profile_retired']=True
        row['stage']='guarded_complete';fence.complete(drain);h.check_closed(db,drain)
        row.update(stage='cleanup',audit=['OPEN','BOUND','CLOSED'],read_denials=3,write_denials=3,positive_canary=True,next_lease=True)
    except BaseException as e:
        row['failure']=error_code(e)
        if isinstance(e,h.NormalExitEvidenceError):row['exit_evidence']=e.evidence
        raise
    finally:
        try:
            if job is not None and not closed:job.close(abort=True);closed=True
            if owned and not retired:
                need(len(owned)==1,'H65_PROFILE_OWNERSHIP');h.retire(n,owned[0],journal);row['profile_retired']=True
        finally:
            if fence is not None:fence.close()
    row.update(status='PASS',stage='done')


def verify_restrictive_drift(fence,row):
    # Independently confirm the intended mutation; a generic failure is not
    # evidence of this particular policy denial. Compare sanitized metadata.
    before=row['metadata_before_guard']['directory']
    after=row['metadata_after_drift']['directory']
    owner=[0,3,0x001f01ff,'OWNER'];system=[0,3,0x001f01ff,'SYSTEM']
    label=[[17,3,3,'S-1-16-8192']]
    def protected(d):
        return (d.get('exists') is True and d.get('owner_matches') is True and
                type(d.get('control')) is int and d['control']&0x1014==0x1014 and
                d.get('label')==label)
    need(protected(before) and protected(after) and
         before.get('dacl') in ([owner,system],[system,owner]) and
         after.get('dacl')==[owner],'H65_RESTRICTIVE_ACL_EVIDENCE')
    try:fence.verify(bound=False)
    except ValueError as e:
        row['guard_error']=error_code(e)
        # verify_descriptor first checks len(dacl)==2, before the directory
        # branch. Removing SYSTEM leaves one ACE and triggers this exact code.
        need(str(e)=='DB_GUARD_DACL_DRIFT','H65_UNEXPECTED_DRIFT_CODE')
    else:raise ValueError('H65_DRIFT_ACCEPTED')
    try:fence.verify(bound=False)
    except ValueError as e:
        row['sticky_error']=error_code(e)
        need(str(e)=='physical_fence_database_drift','H65_STICKY_DENIAL_CODE')
    else:raise ValueError('H65_FAULTED_GUARD_REUSED')


def drift_case(n,root,journal,row):
    import nw_h64_qualification as h
    import windows_canonical_db_guard as g
    import nw_native_physical_fence as b
    import pipeline_lease_physical as f
    import test_pipeline_lease_physical as t
    row.update(case='restrictive_acl_drift',status='BLOCKED',stage='provision')
    db,pin=provision(n,root/'state-drift',row);row['stage']='guard_reserve'
    fence=b.BrokerPhysicalFence(pin=b.PhysicalLeasePin(str(db),'lease-1','broker','task'),scope=replace(t.SCOPE,call_id='call-drift'),guard_pin=pin)
    try:
        fence.verify(bound=False);row['stage']='restrict_scratch_acl'
        # Only the fresh disposable directory. Remove SYSTEM grant, never add access.
        h.record(journal,'restrict_scratch_directory_system_ace');n.acl(db.parent,'/remove:g','*S-1-5-18')
        row['metadata_after_drift']=metadata(g,g._Native(),db.parent,n.owner)
        row['stage']='guard_drift_denial'
        verify_restrictive_drift(fence,row)
        need(h.check_pending(db,(f.OPEN,)) is None,'H65_DRIFT_FENCE_LOST')
        row.update(fence_pending=True,audit=['OPEN'],sticky_denial=True,stage='cleanup')
    finally:fence.close()
    # Reopen through canonical operations after guard/SQLite handles close.
    # No ticket reconstruction or recovery, even in this disposable case.
    need(h.check_pending(db,(f.OPEN,)) is None,'H65_DRIFT_FENCE_LOST_AFTER_CLOSE')
    row.update(status='PASS',stage='done',pending_after_close=True)


def run_cases(n,root,run_id,journal,report,selected):
    for case in selected:
        row={};report['cases'].append(row)
        if case in ROLES:role_case(n,root,case,run_id,journal,row)
        else:drift_case(n,root,journal,row)
    need(len(report['cases'])==len(selected) and all(x.get('status')=='PASS' for x in report['cases']),'H65_CASES_BLOCKED')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',type=Path);p.add_argument('--execute-disposable',action='store_true')
    p.add_argument('--native-only',action='store_true',help='Only with prior recorded 71/71 Windows PASS on exact pins')
    p.add_argument('--case',choices=(*ROLES,'drift'),action='append',help='Run only specified remaining cases, with previous exact-pin PASS for omitted cases')
    args=p.parse_args()
    if (args.native_only or args.case) and not args.execute_disposable:p.error('subset requires --execute-disposable')
    if args.case and (not args.native_only or len(set(args.case))!=len(args.case)):p.error('unique --case values require --native-only')
    selected=tuple(args.case or (*ROLES,'drift'))
    if not args.execute_disposable:
        print(json.dumps({'status':'H65_PLAN_ONLY',**plan()},sort_keys=True));return 0
    report={'status':'H65_GUARDED_DB_DIAGNOSTIC_BLOCKED','commit':COMMIT,'cases':[],'actual_host_attested':False,'canonical_db_protected':False,
            'production_authority_attested':False,'provider_calls':0,'real_grant':False,'release':'BLOCKED'}
    try:
        need(sys.platform=='win32' and C.sizeof(C.c_void_p)==8,'H65_WINDOWS64_REQUIRED')
        need(sys.flags.isolated and sys.flags.dont_write_bytecode,'H65_PYTHON_ISOLATED_REQUIRED')
        need(not C.windll.shell32.IsUserAnAdmin(),'H65_NON_ELEVATED_REQUIRED')
        need(args.repo is not None and args.repo.is_dir(),'H65_REPO_REQUIRED')
        root=Path(tempfile.mkdtemp(prefix='nw-h65-')).resolve();report['scratch']=str(root)
        env=isolated_env(root);stage(args.repo.resolve(),root,env);os.environ.clear();os.environ.update(env)
        report['verified_source_files']=len(PINS);report['tests']=0 if args.native_only else run_tests()
        report['tests_status']='NOT_RERUN_REQUIRES_PRIOR_EXACT_WINDOWS_PASS' if args.native_only else 'PASS'
        report['selected_cases']=selected;report['omitted_cases']=[x for x in (*ROLES,'drift') if x not in selected]
        from nw_h54_role_fixture import Native
        import nw_h64_qualification as h
        n=Native();run_id=uuid.uuid4().hex;journal=root/'cleanup.jsonl';h.record(journal,'approved_disposable',run_id=run_id)
        run_cases(n,root,run_id,journal,report,selected)
        # Only exact owned scratch, all profiles retired, no recovery of drift fence.
        shutil.rmtree(root);report.update(scratch=None,cleanup_verified=True,status='H65_GUARDED_DB_CASES_PASS' if args.native_only else 'H65_GUARDED_DB_DIAGNOSTIC_PASS')
    except Exception as e:
        report['error']=error_code(e)
    print(json.dumps(report,sort_keys=True));return 0 if report['status'].endswith('_PASS') else 2


if __name__=='__main__':
    import multiprocessing as mp
    mp.freeze_support();sys.exit(main())
