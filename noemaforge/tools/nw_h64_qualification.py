"""Pinned, disposable H6.4 Windows diagnostic; never a live admission gate.
Run with Python -I -B. Default prints plan only; --execute-disposable explicitly
permits new test profiles, fixed inert processes and scratch SQLite only.
"""
import argparse
import base64
from contextlib import closing
import ctypes as C
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

COMMIT = '210d8dc6a3d32d47297f3842426ebdf09da7b9dd'
PINS = {
    'tools/nw_windows_job_witness.py': '1b1e960890bc452671ec3442222dd8b0b103769b',
    'tools/nw_native_physical_fence.py': '0f061a17354a3ba2e2f78d62345a177d9cf969d6',
    'src/pipeline_lease_atomic.py': '90cfe905f8fe85efbe174d6ab536c4466a56072a',
    'src/pipeline_lease_physical.py': '87550c55efc3c5559d1b541432a175cc058f63b7',
    'tools/nw_h54_role_fixture.py': '099ce5dca53bf51b9b9a3b96bd8170d0e9bff574',
    'tools/nw_h5_message_fixture.py': 'a6833d141c544d64d3b725a969ca3521aa503d7e',
    'tests/test_nw_windows_job_witness.py': '14c26e9589709a39181cc6e1c9c9a121c4175572',
    'tests/test_pipeline_lease_physical.py': '65f774ad7f3103f5ce8844d50300e04f1ddc7725',
}
TARGETED = ('test_multiprocess_one_reservation', 'test_crash_after_reserve',
            'test_expiry_does_not_clear_and_drain_can_complete',
            'test_marker_removed_does_not_clear', 'test_audit_removed_does_not_clear',
            'test_old_writer_preempt_does_not_clear', 'test_legacy_replacement_does_not_clear')
MEMORY = 512 * 1024**2


def need(ok, code):
    if not ok:
        raise ValueError(code)


class NormalExitEvidenceError(ValueError):
    """The witness observed drain, but the fixed diagnostic worker failed its contract."""
    def __init__(self, evidence):
        super().__init__('H64_NORMAL_EXIT_EVIDENCE')
        self.evidence = evidence


def normal_exit_evidence(drain, job):
    # Fixed scalar observations only; never log the process environment or command output.
    return {'root_exit': drain.exit_code, 'root_exit_hex': f'0x{drain.exit_code:08X}',
            'total': drain.total, 'derived_drained': drain.terminated,
            'raw_total': job.total, 'raw_active': job.active,
            'raw_limit_terminated': job.limit_terminated, 'raw_pid_count': len(job.pids)}


def require_normal_exit(evidence):
    # ActiveProcessLimit bounds simultaneous membership, not lifetime accounting.
    # Keep both the independent witness and the separate raw snapshot consistent.
    # TotalProcesses may include unsuccessful associations; no claim about the
    # identity or successful exit of every process follows from this counter.
    fields = ('root_exit', 'total', 'derived_drained', 'raw_total', 'raw_active',
              'raw_limit_terminated', 'raw_pid_count')
    if not (all(type(evidence[k]) is int for k in fields) and
            evidence['root_exit'] == 0 and
            1 <= evidence['total'] == evidence['derived_drained'] == evidence['raw_total'] <= 0xffffffff and
            evidence['raw_active'] == evidence['raw_pid_count'] == evidence['raw_limit_terminated'] == 0):
        raise NormalExitEvidenceError(evidence)


def blob(raw):
    return hashlib.sha1(b'blob '+str(len(raw)).encode('ascii')+b'\0'+raw).hexdigest()


def isolated_env(root):
    env = {k: os.environ[k] for k in ('SystemRoot','WINDIR','SystemDrive','PATH','PATHEXT','COMSPEC','LANG') if k in os.environ}
    home, temp = root/'home', root/'temp'
    for p in (home,temp,home/'AppData'/'Local',home/'AppData'/'Roaming',root/'templates'):
        p.mkdir(parents=True,exist_ok=True)
    config=root/'empty.gitconfig';config.touch(exist_ok=True)
    env.update(HOME=str(home),USERPROFILE=str(home),APPDATA=str(home/'AppData'/'Roaming'),
               LOCALAPPDATA=str(home/'AppData'/'Local'),TEMP=str(temp),TMP=str(temp),TMPDIR=str(temp),
               GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL=str(config),GIT_CONFIG_COUNT='0',
               GIT_TEMPLATE_DIR=str(root/'templates'),GIT_TERMINAL_PROMPT='0',GIT_OPTIONAL_LOCKS='0',
               GIT_NO_REPLACE_OBJECTS='1',GIT_NO_LAZY_FETCH='1',GIT_ALLOW_PROTOCOL='')
    return env


