"""Disposable integration of the actual product deny-only IPC and two role peers.

Uses the already-qualified H54 profile/ABI helpers. No real authkey is shared:
this fixture uses a public test key and a fixed inert exec.run envelope, which
must be denied. No canonical capability verification or live authorization.
"""
import base64
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import threading
import shutil

import windows_toolproxy_ipc as ipc
from windows_toolproxy_role_boundary import RolePipeBoundary, RoleBoundDenyServer
from nw_h54_role_fixture import Native, ROLES, canonical, require

TEST_KEY = bytes(range(32))  # deliberately public, fixture only
FIXED_REQUEST = {'action':'exec.run','meta':{'stream_id':'present'}}


def make_plan(run_id):
    require(type(run_id) is str and re.fullmatch('[0-9a-f]{32}',run_id),'H55_RUN_ID')
    return {r:{'moniker':'NoemaForge.NW.H55.'+r+'.'+run_id,
               'address':ipc.PIPE_PREFIX+hashlib.sha256((run_id+':'+r).encode('ascii')).hexdigest()[:32]}
            for r in ROLES}


def validate_plan(plan,run_id):
    require(type(plan) is dict and plan==make_plan(run_id),'H55_PLAN_DRIFT')
    require(len({x['address'] for x in plan.values()})==2,'H55_ADDRESS_COLLISION')
    for x in plan.values():ipc.validate_pipe_address(x['address'])


def encoded_client(own,other):
    # Only product-generated local pipe names and fixed synthetic test values.
    ipc.validate_pipe_address(own);ipc.validate_pipe_address(other)
    require(own!=other,'H55_PIPE_COLLISION')
    own=own[len('\\\\.\\pipe\\'):];other=other[len('\\\\.\\pipe\\'):]
    script=r'''
$ErrorActionPreference='Stop'
$c=$null; $x=$null; $mac=$null; $rng=$null; $result=49
function OpenPipe([string]$name) {
  return [System.IO.Pipes.NamedPipeClientStream]::new('.', $name,
    [System.IO.Pipes.PipeAccessRights]1180043, [System.IO.Pipes.PipeOptions]::Asynchronous,
    [System.Security.Principal.TokenImpersonationLevel]::Identification,
    [System.IO.HandleInheritability]::None)
}
function ReadMsg($p,[int]$limit) {
  [byte[]]$buf=New-Object byte[] $limit
  $task=$p.ReadAsync($buf,0,$limit)
  if (-not $task.Wait(4000)) { throw 'read deadline' }
  $n=$task.Result
  if (($n -le 0) -or (-not $p.IsMessageComplete)) { throw 'bounded message required' }
  return ,([byte[]]$buf[0..($n-1)])
}
function WriteMsg($p,[byte[]]$data) {
  $task=$p.WriteAsync($data,0,$data.Length)
  if (-not $task.Wait(4000)) { throw 'write deadline' }
  [void]$task.GetAwaiter().GetResult()
}
function Eq([byte[]]$a,[byte[]]$b) {
  return ([Convert]::ToBase64String($a) -ceq [Convert]::ToBase64String($b))
}
try {
  # Explicit cross-role ACL denial is required; namespace/timeout never qualifies.
  $result=51
  $x=OpenPipe '__OTHER__'
  $crossDenied=$false
  try { $x.Connect(2500) }
  catch {
    $e=$_.Exception
    while ($null -ne $e.InnerException) { $e=$e.InnerException }
    if (($e -is [System.UnauthorizedAccessException]) -or ($e.HResult -eq -2147024891)) { $crossDenied=$true }
    else { $result=42; throw 'cross connection did not return access denied' }
  }
  if (-not $crossDenied) { $result=43; throw 'cross connection unexpectedly accepted' }
  $result=52
  $x.Dispose(); $x=$null
  $result=53
  $c=OpenPipe '__OWN__'; $c.Connect(2500)
  $result=54
  $c.ReadMode=[System.IO.Pipes.PipeTransmissionMode]::Message
  $ascii=[System.Text.Encoding]::ASCII
  [byte[]]$key=[Convert]::FromBase64String('__TEST_KEY__')
  $mac=[System.Security.Cryptography.HMACSHA256]::new($key)
  $rng=[System.Security.Cryptography.RNGCryptoServiceProvider]::new()
  $result=55
  [byte[]]$ch=ReadMsg $c 128
  if (($ch.Length -ne 40) -or ($ascii.GetString($ch,0,8) -cne 'NFTP-CH1')) { throw 'challenge' }
  [byte[]]$ns=$ch[8..39]; [byte[]]$nc=New-Object byte[] 32; $rng.GetBytes($nc)
  [byte[]]$clientMac=$mac.ComputeHash([byte[]]($ascii.GetBytes('c2s|')+$ns+$nc))
  $result=56
  WriteMsg $c ([byte[]]($ascii.GetBytes('NFTP-RS1')+$clientMac+$nc))
  $result=57
  [byte[]]$confirm=ReadMsg $c 128
  [byte[]]$serverMac=$mac.ComputeHash([byte[]]($ascii.GetBytes('s2c|')+$ns+$nc))
  if (-not (Eq $confirm ([byte[]]($ascii.GetBytes('NFTP-OK1')+$serverMac)))) { throw 'confirmation' }
  $result=58
  WriteMsg $c ([Convert]::FromBase64String('__FRAME__'))
  $result=59
  [byte[]]$reply=ReadMsg $c 4096
  if (($reply.Length -le 10) -or ($ascii.GetString($reply,0,4) -cne 'NFTP') -or ($reply[4] -ne 1) -or ($reply[5] -ne 0)) { throw 'frame' }
  $len=[int]$reply[6]*16777216+[int]$reply[7]*65536+[int]$reply[8]*256+[int]$reply[9]
  if ($len -ne ($reply.Length-10)) { throw 'frame length' }
  $obj=[System.Text.Encoding]::UTF8.GetString($reply,10,$len) | ConvertFrom-Json
  if (($obj.ok -isnot [bool]) -or ($obj.ok) -or ($obj.authorized -isnot [bool]) -or ($obj.authorized) -or
      ($obj.authorization_state -cne 'BLOCKED') -or ($obj.error_class -cne 'deny') -or
      ($obj.code -cne 'WINDOWS_TOOLPROXY_FAIL_CLOSED') -or
      ($obj.blockers -cnotcontains 'EXEC_RUN_DISABLED') -or ($obj.blockers -cnotcontains 'PRIVILEGED_BINDING_DISABLED')) { throw 'typed deny required' }
  $result=60
  $c.Dispose(); $c=$null
  # Exact process exit is the result channel. No file markers, no release wait.
  $result=0
} catch {
  # Deliberately do not log exception text, paths, nonce, key or payload.
  if ($result -eq 0) { $result=49 }
}
finally {
  foreach ($resource in @($x,$c,$mac,$rng)) { if ($null -ne $resource) { try {$resource.Dispose()} catch {$result=49} } }
}
exit $result
'''
    values={'__OWN__':own,'__OTHER__':other,'__TEST_KEY__':base64.b64encode(TEST_KEY).decode('ascii'),
            '__FRAME__':base64.b64encode(ipc.encode_frame(FIXED_REQUEST)).decode('ascii')}
    for k,v in values.items():script=script.replace(k,v)
    return base64.b64encode(script.encode('utf-16-le')).decode('ascii')


