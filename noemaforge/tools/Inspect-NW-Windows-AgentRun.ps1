<#
Read-only inspection of a stopped Windows-native Claude/Codex lab run.
Displays ONLY structural status, classified error and version/flag support.
NEVER prints or uploads raw agent logs (may contain private prompts/tokens).
No source edits, provider calls, Git mutations, model calls, retry or release.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)]
    [ValidatePattern('^[0-9]{8}T[0-9]{6}$')]
    [string]$RunId,
    [switch]$SkipCliProbe
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'WIN32_ONLY'
}
if ([string]::IsNullOrWhiteSpace($env:LOCALAPPDATA)) { throw 'LOCALAPPDATA_UNAVAILABLE' }
$dir = Join-Path $env:LOCALAPPDATA ('NoemaForge\agent-runs\' + $RunId)
$reportPath = Join-Path $dir 'run-report.json'
$logPath = Join-Path $dir 'claude-1.json'
if (!(Test-Path -LiteralPath $reportPath -PathType Leaf)) {
    throw ('RUN_REPORT_MISSING: ' + $dir)
}
$report = Get-Content -LiteralPath $reportPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($report.apiVersion -ne 'noemaforge.windows-agent-lane/v1') { throw 'UNEXPECTED_RUN_REPORT_SCHEMA' }
$raw = ''
if (Test-Path -LiteralPath $logPath -PathType Leaf) {
    # Bound amount of locally inspected untrusted text. Do NOT expose or log raw.
    $raw = (Get-Content -LiteralPath $logPath -Tail 300 -Encoding UTF8) -join [Environment]::NewLine
}
$class = 'CLAUDE_FAILURE_UNCLASSIFIED'
if (-not (Test-Path -LiteralPath $logPath -PathType Leaf)) {
    $class = 'CLAUDE_LOG_MISSING'
} elseif ($raw -match '(?i)unknown option|unrecognized option|unknown argument|invalid option|unexpected argument') {
    $class = 'CLAUDE_CLI_OPTION_UNSUPPORTED'
} elseif ($raw -match '(?i)login required|not logged in|authentication required|invalid api key|unauthorized|token expired') {
    $class = 'CLAUDE_AUTH_OR_CREDENTIAL'
} elseif ($raw -match '(?i)rate limit|rate_limit|429\b|too many requests') {
    $class = 'CLAUDE_RATE_LIMIT'
} elseif ($raw -match '(?i)budget limit|billing|credits exhausted|insufficient credits|payment required') {
    $class = 'CLAUDE_BUDGET_OR_BILLING'
} elseif ($raw -match '(?i)permission denied|tool.*denied|blocked by permissions|not permitted|policy restriction') {
    $class = 'CLAUDE_PERMISSION_DENIED'
} elseif ($raw -match '(?i)overloaded|service unavailable|ECONNRESET|ETIMEDOUT|network error') {
    $class = 'CLAUDE_TRANSIENT_OR_NETWORK'
} elseif ($raw -match '(?i)context length|maximum context|prompt is too long') {
    $class = 'CLAUDE_CONTEXT_LIMIT'
}
# Claude -p returns machine-readable result objects. Extract only bounded
# safe enum/boolean metadata; never echo result, message or error text.
$claudeResultSubtype = $null
$claudeIsError = $null
$matchSubtype = [regex]::Match($raw, '"subtype"\s*:\s*"([A-Za-z0-9_-]{1,64})"')
if ($matchSubtype.Success) { $claudeResultSubtype = $matchSubtype.Groups[1].Value }
$matchIsError = [regex]::Match($raw, '"is_error"\s*:\s*(true|false)', [System.Text.RegularExpressions.RegexOptions]::IgnoreCase)
if ($matchIsError.Success) { $claudeIsError = [bool]::Parse($matchIsError.Groups[1].Value) }
if ($class -eq 'CLAUDE_FAILURE_UNCLASSIFIED' -and $claudeResultSubtype -in @('error_max_turns','error_during_execution','error_max_budget_usd','error_context_window','error_max_structured_output_retries')) {
    $class = 'CLAUDE_RESULT_' + $claudeResultSubtype.ToUpperInvariant()
}
$invalidFlag = $null
if ($class -eq 'CLAUDE_CLI_OPTION_UNSUPPORTED') {
    foreach ($flag in @('--restricted','--permission-prompts','--max-budget-usd','--disallowedTools','--permission-mode','--tools','--max-turns','--output-format')) {
        if ($raw.IndexOf($flag,[StringComparison]::OrdinalIgnoreCase) -ge 0) {
            $invalidFlag = $flag
            break
        }
    }
}
# Parse the actual Claude -p output envelope instead of inferring error type
# from substring matches in a transcript that can include private prompts.
# The Python helper emits ONLY allowlisted metadata; NEVER forward its raw
# stderr/stdout on failure to the report (those may contain private details).
$claudeEnvelope = $null
$claudeEnvelopeStatus = 'UNAVAILABLE'
$envelopeTool = Join-Path $PSScriptRoot 'windows_native_claude_result.py'
if ((Test-Path -LiteralPath $envelopeTool -PathType Leaf) -and
    (Test-Path -LiteralPath $logPath -PathType Leaf) -and
    (Get-Command py -ErrorAction SilentlyContinue)) {
    $oldPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $envelopeLines = & py -3 -B $envelopeTool --log $logPath 2>&1
        $envelopeExit = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $oldPreference
    }
    if ($envelopeExit -eq 0) {
        try {
            $claudeEnvelope = ($envelopeLines | Out-String) | ConvertFrom-Json -ErrorAction Stop
            $claudeEnvelopeStatus = 'PARSED_SAFE_METADATA'
        } catch {
            $claudeEnvelopeStatus = 'INVALID_SAFE_METADATA'
        }
    } else {
        $claudeEnvelopeStatus = 'HELPER_FAILED'
    }
}
if ($null -ne $claudeEnvelope -and $claudeEnvelope.result_present) {
    $claudeResultSubtype = $claudeEnvelope.subtype
    $claudeIsError = $claudeEnvelope.is_error
    if ($claudeEnvelope.error_class -ne 'NONE' -and
        $claudeEnvelope.error_class -ne 'RESULT_UNAVAILABLE') {
        $class = $claudeEnvelope.error_class
    }
}