def stage(repo, root, env):
    git=shutil.which('git')
    need(git is not None,'H64_GIT_REQUIRED')
    def read(*args):
        p=subprocess.run([git,'--no-replace-objects','-C',str(repo),*args],env=env,
                         stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                         timeout=20,check=False)
        need(p.returncode==0 and len(p.stdout)<=250000,'H64_LOCAL_GIT_OBJECT_REQUIRED')
        return p.stdout
    need(read('cat-file','-t',COMMIT).strip()==b'commit','H64_COMMIT_REQUIRED')
    for name,digest in PINS.items():
        raw=read('cat-file','blob',COMMIT+':noemaforge/'+name)
        need(blob(raw)==digest,'H64_SOURCE_PIN_DRIFT')
        compile(raw,name,'exec')
        p=root/'noemaforge'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        need(blob(p.read_bytes())==digest,'H64_STAGE_READBACK')
    for folder in ('src','tools','tests'):
        sys.path.insert(0,str(root/'noemaforge'/folder))


def fixture_modules():
    import pipeline_lease_atomic as a
    import pipeline_lease_physical as f
    import nw_native_physical_fence as b
    import nw_windows_job_witness as w
    import test_pipeline_lease_physical as t
    return a,f,b,w,t


def new_db(root):
    a,f,b,w,t=fixture_modules()
    root.mkdir();db=root/'pipeline_registry.sqlite'
    with closing(t.connect(db)) as c:
        need(c.execute('PRAGMA journal_mode=WAL').fetchone()==('wal',),'H64_WAL_REQUIRED')
        c.execute(t.LEASE_SCHEMA);c.execute(t.EVENT_SCHEMA);c.commit()
        a.acquire(c,owner='broker',task_id='task',lease_id='lease-1',ttl_seconds=600)
    return db


def reserve(db):
    a,f,b,w,t=fixture_modules()
    return b.BrokerPhysicalFence(pin=b.PhysicalLeasePin(str(db),'lease-1','broker','task'),scope=t.SCOPE)


def check_pending(db, expected):
    a,f,b,w,t=fixture_modules()
    with closing(t.connect(db)) as c:
        for action in (lambda:a.active_snapshot(c),lambda:a.finish(c,lease_id='lease-1'),
                       lambda:a.acquire(c,owner='other',task_id='other',preempt=True)):
            try:action()
            except a.LeaseError as e:need(str(e)=='lease_physical_fence_pending','H64_WRONG_DENIAL')
            else:raise ValueError('H64_FENCE_BYPASSED')
        need(not c.in_transaction,'H64_TRANSACTION_LEAK')
        rows=c.execute('SELECT event_type,payload FROM events WHERE run_id=? ORDER BY id',(f.RUN,)).fetchall()
        need(tuple(r[0] for r in rows)==expected,'H64_AUDIT_DRIFT')
        return json.loads(rows[-1][1])['root']


def check_closed(db, drain):
    a,f,b,w,t=fixture_modules()
    with closing(t.connect(db)) as c:
        rows=c.execute('SELECT event_type,payload FROM events WHERE run_id=? ORDER BY id',(f.RUN,)).fetchall()
        need(tuple(r[0] for r in rows)==(f.OPEN,f.BOUND,f.CLOSED),'H64_CLOSE_AUDIT_DRIFT')
        rec=json.loads(rows[-1][1])
        need(rec['root']=={'pid':drain.pid,'creation_ticks':drain.creation_ticks} and
             rec['drain']=={'exit_code':drain.exit_code,'total':drain.total,'terminated':drain.terminated},'H64_CLOSE_EVIDENCE_DRIFT')
        need(a.finish(c,lease_id='lease-1')['state']=='released','H64_RELEASE_FAILED')
        need(a.acquire(c,owner='next',task_id='next')['owner']=='next','H64_NEXT_LEASE_FAILED')


def profile(n, case, run_id, journal, owned):
    name='NoemaForge.NW.H64.'+case+'.'+run_id
    record(journal,'profile_intent',name=name)
    sid=n.create_profile(name,owned)
    record(journal,'profile_created',name=name)
    return name,sid


