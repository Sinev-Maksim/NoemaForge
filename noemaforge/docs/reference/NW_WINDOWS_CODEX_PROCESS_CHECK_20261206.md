# Night Watch: Windows Codex liveness precheck replacement (2026-12-06)

> Status: **PREPARED / OFFLINE-TESTED / NOT WINDOWS-ATTESTED**. This changes only the external lab recovery controller's **process liveness preflight**. It does NOT prove OS process isolation, NF-native runtime acceptance, or allow new provider calls outside the owner's already approved finite 2+2 window.

## Verified host evidence

User ran read-only `NW-Salvage-Preflight-Diagnostic.py` against the previously pinned external run `20261204T183722`; the following stages passed:

- `GIT_RUNNER_HEAD` ~0.1s, `GIT_RUNNER_STATUS` ~0.1s, `GIT_WORKTREE_HEAD` <0.1s;
- `TRUSTED_SOURCE_INSPECTOR` ~0.3s;
- `GIT_WORKTREE_STATUS` ~0.1s.

The only failure was `WINDOWS_CODEX_PROCESS_CHECK`: **`TIMEOUT_STAGE=WINDOWS_CODEX_PROCESS_CHECK`**, `LIMIT_SECONDS=25`, `ELAPSED_SECONDS=25.0`, `PRECHECK_RESULT=TIMEOUT`. The pinned `NW-Continue-Repair-v2.py` implements this check by running `powershell.exe -NoProfile -NonInteractive -Command ... Get-CimInstance Win32_Process ...`, and the subprocess is capped at 25 s. This is a **hung/slow WMI/CIM query**, not evidence that Claude or Codex failed, and not proof that any Codex task is active/inactive. The prior attempt ran **only preflight** before salvage claim reservation and provider dispatch, so did not spend additional provider calls.

## Replacement contract

A standalone, separately SHA-pinned chat-delivered `NW-Recover-TurnLimit-v2.py` replaces **only** the imported parent module's `active_codex_exec` process predicate after validating exact parent script SHA256. All other predecessor ledger, source fingerprint, two-file allowlist, Claude-error-envelope, budget, claim and provider-call gates are reused unchanged.

Native liveness guard:

1. In a separate bounded Python subprocess, enumerate `codex.exe` PIDs via Win32 `CreateToolhelp32Snapshot` and `Process32FirstW/Process32NextW`.
2. Retrieve each process's command line via `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` and the Windows native `NtQueryInformationProcess` information class 60 (`ProcessCommandLineInformation`), then tokenize with `CommandLineToArgvW` to detect `exec` or `resume` process arguments. **This internal API class is not a documented stable production contract; Windows compatibility is unverified.** If the NT query fails or access is denied, block instead of assuming inactivity. Never log raw command lines.
3. Return only sanitized `CLEAR_NO_EXEC_RESUME`, `ACTIVE_BLOCKED`, or `UNKNOWN_BLOCKED` with no command-line/PID output. The subprocess has a strict **9-second timeout**; timeout, unknown, incomplete snapshot, conflicting status/exit, invalid buffer, inaccessible process, or unsupported native API => **BLOCKED**. No WMI/CIM fallback and no bypass.
4. The parent salvage controller rechecks this guard before reserving Codex and before each Codex review. Preserve the existing one-time authorization ledger; no blind automatic retries.
5. The public `--check-process` mode invokes the native guard only: **no model calls, no ledger mutation, no old claim deletion, no provider retry**. On a confirmed `CLEAR` the operator may run the existing already-authorized `--run`; `--run` performs preflight itself again.

**Safety caveat:** process-list/command-line inspection cannot guarantee that an interactive Codex TUI is not working internally, or remove TOCTOU races between snapshots and task starts. It replaces the prior narrower CLI exec/resume check but is not a certified exclusive lease. Never change NF ToolProxy/epoch/capability or native sandbox based on its output.

## Artifacts and evidence

- Standalone code: `NW-Recover-TurnLimit-v2.py`, SHA256 `5ecd7454b85fe195cc6db9fe3115469433be2672e8af0c8a76065301a4573262`.
- Fake-provider/native-gate tests: `test_nw_turnlimit_salvage_v2_offline.py`, SHA256 `9d4693116ec8fd719beeac77f77c0471ec0c349e754f2eb6a4705a129f13bfb1`.
- Exact pinned parent script: `NW-Continue-Repair-v2.py`, SHA256 `8bf5072b52e921874bf24ffc0417a2aee59c56b1965b887bf8362d250029af3d`.
- Both standalone scripts passed Python bytecode compilation, and salvage's `--selftest` passed. Salvage **22/22** offline fake-provider and native-check tests PASS. Full parent and salvage suite **61/61** offline tests PASS in a repository-like layout.
- **No native Windows process scan or new model calls have yet been witnessed with this v2 script.** Those results require fresh host operator output.
- Existing consumed Claude continuation estimated cost is **USD 2.1939292** (`error_max_turns`), two edited Python files preserved; no new Codex was called in that continuation.
- Within the original explicit 2 Claude+2 Codex approval, allowed recovery remains one previously unused Codex advisory review of the partial patch, and **only if FAIL without global blockers**, at most one Claude+Codex pair. Estimated remaining Claude allowance: up to USD 3 per next call, cumulative USD 6 new estimate cap (remaining USD 3.8060708); Codex dollar billing unknown. Do not clear original single-use claim or repeat the failed Claude call.

## Source persistence

This documentation is stored in draft PR #365. The standalone v2 code/test artifacts have **NOT** been committed into repository source in this documentation-only step, and should not be misrepresented as GitHub tested code. All tests are offline and executed in an isolated Linux container with mocked Windows APIs. Use the user's exact downloaded source SHA before running; a successful preflight is not a release PASS.

## Windows API references

- https://learn.microsoft.com/en-us/windows/desktop/ToolHelp/taking-a-snapshot-and-viewing-processes
- https://learn.microsoft.com/en-us/windows/win32/api/winternl/nf-winternl-ntqueryinformationprocess
- https://learn.microsoft.com/en-us/windows/win32/api/shellapi/nf-shellapi-commandlinetoargvw
