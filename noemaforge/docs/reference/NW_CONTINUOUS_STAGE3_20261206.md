# Night Watch Continuous Supervisor — Stage 3 (2026-12-06)

**Provider dispatch remains DISABLED. No real 24/7 coding loop has been enabled.**

Contains the Stage 2 durable core plus a read-only, strict-binding Native Night Watch v3.8.5 bridge. It does NOT contain the private frozen Native Night Watch installer ZIP. The frozen ZIP was verified against its exact 2026-09-21 SHA256; Stage 3 never unpacks/executes code from it.

## What was implemented

- `nw_native_v385_bridge.py` checks the *entire* frozen v3.8.5 outer/inner ZIP integrity and all 34 sealed closure members, with optional byte-exact installed-directory verification. It requires the canonical immutable `noemaforge/tests/**` self-heal boundary.
- It binds a work item to an **actual 40-digit Git base SHA1** distinct from the 64-digit candidate SHA256 in supervisor state.
- Current Windows AF_PIPE IPC work item has Git base `899b5dfc55f1911aa4a8094db9cff6f5e60fce54`, incompatible with frozen native runner base `a3c172f5d60113876f0c103010de411fc30b8c38`. It returns `NATIVE_EXACT_BASE_MISMATCH_BLOCKED`. An exact-base match **still does not grant model calls or native acceptance**.
- Supervisor `native-bind` records the SHA-pinned read-only eligibility finding in its append-only ledger (`NATIVE_BIND`) without invoking the runner or changing task status.
- The report parser treats Native v3.8.5 local PASS **only as an observation**, never an independent reviewer/NF-native acceptance. Rejects policy drift and forged merge/acceptance flags.
- Corrected the Stage 2 frozen-archive test's incorrect `tools/` import. For the private frozen ZIP fixture set `NW_FROZEN_ARCHIVE` in a local test-only environment; do **not** commit it to GitHub or include in a distributed package.
- Existing provider adapter stays intentionally unimplemented; service install/boot/reboot and Windows target-host runtime tests remain **PENDING**.

## Read-only command example

From the ZIP directory containing `noemaforge/`:

```powershell
$root = Join-Path $env:LOCALAPPDATA 'NoemaForge\nw-continuous-stage3'
py -3 -B noemaforge/tools/nw_continuous_supervisor.py init --root $root --task-file examples/windows_ipc_supervisor_task.json
py -3 -B noemaforge/tools/nw_continuous_supervisor.py native-bind --root $root --task-file examples/windows_ipc_native_binding.json --archive 'C:\path\to\NightWatch-Agent-Self-Heal.zip'
py -3 -B noemaforge/tools/nw_continuous_supervisor.py verify --root $root
py -3 -B noemaforge/tools/nw_continuous_supervisor.py serve --root $root --poll-seconds 30 --max-ticks 2
```

The `init` and `native-bind` operations modify **only** the explicitly chosen supervisor ledger root, never source, provider history or permission claims. The `serve` command updates a heartbeat and remains in `PAUSED_RESOURCE`. Do NOT run the frozen native runner against the IPC task or reset previously consumed claims.

This is not a request to execute any model, cloud call, generated tests on an unattested Windows sandbox, merge, or release.

## Tests

```powershell
$env:NW_FROZEN_ARCHIVE = 'C:\path\to\NightWatch-Agent-Self-Heal.zip'
py -3 -B -m unittest discover -s noemaforge/tests -p 'test_nw*.py' -v
```

The frozen ZIP is not distributed. Tests that require it skip unless `NW_FROZEN_ARCHIVE` points to the exact trusted frozen copy; all non-ZIP tests still run. Local offline result with exact frozen source: **65 tests PASS**, 0 skipped. The archive alone does not prove a running Windows installation or a 24/7 coding capability.

## Authority and next P0 gate

Native Self-Heal v3.8.5 policy sets stable PRODUCT task stagnation to **2**, control-plane retries to **4**, global iteration count unlimited, and self-heal test tree immutable. Historical 4-attempt defaults must not override this rule without a separate owner policy change. Checkpoint every 3 rounds is a supervisor trend check; it is not permission for new provider calls.

Next implementation: verified adapter for the **new** IPC Git base and immutable-test separation, bounded caller-authorized provider delivery/reconciliation, Windows service identity/boot smoke test, target-host sandbox evidence, and rolling spend policy approved separately. Until then, `PROVIDER_DISPATCH=DISABLED`, NF-native model calls=0 and `release=BLOCKED`.
