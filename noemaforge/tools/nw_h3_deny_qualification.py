"""H3: disposable Windows package DENY_ALL rule lifecycle, no network/CLI calls.

Uses supported NetSecurity cmdlets backed by WFP. Never changes default
firewall policy, creates an allow rule, enables loopback, launches a process
in the disposable profiles, signs a grant or authorizes a model. ActiveStore
readback is NOT effective packet-path or provider-hostname attestation.
Exact interactive approval required before creating profiles or firewall rules.
An interrupted run retains deny rules; never bulk-remove rules or profiles.
"""
import argparse
import base64
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import uuid

ROLES = ('implementer', 'reviewer')
DIRECTIONS = ('Inbound', 'Outbound')
SID = re.compile(r'S-1-15-2(?:-\d{1,10}){7}\Z')
RUN_ID = re.compile(r'[0-9a-f]{32}\Z')


def require(ok, code):
    if not ok:
        raise ValueError(code)


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def make_plan(run_id, role_sids):
    require(isinstance(run_id, str) and RUN_ID.fullmatch(run_id), 'H3_RUN_ID')
    require(type(role_sids) is dict and set(role_sids) == set(ROLES) and
            all(isinstance(s, str) and SID.fullmatch(s) for s in role_sids.values()) and
            len(set(role_sids.values())) == 2, 'H3_ROLE_SIDS')
    prefix = 'NoemaForge.NW.H3.' + run_id
    profiles = [{'role': role, 'moniker': prefix + '.' + role, 'sid': role_sids[role]} for role in ROLES]
    rules = []
    for p in profiles:
        for direction in DIRECTIONS:
            name = prefix + '.' + p['role'] + '.' + direction
            rules.append({'name': name, 'display': name, 'group': prefix,
                          'description': 'NoemaForge disposable DENY_ALL ' + name,
                          'package': p['sid'], 'direction': direction,
                          'action': 'Block', 'enabled': 'True', 'profile': 'Any',
                          'program': 'Any', 'protocol': 'Any', 'local_address': ['Any'],
                          'remote_address': ['Any'], 'local_port': ['Any'], 'remote_port': ['Any'],
                          'service': 'Any', 'interface_type': 'Any', 'interface_alias': ['Any']})
    plan = {'schema': 'noemaforge.nw-h3-deny-lifecycle/v1', 'run_id': run_id, 'profiles': profiles,
            'rules': rules, 'policy_store': 'PersistentStore', 'active_readback': 'ActiveStore',
            'mode': 'DISPOSABLE_DENY_ALL', 'creates_worker_processes': False,
            'network_probe': False, 'live_dispatch_authorized': False,
            'rollback': 'Retire only successfully created profiles; verify exact owned rules; remove only their exact names; retain on uncertainty.'}
    plan['sha256'] = hashlib.sha256(canonical(plan)).hexdigest()
    return plan


def validate_plan(plan):
    require(type(plan) is dict and type(plan.get('profiles')) is list and len(plan['profiles']) == 2, 'H3_PLAN_SCHEMA')
    require(plan == make_plan(plan['run_id'], {p['role']: p['sid'] for p in plan['profiles']}), 'H3_PLAN_DRIFT')


def verify_snapshot(rows, expected):
    require(type(rows) is list and all(type(r) is dict for r in rows), 'H3_READBACK_SCHEMA')
    require(len(rows) == len({r.get('name') for r in rows}), 'H3_DUPLICATE_RULE')
    want = {r['name']: r for r in expected}
    require({r.get('name'): r for r in rows} == want, 'H3_RULE_SCOPE_OR_READBACK_DRIFT')
    return hashlib.sha256(canonical(sorted(rows, key=lambda x: x['name']))).hexdigest()


def journal_append(path, event):
    with path.open('ab') as out:
        out.write(canonical(event) + b'\n'); out.flush(); os.fsync(out.fileno())