def record(journal,event,**data):
    with journal.open('a',encoding='utf-8') as out:
        out.write(json.dumps({'event':event,**data},sort_keys=True)+'\n');out.flush();os.fsync(out.fileno())


def retire(n,name,journal):
    need(n.DeleteAppContainerProfile(name)==0,'H64_PROFILE_RETIRE_FAILED')
    record(journal,'profile_retired',name=name)


def prepare_scratch(n,root,sid):
    home=root/'home';app=home/'AppData';temp=root/'temp'
    for p in (app/'Local',app/'Roaming',temp):p.mkdir(parents=True)
    principal='*'+sid
    # Grant only the fresh case directory, never the broker database or repo.
    n.acl(root.parent,'/grant',principal+':(X)')  # traversal only, no inheritance
    n.acl(root,'/grant',principal+':(RX)')
    for p in (home,temp):
        n.acl(p,'/grant',principal+':(OI)(CI)(M)');n.acl(p,'/setintegritylevel','(OI)(CI)L')


class InertJob:
    def __init__(self,n,root,sid):
        self.n,self.root,self.sid=n,root,sid;self.pi=n.ProcessInfo();self.job=None;self.witness=None

    def create(self):
        _,_,_,w,_=fixture_modules();n=self.n;R,S=C.byref,C.sizeof
        H,P,Z=n.H,n.P,n.Z;sid=P();attrs=None;initialized=False
        try:
            n.check(n.ConvertStringSidToSidW,self.sid,R(sid))
            self.job=n.check(n.CreateJobObjectW,None,None);n.not_inheritable(self.job)
            lim=n.Extended();lim.Basic.LimitFlags=w.JOB_FLAGS;lim.Basic.ActiveProcessLimit=1;lim.JobMemoryLimit=MEMORY
            n.check(n.SetInformationJobObject,self.job,9,R(lim),S(lim))
            size=Z();n.InitializeProcThreadAttributeList(None,2,0,R(size));need(0<size.value<=65536,'H64_ATTR_SIZE')
            attrs=C.create_string_buffer(size.value);n.check(n.InitializeProcThreadAttributeList,attrs,2,0,R(size));initialized=True
            jobs=(H*1)(self.job);caps=n.Caps(sid,None,0,0)
            n.check(n.UpdateProcThreadAttribute,attrs,0,0x2000D,jobs,S(jobs),None,None)
            n.check(n.UpdateProcThreadAttribute,attrs,0,0x20009,R(caps),S(caps),None,None)
            si=n.StartupEx();si.StartupInfo.cb=S(si);si.Attributes=C.cast(attrs,P)
            script=base64.b64encode('exit 0'.encode('utf-16-le')).decode('ascii')
            cmd=C.create_unicode_buffer(subprocess.list2cmdline([str(n.ps),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',script]))
            home=self.root/'home';temp=self.root/'temp';app=home/'AppData'
            env={'SystemRoot':str(n.system.parent),'WINDIR':str(n.system.parent),'SystemDrive':n.system.drive,'PATH':str(n.system),
                 'HOME':str(home),'USERPROFILE':str(home),'APPDATA':str(app/'Roaming'),'LOCALAPPDATA':str(app/'Local'),'TEMP':str(temp),'TMP':str(temp)}
            block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
            n.check(n.CreateProcessW,str(n.ps),cmd,None,None,False,0x80000|0x4|0x08000000|0x400,C.cast(block,P),str(self.root),R(si),R(self.pi))
            expected=w.ExpectedRoot(self.pi.Pid,n.owner,self.sid,str(n.ps),(),1,MEMORY)
            self.witness=w.retain_root_job(expected=expected,process_handle=self.pi.hProcess,job_handle=self.job)
            return self.witness.observe_before_resume()
        finally:
            if initialized:n.DeleteProcThreadAttributeList(attrs)
            if sid:need(not bool(n.LocalFree(sid)),'H64_SID_FREE_FAILED')

    def wait_drain(self,journal):
        n=self.n;_,_,_,w,_=fixture_modules()
        need(n.ResumeThread(self.pi.hThread)==1,'H64_RESUME_FAILED')
        need(n.WaitForSingleObject(self.pi.hProcess,20000)==0,'H64_ROOT_EXIT_TIMEOUT')
        end=time.monotonic()+5;native=w._Native()
        while True:
            job=native.job(self.job)
            if job.active==0:break
            need(time.monotonic()<end,'H64_JOB_DRAIN_TIMEOUT');time.sleep(.02)
        drain=self.witness.observe_drained()
        evidence=normal_exit_evidence(drain,job)
        record(journal,'normal_exit_observation',**evidence)
        require_normal_exit(evidence)
        return drain,evidence

    def close(self,*,abort=False):
        n=self.n;errors=[]
        # Only exact handles of this owned diagnostic job/root are ever stopped.
        try:
            if self.job:
                acc=n.Accounting();n.check(n.QueryInformationJobObject,self.job,1,C.byref(acc),C.sizeof(acc),None)
                if abort and acc.ActiveProcesses:n.check(n.TerminateJobObject,self.job,1)
                if self.pi.hProcess:
                    state=n.WaitForSingleObject(self.pi.hProcess,5000)
                    if abort and state==258:
                        # Defensive partial-create case: still the exact owned root.
                        n.check(n.TerminateProcess,self.pi.hProcess,1);state=n.WaitForSingleObject(self.pi.hProcess,5000)
                    need(state==0,'H64_ROOT_CLEANUP_UNVERIFIED')
                end=time.monotonic()+5
                while True:
                    n.check(n.QueryInformationJobObject,self.job,1,C.byref(acc),C.sizeof(acc),None)
                    if acc.ActiveProcesses==0:break
                    need(time.monotonic()<end,'H64_CLEANUP_DRAIN_TIMEOUT');time.sleep(.02)
            else:need(not self.pi.hProcess,'H64_JOB_HANDLE_MISSING')
        except Exception as e:
            errors.append(e)
            if abort and self.pi.hProcess and n.WaitForSingleObject(self.pi.hProcess,0)==258:
                try:n.check(n.TerminateProcess,self.pi.hProcess,1);need(n.WaitForSingleObject(self.pi.hProcess,5000)==0,'H64_ROOT_CLEANUP_UNVERIFIED')
                except Exception as stop:errors.append(stop)
        if errors and not abort:raise errors[0]  # retain handles for abort path
        # On abort even uncertain cleanup must attempt to close all owned handles.
        if self.witness is not None:
            try:self.witness.close();self.witness=None
            except Exception as e:errors.append(e)
        for obj,key in ((self.pi,'hThread'),(self.pi,'hProcess'),(self,'job')):
            h=getattr(obj,key)
            if h:
                try:n.check(n.CloseHandle,h);setattr(obj,key,None)
                except Exception as e:errors.append(e)
        if errors:raise errors[0]


def clean_case(n,root,run_id,journal):
    a,f,b,w,t=fixture_modules();owned=[];name,sid=profile(n,'clean',run_id,journal,owned)
    scratch=root/'clean-worker';prepare_scratch(n,scratch,sid)
    db=new_db(root/'clean-db');fence=reserve(db);job=InertJob(n,scratch,sid);closed=False
    try:
        fence.verify(bound=False);obs=job.create();fence.bind_root(obs)
        need(check_pending(db,(f.OPEN,f.BOUND))=={'pid':obs.pid,'creation_ticks':obs.creation_ticks},'H64_BIND_DRIFT')
        try:job.witness.observe_drained()
        except ValueError as e:need(str(e)=='JOB_WITNESS_ROOT_EXIT_UNPROVEN','H64_WRONG_ROOT_DENIAL')
        else:raise ValueError('H64_LIVE_ROOT_DRAIN_ACCEPTED')
        need(job.witness.observe_before_resume()==obs,'H64_ROOT_DRIFT');fence.verify(bound=True)
        try:
            drain,evidence=job.wait_drain(journal)
        except NormalExitEvidenceError as e:
            # Exact root already signaled and independent witness verified drain.
            # Do NOT complete the fence on a failed worker contract. Only after
            # clean handle close and exact profile retirement can crash run safely.
            job.close();closed=True
            retire(n,name,journal)
            need(check_pending(db,(f.OPEN,f.BOUND))=={'pid':obs.pid,'creation_ticks':obs.creation_ticks},'H64_FAILED_EXIT_FENCE_LOST')
            return {'case':'native_clean','status':'BLOCKED','error':str(e),**e.evidence,
                    'witness_drain_observed':True,'pre_resume_denial':True,'next_lease':False,
                    'fence_pending':True,'profile_retired':True,'audit':['OPEN','BOUND']}
        job.close();closed=True
        retire(n,name,journal)
        fence.complete(drain);check_closed(db,drain)
        return {'case':'native_clean','status':'PASS',**evidence,'witness_drain_observed':True,
                'pre_resume_denial':True,'next_lease':True,'profile_retired':True,
                'audit':['OPEN','BOUND','CLOSED']}
    finally:
        try:
            if not closed:job.close(abort=True)
        finally:fence.close()


def crash_child(scratch,sid,db,pipe):
    # The child has its own broker handles and no real authorization. It never
    # resumes the inert root; only an explicit parent handshake triggers exit.
    from nw_h54_role_fixture import Native
    n=Native();fence=reserve(db);job=InertJob(n,scratch,sid)
    try:
        fence.verify(bound=False);obs=job.create();fence.bind_root(obs);fence.verify(bound=True)
        pipe.send((obs.pid,obs.creation_ticks))
        need(pipe.poll(20) and pipe.recv()=='CRASH_TEST_BROKER','H64_CRASH_ACK_REQUIRED')
        os._exit(37)
    finally:
        try:job.close(abort=True)
        finally:fence.close();pipe.close()


def crash_case(n,root,run_id,journal):
    a,f,b,w,t=fixture_modules();owned=[];name,sid=profile(n,'crash',run_id,journal,owned)
    scratch=root/'crash-worker';prepare_scratch(n,scratch,sid);db=new_db(root/'crash-db')
    ctx=mp.get_context('spawn');parent,child=ctx.Pipe();p=ctx.Process(target=crash_child,args=(scratch,sid,db,child));h=None;started=False
    try:
        p.start();started=True;child.close()
        need(parent.poll(30),'H64_CRASH_CHILD_TIMEOUT');pid,ticks=parent.recv()
        need(type(pid) is int and pid>0 and type(ticks) is int and ticks>0,'H64_CRASH_IDENTITY')
        need(check_pending(db,(f.OPEN,f.BOUND))=={'pid':pid,'creation_ticks':ticks},'H64_CRASH_BIND_DRIFT')
        # Read-only process handle, no Job duplication (kill-on-last-close).
        k=C.WinDLL('kernel32',use_last_error=True);open_process=k.OpenProcess
        open_process.restype=n.H;open_process.argtypes=[n.D,n.B,n.D]
        h=n.check(open_process,0x00101000,False,pid);native=w._Native()
        need(native.identity(h)==(pid,ticks) and native.alive(h),'H64_CRASH_ROOT_DRIFT')
        parent.send('CRASH_TEST_BROKER');p.join(15);need(p.exitcode==37,'H64_CRASH_EXIT_UNVERIFIED')
        need(n.WaitForSingleObject(h,10000)==0 and native.identity(h)==(pid,ticks),'H64_CRASH_ROOT_EXIT_UNVERIFIED')
        need(check_pending(db,(f.OPEN,f.BOUND))=={'pid':pid,'creation_ticks':ticks},'H64_CRASH_FENCE_LOST')
        # The single owned root never resumed; no native Job drain assertion is
        # made after handle loss, and no completion/recovery API is called.
        n.check(n.CloseHandle,h);h=None;retire(n,name,journal)
        return {'case':'native_crash_before_resume','status':'PASS','broker_exit':37,'root_exit_signaled':True,
                'fence_pending':True,'job_drain_attested':False,'profile_retired':True,'audit':['OPEN','BOUND']}
    finally:
        try:
            if started and p.is_alive():p.terminate();p.join(10)
            if started and not p.is_alive():p.close()
        finally:
            parent.close();child.close()
            if h:n.check(n.CloseHandle,h)


def run_tests():
    import test_nw_windows_job_witness as t
    import test_pipeline_lease_physical as f
    loader=unittest.TestLoader();w=loader.loadTestsFromModule(t)
    need(w.countTestCases()==29,'H64_WITNESS_COUNT_DRIFT')
    tests=unittest.TestSuite([w,loader.loadTestsFromNames(['PhysicalFenceTests.'+x for x in TARGETED],f)])
    need(tests.countTestCases()==36,'H64_TEST_COUNT_DRIFT')
    result=unittest.TextTestRunner(verbosity=1,stream=sys.stderr).run(tests)
    need(result.wasSuccessful() and result.testsRun==36 and not result.skipped and not result.expectedFailures and not result.unexpectedSuccesses,'H64_REGRESSION_BLOCKED')
    return result.testsRun


def run_native_cases(n,root,run_id,journal,report,*,clean_only=False):
    clean=clean_case(n,root,run_id,journal)
    report['cases'].append(clean)
    # A returned blocked clean case has already confirmed drain, closed handles,
    # retired the exact profile and verified pending audit. Any uncertain cleanup
    # raises instead and prevents starting the independent crash case.
    if clean['status']=='BLOCKED':
        report['error']=clean['error']
    if not clean_only:
        report['cases'].append(crash_case(n,root,run_id,journal))
    return all(case['status']=='PASS' for case in report['cases'])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--repo',type=Path);p.add_argument('--execute-disposable',action='store_true');p.add_argument('--native-only',action='store_true',help='Do not rerun the unchanged 36 tests; use only with recorded prior Windows PASS on these exact pins')
    p.add_argument('--clean-only',action='store_true',help='Only repeat the clean case; requires --native-only and recorded prior crash PASS on identical pins')
    args=p.parse_args()
    if args.native_only and not args.execute_disposable:p.error('--native-only requires --execute-disposable')
    if args.clean_only and not args.native_only:p.error('--clean-only requires --native-only')
    plan={'commit':COMMIT,'source_pins':PINS,'cases':['36 targeted tests','native_clean','native_crash_before_resume'],
          'fixed_worker':'system PowerShell exit 0','network_capabilities':0,'profile_count':2,
          'provider_calls':0,'real_grant':False,'release':'BLOCKED','native_only_supported':True,'clean_only_supported':True}
    if not args.execute_disposable:
        print(json.dumps({'status':'H64_PLAN_ONLY',**plan},sort_keys=True));return 0
    report={'status':'H64_DIAGNOSTIC_BLOCKED','commit':COMMIT,'provider_calls':0,'real_grant':False,
            'actual_host_attested':False,'canonical_db_protected':False,'release':'BLOCKED','cases':[]}
    root=None
    try:
        need(sys.platform=='win32' and C.sizeof(C.c_void_p)==8,'H64_WINDOWS64_REQUIRED')
        need(sys.flags.isolated and sys.flags.dont_write_bytecode,'H64_PYTHON_ISOLATED_REQUIRED')
        need(not C.windll.shell32.IsUserAnAdmin(),'H64_NON_ELEVATED_REQUIRED')
        need(args.repo is not None and args.repo.is_dir(),'H64_REPO_REQUIRED')
        root=Path(tempfile.mkdtemp(prefix='nw-h64-')).resolve();report['scratch']=str(root)
        env=isolated_env(root);stage(args.repo.resolve(),root,env);os.environ.clear();os.environ.update(env)
        report['verified_source_files']=len(PINS)
        report['tests']=0 if args.native_only else run_tests()
        report['tests_status']='NOT_RERUN_REQUIRES_PRIOR_EXACT_WINDOWS_PASS' if args.native_only else 'PASS'
        from nw_h54_role_fixture import Native
        n=Native();run_id=uuid.uuid4().hex;journal=root/'cleanup.jsonl';record(journal,'approved_disposable',run_id=run_id)
        report['crash_status']='NOT_RERUN_REQUIRES_PRIOR_EXACT_WINDOWS_PASS' if args.clean_only else 'SELECTED'
        if run_native_cases(n,root,run_id,journal,report,clean_only=args.clean_only):
            # Only after selected cases retired their exact new profiles. The crash DB
            # is deliberately pending; deletion here is scratch disposal, not recovery.
            shutil.rmtree(root);report['scratch']=None;report['cleanup_verified']=True
            report['status']=('H64_NATIVE_CLEAN_CASE_PASS' if args.clean_only else
                              'H64_NATIVE_FENCE_CASES_PASS' if args.native_only else 'H64_NATIVE_FENCE_DIAGNOSTIC_PASS')
        else:
            # Keep both disposable DBs and the journal for diagnosis; no recovery.
            report['profiles_retired']=all(case['profile_retired'] for case in report['cases'])
    except Exception as e:
        # Retain scratch/journal on ANY uncertain cleanup or failed assertion.
        report['error']=str(e)[:160] if isinstance(e,ValueError) and str(e).startswith(('H64_','H54_','JOB_WITNESS_','physical_fence_','lease_')) else type(e).__name__
    print(json.dumps(report,sort_keys=True));return 0 if report['status'].endswith('_PASS') else 2


if __name__=='__main__':
    mp.freeze_support();sys.exit(main())
