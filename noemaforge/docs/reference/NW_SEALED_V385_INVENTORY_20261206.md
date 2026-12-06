# Night Watch v3.8.5 frozen release: direct byte-level inspection (2026-12-06)

**Status:** `EXACT_ARCHIVE_VERIFIED` / `NATIVE_RUNNER_SOURCE_INSPECTED` / `READ_ONLY` / `NOT_WINDOWS_HOST_ATTESTED` / `NOT_NW_IPC_RUNNER`. This is evidence for P0 [Issue #366](https://github.com/Sinev-Maksim/NoemaForge/issues/366), not authorization for paid calls or release.

## Primary provenance

Recovered the actual 183,265-byte frozen package from the authorized personal Library folder `/NightWatch-Recovered/NightWatch-Agent-Self-Heal.zip`, not an inferred archive from Markdown. The bytes were inspected **without extracting code for execution, invoking the packaged PowerShell, running packaged product tests, or calling any model/provider**.

| Exact artifact | SHA256 |
| --- | --- |
| Outer `NightWatch-Agent-Self-Heal.zip` | `6adbcabac444c393cb40b7f4cb495b6a78d410c2adefe2ce81cbd74aad3dbd5d` |
| Inner `NightWatch-Sealed-Release-v3.8.5.zip` | `16e11736e5241e310b56f84acdd3a71e1d95b9a27f3a29d9ee26f221b45e371c` |
| `RUN_AGENT_SELF_HEAL.ps1`, inner entry | `ace3e37728bed0cb0ec78782e1c6cd92fac02fcc4f4c507960107ea3f96cb93a` |
| `SELF_HEAL_POLICY.json`, inner entry | `0a168b1f4bcc5747ed6f50638c8fe8ef8b3201b172cdfbac9d0dd6b237b98d1d` |

The exact nested package contains 35 members, including `RUN_AGENT_SELF_HEAL.ps1`, `SELF_HEAL_POLICY.json`, `ENGINEERING_GUARDRAILS.json`, `AGENT_PROTOCOL.json`, `RUN_LOCAL_ROUTING_CONTRACT_INNER.ps1`, Codex/Claude role helpers, and `SHA256SUMS.json`. Direct ZIP traversal and full closure check validated **34/34 manifest entries**, each SHA256 and size, with `SHA256SUMS.json` excluded from its own closure. This is stronger than comparing only the outer ZIP hash.

## Actual runner interface and scope

The exact PowerShell script header is:

```powershell
param(
    [int]$StagnationLimitPerTask = -1,
    [int]$TraversalDepthLimit = -1,
    [string]$TranscriptPath = ""
)
```

The runner itself pins `$ExpectedBase = "a3c172f5d60113876f0c103010de411fc30b8c38"` and invokes its frozen `RUN_LOCAL_ROUTING_CONTRACT_INNER.ps1`/provider helpers. It outputs `TERMINAL_REASON`, `PRODUCT_REPAIR_ATTEMPTS_CHARGED`, `INFRASTRUCTURE_RECOVERY_ATTEMPTS`, `ACCEPTANCE=PENDING` and typed Next gates into its own report, **not an independent NF acceptance**. It hard-blocks remote GitHub/GCP writes and does not issue release authority.

The **exact sealed** `SELF_HEAL_POLICY.json` confirms `stagnation_limit_per_task=2` and `traversal_depth_limit=0`; canonical development rules section 3 also gives **control-plane retry limit 4**. This supersedes historical v2.2 chat guidance of 4 *PRODUCT* attempts for this release. The product-level stagnation value **2** does not change the owner's separate three-round progress checkpoint interval for NW evolution.

**WARNING — identity/scope mismatch:** current external Windows AF_PIPE IPC work item pins source HEAD `899b5dfc55f1911aa4a8094db9cff6f5e60fce54` and two allowlisted Python files (`windows_toolproxy_ipc.py` and `test_windows_native_toolproxy_ipc.py`). The sealed Native NW v3.8.5 runner pins `a3c172f5...` and is a **routing-runtime self-heal harness**. Running it automatically for the Windows IPC work item would be an unauthorized exact-base/scope substitution. It is not a drop-in implementer adapter for the current task. A separate exact-base and capability binding must be designed and attested before any model calls.

## Read-only verifier source and tests

New stage-2 local artifacts (created, byte-compiled and executed in offline Linux fixture):
- `nw_sealed_runner_inventory.py` SHA256 `d9a7aa3365c69a95c43ae2c92244b5539a1c865b813604e8b2c562e6ebeae4f0`: verifies pinned outer/inner ZIP SHA256, 34/34 exact closure hashes/sizes, strict ZIP member path/size/dup rules, canonical policy and pinned PS runner params; returns `safe_to_dispatch_on_windows_ipc_work_item=false`, `model_calls_executed=0`, `release=BLOCKED`.
- `test_nw_sealed_runner_inventory.py` SHA256 `4eb192e9b84fcce5a79f8a4c58704a849237f39b7ed234a3c9cbeb6ef7702027`: **12/12 OFFLINE** positive/negative checks PASS, including package corruption, unsafe ZIP members, duplicate name, closure mutation and missing/symlink file.
- A download-only stage-2 ZIP includes these scripts plus the already GitHub-persisted 26-test continuous supervisor code: `NW-Continuous-Supervisor-stage2.zip`, SHA256 `f1ad22f6fb493a6e955ddd1696e6e1e92ae80454c3bcd234f9dc0ba8af8cc292`. This user-deliverable ZIP **does not contain** the private sealed Native NW installer bytes.
- New standalone archive-verifier and tests are **NOT_PERSISTED as GitHub code** in this documentation-only step; available as conversation artifacts. The primary continuous-supervisor source/tests remain **PERSISTED as native readable Python** under Draft PR #365, verified.
- Combined distinct suite: **26 existing supervisor + 12 sealed-archive verifier = 38/38 OFFLINE PASS**. Does not constitute Windows-host CI or 24/7 development.

## Remaining P0 blockers

The host's **currently installed** runner and permissions have not been checked (historical frozen ZIP identity alone is not live install evidence). The sealed legacy runner covers a different task/base. A trusted Native NW adapter for current Windows ToolProxy AF_PIPE IPC, target-host test sandbox, exact-SHA independent review binding, Windows scheduled auto-restart and a separate authorized rolling provider budget remain pending. Current supervisor legitimately reports `PAUSED_RESOURCE`; **it is not actively developing 24/7**.

No calls to Claude/Codex or NF-native runtime in this step. No test binaries from the frozen package executed. No merging, pushing to production, release, or broadening of the original two-file lab allowlist. `release=BLOCKED`.
