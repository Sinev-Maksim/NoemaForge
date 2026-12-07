"""Disposable H3 IPv4 TCP differential test. No provider, DNS or payload traffic.

Only an explicitly selected owner-controlled RFC1918 TCP endpoint is contacted.
The already-qualified NetSecurity rule operations are reused unchanged. The
worker is a fixed system PowerShell socket canary, never a native model CLI.
A timeout is inconclusive; PASS requires explicit access denial, unchanged
host connectivity, and a cross-role positive control. Not a production attestor.
"""
import argparse
import base64
import ctypes as C
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from nw_h3_deny_qualification import (WindowsHost, ROLES, require, canonical,
                                       make_plan, verify_snapshot, journal_append)

CAPABILITY = 'S-1-15-3-3'
PRIVATE = tuple(ipaddress.IPv4Network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
STORES = ('PersistentStore','ActiveStore')
OUTCOMES = {0:'CONNECTED',13:'WSAEACCES_10013',14:'TIMEOUT',15:'OTHER_SOCKET_ERROR'}


def endpoint(ip, port):
    require(type(ip) is str and type(port) is int and 1 <= port <= 65535,'H3_TCP_ENDPOINT')
    addr = ipaddress.IPv4Address(ip)
    require(str(addr)==ip and any(addr in net for net in PRIVATE),'H3_OWNER_PRIVATE_IPV4_REQUIRED')
    return {'ip':ip,'port':port}


def packet_plan(run_id, sids, ip, port):
    target=endpoint(ip,port); spec=make_plan(run_id,sids)
    plan={'schema':'noemaforge.nw-h3-packet-qualification/v1','run_id':run_id,
          'profiles':spec['profiles'],'rules':spec['rules'],'rule_spec_sha256':spec['sha256'],
          'target':target,'capability':CAPABILITY,'connect_timeout_ms':3000,
          'max_host_connections':4,'max_container_connections':6,
          'no_payload':True,'no_dns':True,'no_loopback_exemption':True,
          'live_dispatch_authorized':False,'release':'BLOCKED'}
    plan['sha256']=hashlib.sha256(canonical(plan)).hexdigest();return plan


def validate_plan(plan):
    require(type(plan) is dict and type(plan.get('profiles')) is list and len(plan['profiles'])==2,'H3_PACKET_PLAN_SCHEMA')
    require(plan==packet_plan(plan['run_id'],{p['role']:p['sid'] for p in plan['profiles']},
                              plan['target']['ip'],plan['target']['port']),'H3_PACKET_PLAN_DRIFT')


def socket_command(target):
    t=endpoint(target['ip'],target['port'])
    # Strictly canonical IPv4 + integer port, not arbitrary PowerShell.
    source=r"""
$ErrorActionPreference='Stop'
$s=$null; $code=15
try {
    $s=[Net.Sockets.Socket]::new([Net.Sockets.AddressFamily]::InterNetwork,[Net.Sockets.SocketType]::Stream,[Net.Sockets.ProtocolType]::Tcp)
    $a=$s.BeginConnect([Net.IPAddress]::Parse('__IP__'),__PORT__,$null,$null)
    if (-not $a.AsyncWaitHandle.WaitOne(3000)) { $code=14 }
    else { $s.EndConnect($a); if($s.Connected){$code=0} }
} catch {
    $e=$_.Exception
    while($null -ne $e) {
        if($e -is [Net.Sockets.SocketException]) {
            if($e.NativeErrorCode -eq 10013){$code=13}
            elseif($e.NativeErrorCode -eq 10060){$code=14}
            break
        }
        $e=$e.InnerException
    }
} finally { if($null -ne $s){$s.Dispose()} }
exit $code
""".replace('__IP__',t['ip']).replace('__PORT__',str(t['port']))
    return base64.b64encode(source.encode('utf-16-le')).decode('ascii')


class PacketHost(WindowsHost):
    def __init__(self):
        super().__init__();self.quiescent=True

    def host_connect(self,target):
        t=endpoint(target['ip'],target['port'])
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as s:
                s.settimeout(3);s.connect((t['ip'],t['port']))
            return 'CONNECTED'
        except OSError:return 'HOST_CONNECT_FAILED'

    def role_connect(self,profile,target):
        require(self.quiescent,'H3_PREVIOUS_PROCESS_DRAIN_UNVERIFIED')
        require(self.derive_sid(profile['moniker'])==profile['sid'],'H3_PROBE_SID_DRIFT')
        self.quiescent=False
        code=run_socket_canary(self,profile,target)
        self.quiescent=True
        return OUTCOMES[code]


def run_socket_canary(host,profile,target):
    """Fixed one-process low-integrity AppContainer, no inherited handles."""
    from ctypes import wintypes as W
    H,D,B,P,Z=W.HANDLE,W.DWORD,W.BOOL,C.c_void_p,C.c_size_t
    R,S=C.byref,C.sizeof
    K=C.WinDLL('kernel32',use_last_error=True);A=C.WinDLL('advapi32',use_last_error=True)
    def bind(dll,name,result,*args):
        f=getattr(dll,name);f.restype=result;f.argtypes=args;return f
    def api(name,result,*args):return bind(K,name,result,*args)
    def check(f,*args):
        C.set_last_error(0);v=f(*args);require(bool(v),f.__name__+'_WIN32_'+str(C.get_last_error()));return v
    class Basic(C.Structure):
        _fields_=[('UserTime',C.c_int64),('JobTime',C.c_int64),('LimitFlags',D),('MinWS',Z),('MaxWS',Z),('ActiveProcessLimit',D),('Affinity',Z),('PriorityClass',D),('SchedulingClass',D)]
    class Extended(C.Structure):
        _fields_=[('Basic',Basic),('IO',C.c_uint64*6),('ProcessMemoryLimit',Z),('JobMemoryLimit',Z),('PeakProcessMemoryUsed',Z),('PeakJobMemoryUsed',Z)]
    class Accounting(C.Structure):
        _fields_=[('Times',C.c_int64*4),('Faults',D),('TotalProcesses',D),('ActiveProcesses',D),('Terminated',D)]
    class Startup(C.Structure):
        _fields_=[('cb',D),('Reserved',W.LPWSTR),('Desktop',W.LPWSTR),('Title',W.LPWSTR),('Numbers',D*8),('Show',W.WORD),('Reserved2',W.WORD),('ReservedPtr',P),('Input',H),('Output',H),('Error',H)]
    class StartupEx(C.Structure):_fields_=[('StartupInfo',Startup),('Attributes',P)]
    class ProcessInfo(C.Structure):_fields_=[('hProcess',H),('hThread',H),('Pid',D),('Tid',D)]
    class SidAttr(C.Structure):_fields_=[('Sid',P),('Attributes',D)]
    class TokenGroups(C.Structure):_fields_=[('Count',D),('Groups',SidAttr*1)]
    class Caps(C.Structure):_fields_=[('Sid',P),('Capabilities',P),('Count',D),('Reserved',D)]
    require(S(Extended)==144 and S(StartupEx)==112 and S(ProcessInfo)==24 and S(SidAttr)==16,'H3_WIN32_ABI')
    create_job=api('CreateJobObjectW',H,P,W.LPCWSTR)
    set_job=api('SetInformationJobObject',B,H,C.c_int,P,D);query_job=api('QueryInformationJobObject',B,H,C.c_int,P,D,P)
    terminate_job=api('TerminateJobObject',B,H,W.UINT);get_flags=api('GetHandleInformation',B,H,C.POINTER(D))
    init=api('InitializeProcThreadAttributeList',B,P,D,D,C.POINTER(Z));update=api('UpdateProcThreadAttribute',B,P,D,Z,P,Z,P,P);delete=api('DeleteProcThreadAttributeList',None,P)
    create=api('CreateProcessW',B,W.LPCWSTR,W.LPWSTR,P,P,B,D,P,W.LPCWSTR,P,C.POINTER(ProcessInfo))
    member=api('IsProcessInJob',B,H,H,C.POINTER(B));resume=api('ResumeThread',D,H);wait=api('WaitForSingleObject',D,H,D)
    close=api('CloseHandle',B,H);exit_code=api('GetExitCodeProcess',B,H,C.POINTER(D));terminate=api('TerminateProcess',B,H,W.UINT)
    sid_parse=bind(A,'ConvertStringSidToSidW',B,W.LPCWSTR,C.POINTER(P));equal_sid=bind(A,'EqualSid',B,P,P);free=api('LocalFree',H,H)
    open_token=bind(A,'OpenProcessToken',B,H,D,C.POINTER(H));token_info=bind(A,'GetTokenInformation',B,H,C.c_int,P,D,C.POINTER(D))
    def token_buffer(kind):
        needed=D();token_info(tok,kind,None,0,R(needed));require(0<needed.value<=65536,'H3_TOKEN_BUFFER')
        buf=C.create_string_buffer(needed.value);check(token_info,tok,kind,buf,needed.value,R(needed));return buf
    ps=host.powershell;icacls=host.system/'icacls.exe';require(ps.is_file() and icacls.is_file(),'H3_SYSTEM_TOOLS')
    encoded=socket_command(target);sid=P();cap_sid=P();low_sid=P();tok=H();pi=ProcessInfo();job=None;attrs=None;initialized=False
    with tempfile.TemporaryDirectory(prefix='nw-h3-packet-child-') as td:
        root=Path(td).resolve();home=root/'home';app=home/'AppData';local=app/'Local';roaming=app/'Roaming';scratch=root/'temp'
        for p in (local,roaming,scratch):p.mkdir(parents=True,exist_ok=True)
        def acl(p,*args):
            cp=subprocess.run([str(icacls),str(p),*args],cwd=str(root),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,shell=False)
            require(cp.returncode==0,'H3_FIXTURE_ACL')
        primary=None;cleanup=[];result=None
        try:
            check(sid_parse,profile['sid'],R(sid));check(sid_parse,CAPABILITY,R(cap_sid));check(sid_parse,'S-1-16-4096',R(low_sid))
            principal='*'+profile['sid'];acl(root,'/grant',principal+':(RX)')
            for p in (home,scratch):acl(p,'/grant',principal+':(OI)(CI)(M)');acl(p,'/setintegritylevel','(OI)(CI)L')
            job=check(create_job,None,None);flags=D();check(get_flags,job,R(flags));require(not flags.value&1,'H3_JOB_INHERITABLE')
            limits=Extended();limits.Basic.LimitFlags=0x2008;limits.Basic.ActiveProcessLimit=1
            check(set_job,job,9,R(limits),S(limits));observed=Extended();check(query_job,job,9,R(observed),S(observed),None)
            require(observed.Basic.LimitFlags==0x2008 and observed.Basic.ActiveProcessLimit==1,'H3_JOB_LIMIT_DRIFT')
            size=Z();init(None,2,0,R(size));require(0<size.value<=65536,'H3_ATTRIBUTE_SIZE');attrs=C.create_string_buffer(size.value)
            check(init,attrs,2,0,R(size));initialized=True;jobs=(H*1)(job);cap=SidAttr(cap_sid,4);caps=Caps(sid,C.cast(R(cap),P),1,0)
            check(update,attrs,0,0x2000D,jobs,S(jobs),None,None);check(update,attrs,0,0x20009,R(caps),S(caps),None,None)
            si=StartupEx();si.StartupInfo.cb=S(si);si.Attributes=C.cast(attrs,P)
            command=C.create_unicode_buffer(subprocess.list2cmdline([str(ps),'-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',encoded]))
            env={'SystemRoot':str(host.system.parent),'WINDIR':str(host.system.parent),'SystemDrive':host.system.drive,'PATH':str(host.system),
                 'HOME':str(home),'USERPROFILE':str(home),'APPDATA':str(roaming),'LOCALAPPDATA':str(local),'TEMP':str(scratch),'TMP':str(scratch)}
            block=C.create_unicode_buffer('\0'.join(k+'='+v for k,v in sorted(env.items(),key=lambda x:x[0].upper()))+'\0\0')
            check(create,str(ps),command,None,None,False,0x00080000|0x4|0x08000000|0x400,C.cast(block,P),str(root),R(si),R(pi))
            inside=B();check(member,pi.hProcess,job,R(inside));require(inside.value,'H3_JOB_MEMBERSHIP')
            check(open_token,pi.hProcess,8,R(tok));ac=token_buffer(29);package=token_buffer(31);groups=token_buffer(30);integrity=token_buffer(25)
            require(C.cast(ac,C.POINTER(D)).contents.value==1 and equal_sid(C.cast(package,C.POINTER(P)).contents.value,sid),'H3_APP_CONTAINER_TOKEN_DRIFT')
            g=C.cast(groups,C.POINTER(TokenGroups)).contents
            require(g.Count==1 and equal_sid(g.Groups[0].Sid,cap_sid) and g.Groups[0].Attributes&4,'H3_CAPABILITY_DRIFT')
            require(equal_sid(C.cast(integrity,C.POINTER(SidAttr)).contents.Sid,low_sid),'H3_LOW_INTEGRITY_REQUIRED')
            check(close,tok);tok=H();require(resume(pi.hThread)==1,'H3_RESUME_FAILED');require(wait(pi.hProcess,20000)==0,'H3_PROCESS_TIMEOUT')
            ec=D();check(exit_code,pi.hProcess,R(ec));require(ec.value in OUTCOMES,'H3_UNEXPECTED_CANARY_EXIT_'+str(ec.value));result=int(ec.value)
        except BaseException as exc:primary=exc
        finally:
            try:
                if job:
                    acc=Accounting();check(query_job,job,1,R(acc),S(acc),None)
                    if acc.ActiveProcesses:check(terminate_job,job,1)
                    if pi.hProcess:require(wait(pi.hProcess,5000)==0,'H3_ROOT_EXIT_UNVERIFIED')
                    deadline=time.monotonic()+5
                    while True:
                        check(query_job,job,1,R(acc),S(acc),None)
                        if acc.ActiveProcesses==0:break
                        require(time.monotonic()<deadline,'H3_JOB_DRAIN_TIMEOUT');time.sleep(.02)
                    check(close,job);job=None
            except Exception as exc:cleanup.append(str(exc))
            if job:close(job) # kill-on-close fallback does not qualify as drain
            if pi.hProcess:
                if wait(pi.hProcess,0)!=0:
                    cleanup.append('H3_ROOT_EXIT_UNVERIFIED');terminate(pi.hProcess,1);wait(pi.hProcess,5000)
                if not close(pi.hProcess):cleanup.append('H3_ROOT_CLOSE_FAILED')
            if pi.hThread and not close(pi.hThread):cleanup.append('H3_THREAD_CLOSE_FAILED')
            if tok and not close(tok):cleanup.append('H3_TOKEN_CLOSE_FAILED')
            if initialized:delete(attrs)
            for ptr in (sid,cap_sid,low_sid):
                if ptr:free(ptr)
            require(not cleanup,'H3_CANARY_CLEANUP_UNVERIFIED:'+','.join(cleanup))
    # Only after verified job/handle cleanup AND successful scratch removal.
    host.quiescent=True
    if primary is not None:raise primary
    require(result in OUTCOMES,'H3_CANARY_RESULT_MISSING')
    return result


def execute(host,plan,*,approval,record):
    validate_plan(plan);require(approval=='APPLY '+plan['sha256'],'H3_EXPLICIT_APPROVAL_REQUIRED')
    profiles=plan['profiles'];rules=plan['rules'];target=plan['target'];by_role={p['role']:p for p in profiles}
    for store in STORES:verify_snapshot(host.read(store,rules),[])
    owned=[];attempted=[];retired=[];removed=[];cleanup=[];cases={};hashes={};primary=None
    record({'event':'approved_plan','plan':plan})
    def observe(label,role=None,expected='CONNECTED'):
        value=host.host_connect(target) if role is None else host.role_connect(by_role[role],target)
        cases[label]=value;record({'event':'connection','case':label,'outcome':value})
        if expected=='WSAEACCES_10013' and value=='CONNECTED':raise ValueError('H3_BLOCK_NOT_EFFECTIVE:'+label)
        require(value==expected,'H3_CONTROL_INCONCLUSIVE:'+label+':'+value)
    def readback(phase):
        hashes[phase]={s:verify_snapshot(host.read(s,rules),attempted) for s in STORES}
        record({'event':'store_readback','phase':phase,'hashes':hashes[phase]})
    def install(role):
        for r in rules:
            if r['package']!=by_role[role]['sid']:continue
            record({'event':'rule_create_intent','rule':r});attempted.append(r);host.add(r)
            record({'event':'rule_created','name':r['name']})
        readback(role+'_installed')
    try:
        observe('host_before')
        for p in profiles:
            record({'event':'profile_create_intent','profile':p});actual=host.create_profile(p);owned.append(p)
            record({'event':'profile_created','profile':p,'observed_sid':actual});require(actual==p['sid'],'H3_PROFILE_SID_DRIFT')
        observe('implementer_before','implementer');observe('reviewer_before','reviewer')
        install('implementer');observe('host_first_block');observe('implementer_blocked','implementer','WSAEACCES_10013')
        observe('reviewer_cross_control','reviewer');readback('implementer_tested');install('reviewer');observe('host_both_blocked')
        observe('implementer_both_blocked','implementer','WSAEACCES_10013');observe('reviewer_blocked','reviewer','WSAEACCES_10013');readback('both_tested')
    except Exception as exc:primary=str(exc)[:500]
    finally:
        if host.quiescent is not True:cleanup.append('H3_RETAIN_RULES_AND_PROFILES_PROCESS_DRAIN_UNVERIFIED')
        else:
            for p in reversed(owned):
                try:host.retire_profile(p);retired.append(p);record({'event':'profile_retired','profile':p})
                except Exception as exc:cleanup.append('RETIRE:'+str(exc)[:250])
            if len(retired)==len(owned):
                try:
                    rows=host.read('PersistentStore',rules);names={r.get('name') for r in rows}
                    require(names<={r['name'] for r in attempted},'H3_UNOWNED_RULE_RETAINED')
                    present=[r for r in attempted if r['name'] in names];verify_snapshot(rows,present)
                    for r in reversed(present):
                        verify_snapshot(host.read('PersistentStore',[r]),[r]);host.remove(r);removed.append(r['name']);record({'event':'rule_removed','name':r['name']})
                    for store in STORES:verify_snapshot(host.read(store,rules),[])
                except Exception as exc:cleanup.append('ROLLBACK:'+str(exc)[:500])
            else:cleanup.append('H3_DENY_RULES_RETAINED_PROFILE_RETIRE_UNVERIFIED')
    if primary is None and not cleanup:
        try:observe('host_after')
        except Exception as exc:primary=str(exc)[:500]
    ok=primary is None and not cleanup and len(removed)==4 and len(retired)==2 and len(cases)==10
    status='H3_PRIVATE_IPV4_TCP_DIFFERENTIAL_PASS' if ok else ('H3_PRIVATE_IPV4_TCP_BLOCK_NOT_EFFECTIVE' if primary and primary.startswith('H3_BLOCK_NOT_EFFECTIVE:') else 'H3_PRIVATE_IPV4_TCP_INCONCLUSIVE_OR_BLOCKED')
    report={'status':status,'plan_sha256':plan['sha256'],'target':target,'cases':cases,'store_sha256':hashes,
            'created_profiles':len(owned),'retired_profiles':len(retired),'rule_create_attempts':len(attempted),'removed_rules':removed,
            'primary_error':primary,'cleanup_errors':cleanup,'private_ipv4_tcp_differential_pass':ok,
            'effective_egress_attested':False,'provider_hostname_attested':False,'ipv6_udp_dns_tested':False,
            'sandbox_attested':False,'provider_calls':0,'owner_ledger_modified':False,'release':'BLOCKED'}
    record({'event':'report','report':report});return report


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--qualify-packet-path',action='store_true',required=True)
    parser.add_argument('--target');parser.add_argument('--port',type=int);a=parser.parse_args()
    try:
        host=PacketHost();ip=a.target if a.target is not None else input('Owner-controlled LAN IPv4 with known listening TCP service: ').strip()
        port=a.port if a.port is not None else int(input('Known listening TCP port: '));endpoint(ip,port)
        run=uuid.uuid4().hex;prefix='NoemaForge.NW.H3.'+run
        plan=packet_plan(run,{r:host.derive_sid(prefix+'.'+r) for r in ROLES},ip,port)
        print(json.dumps(plan,indent=2,sort_keys=True),flush=True)
        print('Only approve if you control this endpoint and authorize up to ten TCP connect/close attempts (no application data), two disposable profiles and four scoped BLOCK rules.',flush=True)
        consent=input('Type APPLY '+plan['sha256']+' to authorize this exact test: ');require(consent=='APPLY '+plan['sha256'],'H3_EXPLICIT_APPROVAL_REQUIRED')
        journal=Path(tempfile.mkdtemp(prefix='nw-h3-packet-')).resolve()/'journal.jsonl';print('RECOVERY_JOURNAL='+str(journal),flush=True)
        report=execute(host,plan,approval=consent,record=lambda e:journal_append(journal,e));print(json.dumps(report,sort_keys=True))
        return 0 if report['status']=='H3_PRIVATE_IPV4_TCP_DIFFERENTIAL_PASS' else 2
    except (ValueError,OSError,EOFError,KeyboardInterrupt,subprocess.TimeoutExpired) as exc:
        print('FAIL_CLOSED='+(str(exc)[:500] if isinstance(exc,ValueError) else type(exc).__name__),file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