def check_server(srv):
    stats=srv.stats();audit=srv.audit_snapshot()
    return (stats.get('connections')==1 and stats.get('denied')==1 and
            all(stats.get(k)==0 for k in ('errors','timeouts','handshake_failures','oversize')) and
            len(audit)==1 and audit[0].get('decision')=='deny' and audit[0].get('code')=='WINDOWS_TOOLPROXY_FAIL_CLOSED')


EXIT_STAGES = {0:'typed_deny_validated_and_disposed', 42:'cross_connection_not_acl_denial',
               43:'cross_connection_unexpectedly_accepted', 49:'client_cleanup_or_unclassified_failure',
               51:'cross_connect', 52:'cross_dispose', 53:'own_connect', 54:'read_mode_or_crypto_init',
               55:'challenge_read_or_validation', 56:'client_proof_write',
               57:'confirmation_read_or_validation', 58:'request_write',
               59:'reply_read_or_validation', 60:'pipe_dispose', 259:'running'}
STATS_KEYS = ('connections','denied','errors','timeouts','handshake_failures','oversize')
AUDIT_CODES = frozenset(('ACCEPT_FAILED','CONNECTION_FAILED','HANDSHAKE_TIMEOUT',
                         'HANDSHAKE_FAILED','FRAME_TOO_LARGE','REQUEST_TIMEOUT',
                         'TRANSPORT_CLOSED','RESPONSE_SEND_FAILED','WINDOWS_TOOLPROXY_FAIL_CLOSED',
                         'missing_stream_id'))