# Input is generated internally by make_plan. No user-supplied PowerShell,
# rule names, executable paths, endpoint addresses or policy stores accepted.
PS = r'''
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Import-Module -Name (Join-Path $PSHOME 'Modules\NetSecurity\NetSecurity.psd1') -ErrorAction Stop
$inputData=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('__DATA__')) | ConvertFrom-Json
$store=[string]$inputData.store
$names=@($inputData.rules | ForEach-Object { [string]$_.name })
function Get-ExactRows($s) {
    $rules=@(Get-NetFirewallRule -PolicyStore $s -ErrorAction Stop | Where-Object { $names -ccontains $_.Name })
    $rows=@(foreach($r in $rules) {
        $app=@($r | Get-NetFirewallApplicationFilter -ErrorAction Stop)
        $addr=@($r | Get-NetFirewallAddressFilter -ErrorAction Stop)
        $port=@($r | Get-NetFirewallPortFilter -ErrorAction Stop)
        $svc=@($r | Get-NetFirewallServiceFilter -ErrorAction Stop)
        $iface=@($r | Get-NetFirewallInterfaceFilter -ErrorAction Stop)
        $itype=@($r | Get-NetFirewallInterfaceTypeFilter -ErrorAction Stop)
        if(@(@($app.Count,$addr.Count,$port.Count,$svc.Count,$iface.Count,$itype.Count) | Where-Object {$_ -ne 1}).Count -ne 0) {
            throw 'Unexpected filter count'
        }
        [ordered]@{name=[string]$r.Name;display=[string]$r.DisplayName;group=[string]$r.Group;
            description=[string]$r.Description;package=[string]$app[0].Package;
            direction=[string]$r.Direction;action=[string]$r.Action;enabled=[string]$r.Enabled;
            profile=[string]$r.Profile;program=[string]$app[0].Program;protocol=[string]$port[0].Protocol;
            local_address=@($addr[0].LocalAddress | ForEach-Object {[string]$_});
            remote_address=@($addr[0].RemoteAddress | ForEach-Object {[string]$_});
            local_port=@($port[0].LocalPort | ForEach-Object {[string]$_});
            remote_port=@($port[0].RemotePort | ForEach-Object {[string]$_});
            service=[string]$svc[0].Service;interface_type=[string]$itype[0].InterfaceType;
            interface_alias=@($iface[0].InterfaceAlias | ForEach-Object {[string]$_})}
    })
    ConvertTo-Json -InputObject $rows -Compress -Depth 5
}
try {
    if($inputData.op -eq 'read') { Get-ExactRows $store }
    elseif($inputData.op -eq 'create') {
        if($store -cne 'PersistentStore' -or $inputData.rules.Count -ne 1){throw 'Invalid create scope'}
        $r=$inputData.rules[0]
        New-NetFirewallRule -PolicyStore PersistentStore -Name $r.name -DisplayName $r.display `
            -Group $r.group -Description $r.description -Package $r.package -Direction $r.direction `
            -Action Block -Enabled True -Profile Any -Protocol Any -LocalAddress Any -RemoteAddress Any `
            -ErrorAction Stop | Out-Null
        ConvertTo-Json -InputObject @{ok=$true} -Compress
    } elseif($inputData.op -eq 'remove') {
        if($store -cne 'PersistentStore' -or $inputData.rules.Count -ne 1){throw 'Invalid remove scope'}
        $n=[string]$inputData.rules[0].name
        $r=@(Get-NetFirewallRule -PolicyStore PersistentStore -ErrorAction Stop | Where-Object {$_.Name -ceq $n})
        if($r.Count -ne 1){throw 'Exact owned rule not found'}
        # Remove the exact CIM object, not a wildcard/group/name prefix.
        Remove-NetFirewallRule -InputObject $r[0] -ErrorAction Stop
        ConvertTo-Json -InputObject @{ok=$true} -Compress
    } else { throw 'Invalid operation' }
} catch { [Console]::Error.WriteLine($_.Exception.Message); exit 2 }
'''


