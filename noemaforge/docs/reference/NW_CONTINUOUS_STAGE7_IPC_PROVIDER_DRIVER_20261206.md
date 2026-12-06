# Night Watch Stage 7 — IPC provider round driver (2026-12-06)

**Status: CODE IMPLEMENTED AND OFFLINE MOCK-TESTED; REAL MODEL DISPATCH DISABLED.** This is an implementation milestone in P0 #366, **not** a Windows sandbox acceptance report, provider authorization, independent review PASS, merge or release. The owner starts a foreground `serve` process manually and restarts it manually after reboot. No service, scheduled task, watchdog or external heartbeat checker.

## What is new

`noemaforge/tools/nw_ipc_provider_driver.py` implements the **real execution code path** for one implementer → separate reviewer cycle, beyond the previous read-only `IPC_HANDOFF`:

1. Take the supervisor's exclusive OS-held lease and verify the existing durable `IPC_BIND` and `IPC_HANDOFF` history. Refuse terminal tasks and unresolved previous provider attempts.
2. Require **both** independent gates: compiled supervisor policy `provider_execution_enabled` and `trusted_native_adapter_attested` must be true **and** an injected trusted `permits.check` implementation must independently attest sandbox and owner spending authority for both provider roles. **Production policy stays false, no trusted permit service exists yet.** The default `DenyByDefaultPermits` blocks all real calls. Synthetic approvals exist **only in unit-test fixtures**.
3. Confirm pinned source/tests (first round) or previous candidate lineage (later rounds); exact Git HEAD/status; SHA256 inventory of all non-`.git` workspace files, including ignored files. Allow only an update to `noemaforge/src/windows_toolproxy_ipc.py`. The previously changed `noemaforge/tests/test_windows_native_toolproxy_ipc.py` is **immutable for all new rounds**.
4. Fsync append-only `RESERVE` **before** invoking the implementer. After response, verify whole workspace SHA, test immutability, AST and git status/HEAD. An unknown/failed/over-budget provider response remains `UNKNOWN_RESERVED`, not auto-replayed or billed $0.
5. Independently reserve and invoke Codex reviewer only after implementer settlement and reattestation. Check no worktree writes and parse explicit `Verdict`, four `B1`–`B4` dispositions, and one `GLOBAL_DECISION`; missing/contradictory claims stay blocked.
6. Append `SETTLE` and `ROUND` into the existing SHA-linked ledger, calculate progress/stagnation/checkpoint at rounds 3/6/9/etc. Even a reviewer `PASS` is advisory; no native Windows tests were run, and release remains BLOCKED.

`nw_continuous_supervisor.py` now has an **internal-only** `trusted_round_hook` into its manually launched foreground `serve`, keeping the exclusive lease held for the whole session. No CLI option can provide/import this hook; the normal `serve` is unchanged and **still only prints `PAUSED_RESOURCE`**. The hook cannot be used unless compiled policy and independent host-approval change.

`PinnedSubprocessBackend` includes the eventual no-shell CLI process transport with binary SHA256 pins, fresh output file and timeout. It intentionally cannot classify authentic provider usage or charge: it returns **unknown monetary cost**, and the driver blocks rather than pretending Codex is free. It is not a Windows OS sandbox or permission service. A guest disk/resource cap and independent usage classifier are required **before** production transport can run safely. Its output SHA alone cannot authenticate a reviewer.

## Actual validations

- `python -m py_compile`: PASS on new driver, supervisor and tests.
- `NW_FROZEN_ARCHIVE=<private frozen ZIP> NW_IPC_SAVED_ARCHIVE=<private saved review ZIP> python -m unittest discover -s noemaforge/tests -p 'test_nw_*.py'`: **129/129 tests PASS**, 0 skip on Linux/offline (not actual Windows host).
- 16 new tests in `test_nw_ipc_provider_driver.py` [count depends on exact set]: local `FakeBackend` actually edits a tiny throwaway repository and returns four structured reviewer dispositions. Verified 3 successive rounds, round-3 checkpoint, implementation/review roles, real fsync ledger reservations, rejected missing cost, changed immutable tests, rogue file, changed Git status, reviewer mutation, repeated call IDs, wrong review B1 and forbidden default policy. All mocks are temporary local files, **no cloud/model calls**, no user host files or generated-product tests executed.
- Exact private reference ZIPs are **offline fixture inputs only**, not inside GitHub or distributable package: frozen Native Night Watch v3.8.5 SHA256 `6adbcabac444c393cb40b7f4cb495b6a78d410c2adefe2ce81cbd74aad3dbd5d`; saved prior IPC Codex FAIL SHA256 `2a57f7d1de4f2daea06b7d0bc91f8c9e2e5e14dcde18947b3f6e7823cf5e22cb`.

## Unresolved, never downgrade

**BLOCKED**: Windows Sandbox/AppContainer or equivalent real OS isolation and fault-injection negative control; local owner-signed rolling spend permission; trusted provider CLI binary/model config and independently parsed billed/estimated costs; exact reviewer provenance; current-base Native NW adapter; native Windows deterministic test execution in attested sandbox; robust process tree cleanup and live output quota; external security/release acceptance.

The existing previous 2+2 owner approval has one Claude and one Codex already consumed; at most one final Claude and Codex call remain **under the old separate recovery controller**, **not imported as new authorization into Stage 7**. No model/cloud/NF-native calls, no generated product tests, no Git push/merge/release in these tests. `PROVIDER_DISPATCH=DISABLED`, `release=BLOCKED`.

**Next acceptance gate:** qualify an actual owner Windows isolated guest and owner spend envelope, bind their attestations to exact adapter SHA and a sandbox-owned checkout; only then expose a single manually launched `serve` that can use the trusted hook. No Task Scheduler, service or watchdog.