class SingleExchangeFixtureServer(RoleBoundDenyServer):
    """Fixture-only post-response barrier. All protocol I/O is product code.

    Keep the already-created spare pipe available for the other role's negative
    connection, without attempting to create another instance after the intended
    peer exits. Broker stops both servers after kernel-confirmed client exits.
    No request is handled by this barrier; no product authorization changes.
    """
    def _handle_connection(self, conn):
        super()._handle_connection(conn)
        # Parent stop() sets _stop and aborts active I/O before joining.
        # The product watchdog still bounds the accepted connection lifetime.
        require(self._stop.wait(25), 'H55_FIXTURE_POST_RESPONSE_STOP_TIMEOUT')


def progress(child, *, wait_process):
    srv=child.server
    stats=srv.stats() if srv is not None else {}
    audit=srv.audit_snapshot() if srv is not None else []
    state=wait_process(child.pi.hProcess,0) if child.pi.hProcess else None
    ec=child.exit_code() if state==0 else None
    return {'process_wait_state':state, 'exit_code':ec,
            'phase':EXIT_STAGES.get(ec,'unexpected_exit') if state==0 else ('running' if state==258 else 'wait_unverified'),
            'server_running':bool(srv and srv.running),
            'stats':{k:stats.get(k) for k in STATS_KEYS},
            'audit':[{'decision':r.get('decision') if r.get('decision') in ('deny','error') else 'OTHER',
                      'code':r.get('code') if r.get('code') in AUDIT_CODES else 'OTHER'}
                     for r in audit[-16:]]}


def wait_for_exchange(children, *, wait_process, now=time.monotonic, sleep=time.sleep):
    require(set(children)==set(ROLES),'H55_TWO_ROLES_REQUIRED')
    end=now()+20
    while True:
        ready=[]
        for role,child in children.items():
            report=progress(child,wait_process=wait_process)
            state=report['process_wait_state'];ec=report['exit_code']
            require(state in (0,258),'H55_PROCESS_WAIT_UNVERIFIED_'+role)
            require(report['server_running'],'H55_SERVER_STOPPED_'+role)
            require(not any(r['decision']=='error' for r in report['audit']), 'H55_SERVER_AUDIT_ERROR_'+role)
            require(not any(report['stats'].get(k) for k in ('errors','timeouts','handshake_failures','oversize')),
                    'H55_SERVER_COUNTER_ERROR_'+role)
            if state==0:
                require(ec==0,'H55_CLIENT_EXIT_'+role+'_'+str(ec)+'_'+report['phase'])
                require(check_server(child.server),'H55_SERVER_AUDIT_DRIFT_'+role)
            ready.append(state==0 and ec==0)
        if all(ready):return
        require(now()<end,'H55_EXIT_EXCHANGE_TIMEOUT');sleep(.05)