class WindowsHost:
    def __init__(self):
        require(os.name == 'nt' and C.sizeof(C.c_void_p) == 8, 'H3_NATIVE_WINDOWS_64BIT_REQUIRED')
        from ctypes import wintypes as W
        require(bool(C.WinDLL('shell32').IsUserAnAdmin()), 'H3_ELEVATED_OWNER_TERMINAL_REQUIRED')
        self.P = C.c_void_p
        K = C.WinDLL('kernel32', use_last_error=True); U = C.WinDLL('userenv', use_last_error=True)
        A = C.WinDLL('advapi32', use_last_error=True)
        def bind(lib, name, restype, *args):
            f = getattr(lib, name); f.restype = restype; f.argtypes = args; return f
        self.derive = bind(U, 'DeriveAppContainerSidFromAppContainerName', C.c_long, W.LPCWSTR, C.POINTER(self.P))
        self.create = bind(U, 'CreateAppContainerProfile', C.c_long, W.LPCWSTR, W.LPCWSTR, W.LPCWSTR, self.P, W.DWORD, C.POINTER(self.P))
        self.delete = bind(U, 'DeleteAppContainerProfile', C.c_long, W.LPCWSTR)
        self.to_text = bind(A, 'ConvertSidToStringSidW', W.BOOL, self.P, C.POINTER(W.LPWSTR))
        self.free_sid = bind(A, 'FreeSid', self.P, self.P)
        self.local_free = bind(K, 'LocalFree', self.P, self.P)
        self.W = W
        system = bind(K, 'GetSystemDirectoryW', W.UINT, W.LPWSTR, W.UINT)
        buf = C.create_unicode_buffer(32768); n = system(buf, len(buf))
        require(0 < n < len(buf), 'H3_SYSTEM_DIRECTORY')
        self.system = Path(buf.value)
        self.powershell = self.system / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
        require(self.powershell.is_file(), 'H3_SYSTEM_POWERSHELL_REQUIRED')

    def _sid_text(self, sid):
        ptr = self.W.LPWSTR()
        require(bool(sid) and bool(self.to_text(sid, C.byref(ptr))), 'H3_SID_CONVERT')
        try: return ptr.value
        finally: self.local_free(C.cast(ptr, self.P))

    def derive_sid(self, moniker):
        sid = self.P(); hr = self.derive(moniker, C.byref(sid))
        try:
            require(hr == 0, 'H3_DERIVE_SID_' + format(hr & 0xffffffff, '08X'))
            return self._sid_text(sid)
        finally:
            if sid: self.free_sid(sid)

    def create_profile(self, p):
        sid = self.P(); hr = self.create(p['moniker'], p['moniker'], 'Disposable NW H3 fixture', None, 0, C.byref(sid))
        try:
            require(hr == 0, 'H3_PROFILE_CREATE_' + format(hr & 0xffffffff, '08X'))
            # Return successful creation plus actual SID; the orchestrator
            # records ownership before checking SID equality.
            try: return self._sid_text(sid)
            except ValueError: return None
        finally:
            if sid: self.free_sid(sid)

    def retire_profile(self, p):
        hr = self.delete(p['moniker'])
        require(hr == 0, 'H3_PROFILE_RETIRE_' + format(hr & 0xffffffff, '08X'))

    def _ps(self, op, store, rules):
        require(op in ('read', 'create', 'remove') and store in ('PersistentStore', 'ActiveStore'), 'H3_PS_SCOPE')
        data = base64.b64encode(canonical({'op': op, 'store': store, 'rules': rules})).decode('ascii')
        command = base64.b64encode(PS.replace('__DATA__', data).encode('utf-16-le')).decode('ascii')
        env = {k: os.environ[k] for k in ('SystemRoot','WINDIR','SystemDrive','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','COMSPEC') if k in os.environ}
        env['PATH'] = str(self.system)
        env['PSModulePath'] = str(self.powershell.parent / 'Modules')
        cp = subprocess.run([str(self.powershell), '-NoLogo', '-NoProfile', '-NonInteractive', '-EncodedCommand', command],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=90, check=False, shell=False,
                            cwd=str(self.system), env=env)
        require(len(cp.stdout) <= 65536 and len(cp.stderr) <= 65536, 'H3_PS_OUTPUT_LIMIT')
        if cp.returncode != 0:
            # Retain exact diagnostic locally (only fixed scoped rule cmdlets).
            raise ValueError('H3_NETSECURITY_' + op.upper() + '_EXIT_' + str(cp.returncode) + ':' + cp.stderr.decode('utf-8', 'replace')[:400])
        return json.loads(cp.stdout.decode('utf-8-sig'))

    def read(self, store, rules): return self._ps('read', store, rules)
    def add(self, rule): require(self._ps('create', 'PersistentStore', [rule]) == {'ok': True}, 'H3_CREATE_RESULT')
    def remove(self, rule): require(self._ps('remove', 'PersistentStore', [rule]) == {'ok': True}, 'H3_REMOVE_RESULT')


