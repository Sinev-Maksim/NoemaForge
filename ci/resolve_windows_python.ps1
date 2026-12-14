# Resolve one existing Python for CI validation. No installation, network or model calls.
[CmdletBinding()]
param(
    [string]$PythonPath = $env:NF_CI_PYTHON,
    [switch]$EmitGitHubEnv
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Resolve-LocalPython([string]$Path) {
    if ([string]::IsNullOrWhiteSpace($Path) -or $Path -notmatch '^[A-Za-z]:[\\/]' -or $Path -match '[\r\n]') {
        throw 'NF_CI_PYTHON must be an absolute local path to the existing runner Python executable.'
    }
    $item = Get-Item -LiteralPath $Path -ErrorAction Stop
    if ($item.PSIsContainer -or $item.Extension -ine '.exe' -or $item.FullName -match '(?i)[\\/]WindowsApps[\\/]') {
        throw 'Refusing a non-executable path or Windows Store alias. Use a real installed Python executable.'
    }
    return $item.FullName
}

if (-not [string]::IsNullOrWhiteSpace($PythonPath)) {
    $candidate = Resolve-LocalPython $PythonPath
} else {
    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $launcher) {
        $launcherPath = Resolve-LocalPython $launcher.Source
        $probe = @(& $launcherPath -3.11 -I -c 'import sys; print(sys.executable)')
        if ($LASTEXITCODE -ne 0 -or $probe.Count -ne 1) {
            throw 'Python launcher could not resolve Python 3.11. Configure NF_CI_PYTHON to a prepared interpreter.'
        }
        $candidate = Resolve-LocalPython ([string]$probe[0])
    } else {
        $command = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($null -eq $command) {
            throw 'No existing Python found. Configure NF_CI_PYTHON to a prepared interpreter.'
        }
        $candidate = Resolve-LocalPython $command.Source
    }
}

$probeCode = @'
import json, sys
from importlib.metadata import version
if sys.version_info < (3, 11):
    raise SystemExit('Python >=3.11 is required')
import pytest, yaml, jsonschema
if int(version('pytest').split('.')[0]) != 8:
    raise SystemExit('pytest>=8,<9 is required')
print(json.dumps({'executable': sys.executable, 'python': '.'.join(map(str, sys.version_info[:3])),
                  'pytest': version('pytest'), 'pyyaml': version('pyyaml'), 'jsonschema': version('jsonschema')}))
'@
$result = @(& $candidate -I -c $probeCode)
if ($LASTEXITCODE -ne 0 -or $result.Count -ne 1) {
    throw 'Selected Python failed isolated dependency/version probe. Prepare the runner test environment separately; no dependencies were installed.'
}
$info = ([string]$result[0]) | ConvertFrom-Json -ErrorAction Stop
$resolved = Resolve-LocalPython ([string]$info.executable)
if (-not [string]::Equals($candidate, $resolved, [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Python reported a different executable from the selected path. Configure the exact interpreter, not a redirector.'
}
Write-Host ('CI Python: {0} ({1}); pytest {2}; PyYAML {3}; jsonschema {4}' -f $resolved,$info.python,$info.pytest,$info.pyyaml,$info.jsonschema)
if ($EmitGitHubEnv) {
    if ([string]::IsNullOrWhiteSpace($env:GITHUB_ENV)) { throw 'GITHUB_ENV unavailable.' }
    "NF_CI_PYTHON_RESOLVED=$resolved" | Out-File -LiteralPath $env:GITHUB_ENV -Append -Encoding utf8
}
