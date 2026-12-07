"""Option A launch contract; no credential reads, subprocess or authorization issuance.

Native CLI flags are a defense in depth, not the security boundary. A separately
qualified host must verify the actual pinned CLI help, configuration and OS
isolation before dispatch. No caller-supplied arbitrary flags or environment.
"""
from dataclasses import dataclass
import hashlib
import json
from pathlib import PureWindowsPath
import re
from nw_native_cli_accounting import PINS, ident, sha, money, require

MAX_PROMPT = 100_000
VERSIONS = {'implementer': '2.1.322', 'reviewer': '0.162.1'}
EXE_SIZE = {'implementer': 346496160, 'reviewer': 333479728}
CLI_NAMES = {'implementer': 'claude.exe', 'reviewer': 'codex.exe'}


def windows_path(raw):
    require(isinstance(raw, str) and len(raw) <= 1024 and '\0' not in raw and
            re.match(r'^[A-Za-z]:[\\/]', raw) is not None, 'LAB_LOCAL_WINDOWS_PATH_REQUIRED')
    parts = re.split(r'[\\/]', raw[3:])
    require(all(p not in ('', '.', '..') and not p.endswith((' ', '.')) and ':' not in p and
                not re.search(r'[<>"|?*\x00-\x1f]', p) and
                not re.fullmatch(r'(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', p)
                for p in parts), 'LAB_UNSAFE_WINDOWS_PATH')
    return PureWindowsPath(raw)


def disjoint(a, b):
    return a != b and a not in b.parents and b not in a.parents


@dataclass(frozen=True)
class RoleProfile:
    role: str
    moniker: str
    sid: str
    config_dir: str


def validate_profiles(profiles, *, workspace, ledger, output, owner_home):
    """Lexical check only; actual paths, reparse points, ACLs and SID need OS proof."""
    require(type(profiles) is tuple and len(profiles) == 2 and
            all(type(p) is RoleProfile for p in profiles) and
            {p.role for p in profiles} == set(PINS), 'LAB_TWO_ROLE_PROFILES_REQUIRED')
    protected = [windows_path(p) for p in (workspace, ledger, output)]
    home = windows_path(owner_home)
    roots = []
    for p in profiles:
        require(isinstance(p.moniker, str) and re.fullmatch(r'NoemaForge\.NW\.(?:Claude|Codex)\.[0-9a-f]{32}', p.moniker), 'LAB_PROFILE_MONIKER')
        require(('.Claude.' if p.role == 'implementer' else '.Codex.') in p.moniker, 'LAB_PROFILE_ROLE')
        require(isinstance(p.sid, str) and re.fullmatch(r'S-1-15-2(?:-\d{1,10}){7}', p.sid), 'LAB_PROFILE_SID')
        root = windows_path(p.config_dir)
        require(all(disjoint(root, x) for x in protected), 'LAB_PROFILE_PROTECTED_OVERLAP')
        for original in (home / '.claude', home / '.codex', home / '.claude.json'):
            require(disjoint(root, original), 'LAB_EXISTING_OWNER_AUTH_NOT_REUSABLE')
        require(root != home and root not in home.parents, 'LAB_PROFILE_ROOT')
        roots.append(root)
    require(disjoint(*roots) and profiles[0].sid != profiles[1].sid and
            profiles[0].moniker != profiles[1].moniker, 'LAB_PROFILE_CROSS_ROLE_OVERLAP')
    return profiles


def build_environment(role, profile, *, system_dir, scratch_dir, host_paths):
    """Legacy environment for the already-qualified inert system fixture only."""
    require(role in PINS and type(profile) is RoleProfile and profile.role == role, 'LAB_PROFILE_ROLE')
    system = windows_path(system_dir); scratch = windows_path(scratch_dir)
    config = windows_path(profile.config_dir)
    env = {'SystemRoot': str(system.parent), 'WINDIR': str(system.parent),
           'SystemDrive': system.drive, 'PATH': str(system), 'TEMP': str(scratch), 'TMP': str(scratch)}
    for key in ('LOCALAPPDATA', 'APPDATA', 'USERPROFILE'):
        env[key] = str(windows_path(host_paths.get(key)))
    env['CLAUDE_CONFIG_DIR' if role == 'implementer' else 'CODEX_HOME'] = str(config)
    return env


