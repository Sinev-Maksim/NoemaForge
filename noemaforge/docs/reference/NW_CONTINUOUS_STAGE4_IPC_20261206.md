# Night Watch Continuous Supervisor — Stage 4 (2026-12-06)

**External IPC binding is READ-ONLY, NO DISPATCH.** This package does not call Claude/Codex or execute generated code/tests. It does not activate Native Night Watch, install Windows services, or grant release privileges. It *extends* the Stage 3 supervisor and Native v3.8.5 bridge, without changing frozen release bytes.

## Current supported work item

- External Windows IPC repair source: `noemaforge/src/windows_toolproxy_ipc.py` SHA256 `a326f28f...833ead7a`.
- External lab-authored regression source: `noemaforge/tests/test_windows_native_toolproxy_ipc.py` SHA256 `5d1eafe4...ef7dfa3`.
- Source **IPC worktree** Git HEAD expected: `899b5dfc55f1911aa4a8094db9cff6f5e60fce54`.
- External **controller repository** Git HEAD `8331186ec118b44503cee1d030efb288e920cf44` belongs to a different checkout and is not the IPC worktree HEAD. Neither Git SHA-1 is a candidate file SHA256.
- Saved salvage Codex review ZIP: `turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip`, as provided by owner, contains `FAIL` on B1–B4, `GLOBAL_DECISION: NOT_REQUIRED` and full 2,376-path historical inventory.
- Frozen Native v3.8.5 exact Git base `a3c172f5d60113876f0c103010de411fc30b8c38` does not match the newer IPC task and **MUST NOT** be used to execute that task.

## Work item separation

Frozen Native NW self-heal is a different lane: `noemaforge/tests/**` is **immutable** in that lane, and its canonical stagnation PRODUCT limit is **2**. The earlier external IPC development session allowed the specific two-file scope including one test file, but that is **not** a capability transfer into Native NW. In Stage 4, those two paths are observed read-only. The supervisor's own task scope remains source-only, with `immutable_tests=true` for any future Native integration.

## Exact read-only Windows probe

From the extracted Stage 4 package, substitute only the paths below. These commands do **not** invoke models, run tests, modify Git, use cloud resources or consume provider call approval:

```powershell
$workspace = 'C:\path\to\existing\verified\ipc\worktree'
$evidence = Join-Path $HOME 'Downloads\turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35.zip'
py -3 -B noemaforge/tools/nw_ipc_execution_bridge.py --workspace $workspace --evidence-zip $evidence
```

The probe verifies:

1. Exact worktree root and pinned Git HEAD. No index mutation.
2. Git porcelain -z status contains only the historical two files; no renames, staged changes or unexpected paths.
3. SHA256 bytes and non-symlink identity of both files.
4. SHA256 of the historical state, Codex log, inventory and review ZIP members, including structured FAIL B1–B4.
5. **Full worktree inventory (2,376 entries)**, including ignored and untracked paths, matches the original saved snapshot. Any extra/missing/changed entry blocks.

A successful `IPC_EXTERNAL_LAB_EVIDENCE_ATTESTED_NO_DISPATCH` is a historical provenance certificate, **not an implementation PASS**. If the owner has run another round since the saved ZIP, old pins will no longer match: stop and gather new read-only evidence; do not loosen these constants.

## Optional durable binding in supervisor (writes only to chosen supervisor ledger root)

```powershell
$state = Join-Path $env:LOCALAPPDATA 'NoemaForge\nw-continuous-stage4'
py -3 -B noemaforge/tools/nw_continuous_supervisor.py init --root $state --task-file examples/windows_ipc_supervisor_task.json
py -3 -B noemaforge/tools/nw_continuous_supervisor.py ipc-bind --root $state --task-id nw-ipc-afpipe --workspace $workspace --evidence-zip $evidence
py -3 -B noemaforge/tools/nw_continuous_supervisor.py verify --root $state
```

`ipc-bind` records a single SHA-validated `IPC_BIND` event, preserving history on process restart; never rewrites older Claude/Codex session files, claim or budget. Do not `init` an already registered task again. `tick/serve` still only produce heartbeat in `PAUSED_RESOURCE`: they do not enable a provider.

## Limits and next step

- **No Windows host execution was performed by this ChatGPT artifact build.** Verify `git` and `py -3` availability and test the read-only probe on the actual owner host.
- The snapshot comparison is an integrity *observation*, not OS confinement or future-mutation protection.
- An executable **new-base Native NW adapter** requires separate source work, sandbox qualification, independent-review and test/release evidence; sealed v3.8.5 cannot be edited in place.
- A rolling, bounded monthly/daily model authorization with explicit provider limits has not been given. The old one-Claude+one-Codex pair is a different, finite existing authorization. No additional model calls have been performed and `PROVIDER_DISPATCH=DISABLED` remains.
- Do not execute generated tests on an unattested Windows sandbox, merge, or release.

## Offline tests

`NW_FROZEN_ARCHIVE=/path/to/private/NightWatch-Agent-Self-Heal.zip python -B -m unittest discover -s noemaforge/tests -p 'test_nw*.py' -v`

The private frozen archive and owner evidence ZIP are **not** included in this stage package. Tests mock or use fake provider/command responses; the frozen package tests only run if supplied separately under `NW_FROZEN_ARCHIVE`.
