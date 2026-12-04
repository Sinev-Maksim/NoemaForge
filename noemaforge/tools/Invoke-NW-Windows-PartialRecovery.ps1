<#
Safe recovery of an existing TURN_LIMIT Claude developer run (native Windows).

Default is read-only inspection. -Review is explicit opt-in to a SINGLE
independent Codex CLI provider review of the existing uncommitted changes.
Never calls Claude, executes agent-written tests, creates a new worktree,
mutates git index, merges, pushes, releases or alters NF runtime gates.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)]
    [ValidatePattern('^[0-9]{8}T[0-9]{6}$')]
    [string]$RunId,
    [Parameter(Mandatory=$true)]
    [ValidatePattern('^[a-f0-9]{40}$')]
    [string]$ExpectedSourceSha,
    [switch]$Review,
    [ValidatePattern('^(?:gpt-|codex-|o[0-9])[-A-Za-z0-9._/]{1,80}
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
# Explicit account-selected model required for any future paid Codex review;
# -Review on the already-attempted run remains blocked by saved evidence.
# A syntactically valid ID alone does not prove account entitlement.
if ($Review -and [string]::IsNullOrWhiteSpace($CodexModel)) {
    throw 'CODEX_MODEL_SELECTION_REQUIRED'
}
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'NATIVE_WIN32_REQUIRED'
}
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$gitHead = (git -C $repo rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $gitHead -notmatch '^[a-f0-9]{40}$') {
    throw 'SOURCE_RUNNER_GIT_HEAD_UNAVAILABLE'
}
$sourceDirty = @(git -C $repo status --porcelain --untracked-files=all)
if ($LASTEXITCODE -ne 0 -or $sourceDirty.Count -gt 0) {
    throw 'SOURCE_RUNNER_NOT_CLEAN'
}
if ([string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
    throw 'LOCALAPPDATA_UNAVAILABLE'
}
$evidence = Join-Path $env:LOCALAPPDATA ('NoemaForge\agent-runs\' + $RunId)
$reportPath = Join-Path $evidence 'run-report.json'
$inspector = Join-Path $PSScriptRoot 'windows_native_partial_recovery.py'
if (!(Test-Path -LiteralPath $inspector -PathType Leaf)) {
    throw 'TRUSTED_RECOVERY_INSPECTOR_MISSING'
}
if (!(Test-Path -LiteralPath $reportPath -PathType Leaf)) {
    throw 'ORIGINAL_RUN_REPORT_MISSING'
}
$raw = & py -3 -B $inspector --run-id $RunId --report $reportPath
$parseExit = $LASTEXITCODE
if ($parseExit -ne 0) {
    throw 'PRESERVED_WORKTREE_RECOVERY_PRECHECK_BLOCKED'
}
try {
    $metadata = ($raw | Out-String) | ConvertFrom-Json -ErrorAction Stop
} catch {
    throw 'TRUSTED_RECOVERY_METADATA_UNREADABLE'
}
if ($metadata.source_sha -ne $ExpectedSourceSha -or
    $metadata.status -ne 'PARTIAL_CODE_PRESERVED' -or
    $metadata.native_nf_model_calls_authorized -ne 0) {
    throw 'RECOVERY_SHA_OR_AUTHORITY_MISMATCH'
}
$worktree = [string]$metadata.worktree
$files = @($metadata.changed | ForEach-Object { [string]$_.path })
$names = $files -join ', '
Write-Host ('RECOVERING_EXISTING_RUN=' + $RunId)
Write-Host ('SOURCE_SHA=' + $metadata.source_sha)
Write-Host ('CHANGED_FILES=' + $files.Count)
Write-Host ('CHANGED_PATHS=' + $names)
Write-Host ('CLAUDE_TURNS=' + $metadata.original_claude_turns)
Write-Host ('CLAUDE_COST_ESTIMATE_USD=' + $metadata.original_claude_cost_estimate_usd)
Write-Host 'GENERATED_CODE_NOT_EXECUTED; NF_MODEL_CALLS_AUTHORIZED=0'
if (-not $Review) {
    Write-Output ($metadata | ConvertTo-Json -Depth 10)
    Write-Host 'READ_ONLY_INSPECTION_COMPLETE; Codex was NOT invoked.'
    return
}
if ($metadata.can_request_readonly_codex_review -ne $true) {
    # Safe structural evidence, no generated code or private agent transcripts.
    Write-Output ($metadata | ConvertTo-Json -Depth 10)
    throw 'STATIC_PYTHON_GATE_BLOCKED_NO_CODEX_CALL'
}
if (!(Get-Command codex -ErrorAction SilentlyContinue)) {
    throw 'CODEX_CLI_NOT_FOUND'
}
# Do not replay a possibly already-billed review from this exact run.
$reviewFile = Join-Path $evidence 'codex-recovery-review.md'
$reviewLog = Join-Path $evidence 'codex-recovery.log'
$recoveryReport = Join-Path $evidence 'recovery-review-report.json'
foreach ($file in @($reviewFile, $reviewLog, $recoveryReport)) {
    if (Test-Path -LiteralPath $file) {
        throw 'EXISTING_RECOVERY_REVIEW_PRESERVED_NO_DUPLICATE_CALL'
    }
}
function Invoke-PrivateNative {
    param([string]$Command, [string[]]$Arguments, [string]$Log)
    $prev = $ErrorActionPreference
    $code = $null
    try {
        # PowerShell 5.1 can turn informational stderr into NativeCommandError.
        $ErrorActionPreference = 'Continue'
        & $Command @Arguments 2>&1 |
            Out-File -LiteralPath $Log -Width 131072 -Encoding UTF8
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($null -eq $code) { throw 'NATIVE_EXIT_CODE_UNAVAILABLE' }
    return [int]$code
}
$authLog = [System.IO.Path]::GetTempFileName()
try {
    $authExit = Invoke-PrivateNative -Command 'codex' -Arguments @('login','status') -Log $authLog
    if ($authExit -ne 0) { throw 'CODEX_AUTH_NOT_READY' }
} finally {
    Remove-Item -LiteralPath $authLog -Force -ErrorAction SilentlyContinue
}
$reviewMetadata = [ordered]@{
    apiVersion = 'noemaforge.nw-windows-agent-recovery-review/v1'
    run_id = $RunId
    source_sha = $ExpectedSourceSha
    original_claude_attempts = 1
    recovery_claude_attempts = 0
    recovery_codex_attempts = 1
    status = 'CODEX_REVIEW_ATTEMPTED'
    error = $null
    codex_process_exit_code = $null
    review_output_file_present = $false
    verdict = 'UNKNOWN'
    generated_tests_executed = $false
    generated_test_sandbox_attested = $false
    independent_native_e2e_attested = $false
    nf_model_calls_authorized = 0
    release = 'BLOCKED'
}
$reviewMetadata | ConvertTo-Json -Depth 8 |
    Set-Content -LiteralPath $recoveryReport -Encoding UTF8

$reviewPrompt = @"
You are INDEPENDENT Codex security reviewer for a PARTIAL Claude implementation
stopped by --max-turns, not an implementer. This review is advisory and does
NOT attest native NF runtime, ToolProxy ACL, epoch, leases, sandbox or E2E.

Repository directory: $worktree
Immutable source HEAD: $ExpectedSourceSha
Original run ID: $RunId
Review ALL current uncommitted edits AND untracked paths, including:
$($files -join [Environment]::NewLine)

IMPORTANT: generated files may be untracked and absent from 'git diff HEAD'.
Inspect the explicit files as text and compare to their source context.
Do not ignore the new files, do not edit or stage anything, and do not run
Python files, generated tests, or other agent-written code. Do not fetch,
install, invoke models, access NF privileged Handler, or use WSL/Docker/VM.
Read source, test design, failure modes, protocol framing, timeouts, DACL
and identity boundaries, immutable epoch/lease and typed fail-closed state.
There were 11 Claude turns and a TURN_LIMIT; check completeness and whether
both required adapter and test were actually written.

FIRST LINE of final answer exactly 'Verdict: PASS' or 'Verdict: FAIL'.
Then 'Blocking Issues:' (with path/line evidence, not guesses),
'Unverified:' and 'Suggested smallest next patch:'.
PASS must NOT indicate CI, native sandbox, ToolProxy security gates, merge
readiness or release. No commands that execute generated code or tests.
"@
$codexExit = $null
$reviewState = 'REVIEW_UNKNOWN'
try {
    Push-Location -LiteralPath $worktree
    try {
        $codexExit = Invoke-PrivateNative -Command 'codex' -Arguments @(
            'exec','--sandbox','read-only','--model',$CodexModel,
            '--output-last-message',$reviewFile,$reviewPrompt
        ) -Log $reviewLog
    } finally {
        Pop-Location
    }
    $reviewMetadata['codex_process_exit_code'] = $codexExit
    $reviewMetadata['review_output_file_present'] = [bool](Test-Path -LiteralPath $reviewFile -PathType Leaf)
    if ($codexExit -ne 0) {
        throw 'CODEX_PROCESS_NONZERO_EXIT'
    }
    if ($reviewMetadata['review_output_file_present'] -ne $true) {
        throw 'CODEX_REVIEW_OUTPUT_MISSING'
    }
    # Verify a reviewer configured as read-only did not modify any code,
    # including untracked files which Git diff HEAD may omit.
    $afterRaw = & py -3 -B $inspector --run-id $RunId --report $reportPath
    if ($LASTEXITCODE -ne 0) { throw 'POST_REVIEW_WORKTREE_UNVERIFIED' }
    try {
        $after = ($afterRaw | Out-String) | ConvertFrom-Json -ErrorAction Stop
    } catch {
        throw 'POST_REVIEW_METADATA_UNREADABLE'
    }
    $initialFingerprints = @($metadata.changed | ForEach-Object {
        "$($_.path):$($_.sha256)"
    }) -join ';'
    $postFingerprints = @($after.changed | ForEach-Object {
        "$($_.path):$($_.sha256)"
    }) -join ';'
    if ($after.source_sha -ne $ExpectedSourceSha -or
        $initialFingerprints -ne $postFingerprints) {
        throw 'REVIEW_UNEXPECTEDLY_CHANGED_GENERATED_CODE'
    }
    $reviewText = Get-Content -LiteralPath $reviewFile -Raw -Encoding UTF8
    $lines = @($reviewText -split "\r?\n")
    $first = if ($lines.Count -gt 0) { $lines[0].Trim() } else { '' }
    if ($first -eq 'Verdict: PASS') {
        $reviewState = 'ADVISORY_PASS_TESTS_NOT_EXECUTED'
    } elseif ($first -eq 'Verdict: FAIL') {
        $reviewState = 'ADVISORY_FAIL_BLOCKERS_REMAIN'
    } else {
        $reviewState = 'REVIEW_UNKNOWN'
    }
    $reviewMetadata['status'] = $reviewState
    $reviewMetadata['verdict'] = $first
    Write-Host ('CODEX_PARTIAL_REVIEW=' + $reviewState)
    Write-Host ('REVIEW_FILE=' + $reviewFile)
    Write-Host 'TESTS_NOT_EXECUTED_ON_UNATTESTED_HOST_SANDBOX'
    Write-Host 'NO_CLAUDE_RETRY; NO_COMMIT; NO_PUSH; NO_MERGE; RELEASE_BLOCKED'
} catch {
    $reviewMetadata['status'] = 'REVIEW_BLOCKED'
    $reviewMetadata['error'] = $_.Exception.Message
    $reviewMetadata | ConvertTo-Json -Depth 8 |
        Set-Content -LiteralPath $recoveryReport -Encoding UTF8
    Write-Host ('CODEX_PARTIAL_REVIEW_BLOCKED: ' + $_.Exception.Message)
    # Local read-only categorization; no raw stdout/stderr or model content.
    $diagnosticScript = Join-Path $PSScriptRoot 'windows_native_codex_failure.py'
    if (Test-Path -LiteralPath $diagnosticScript -PathType Leaf) {
        try {
            $safeDiagnosis = & py -3 -B $diagnosticScript --run-id $RunId
            if ($LASTEXITCODE -eq 0) {
                Write-Output $safeDiagnosis
            }
        } catch {
            Write-Host 'CODEX_SAVED_LOG_DIAGNOSIS_UNAVAILABLE'
        }
    }
    throw
} finally {
    $reviewMetadata | ConvertTo-Json -Depth 8 |
        Set-Content -LiteralPath $recoveryReport -Encoding UTF8
}
)]
    [string]$CodexModel
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'NATIVE_WIN32_REQUIRED'
}
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$gitHead = (git -C $repo rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $gitHead -notmatch '^[a-f0-9]{40}$') {
    throw 'SOURCE_RUNNER_GIT_HEAD_UNAVAILABLE'
}
$sourceDirty = @(git -C $repo status --porcelain --untracked-files=all)
if ($LASTEXITCODE -ne 0 -or $sourceDirty.Count -gt 0) {
    throw 'SOURCE_RUNNER_NOT_CLEAN'
}
if ([string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) {
    throw 'LOCALAPPDATA_UNAVAILABLE'
}
$evidence = Join-Path $env:LOCALAPPDATA ('NoemaForge\agent-runs\' + $RunId)
$reportPath = Join-Path $evidence 'run-report.json'
$inspector = Join-Path $PSScriptRoot 'windows_native_partial_recovery.py'
if (!(Test-Path -LiteralPath $inspector -PathType Leaf)) {
    throw 'TRUSTED_RECOVERY_INSPECTOR_MISSING'
}
if (!(Test-Path -LiteralPath $reportPath -PathType Leaf)) {
    throw 'ORIGINAL_RUN_REPORT_MISSING'
}
$raw = & py -3 -B $inspector --run-id $RunId --report $reportPath
$parseExit = $LASTEXITCODE
if ($parseExit -ne 0) {
    throw 'PRESERVED_WORKTREE_RECOVERY_PRECHECK_BLOCKED'
}
try {
    $metadata = ($raw | Out-String) | ConvertFrom-Json -ErrorAction Stop
} catch {
    throw 'TRUSTED_RECOVERY_METADATA_UNREADABLE'
}
if ($metadata.source_sha -ne $ExpectedSourceSha -or
    $metadata.status -ne 'PARTIAL_CODE_PRESERVED' -or
    $metadata.native_nf_model_calls_authorized -ne 0) {
    throw 'RECOVERY_SHA_OR_AUTHORITY_MISMATCH'
}
$worktree = [string]$metadata.worktree
$files = @($metadata.changed | ForEach-Object { [string]$_.path })
$names = $files -join ', '
Write-Host ('RECOVERING_EXISTING_RUN=' + $RunId)
Write-Host ('SOURCE_SHA=' + $metadata.source_sha)
Write-Host ('CHANGED_FILES=' + $files.Count)
Write-Host ('CHANGED_PATHS=' + $names)
Write-Host ('CLAUDE_TURNS=' + $metadata.original_claude_turns)
Write-Host ('CLAUDE_COST_ESTIMATE_USD=' + $metadata.original_claude_cost_estimate_usd)
Write-Host 'GENERATED_CODE_NOT_EXECUTED; NF_MODEL_CALLS_AUTHORIZED=0'
if (-not $Review) {
    Write-Output ($metadata | ConvertTo-Json -Depth 10)
    Write-Host 'READ_ONLY_INSPECTION_COMPLETE; Codex was NOT invoked.'
    return
}
if ($metadata.can_request_readonly_codex_review -ne $true) {
    # Safe structural evidence, no generated code or private agent transcripts.
    Write-Output ($metadata | ConvertTo-Json -Depth 10)
    throw 'STATIC_PYTHON_GATE_BLOCKED_NO_CODEX_CALL'
}
if (!(Get-Command codex -ErrorAction SilentlyContinue)) {
    throw 'CODEX_CLI_NOT_FOUND'
}
# Do not replay a possibly already-billed review from this exact run.
$reviewFile = Join-Path $evidence 'codex-recovery-review.md'
$reviewLog = Join-Path $evidence 'codex-recovery.log'
$recoveryReport = Join-Path $evidence 'recovery-review-report.json'
foreach ($file in @($reviewFile, $reviewLog, $recoveryReport)) {
    if (Test-Path -LiteralPath $file) {
        throw 'EXISTING_RECOVERY_REVIEW_PRESERVED_NO_DUPLICATE_CALL'
    }
}
function Invoke-PrivateNative {
    param([string]$Command, [string[]]$Arguments, [string]$Log)
    $prev = $ErrorActionPreference
    $code = $null
    try {
        # PowerShell 5.1 can turn informational stderr into NativeCommandError.
        $ErrorActionPreference = 'Continue'
        & $Command @Arguments 2>&1 |
            Out-File -LiteralPath $Log -Width 131072 -Encoding UTF8
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    if ($null -eq $code) { throw 'NATIVE_EXIT_CODE_UNAVAILABLE' }
    return [int]$code
}
$authLog = [System.IO.Path]::GetTempFileName()
try {
    $authExit = Invoke-PrivateNative -Command 'codex' -Arguments @('login','status') -Log $authLog
    if ($authExit -ne 0) { throw 'CODEX_AUTH_NOT_READY' }
} finally {
    Remove-Item -LiteralPath $authLog -Force -ErrorAction SilentlyContinue
}
$reviewMetadata = [ordered]@{
    apiVersion = 'noemaforge.nw-windows-agent-recovery-review/v1'
    run_id = $RunId
    source_sha = $ExpectedSourceSha
    original_claude_attempts = 1
    recovery_claude_attempts = 0
    recovery_codex_attempts = 1
    status = 'CODEX_REVIEW_ATTEMPTED'
    error = $null
    codex_process_exit_code = $null
    review_output_file_present = $false
    verdict = 'UNKNOWN'
    generated_tests_executed = $false
    generated_test_sandbox_attested = $false
    independent_native_e2e_attested = $false
    nf_model_calls_authorized = 0
    release = 'BLOCKED'
}
$reviewMetadata | ConvertTo-Json -Depth 8 |
    Set-Content -LiteralPath $recoveryReport -Encoding UTF8

$reviewPrompt = @"
You are INDEPENDENT Codex security reviewer for a PARTIAL Claude implementation
stopped by --max-turns, not an implementer. This review is advisory and does
NOT attest native NF runtime, ToolProxy ACL, epoch, leases, sandbox or E2E.

Repository directory: $worktree
Immutable source HEAD: $ExpectedSourceSha
Original run ID: $RunId
Review ALL current uncommitted edits AND untracked paths, including:
$($files -join [Environment]::NewLine)

IMPORTANT: generated files may be untracked and absent from 'git diff HEAD'.
Inspect the explicit files as text and compare to their source context.
Do not ignore the new files, do not edit or stage anything, and do not run
Python files, generated tests, or other agent-written code. Do not fetch,
install, invoke models, access NF privileged Handler, or use WSL/Docker/VM.
Read source, test design, failure modes, protocol framing, timeouts, DACL
and identity boundaries, immutable epoch/lease and typed fail-closed state.
There were 11 Claude turns and a TURN_LIMIT; check completeness and whether
both required adapter and test were actually written.

FIRST LINE of final answer exactly 'Verdict: PASS' or 'Verdict: FAIL'.
Then 'Blocking Issues:' (with path/line evidence, not guesses),
'Unverified:' and 'Suggested smallest next patch:'.
PASS must NOT indicate CI, native sandbox, ToolProxy security gates, merge
readiness or release. No commands that execute generated code or tests.
"@
$codexExit = $null
$reviewState = 'REVIEW_UNKNOWN'
try {
    Push-Location -LiteralPath $worktree
    try {
        $codexExit = Invoke-PrivateNative -Command 'codex' -Arguments @(
            'exec','--sandbox','read-only','--output-last-message',
            $reviewFile,$reviewPrompt
        ) -Log $reviewLog
    } finally {
        Pop-Location
    }
    $reviewMetadata['codex_process_exit_code'] = $codexExit
    $reviewMetadata['review_output_file_present'] = [bool](Test-Path -LiteralPath $reviewFile -PathType Leaf)
    if ($codexExit -ne 0) {
        throw 'CODEX_PROCESS_NONZERO_EXIT'
    }
    if ($reviewMetadata['review_output_file_present'] -ne $true) {
        throw 'CODEX_REVIEW_OUTPUT_MISSING'
    }
    # Verify a reviewer configured as read-only did not modify any code,
    # including untracked files which Git diff HEAD may omit.
    $afterRaw = & py -3 -B $inspector --run-id $RunId --report $reportPath
    if ($LASTEXITCODE -ne 0) { throw 'POST_REVIEW_WORKTREE_UNVERIFIED' }
    try {
        $after = ($afterRaw | Out-String) | ConvertFrom-Json -ErrorAction Stop
    } catch {
        throw 'POST_REVIEW_METADATA_UNREADABLE'
    }
    $initialFingerprints = @($metadata.changed | ForEach-Object {
        "$($_.path):$($_.sha256)"
    }) -join ';'
    $postFingerprints = @($after.changed | ForEach-Object {
        "$($_.path):$($_.sha256)"
    }) -join ';'
    if ($after.source_sha -ne $ExpectedSourceSha -or
        $initialFingerprints -ne $postFingerprints) {
        throw 'REVIEW_UNEXPECTEDLY_CHANGED_GENERATED_CODE'
    }
    $reviewText = Get-Content -LiteralPath $reviewFile -Raw -Encoding UTF8
    $lines = @($reviewText -split "\r?\n")
    $first = if ($lines.Count -gt 0) { $lines[0].Trim() } else { '' }
    if ($first -eq 'Verdict: PASS') {
        $reviewState = 'ADVISORY_PASS_TESTS_NOT_EXECUTED'
    } elseif ($first -eq 'Verdict: FAIL') {
        $reviewState = 'ADVISORY_FAIL_BLOCKERS_REMAIN'
    } else {
        $reviewState = 'REVIEW_UNKNOWN'
    }
    $reviewMetadata['status'] = $reviewState
    $reviewMetadata['verdict'] = $first
    Write-Host ('CODEX_PARTIAL_REVIEW=' + $reviewState)
    Write-Host ('REVIEW_FILE=' + $reviewFile)
    Write-Host 'TESTS_NOT_EXECUTED_ON_UNATTESTED_HOST_SANDBOX'
    Write-Host 'NO_CLAUDE_RETRY; NO_COMMIT; NO_PUSH; NO_MERGE; RELEASE_BLOCKED'
} catch {
    $reviewMetadata['status'] = 'REVIEW_BLOCKED'
    $reviewMetadata['error'] = $_.Exception.Message
    $reviewMetadata | ConvertTo-Json -Depth 8 |
        Set-Content -LiteralPath $recoveryReport -Encoding UTF8
    Write-Host ('CODEX_PARTIAL_REVIEW_BLOCKED: ' + $_.Exception.Message)
    # Local read-only categorization; no raw stdout/stderr or model content.
    $diagnosticScript = Join-Path $PSScriptRoot 'windows_native_codex_failure.py'
    if (Test-Path -LiteralPath $diagnosticScript -PathType Leaf) {
        try {
            $safeDiagnosis = & py -3 -B $diagnosticScript --run-id $RunId
            if ($LASTEXITCODE -eq 0) {
                Write-Output $safeDiagnosis
            }
        } catch {
            Write-Host 'CODEX_SAVED_LOG_DIAGNOSIS_UNAVAILABLE'
        }
    }
    throw
} finally {
    $reviewMetadata | ConvertTo-Json -Depth 8 |
        Set-Content -LiteralPath $recoveryReport -Encoding UTF8
}