def isolated_role_directories(profile):
    require(type(profile) is RoleProfile and profile.role in PINS, 'LAB_PROFILE_ROLE')
    config = windows_path(profile.config_dir)
    home = config / 'home'
    return (home, home / 'AppData', home / 'AppData' / 'Local', home / 'AppData' / 'Roaming')


def build_isolated_environment(role, profile, *, system_dir, scratch_dir):
    """Live-path environment: no owner paths, keys, proxy settings or inherited env.

    Directory creation and independent ACL/native-auth attestation are required
    from the host. This function is not itself a security boundary.
    """
    require(type(profile) is RoleProfile and profile.role == role and role in PINS, 'LAB_PROFILE_ROLE')
    system = windows_path(system_dir); scratch = windows_path(scratch_dir)
    config = windows_path(profile.config_dir)
    require(disjoint(config, scratch) and disjoint(config, system) and disjoint(scratch, system), 'LAB_ISOLATED_ENV_PATH_OVERLAP')
    home, _, local, roaming = isolated_role_directories(profile)
    return {'SystemRoot': str(system.parent), 'WINDIR': str(system.parent),
            'SystemDrive': system.drive, 'PATH': str(system), 'TEMP': str(scratch), 'TMP': str(scratch),
            'HOME': str(home), 'USERPROFILE': str(home), 'LOCALAPPDATA': str(local), 'APPDATA': str(roaming),
            ('CLAUDE_CONFIG_DIR' if role == 'implementer' else 'CODEX_HOME'): str(config)}


@dataclass(frozen=True)
class LaunchPlan:
    role: str
    call_id: str
    exe_sha256: str
    exe_bytes: int
    version: str
    model: str
    argv: tuple
    stdin: bytes
    timeout_sec: int

    def digest(self):
        payload = {'role': self.role, 'call_id': self.call_id, 'exe_sha256': self.exe_sha256,
                   'exe_bytes': self.exe_bytes, 'version': self.version, 'model': self.model,
                   'argv': self.argv, 'stdin_sha256': hashlib.sha256(self.stdin).hexdigest(),
                   'timeout_sec': self.timeout_sec}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def build_plan(*, role, call_id, model, prompt, timeout_sec, claude_estimate_cap_usd, max_turns=15):
    require(role in PINS, 'LAB_ROLE'); ident(call_id)
    require(isinstance(model, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}', model), 'LAB_EXPLICIT_MODEL_REQUIRED')
    require(isinstance(prompt, str) and '\0' not in prompt and 0 < len(prompt.encode('utf-8')) <= MAX_PROMPT, 'LAB_PROMPT_SIZE')
    require(type(timeout_sec) is int and 30 <= timeout_sec <= 3600, 'LAB_TIMEOUT')
    if role == 'implementer':
        require(type(max_turns) is int and 1 <= max_turns <= 100 and money(claude_estimate_cap_usd) > 0, 'LAB_CLAUDE_LIMITS')
        argv = ('-p', '--model', model, '--input-format', 'text', '--output-format', 'json',
                '--max-turns', str(max_turns), '--max-budget-usd', claude_estimate_cap_usd,
                '--permission-mode', 'dontAsk', '--tools', 'Read,Edit,Write,Glob,Grep',
                '--allowedTools', 'Read,Edit,Write,Glob,Grep', '--strict-mcp-config',
                '--mcp-config', '{"mcpServers":{}}', '--setting-sources', '', '--no-session-persistence')
    else:
        require(claude_estimate_cap_usd is None, 'LAB_CODEX_NOT_USD')
        argv = ('-a', 'never', '-c', 'model_reasoning_effort="xhigh"', 'exec', '--json',
                '--sandbox', 'read-only', '--model', model, '-')
    return LaunchPlan(role, call_id, PINS[role], EXE_SIZE[role], VERSIONS[role], model, argv,
                      prompt.encode('utf-8'), timeout_sec)
