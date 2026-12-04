<#
Opt-in native Windows Claude implementer -> Codex reviewer lane.
No WSL/VM, unrestricted shell, NF model execution, commit, push, merge or release.
#>
[CmdletBinding()]
param(
    [switch]$Run,
    [switch]$SelfTestNativeStderr,
    [switch]$SelfTestClaudeEnvelope,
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
foreach ($cmd in @('git','py')) {
    if (!(Get-Command $cmd -ErrorAction SilentlyContinue)) { throw ('COMMAND_MISSING: ' + $cmd) }
}
function Invoke-LoggedNative {
    param(
        [Parameter(Mandatory=$true)][string]$Command,
        [string[]]$Arguments = @(),
        [Parameter(Mandatory=$true)][string]$LogPath
    )
    # Windows PowerShell 5.1 wraps stderr from native CLIs in NativeCommandError
    # when redirected. The process exit code, not stderr text, is authoritative.
    # Limit Continue to this invocation; never suppress nonzero exit codes.
    $previousPreference = $ErrorActionPreference
    $exitCode = $null
    try {
        $ErrorActionPreference = 'Continue'
        & $Command @Arguments 2>&1 | Out-File -LiteralPath $LogPath -Encoding UTF8
        $exitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($null -eq $exitCode) { throw ('NATIVE_EXIT_CODE_MISSING: ' + $Command) }
    return [int]$exitCode
}
if ($SelfTestNativeStderr) {
    $tmpLog = [System.IO.Path]::GetTempFileName()
    try {
        # No nested quote characters: Windows PowerShell 5.1 uses legacy native
        # argument quoting, which can change Python -c scripts containing quotes.
        $probeCode = 'import sys; sys.stderr.write(str(571094)); sys.exit(0)'
        $probeExit = Invoke-LoggedNative -Command 'py' -Arguments @('-3','-c',$probeCode) -LogPath $tmpLog
        $probeLog = Get-Content -LiteralPath $tmpLog -Raw
        if ($probeExit -ne 0 -or $probeLog -notmatch '571094') {
            throw ('WINDOWS_NATIVE_STDERR_SELFTEST_FAILED: exit=' + $probeExit)
        }
        $negativeCode = 'import sys; sys.stderr.write(str(571095)); sys.exit(9)'
        $negativeExit = Invoke-LoggedNative -Command 'py' -Arguments @('-3','-c',$negativeCode) -LogPath $tmpLog
        if ($negativeExit -ne 9) {
            throw ('WINDOWS_NATIVE_NONZERO_EXITCODE_SELFTEST_FAILED: exit=' + $negativeExit)
        }
        # Negative case intentionally left LASTEXITCODE=9; clear it only after
        # asserting that the wrapper correctly reported 9, so the script test exits 0.
        $global:LASTEXITCODE = 0
        Write-Output 'NW_NATIVE_STDERR_EXITCODE_SELFTEST_PASS'
        return
    }
    finally {
        Remove-Item -LiteralPath $tmpLog -Force -ErrorAction SilentlyContinue
    }
}
if ($SelfTestClaudeEnvelope) {
    $file = [System.IO.Path]::GetTempFileName()
    try {
        $tool = Join-Path $PSScriptRoot 'windows_native_claude_result.py'
        if (!(Test-Path -LiteralPath $tool -PathType Leaf)) { throw 'CLAUDE_RESULT_HELPER_MISSING' }
        [System.IO.File]::WriteAllText($file,'{"type":"result","subtype":"success","is_error":true,"result":"API Error: Rate limit reached"}')
        $bad = & py -3 -B $tool --log $file | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0 -or $bad.verified_success -ne $false -or
            $bad.contradictory_success_envelope -ne $true -or $bad.error_class -ne 'API_RATE_LIMIT') {
            throw 'CLAUDE_RESULT_CONTRADICTORY_SUCCESS_NOT_BLOCKED'
        }
        [System.IO.File]::WriteAllText($file,'{"type":"result","subtype":"success","is_error":false,"result":"done"}')
        $good = & py -3 -B $tool --log $file | ConvertFrom-Json
        if ($LASTEXITCODE -ne 0 -or $good.verified_success -ne $true -or $good.error_class -ne 'NONE') {
            throw 'CLAUDE_RESULT_TRUE_SUCCESS_NOT_ACCEPTED'
        }
        $global:LASTEXITCODE = 0
        Write-Output 'NW_CLAUDE_RESULT_ENVELOPE_SELFTEST_PASS'
        return
    } finally {
        Remove-Item -LiteralPath $file -Force -ErrorAction SilentlyContinue
    }
}
if (-not $Run) {
    Write-Output ('DRY_RUN_ONLY: source=' + $originalSha)
    Write-Output 'Execute with -Run only after deciding to permit bounded external Claude/Codex calls.'
    Write-Output 'NF_MODEL_CALLS_AUTHORIZED=0'
    return
}
foreach ($cmd in @('claude','codex')) {
    if (!(Get-Command $cmd -ErrorAction SilentlyContinue)) { throw ('COMMAND_MISSING: ' + $cmd) }
}
$authLog = [System.IO.Path]::GetTempFileName()
try {
    if ((Invoke-LoggedNative -Command 'claude' -Arguments @('auth','status') -LogPath $authLog) -ne 0) {
        throw 'CLAUDE_AUTH_REQUIRED'
    }
    if ((Invoke-LoggedNative -Command 'codex' -Arguments @('login','status') -LogPath $authLog) -ne 0) {
        throw 'CODEX_AUTH_REQUIRED'
    }
}
finally {
    Remove-Item -LiteralPath $authLog -Force -ErrorAction SilentlyContinue
}

# Validate required Claude CLI syntax BEFORE allocating a new worktree or model budget.
$helpLog = [System.IO.Path]::GetTempFileName()
try {
    if ((Invoke-LoggedNative -Command 'claude' -Arguments @('--help') -LogPath $helpLog) -ne 0) {
        throw 'CLAUDE_CLI_HELP_UNAVAILABLE'
    }
    $helpText = Get-Content -LiteralPath $helpLog -Raw
    # claude --help intentionally omits some documented -p flags (notably
    # --max-turns). Do not fail a valid and bounded CLI based only on help text.
    # Keep --max-turns in the invocation: it is an official print-mode limit.
    foreach ($requiredFlag in @('--restricted','--permission-prompts','--max-budget-usd','--permission-mode','--tools','--output-format')) {
        if ($helpText.IndexOf($requiredFlag,[StringComparison]::OrdinalIgnoreCase) -lt 0) {
            throw ('CLAUDE_CLI_UNSUPPORTED_REQUIRED_FLAG: ' + $requiredFlag)
        }
    }
    if ($helpText.IndexOf('--disallowedTools',[StringComparison]::OrdinalIgnoreCase) -lt 0 -and
        $helpText.IndexOf('--disallowed-tools',[StringComparison]::OrdinalIgnoreCase) -lt 0) {
        throw 'CLAUDE_CLI_UNSUPPORTED_REQUIRED_FLAG: --disallowedTools'
    }
}
finally {
    Remove-Item -LiteralPath $helpLog -Force -ErrorAction SilentlyContinue
}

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
    error = $null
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
    $args = @('-3','-B','-m','unittest','discover','-s',(Join-Path $worktree 'noemaforge\tests'),'-p','test_windows_native_*.py','-v')
    $testExit = Invoke-LoggedNative -Command 'py' -Arguments $args -LogPath $log
    if ($testExit -ne 0) { throw 'WINDOWS_NATIVE_TEST_FAILURE' }
    $testOutput = Get-Content -LiteralPath $log -Raw
    if ($testOutput -notmatch 'Ran [1-9][0-9]* tests') {
        throw 'WINDOWS_NATIVE_TEST_RESULT_UNVERIFIED'
    }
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
    $inventoryLog = Join-Path $evidence 'inventory.log'
    $inventoryOut = Join-Path $evidence 'code-inventory.json'
    & py -3 -B (Join-Path $worktree 'noemaforge\tools\windows_native_code_inventory.py') --repo-root $worktree --output $inventoryOut *> $inventoryLog
    if ($LASTEXITCODE -ne 0) { throw 'CODE_INVENTORY_FAILED' }

    for ($round = 1; $round -le $ReviewRounds; $round++) {
        $report.claude_calls_attempted++
        SaveReport
        Write-Host ('CLAUDE_IMPLEMENTATION_ROUND=' + $round)
        $claudeLog = Join-Path $evidence ('claude-' + $round + '.json')
        $claudeArgs = @('-p',$prompt,'--restricted','--tools','Read,Glob,Grep,Edit,Write','--disallowedTools','mcp__*','--permission-mode','acceptEdits','--permission-prompts','none','--max-turns',"$ClaudeMaxTurns",'--max-budget-usd',"$ClaudeMaxUsdPerRound",'--output-format','json')
        $claudeExit = Invoke-LoggedNative -Command 'claude' -Arguments $claudeArgs -LogPath $claudeLog
        $resultTool = Join-Path $PSScriptRoot 'windows_native_claude_result.py'
        if (!(Test-Path -LiteralPath $resultTool -PathType Leaf)) { throw 'CLAUDE_RESULT_HELPER_MISSING' }
        $resultLines = & py -3 -B $resultTool --log $claudeLog
        if ($LASTEXITCODE -ne 0) { throw 'CLAUDE_RESULT_INSPECTION_FAILED' }
        try {
            $claudeResult = ($resultLines | Out-String) | ConvertFrom-Json -ErrorAction Stop
        } catch {
            throw 'CLAUDE_RESULT_SAFE_METADATA_UNREADABLE'
        }
        if ($claudeExit -ne 0 -or $claudeResult.verified_success -ne $true) {
            # Never mistake subtype=success or exit code=0 for an actual
            # successful agent run when Claude reports is_error=true.
            $class = [string]$claudeResult.error_class
            if ($class -notmatch '^[A-Z_]{1,60}
        $expectedSource = Join-Path $worktree 'noemaforge\src\windows_toolproxy_ipc.py'
        $expectedTest = Join-Path $worktree 'noemaforge\tests\test_windows_native_toolproxy_ipc.py'
        if (!(Test-Path -LiteralPath $expectedSource) -or !(Test-Path -LiteralPath $expectedTest)) {
            throw 'EXPECTED_ADAPTER_OR_TEST_MISSING'
        }
        $newFiles = @(git -C $worktree ls-files --others --exclude-standard)
        if ($LASTEXITCODE -ne 0) { throw 'UNTRACKED_FILES_UNAVAILABLE' }
        foreach ($newFile in $newFiles) {
            & git -C $worktree add -N -- $newFile
            if ($LASTEXITCODE -ne 0) { throw ('INTENT_TO_ADD_FAILED: ' + $newFile) }
        }
        RunWindowsTests (Join-Path $evidence ('tests-' + $round + '.log'))
        $reviewFile = Join-Path $evidence ('codex-review-' + $round + '.md')
        $reviewPrompt = 'Independent security review of current UNCOMMITTED diff against HEAD. Read AGENTS.md and noemaforge/configs/windows-native-code-map.json. Give first line exactly Verdict: PASS or Verdict: FAIL, then Blocking Issues and Tests. Must remain fail-closed: no real ToolProxy handler, ACL/epoch/lease/sandbox assertions, models or host subprocess.'
        $report.codex_calls_attempted++
        SaveReport
        $diffStat = Join-Path $evidence ('diff-' + $round + '.stat')
        & git -C $worktree diff --stat HEAD *> $diffStat
        if ($LASTEXITCODE -ne 0) { throw 'DIFF_STAT_FAILED' }
        $codexLog = Join-Path $evidence ('codex-' + $round + '.log')
        $codexArgs = @('exec','--sandbox','read-only','--output-last-message',$reviewFile,$reviewPrompt)
        if ((Invoke-LoggedNative -Command 'codex' -Arguments $codexArgs -LogPath $codexLog) -ne 0 -or
            !(Test-Path -LiteralPath $reviewFile)) {
            throw 'CODEX_REVIEW_FAILED'
        }
        $review = Get-Content -LiteralPath $reviewFile -Raw
        $verdict = if ($review -match '(?mi)^Verdict:\s*PASS\s*$') { 'PASS' } else { 'FAIL_OR_UNKNOWN' }
        $report.rounds += [ordered]@{ round = $round; native_windows_tests = 'PASS'; codex_advisory = $verdict }
        SaveReport
        if ($verdict -eq 'PASS') { break }
        $prompt = 'Revise the bounded adapter ONLY to address these blocking Codex findings. Preserve ALL restrictions and allowed file paths. Review: ' + $review.Substring(0, [Math]::Min(12000,$review.Length))
    }
    $report.status = if ($verdict -eq 'PASS') { 'LAB_CODEX_ADVISORY_PASS_NOT_NATIVE_ATTESTED' } else { 'LAB_REVIEW_BLOCKED' }
    SaveReport
    Write-Host ('NW_WINDOWS_AGENT_LANE_FINISHED: report=' + $reportPath)
    Write-Host ('WORKTREE=' + $worktree)
    Write-Host 'No automatic commit, push, merge, release or NWEV21 native model calls.'
}
catch {
    $report.status = 'BLOCKED'
    $report['error'] = $_.Exception.Message
    SaveReport
    Write-Host ('NW_WINDOWS_AGENT_LANE_BLOCKED: ' + $_.Exception.Message)
    # This never invokes models, writes source or leaks raw agent logs.
    if ($report.claude_calls_attempted -gt 0) {
        $inspector = Join-Path $PSScriptRoot 'Inspect-NW-Windows-AgentRun.ps1'
        if (Test-Path -LiteralPath $inspector -PathType Leaf) {
            try {
                & $inspector -RunId $stamp -SkipCliProbe
            } catch {
                Write-Host 'RUN_INSPECTION_UNAVAILABLE: use preserved evidence directory'
            }
        }
    }
    throw
}
finally {
    if ($inWorktree) { Pop-Location }
}
) { $class = 'UNKNOWN' }
            throw ('CLAUDE_FAILED_ROUND_' + $round + ': ' + $class)
        }
        CheckAgentChanges
        $expectedSource = Join-Path $worktree 'noemaforge\src\windows_toolproxy_ipc.py'
        $expectedTest = Join-Path $worktree 'noemaforge\tests\test_windows_native_toolproxy_ipc.py'
        if (!(Test-Path -LiteralPath $expectedSource) -or !(Test-Path -LiteralPath $expectedTest)) {
            throw 'EXPECTED_ADAPTER_OR_TEST_MISSING'
        }
        $newFiles = @(git -C $worktree ls-files --others --exclude-standard)
        if ($LASTEXITCODE -ne 0) { throw 'UNTRACKED_FILES_UNAVAILABLE' }
        foreach ($newFile in $newFiles) {
            & git -C $worktree add -N -- $newFile
            if ($LASTEXITCODE -ne 0) { throw ('INTENT_TO_ADD_FAILED: ' + $newFile) }
        }
        RunWindowsTests (Join-Path $evidence ('tests-' + $round + '.log'))
        $reviewFile = Join-Path $evidence ('codex-review-' + $round + '.md')
        $reviewPrompt = 'Independent security review of current UNCOMMITTED diff against HEAD. Read AGENTS.md and noemaforge/configs/windows-native-code-map.json. Give first line exactly Verdict: PASS or Verdict: FAIL, then Blocking Issues and Tests. Must remain fail-closed: no real ToolProxy handler, ACL/epoch/lease/sandbox assertions, models or host subprocess.'
        $report.codex_calls_attempted++
        SaveReport
        $diffStat = Join-Path $evidence ('diff-' + $round + '.stat')
        & git -C $worktree diff --stat HEAD *> $diffStat
        if ($LASTEXITCODE -ne 0) { throw 'DIFF_STAT_FAILED' }
        $codexLog = Join-Path $evidence ('codex-' + $round + '.log')
        $codexArgs = @('exec','--sandbox','read-only','--output-last-message',$reviewFile,$reviewPrompt)
        if ((Invoke-LoggedNative -Command 'codex' -Arguments $codexArgs -LogPath $codexLog) -ne 0 -or
            !(Test-Path -LiteralPath $reviewFile)) {
            throw 'CODEX_REVIEW_FAILED'
        }
        $review = Get-Content -LiteralPath $reviewFile -Raw
        $verdict = if ($review -match '(?mi)^Verdict:\s*PASS\s*$') { 'PASS' } else { 'FAIL_OR_UNKNOWN' }
        $report.rounds += [ordered]@{ round = $round; native_windows_tests = 'PASS'; codex_advisory = $verdict }
        SaveReport
        if ($verdict -eq 'PASS') { break }
        $prompt = 'Revise the bounded adapter ONLY to address these blocking Codex findings. Preserve ALL restrictions and allowed file paths. Review: ' + $review.Substring(0, [Math]::Min(12000,$review.Length))
    }
    $report.status = if ($verdict -eq 'PASS') { 'LAB_CODEX_ADVISORY_PASS_NOT_NATIVE_ATTESTED' } else { 'LAB_REVIEW_BLOCKED' }
    SaveReport
    Write-Host ('NW_WINDOWS_AGENT_LANE_FINISHED: report=' + $reportPath)
    Write-Host ('WORKTREE=' + $worktree)
    Write-Host 'No automatic commit, push, merge, release or NWEV21 native model calls.'
}
catch {
    $report.status = 'BLOCKED'
    $report['error'] = $_.Exception.Message
    SaveReport
    Write-Host ('NW_WINDOWS_AGENT_LANE_BLOCKED: ' + $_.Exception.Message)
    # This never invokes models, writes source or leaks raw agent logs.
    if ($report.claude_calls_attempted -gt 0) {
        $inspector = Join-Path $PSScriptRoot 'Inspect-NW-Windows-AgentRun.ps1'
        if (Test-Path -LiteralPath $inspector -PathType Leaf) {
            try {
                & $inspector -RunId $stamp -SkipCliProbe
            } catch {
                Write-Host 'RUN_INSPECTION_UNAVAILABLE: use preserved evidence directory'
            }
        }
    }
    throw
}
finally {
    if ($inWorktree) { Pop-Location }
}
