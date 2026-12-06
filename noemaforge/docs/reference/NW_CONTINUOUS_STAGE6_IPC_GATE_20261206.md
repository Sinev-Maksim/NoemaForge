# Night Watch Continuous Supervisor — Stage 6 (2026-12-06)

**Status: IPC execution handoff integrated / NO CLOUD, MODEL, TEST RUNNING ON WINDOWS / PROVIDER DISPATCH BLOCKED.**

This is the next P0 #366 implementation increment, not a completed trusted IPC executor.

## What changed

- `noemaforge/tools/nw_continuous_supervisor.py` gained an `IPC_HANDOFF` event type, strictly replay-validated against the previous journal hash and original `IPC_BIND`. Its schema hard-locks `ready_for_provider_dispatch=false`, `new_model_calls_authorized=0`, `release=BLOCKED`.
- `noemaforge/tools/nw_ipc_execution_gate.py` is an **internal-only helper**, invoked by the single existing user-facing `nw_continuous_supervisor.py ipc-handoff` command. It rechecks the exact actual IPC worktree and saved original Codex FAIL B1–B4 ZIP, validates the historical authorizations without renewing them, and appends exactly one durable handoff.
- No new runner, daemon service, Task Scheduler, reboot watcher, heartbeat health monitor, agent-written code execution, cloud calls or provider CLI is introduced. Existing `serve` is still manually started and does not dispatch models.

## Host usage — optional; no model calls

From the extracted package root, with the original Stage4 ledger already at `seq=2` and a matching ZIP in Downloads:

```powershell
$pkg = Join-Path $HOME 'Downloads\NW-Continuous-Supervisor-stage6'
$script = Join-Path $pkg 'noemaforge\tools\nw_continuous_supervisor.py'
$state = Join-Path $env:LOCALAPPDATA 'NoemaForge\nw-continuous-stage4'
$workspace = Join-Path $HOME '.noemaforge\nw-agent-20261204T183722'
$evidence = Join-Path $HOME 'Downloads\turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip'

# Read-only: existing ledger and IPC_BIND integrity
py -3 -B $script verify --root $state

# Optional, a one-time local ledger handoff, no model calls:
py -3 -B $script ipc-handoff --root $state `
    --task-id nw-ipc-afpipe --workspace $workspace --evidence-zip $evidence

py -3 -B $script verify --root $state
```

This does **not** make the machine write code automatically; running it is not required just to preserve previous evidence. It will refuse the same handoff a second time without altering the ledger. Do not clear the journal or old one-time claims to make it repeat.

## Exact scoped identity (attested on Windows in Stage4)

| Item | Expected |
|---|---|
| IPC Git worktree HEAD | `899b5dfc55f1911aa4a8094db9cff6f5e60fce54` |
| External standalone controller HEAD (different checkout) | `8331186ec118b44503cee1d030efb288e920cf44` |
| IPC source SHA256 | `a326f28fde113d64592c8456a92861650341349f79456a033229d54d833ead7a` |
| IPC tests SHA256 (immutable for self-heal) | `5d1eafe4747091da072692ff652b14c25015d94df613711fade2abd59ef7dfa3` |
| Independent saved Codex FAIL SHA256 | `da77c989f4fef5c1a457c664f1a4c7758293b01e96f277488fb812d303f42924` |
| Original salvage ZIP SHA256 | `2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb` |
| Exact historical worktree manifest | 2376 files incl. ignored files |
| Legacy 2+2 continuation allowance | 1 Claude + 1 Codex already consumed; at most 1+1 remains; **not a new grant** |

## Security boundaries / unresolved gates

1. **Real provider dispatch is deliberately absent.** `nw_ipc_execution_gate.no_dispatch()` always fails closed. Neither user-supplied JSON nor a new ledger event can grant model calls.
2. The `IPC_HANDOFF` does not prove a continuous sandbox, independent reviewer PASS, protected Windows process ownership, or actual Windows IPC fixes. If workspace has changed since original saved FAIL, gate returns typed error rather than copying code or resetting the source.
3. Native frozen NW v3.8.5 is pinned to Git `a3c172f5...`, still incompatible with IPC Git `899b5dfc...`; it cannot be silently repurposed as this task's provider executor.
4. Immutable original regression tests must never be edited by an autonomous self-heal model. New tests require separate qualified product/test authoring and an attested sandbox.
5. A **future** IPC executor must have explicit owner-approved financial/provider envelope, an independent native Windows containment/capability proof and active CLI process exclusion before it can call Claude/Codex. These checks must be repeated at the actual dispatch boundary, not inferred from this read-only handoff. Unknown delivery must be reconciled, not retried.
6. Existing `serve` may be started manually once per powered-on session and after reboot by the owner. Its internal heartbeat is not evidence that coding is active. No autostart is planned.

Microsoft Windows Sandbox documentation describes isolated guest environments and optional read-only mapped folders, but the current machine's effective sandbox permissions and supported executor are **not verified** here: https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file .

## Offline verification

- Python compilation of changed modules and tests: PASS.
- Stage6 + Stage4 + native archive tooling in `python -m unittest discover`: **112/112 PASS** with exact original frozen Native NW v3.8.5 ZIP (outer SHA256 `6adbcabac444c393cb40b7f4cb495b6a78d410c2adefe2ce81cbd74aad3dbd5d`, inner manifest 34/34) as an external **test fixture only**.
- Actual previous saved Codex ZIP independently parsed: FAIL B1–B4 and 2376 inventory, original SHA pinned; does not execute log contents.
- No real Windows run of Stage6, no model calls, no generated code tests on Windows, no release.

**Current P0:** execution handoff and evidence continuity are prepared; actual trusted Windows IPC model executor, sandbox acceptance and rolling budget remain **BLOCKED/PENDING**. `release=BLOCKED`.
