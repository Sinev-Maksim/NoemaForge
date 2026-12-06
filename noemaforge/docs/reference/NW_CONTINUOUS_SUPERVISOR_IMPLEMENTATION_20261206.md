# Night Watch Continuous Supervisor — P0 implementation slice 1

**Date:** 2026-12-06  
**Scope:** durable Windows-compatible supervisor core for code-evolution **external lab**.  
**Status:** `SOURCE_PRESENT`, `OFFLINE_TESTS_PASS_26_OF_26`, `WINDOWS_NOT_RUN`, `NATIVE_RUNNER_ADAPTER_NOT_ATTESTED`, `PROVIDER_CALLS_DISABLED`, `RELEASE_BLOCKED`.

## Primary source and tests (native, directly readable Python)

- [`noemaforge/tools/nw_continuous_supervisor.py`](../../tools/nw_continuous_supervisor.py): SHA256 `1cee980e32014ed1882180a42090fff8723292dda8d8f6d00d8f779df4416b86`; Git blob `f1b5057fa5ffac413807688861e8c98cfbf9ef8e`.
- [`noemaforge/tests/test_nw_continuous_supervisor.py`](../../tests/test_nw_continuous_supervisor.py): SHA256 `54ffb08f5158aa7000436b6c560972005fdfd24488c600bf01821f818752cf2c`; Git blob `6b09fdcd0d01ba1f026b89b0bd9052b16a670792`.

These files are **the current sources of truth** for this implementation slice. The earlier `.zlib.b64` and `nw_continuous_v2_delta.json` files in this Draft PR are preliminary archival transport bundles retained for byte-level evidence; their test variant predates the repository-import-path correction. Do not select compressed artifacts over the two primary native Python files.

## Implemented

- **Continuous host process:** `serve` uses exclusive Windows `msvcrt.locking` / POSIX `flock` lease held **for the entire daemon lifetime**, preventing concurrent owners. A clean process crash releases the OS lock rather than requiring dangerous lock-file deletion.
- **Durable ledger:** append-only `events.jsonl`, SHA256-chain and sequence validation on replay, fsync before returning; torn/mutated ledger => typed fail-closed. Atomic `heartbeat.json`, with explicit `PAUSED_RESOURCE` when no verified Native NW adapter or model authorization is installed.
- **Review/progress core:** independent reviewer identity, SHA-pinned candidate and reviewer, no self-acceptance, immutable `noemaforge/tests/**` during canonical Native Night Watch self-heal, scope verification, B1–B4 stable gate IDs, immediate source/review replay detection. `checkpoint_interval=3` (3/6/9/etc) is **not** a global iteration limit. Simulated 66 useful rounds / 22 checkpoints without artificial stop.
- **Task-local stagnation:** default **2** consecutive no-progress PRODUCT attempts, matching the latest canonical [Night Watch development rules](https://github.com/Sinev-Maksim/NoemaForge/blob/night-watch/noemaforge/docs/night-watch/NIGHT_WATCH_DEVELOPMENT_RULES.md), section 3; control-plane recovery budget 4. Earlier conversation memory quoted 4 PRODUCT attempts from older self-heal v2.2. **These versions conflict.** Current canonical source wins pending explicit policy reconciliation; the owner-requested *three-round checkpoint* is separate from task-stagnation policy.
- **Financial boundary:** grant, reserve, settle APIs account for attempted calls, even if they fail. An unknown reserved call blocks another one across restart. No billing claims from success-only counters. **No provider execution is implemented**, and the CLI deliberately has no public model-dispatch or grant command.
- **Acceptance boundary:** no direct NF-native calls, no generated code tests on unattested Windows sandbox, no merge/release, and no fabricated acceptance from self-reported test booleans. Any review PASS remains `CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED` without trusted producer attestation.

## Offline validation (actually executed)

```text
PYTHON_BYTECODE_COMPILE=PASS
OFFLINE_UNIT_TESTS=PASS_26_OF_26
66_ROUND_PROGRESS_SIMULATION=PASS
THIRD_ROUND_CHECKPOINTS=22_OF_22_PASS
DUPLICATE_DAEMON_LOCK_NEGATIVE=PASS
REBOOT_LEDGER_REPLAY=PASS
CRASH_AFTER_RESERVATION_NO_RETRY=PASS
BUDGET_OVERSPEND_NEGATIVE=PASS
IMMUTABLE_TESTS_NEGATIVE=PASS
UNTRUSTED_TEST_ATTESTATION_CANNOT_GRANT_DONE=PASS
NATIVE_REPOSITORY_STYLE_TEST_DISCOVERY=PASS_26_OF_26
OFFLINE_CLI_REGISTER_VERIFY_HEARTBEAT_REOPEN=PASS
PROVIDER_CALLS_EXECUTED=0
RELEASE=BLOCKED
```

All validation above ran in an isolated Linux container on Python 3.13; **it is not Windows Task Scheduler/PowerShell 5.1 qualification**.

Run the exact checked-out tests from the project root without model calls:

```powershell
py -3 -B -m unittest discover -s noemaforge/tests -p test_nw_continuous_supervisor.py -v
```

For a **non-model test of heartbeat** in a throwaway diagnostic root:

```powershell
$store = Join-Path $env:LOCALAPPDATA 'NoemaForge\nw-continuous-dryrun'
py -3 -B noemaforge/tools/nw_continuous_supervisor.py serve --root $store --poll-seconds 2 --max-ticks 3
py -3 -B noemaforge/tools/nw_continuous_supervisor.py status --root $store
```

Expected `PAUSED_RESOURCE: NATIVE_RUNNER_ADAPTER_NOT_ATTESTED_AND_NO_NEW_PROVIDER_APPROVAL`, NOT active development. Do **not** install as an always-on Windows service yet, because this core does not dispatch an approved trusted round.

## Remaining work to meet owner's actual 24/7 goal

1. **Verify exact Native Night Watch Self-Heal v3.8.5** sealed installer / deployed `RUN_AGENT_SELF_HEAL.ps1` on the real host, current hashes, and actual one-round command protocol. The frozen installer lives outside Git repository history (see `night-watch` recovery docs). Do not assume a past manifest proves current installation.
2. Build an **attested Native NW adapter** on this durable supervisor; no arbitrary command execution or duplicate control plane. Typed import of current Windows AF_PIPE IPC work item, preserving 3×3 + failed Claude `TURN_LIMIT` ($2.1939292 CLI estimate) + original independent Codex FAIL (B1–B4). Do not reset previously used claims.
3. Prove trusted Native NW sandbox, immutable tests and exact-SHA independent review gates before any automated acceptance.
4. Qualify Windows Task Scheduler/Service lifecycle at boot, crash/reboot, duplicate process exclusion and fail-closed unknown provider calls. No auto-start registration or real Windows host execution occurred here.
5. Owner's **separate rolling-cost/provider authorization** is still missing. `24/7` is an operational target, not permission for unlimited model/cloud calls. The earlier special finite last-pair allowance was not changed or consumed by this implementation.

**Tracker:** [Issue #366](https://github.com/Sinev-Maksim/NoemaForge/issues/366).  
**Architecture contract:** [`NW_CONTINUOUS_DEVELOPMENT_CONTRACT_20261206.md`](NW_CONTINUOUS_DEVELOPMENT_CONTRACT_20261206.md).  
**PR:** Draft #365; no merge or release permitted.