def execute_lifecycle(host, plan, *, approval, record):
    """One fixed scoped lifecycle; host is real WindowsHost in CLI, fake in tests."""
    validate_plan(plan)
    require(approval == 'APPLY ' + plan['sha256'], 'H3_EXPLICIT_APPROVAL_REQUIRED')
    rules = plan['rules']; profiles = plan['profiles']
    # Detect any name collision before creating a profile or rule.
    for store in ('PersistentStore', 'ActiveStore'):
        verify_snapshot(host.read(store, rules), [])
    owned = []; attempted = []; retired = []; removed = []; errors = []; primary = None; hashes = {}
    record({'event': 'approved_plan', 'plan': plan})
    try:
        for p in profiles:
            record({'event': 'profile_create_intent', 'profile': p})
            actual = host.create_profile(p)
            owned.append(p)
            record({'event': 'profile_created', 'profile': p, 'observed_sid': actual})
            require(actual == p['sid'], 'H3_PROFILE_SID_DRIFT')
        for rule in rules:
            record({'event': 'rule_create_intent', 'rule': rule})
            attempted.append(rule)  # may have succeeded before an exception
            host.add(rule)
            record({'event': 'rule_created', 'name': rule['name']})
        for store in ('PersistentStore', 'ActiveStore'):
            hashes[store] = verify_snapshot(host.read(store, rules), rules)
        record({'event': 'both_stores_verified', 'sha256': hashes})
    except Exception as exc:
        primary = str(exc)[:500]
    finally:
        # No worker was ever launched. Retire fresh profiles before removing
        # any deny rule. On uncertainty, retain deny rules and the journal.
        for p in reversed(owned):
            try:
                host.retire_profile(p); retired.append(p)
                record({'event': 'profile_retired', 'profile': p})
            except Exception as exc: errors.append('RETIRE:' + str(exc)[:250])
        if len(retired) == len(owned):
            try:
                rows = host.read('PersistentStore', rules)
                names = {r.get('name') for r in rows}
                require(names <= {r['name'] for r in attempted}, 'H3_UNOWNED_RULE_RETAINED')
                present = [r for r in attempted if r['name'] in names]
                verify_snapshot(rows, present)
                for r in reversed(present):
                    # Re-read exact identity immediately before each removal.
                    verify_snapshot(host.read('PersistentStore', [r]), [r])
                    host.remove(r); removed.append(r['name'])
                    record({'event': 'rule_removed', 'name': r['name']})
                for store in ('PersistentStore', 'ActiveStore'):
                    verify_snapshot(host.read(store, rules), [])
            except Exception as exc: errors.append('ROLLBACK:' + str(exc)[:500])
        else: errors.append('H3_DENY_RULES_RETAINED_PROFILE_RETIRE_UNVERIFIED')
    ok = primary is None and not errors and len(removed) == len(rules) and len(retired) == len(profiles)
    report = {'status': 'H3_PACKAGE_DENY_RULE_LIFECYCLE_PASS' if ok else 'H3_PACKAGE_DENY_RULE_LIFECYCLE_BLOCKED',
              'plan_sha256': plan['sha256'], 'created_profiles': len(owned), 'retired_profiles': len(retired),
              'rule_create_attempts': len(attempted), 'removed_rules': removed, 'store_sha256': hashes,
              'primary_error': primary, 'cleanup_errors': errors, 'provider_calls': 0,
              'network_isolation_tested': False, 'effective_egress_attested': False,
              'provider_hostname_attested': False, 'owner_ledger_modified': False, 'release': 'BLOCKED'}
    record({'event': 'report', 'report': report})
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--qualify-deny-all', action='store_true', required=True)
    p.parse_args()
    try:
        host = WindowsHost(); run_id = uuid.uuid4().hex
        prefix = 'NoemaForge.NW.H3.' + run_id
        plan = make_plan(run_id, {r: host.derive_sid(prefix + '.' + r) for r in ROLES})
        print(json.dumps(plan, indent=2, sort_keys=True), flush=True)
        print('Only these new disposable SIDs and four BLOCK rules. No model or network traffic.', flush=True)
        consent = input('Type APPLY ' + plan['sha256'] + ' to authorize this exact lifecycle: ')
        require(consent == 'APPLY ' + plan['sha256'], 'H3_EXPLICIT_APPROVAL_REQUIRED')
        root = Path(tempfile.mkdtemp(prefix='nw-h3-deny-')).resolve()
        journal = root / 'journal.jsonl'
        print('RECOVERY_JOURNAL=' + str(journal), flush=True)
        report = execute_lifecycle(host, plan, approval=consent, record=lambda e: journal_append(journal, e))
        print(json.dumps(report, sort_keys=True)); return 0 if report['status'].endswith('_PASS') else 2
    except (ValueError, OSError, EOFError, KeyboardInterrupt, subprocess.TimeoutExpired) as exc:
        print('FAIL_CLOSED=' + (str(exc)[:500] if isinstance(exc, ValueError) else type(exc).__name__), file=sys.stderr)
        return 2


if __name__ == '__main__': raise SystemExit(main())