$worktreeHead = $null
$gitStatus = 'NOT_INSPECTED'
$modifiedCount = $null
if ($report.worktree -is [string] -and (Test-Path -LiteralPath $report.worktree -PathType Container)) {
    $w = $report.worktree
    $headOutput = & git -C $w rev-parse HEAD 2>$null
    if ($LASTEXITCODE -eq 0 -and $headOutput -match '^[a-f0-9]{40}$') {
        $worktreeHead = ($headOutput | Select-Object -First 1).Trim()
        $changes = @(& git -C $w status --porcelain --untracked-files=all 2>$null)
        if ($LASTEXITCODE -eq 0) {
            $gitStatus = if ($changes.Count -eq 0) { 'CLEAN' } else { 'DIRTY_PRESERVE' }
            $modifiedCount = $changes.Count
        } else {
            $gitStatus = 'STATUS_UNAVAILABLE'
        }
    } else {
        $gitStatus = 'HEAD_UNAVAILABLE'
    }
} else {
    $gitStatus = 'WORKTREE_MISSING'
}
$claudeVersion = 'NOT_CHECKED'
# Not all documented options are printed by "claude --help".
# In particular, --max-turns is a real documented -p limit but absent from
# help on some versions. Its absence is NOT an incompatibility.
$requiredFlags = @('--restricted','--permission-prompts','--max-budget-usd','--permission-mode','--tools','--disallowedTools','--output-format')
$documentedHiddenFlags = @('--max-turns')
$missingFlags = @()
if (-not $SkipCliProbe) {
    if (Get-Command claude -ErrorAction SilentlyContinue) {
        $old = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'Continue'
            $versionLines = & claude --version 2>&1
            $versionExit = $LASTEXITCODE
            $helpLines = & claude --help 2>&1
            $helpExit = $LASTEXITCODE
        } finally {
            $ErrorActionPreference = $old
        }
        if ($versionExit -eq 0) {
            $versionText = ($versionLines | Out-String)
            $v = [regex]::Match($versionText,'[0-9]+\.[0-9]+\.[0-9]+')
            if ($v.Success) { $claudeVersion = $v.Value }
        }
        if ($helpExit -eq 0) {
            $helpText = $helpLines | Out-String
            foreach ($flag in $requiredFlags) {
                if ($helpText.IndexOf($flag,[StringComparison]::OrdinalIgnoreCase) -lt 0) {
                    $missingFlags += $flag
                }
            }
        } else {
            $missingFlags += 'HELP_UNAVAILABLE'
        }
    } else {
        $claudeVersion = 'CLI_MISSING'
        $missingFlags += 'CLAUDE_CLI_UNAVAILABLE'
    }
}
# This is a local diagnostic, NOT reviewer attestation or source mutation.
$out = [ordered]@{
    apiVersion = 'noemaforge.windows-agent-run-diagnostic/v1'
    run_id = $RunId
    source_sha = $report.source_sha
    status = $report.status
    recorded_error = $report.error
    claude_calls_attempted = $report.claude_calls_attempted
    codex_calls_attempted = $report.codex_calls_attempted
    claude_error_class = $class
    possible_unsupported_flag = $invalidFlag
    claude_result_subtype = $claudeResultSubtype
    claude_is_error = $claudeIsError
    claude_envelope_status = $claudeEnvelopeStatus
    claude_envelope_verified_success = if ($null -ne $claudeEnvelope) { $claudeEnvelope.verified_success } else { $false }
    claude_contradictory_success_envelope = if ($null -ne $claudeEnvelope) { $claudeEnvelope.contradictory_success_envelope } else { $null }
    claude_error_class_from_result = if ($null -ne $claudeEnvelope) { $claudeEnvelope.error_class } else { $null }
    claude_parse_mode = if ($null -ne $claudeEnvelope) { $claudeEnvelope.parse_mode } else { $null }
    claude_log_lines = if ($null -ne $claudeEnvelope) { $claudeEnvelope.log_lines } else { $null }
    claude_type_result_marker_present = if ($null -ne $claudeEnvelope) { $claudeEnvelope.has_type_result_marker } else { $null }
    claude_error_flag_marker_present = if ($null -ne $claudeEnvelope) { $claudeEnvelope.has_is_error_marker } else { $null }
    claude_subtype_marker_present = if ($null -ne $claudeEnvelope) { $claudeEnvelope.has_subtype_marker } else { $null }
    claude_num_turns = if ($null -ne $claudeEnvelope) { $claudeEnvelope.num_turns } else { $null }
    claude_duration_api_ms = if ($null -ne $claudeEnvelope) { $claudeEnvelope.duration_api_ms } else { $null }
    claude_total_cost_usd_estimated = if ($null -ne $claudeEnvelope) { $claudeEnvelope.total_cost_usd_estimated } else { $null }
    claude_provider_call_proven_by_tokens = if ($null -ne $claudeEnvelope) { $claudeEnvelope.provider_call_proven } else { $false }
    claude_version = $claudeVersion
    required_flags_absent_in_help = $missingFlags
    documented_flags_not_checked_via_help = $documentedHiddenFlags
    local_worktree_head = $worktreeHead
    worktree_state = $gitStatus
    modified_files_count = $modifiedCount
    action = 'PRESERVE_EXISTING_RUN_AND_WORKTREE_NO_RETRY'
    nf_model_calls_authorized = 0
    release = 'BLOCKED'
}
$out | ConvertTo-Json -Depth 6