class Child:
    def __init__(self,native,root,role,sid):
        self.n,self.root,self.role,self.sid=native,root,role,sid
        self.pi=native.ProcessInfo();self.job=None;self.server=None
        self.clean_stop=False;self.drained=False

    def prepare(self,own,other):
        n=self.n;R,S=C.byref,C.sizeof;H,D,B,P,Z=n.H,n.D,n.B,n.P,n.Z
        sid=P();attrs=None;initialized=False
        try:
            n.check(n.ConvertStringSidToSidW,self.sid,R(sid))
            self.job=n.check(n.CreateJobObjectW,None,None);n.not_inheritable(self.job)
            limits=n.Extended();limits.Basic.LimitFlags=0x2008;limits.Basic.ActiveProcessLimit=1
            n.check(n.SetInformationJobObject,self.job,9,R(limits),S(limits));actual=n.Extended()
            n.check(n.QueryInformationJobObject,self.job,9,R(actual),S(actual),None)
            require(actual.Basic.LimitFlags==0x2008 and actual.Basic.ActiveProcessLimit==1,'H55_JOB_LIMIT_DRIFT')
            size=Z();n.InitializeProcThreadAttributeList(None,2,0,R(size));require(0<size.value<=65536,'H55_ATTR_SIZE')
            attrs=C.create_string_buffer(size.value);n.check(n.InitializeProcThreadAttributeList,attrs,2,0,R(size));initialized=True
            jobs=(H*1)(self.job);caps=n.Caps(sid,None,0,0)
            n.check(n.UpdateProcThreadAttribute,attrs,0,0x2000D,jobs,S(jobs),None,None)
            n.check(n.UpdateProcThreadAttribute,attrs,0,0x20009,R(caps),S(caps),None,None)
            si=n.StartupEx();si.StartupInfo.cb=S(si);si.Attributes=C.cast(attrs,P)
            command=C.create_unicode_buffer(subprocess.list2cmdline([str(n.ps),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded_client(own,other)]))
            home=self.root/'home';scratch=self.root/'temp';app=home/'AppData'
            env={'SystemRoot':str(n.system.parent),'WINDIR':str(n.system.parent),'SystemDrive':n.system.drive,'PATH':str(n.system),
                 'HOME':str(home),'USERPROFILE':str(home),'APPDATA':str(app/'Roaming'),'LOCALAPPDATA':str(app/'Local'),'TEMP':str(scratch),'TMP':str(scratch)}
            block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
            n.check(n.CreateProcessW,str(n.ps),command,None,None,False,0x00080000|0x4|0x08000000|0x400,C.cast(block,P),str(self.root),R(si),R(self.pi))
            member=B();n.check(n.IsProcessInJob,self.pi.hProcess,self.job,R(member));require(member.value,'H55_JOB_MEMBERSHIP')
            require(n.token_facts(self.pi.hProcess)==(n.owner,self.sid),'H55_TOKEN_DRIFT')
            # The actual product boundary uses the exact retained process/job handles.
            boundary=RolePipeBoundary(role=self.role,role_sid=self.sid,process_handle=self.pi.hProcess,job_handle=self.job)
            self.server=SingleExchangeFixtureServer(boundary=boundary,io_timeout=3,handshake_timeout=3)
            # Fixture only: pre-approved deterministic local name and public test key.
            self.server._address=own;self.server._authkey=TEST_KEY
            self.server.start()
        finally:
            if initialized:n.DeleteProcThreadAttributeList(attrs)
            if sid:require(not bool(n.LocalFree(sid)),'H55_SID_FREE_FAILED')

    def resume(self):
        require(self.n.ResumeThread(self.pi.hThread)==1,'H55_RESUME_FAILED')

    def exit_code(self):
        ec=self.n.D();self.n.check(self.n.GetExitCodeProcess,self.pi.hProcess,C.byref(ec));return ec.value

    def stop_server(self):
        if self.server is not None:
            report=self.server.stop(join_timeout=5)
            require(report=={'clean':True,'thread_alive':False,'listener_closed':True},'H55_SERVER_STOP_UNVERIFIED')
        self.clean_stop=True

    def cleanup(self):
        n=self.n;errors=[]
        try:self.stop_server()
        except Exception as e:errors.append(str(e))
        if self.job:
            try:
                acc=n.Accounting();n.check(n.QueryInformationJobObject,self.job,1,C.byref(acc),C.sizeof(acc),None)
                if acc.ActiveProcesses:n.check(n.TerminateJobObject,self.job,1)
                if self.pi.hProcess:
                    state=n.WaitForSingleObject(self.pi.hProcess,5000)
                    if state==258:
                        # Owned suspended child may not have joined the job on a failed launch.
                        n.check(n.TerminateProcess,self.pi.hProcess,1)
                        state=n.WaitForSingleObject(self.pi.hProcess,5000)
                    require(state==0,'H55_ROOT_EXIT_UNVERIFIED')
                deadline=time.monotonic()+5
                while True:
                    n.check(n.QueryInformationJobObject,self.job,1,C.byref(acc),C.sizeof(acc),None)
                    if acc.ActiveProcesses==0:break
                    require(time.monotonic()<deadline,'H55_JOB_DRAIN_TIMEOUT');time.sleep(.02)
                self.drained=True
            except Exception as e:
                errors.append(str(e))
                # Best-effort stop of the exact owned root; do not claim drain.
                if self.pi.hProcess and n.WaitForSingleObject(self.pi.hProcess,0)==258:
                    try:n.check(n.TerminateProcess,self.pi.hProcess,1);n.WaitForSingleObject(self.pi.hProcess,5000)
                    except Exception as stop_error:errors.append(str(stop_error))
        else:self.drained=not bool(self.pi.hProcess)
        if not self.clean_stop:
            try:self.stop_server()
            except Exception as e:errors.append(str(e))
        # Never release the borrowed handles while the serving thread may use them.
        if self.clean_stop and self.drained:
            for h in (self.pi.hThread,self.pi.hProcess,self.job):
                if h and not n.CloseHandle(h):errors.append('H55_HANDLE_CLOSE_FAILED')
        else:errors.append('H55_HANDLES_RETAINED_UNCERTAIN')
        return errors


