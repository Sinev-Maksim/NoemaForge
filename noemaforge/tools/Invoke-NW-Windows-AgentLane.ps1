<#
Opt-in native Windows Claude implementer -> Codex reviewer lane.
No WSL/VM, unrestricted shell, NF model execution, commit, push, merge or release.
#>
[CmdletBinding()]
param(
    [switch]$Run,
    [ValidateRange(1,2)][int]$ReviewRounds = 2,
    [ValidateRange(1,15)][int]$ClaudeMaxTurns = 10,
    [ValidateRange(0.5,10)][double]$ClaudeMaxUsdPerRound = 3.0
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { throw 'WIN32_ONLY' }
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$actualRoot = (git -C $root rev-parse --show-toplevel)
if ($LASTEXITCODE -ne 0) { throw 'NOT_GIT_WORKTREE' }
$root = $actualRoot.Trim()
$originalSha = (git -C $root rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $originalSha -notmatch '^[a-f0-9]{40}$') { throw 'HEAD_UNKNOWN' }
$dirty = @(git -C $root status --porcelain --untracked-files=all)
if ($LASTEXITCODE -ne 0 -or $dirty.Count -gt 0) { throw 'SOURCE_NOT_CLEAN' }
if (!(Test-Path -LiteralPath (Join-Path $root 'noemaforge\configs\windows-native-code-map.json'))) {
    throw 'CODE_MAP_MISSING'
}
foreach ($cmd in @('git','py','claude','codex')) {
    if (!(Get-Command $cmd -ErrorAction SilentlyContinue)) { throw ('COMMAND_MISSING: ' + $cmd) }
}
if (-not $Run) {
    Write-Output ('DRY_RUN_ONLY: source=' + $originalSha)
    Write-Output 'Execute with -Run only after deciding to permit bounded external Claude/Codex calls.'
    Write-Output 'NF_MODEL_CALLS_AUTHORIZED=0'
    return
}
& claude auth status *> $null
if ($LASTEXITCODE -ne 0) { throw 'CLAUDE_AUTH_REQUIRED' }
& codex login status *> $null
if ($LASTEXITCODE -ne 0) { throw 'CODEX_AUTH_REQUIRED' }

$stamp = Get-Date -Format 'yyyyMMddTHHmmss'
$branch = 'nw-agent/windows-' + $stamp
$worktree = Join-Path $HOME ('.noemaforge\nw-agent-' + $stamp)
$evidence = Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) ('NoemaForge\agent-runs\' + $stamp)
if ((Test-Path -LiteralPath $worktree) -or (Test-Path -LiteralPath $evidence)) { throw 'OUTPUT_EXISTS' }
New-Item -ItemType Directory -Path $evidence | Out-Null
& git -C $root worktree add -b $branch $worktree $originalSha
if ($LASTEXITCODE -ne 0) { throw 'WORKTREE_CREATE_FAILED' }

$report = [ordered]@{
    apiVersion = 'noemaforge.windows-agent-lane/v1'
    mode = 'EXTERNAL_OPERATOR_LAB'
    source_sha = $originalSha
    branch = $branch
    worktree = $worktree
    evidence_dir = $evidence
    status = 'STARTED'
    claude_calls_attempted = 0
    codex_calls_attempted = 0
    native_nf_model_calls_authorized = 0
    native_runtime_started = $false
    toolproxy_epoch_capability_lease_attested = $false
    windows_sandbox_attested = $false
    independent_exact_sha_pr_review_attested = $false
    release = 'BLOCKED'
    rounds = @()
}
$reportPath = Join-Path $evidence 'run-report.json'
function SaveReport {
    $report | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath $reportPath -Encoding UTF8
}
function CheckAgentChanges {
    $changed = @(git -C $worktree status --porcelain --untracked-files=all)
    if ($LASTEXITCODE -ne 0 -or $changed.Count -eq 0) { throw 'NO_AGENT_DIFF_OR_GIT_STATUS_FAILED' }
    foreach ($line in $changed) {
        if ($line.Length -lt 4) { throw 'BAD_STATUS_ENTRY' }
        $relative = $line.Substring(3).Replace('\','/')
        if ($relative -notmatch '^noemaforge/(src/(windows_native_|windows_toolproxy_)|tests/test_(windows_native_|windows_toolproxy_))[A-Za-z0-9_]+\.py$') {
            throw ('OUT_OF_SCOPE_AGENT_EDIT: ' + $relative)
        }
    }
}
function RunWindowsTests([string]$log) {
    $env:PYTHONPATH = Join-Path $worktree 'noemaforge\src'
    & py -3 -B -m unittest discover -s (Join-Path $worktree 'noemaforge\tests') -p 'test_windows_native_*.py' -v 2>&1 | Tee-Object -FilePath $log
    if ($LASTEXITCODE -ne 0) { throw 'WINDOWS_NATIVE_TEST_FAILURE' }
}

$prompt = @'
You are Claude, implementer ONLY, in a NEW clean native Windows lab worktree.
Read AGENTS.md, CLAUDE.md and noemaforge/configs/windows-native-code-map.json.
Read the existing AF_PIPE smoke and the core toolproxy.py for context.
Implement the FIRST bounded slice of the native Windows ToolProxy port:
add a stdlib-only windows_toolproxy_ipc.py adapter and tests named
test_windows_native_toolproxy_ipc.py. Cover bounded framing, max request size,
timeouts, clean shutdown and typed fail-closed authorization state.
Do NOT bind privileged NF Handler, run models, enable exec.run, issue tokens,
start services, alter Contract Epoch, fabricate Windows NTFS ACL attestation,
claim lease/sandbox/E2E PASS, or use WSL/Docker/Linux VM or a shell.
Use only these paths: noemaforge/src/windows_native_*.py,
noemaforge/src/windows_toolproxy_*.py,
noemaforge/tests/test_windows_native_*.py,
noemaforge/tests/test_windows_toolproxy_*.py.
No Git commands/commits/pushes. The caller runs tests and independent review.
Write code and tests, then summarize evidence and remaining blockers.
'@
$inWorktree = $false
try {
    Push-Location -LiteralPath $worktree
    $inWorktree = $true
    & py -3 -B (Join-Path $worktree 'noemaforge\tools\windows_native_code_inventory.py') --repo-root $worktree --output (Join-Path $evidence 'code-inventory.json') *> (Join-Path $evidence 'inventory.log')
    if ($LASTEXITCODE -ne 0) { throw 'CODE_INVENTORY_FAILED' }

    for ($round = 1; $round -le $ReviewRounds; $round++) {
        $report.claude_calls_attempted++
        SaveReport
        Write-Host ('CLAUDE_IMPLEMENTATION_ROUND=' + $round)
        & claude -p $prompt --restricted --tools 'Read,Glob,Grep,Edit,Write' --disallowedTools 'mcp__*' --permission-mode acceptEdits --permission-prompts none --max-turns $ClaudeMaxTurns --max-budget-usd $ClaudeMaxUsdPerRound --output-format json *> (Join-Path $evidence ('claude-' + $round + '.json'))
        if ($LASTEXITCODE -ne 0) { throw ('CLAUDE_FAILED_ROUND_' + $round) }
        CheckAgentChanges
        RunWindowsTests (Join-Path $evidence ('tests-' + $round + '.log'))
        $reviewFile = Join-Path $evidence ('codex-review-' + $round + '.md')
        $reviewPrompt = 'Independent security review of current UNCOMMITTED diff against HEAD. Read AGENTS.md and noemaforge/configs/windows-native-code-map.json. Give first line exactly Verdict: PASS or Verdict: FAIL, then Blocking Issues and Tests. Must remain fail-closed: no real ToolProxy handler, ACL/epoch/lease/sandbox assertions, models or host subprocess.'
        $report.codex_calls_attempted++
        SaveReport
        & codex exec --sandbox read-only --output-last-message $reviewFile $reviewPrompt *> (Join-Path $evidence ('codex-' + $round + '.log'))
        if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $reviewFile)) { throw 'CODEX_REVIEW_FAILED' }
        $review = Get-Content -LiteralPath $reviewFile -Raw
        $verdict = if ($review -match '(?mi)^Verdict:\s*PASS\s*$') { 'PASS' } else { 'FAIL_OR_UNKNOWN' }
        $report.rounds += [ordered]@{ round = $round; native_windows_tests = 'PASS'; codex_advisory = $verdict }
        SaveReport
        if ($verdict -eq 'PASS') { break }
        $prompt = 'Revise the bounded adapter ONLY to address these blocking Codex findings. Preserve ALL restrictions and allowed file paths. Review: ' + $review.Substring(0, [Math]::Min(12000,$review.Length))
    }
    $report.status = 'LAB_CODE_REVIEWED_NOT_NATIVE_ATTESTED'
    SaveReport
    Write-Host ('NW_WINDOWS_AGENT_LANE_FINISHED: report=' + $reportPath)
    Write-Host ('WORKTREE=' + $worktree)
    Write-Host 'No automatic commit, push, merge, release or NWEV21 native model calls.'
}
catch {
    $report.status = 'BLOCKED'
    $report.error = $_.Exception.Message
    SaveReport
    Write-Host ('NW_WINDOWS_AGENT_LANE_BLOCKED: ' + $_.Exception.Message)
    throw
}
finally {
    if ($inWorktree) { Pop-Location }
}