def qualify_product(*,run_id,approval):
    plan=make_plan(run_id);validate_plan(plan,run_id)
    require(approval==hashlib.sha256(canonical(plan)).hexdigest(),'H55_APPROVAL_DRIFT')
    n=Native();owned=[];profiles={};children={};rows=[];cleanup=[];primary=None
    root=Path(tempfile.mkdtemp(prefix='nw-h55-product-')).resolve();journal=root/'cleanup.jsonl';diagnostics={}
    def record(event,**fields):
        with journal.open('a',encoding='utf-8') as f:
            f.write(json.dumps({'event':event,**fields},sort_keys=True)+'\n');f.flush();os.fsync(f.fileno())
    try:
        record('approved',plan=plan)
        for role in ROLES:
            profiles[role]=n.create_profile(plan[role]['moniker'],owned);record('created',role=role,moniker=owned[-1])
            path=root/role;home=path/'home';app=home/'AppData';scratch=path/'temp'
            for p in (app/'Local',app/'Roaming',scratch):p.mkdir(parents=True,exist_ok=True)
            principal='*'+profiles[role]
            n.acl(root,'/grant',principal+':(RX)');n.acl(path,'/grant',principal+':(RX)')
            for p in (home,scratch):n.acl(p,'/grant',principal+':(OI)(CI)(M)');n.acl(p,'/setintegritylevel','(OI)(CI)L')
        require(len(set(profiles.values()))==2,'H55_ROLE_SID_COLLISION')
        for role in ROLES:
            other=next(x for x in ROLES if x!=role)
            child=Child(n,root/role,role,profiles[role]);children[role]=child
            child.prepare(plan[role]['address'],plan[other]['address'])
        for role in ROLES:children[role].resume()
        wait_for_exchange(children,wait_process=n.WaitForSingleObject)
        for role,c in children.items():
            require(n.WaitForSingleObject(c.pi.hProcess,0)==0,'H55_CHILD_EXIT_UNVERIFIED')
            code=c.exit_code();require(code==0,'H55_CHILD_EXIT_'+role+'_'+str(code))
            c.stop_server()
            require(check_server(c.server),'H55_SERVER_AUDIT_DRIFT')
            row={'role':role,'exit_code':code,'product_typed_deny':True,'cross_role_access_denied':True,
                 'actual_peer_guard_passed':True,'clean_server_stop':True,'kernel_exit_verified':True}
            rows.append(row);record('case',result=row)
    except BaseException as e:
        primary=e
        # Capture before stop/kill/delete alters audit and marker evidence.
        for role,c in children.items():
            try:diagnostics[role]=progress(c,wait_process=n.WaitForSingleObject)
            except Exception as exc:diagnostics[role]={'diagnostic_error':type(exc).__name__}
    finally:
        for c in children.values():
            try:cleanup.extend(c.cleanup())
            except BaseException as e:cleanup.append('H55_CLEANUP_'+type(e).__name__)
        if not cleanup and all(c.drained and c.clean_stop for c in children.values()):
            for name in reversed(owned):
                hr=n.DeleteAppContainerProfile(name)
                if hr!=0:cleanup.append('H55_PROFILE_RETIRE_'+format(hr&0xffffffff,'08X'))
                else:
                    try:record('retired',moniker=name)
                    except OSError:cleanup.append('H55_RETIRE_JOURNAL_WRITE_FAILED')
        else:cleanup.append('H55_PROFILE_RETIRE_WITHHELD')
        if not cleanup:
            try:shutil.rmtree(root)
            except OSError:cleanup.append('H55_SCRATCH_REMOVE_FAILED')
    ok=primary is None and not cleanup and len(rows)==2 and len(owned)==2
    return {'status':'H55_PRODUCT_ROLE_DENY_PASS' if ok else 'H55_PRODUCT_ROLE_DENY_BLOCKED',
            'cases':rows,'result_channel':'KERNEL_PROCESS_EXIT','post_response_barrier':'FIXTURE_ONLY','error':str(primary)[:200] if primary else None,'diagnostics_before_cleanup':diagnostics,'cleanup_errors':cleanup,
            'cleanup_verified':not cleanup,'profiles_retired':len(owned)==2 and not cleanup,
            'retained_journal':str(journal) if cleanup else None,'product_role_transport_verified':ok,
            'canonical_capability_epoch_lease_attested':False,'product_toolproxy_attested':False,
            'owner_grant_issued':False,'provider_calls':0,'release':'BLOCKED'}
