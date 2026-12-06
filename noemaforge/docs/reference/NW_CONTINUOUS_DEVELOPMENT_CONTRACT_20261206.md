# Night Watch — Continuous Development 24/7 contract (2026-12-06)

**Status: OWNER-DIRECTED GOAL / PROPOSED IMPLEMENTATION, NOT YET DEPLOYED.**
This is a binding target behavior for a future external-lab/Native NW integrated supervisor, NOT a new approval for cloud/model calls, Windows executable tests, NF-native privilege, commits, merge, or release. **Owner refinement (2026-12-06): run manually once per powered-on Windows session. No Task Scheduler, Windows service, boot/logon autostart, watchdog or separate heartbeat health-check. After reboot, owner restarts manually.**

## 1. Owner intent and correction

Owner's explicit requirement: **development runs continuously 24/7 until the work item achieves evidence-backed completion or a verified nonprogress/recursion condition**. Human interactions are reserved for final version acceptance and genuinely global decisions. A model-call count of 3, 5 or any other small number is **never by itself** a product-development completion/recursion condition.

The previous separate scripts (`NW-Autonomous-Repair.py`, `NW-Continue-Repair-v2.py`, `NW-Recover-TurnLimit-v2.py`, `NW-Resume-Salvage-From-Review.py`) are **finite externally authorized recovery tools**, not a 24/7 daemon. The most recent salvage script's explicit one-Claude/one-Codex cap is still in force for that specific authorization; do not loop it or clear claims.

We must reuse/extend the existing **Native Night Watch Self-Heal v3.8.5** orchestration, historical `RUN_AGENT_SELF_HEAL.ps1`, immutable regression, provider fallback, recovery and budget mechanisms rather than building a second conflicting control plane. Archive-manifest assertion of v3.8.5 is NOT proof that the live Windows installation has it; verify native filesystem and exact hashes before integration.

## 2. State machine

`CREATED → PREFLIGHT → RUNNING → (CANDIDATE_PATCH → CHECKS → INDEPENDENT_REVIEW) → PROGRESS_CHECK → RUNNING`.

A separate durable control plane must support:

| State | Meaning / legal next step |
|---|---|
| `RUNNING` | Continue next eligible work item/round. |
| `PROGRESS_EVIDENCED` | Independent, attested improvements; continue automatically, not owner approval. |
| `TECHNICAL_RECOVERY` | Bounded local evidence inspection, partial-patch salvage and provider fallback; resume without duplicating already paid calls. |
| `PAUSED_RESOURCE` | Explicit spend/provider authorization, quota, safe sandbox or other prerequisite missing. Preserve queue, ledger and heartbeat. May auto-recover if prerequisite actually resolves and still within authorization. Not `DONE` or `RECURSION`. |
| `BLOCKED_SCOPE_OR_GLOBAL_DECISION` | Scope, architecture, safety or budget decision needs owner; never silently expand approval. |
| `STOPPED_RECURSION` | Deterministic documented cycle/no-progress proof for same stable task. Stop that task and optionally continue independent authorized items. |
| `READY_FOR_FINAL_ACCEPTANCE` | All configured goal-specific acceptance gates passed and immutable evidence is sealed; request owner acceptance. Does NOT automatically merge/release. |
| `STOPPED_INTEGRITY` | Ledger/source SHA drift, out-of-scope write, unknown provider delivery, ambiguous process state, unsafe test environment: fail closed, preserve evidence. |

The supervisor remains alive/observable during `PAUSED_*` but **does not execute unauthorized model calls**. It must not report 24/7 *active development* when it is simply paused/idle.

## 3. Goal = explicit acceptance contract, not model PASS

Every `EvolutionWorkItem` must specify: unique work item ID; pinned repository/HEAD; exact allowlisted files; original failing gates and stable regression IDs; expected invariants; target behavior; negative tests; independent reviewer requirements; sandbox identity; spend authorization envelope; and an explicit `done_if` predicate.

For current Windows ToolProxy AF_PIPE IPC item, `done_if` requires:
1. B1: deterministic ownership/cancellation/cleanup fault-injection for Windows named-pipe handles and `stop()` correctness.
2. B2: bind validated request action/stream ID to encoded/forwarded request and typed-rejection validation, including mutation-race regressions.
3. B3: bounded preflight resource use, mutation/huge-int/authkey/deadline regressions.
4. B4: symmetric inbound/outbound JSON finite/depth/Unicode surrogate validation.
5. Static AST, change scope, baseline + new immutable regression evidence; Windows-native target-runtime acceptance **in a proven isolated environment**; independent reviewer PASS bound to the exact code SHA. NF-native acceptance (peer identity, DACL, ToolProxy capabilities, epoch/lease and E2E) remains **separate and BLOCKED** until demonstrated.
6. Owner final acceptance. Passing only Codex advisory review must yield `CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED`, NOT product completion.

## 4. Recursion/progress guard: checks every third round, not third-round stop

Historical NW Self-Heal v2.2 discussion recorded `stagnation_limit_per_task=4`, `traversal_depth_limit=0` and `global_iteration_limit=0` (0 means no global cap). A stable task is identified by the **failed gate + stable failing test/reviewer IDs**, not by mutable code SHA or prompt text. A cosmetic patch or new branch **does not reset** stagnation (`POST_FIX_SAME_TASK=true`). These historical settings are recovered from prior conversations, NOT verified from current live Native NW source.

Set:
- `progress_checkpoint_interval=3` **completed independent implementer/reviewer product rounds**: 3, 6, 9, 12, ... (also the current predecessor 3/3).
- `global_iteration_limit=0` **for progress**, not unlimited spending/calls.
- `stagnation_limit_per_stable_task=4` consecutive attested no-progress attempts.
- **Immediate anti-cycle** after each review: repeated candidate/composite source SHA, duplicate attested reviewer SHA, repeated same failed gate+blocker IDs despite candidate claims, or oscillation A→B→A => stop affected task before the next provider call.
- A checkpoint requires a persisted, monotonically ordered history of immutable candidate SHA, independent reviewer SHA and path:line findings, stable blocker IDs, tests/regression gate results and scope inventory. A numeric count alone (legacy 6→5→4) is *provisional*, never full acceptance proof.
- `PROGRESS_EVIDENCED` only with independent and reproducible evidence: a stable blocker truly resolved with no newly introduced blocker/regression, or previously failing deterministic gate becomes PASS, anchored to candidate SHA.
- Any newly failing required gate cancels claims of net progress until independently explained; a moving/fabricated task ID must not reset no-progress counters.
- If technical tools fail, classify separately as `TECHNICAL_RECOVERY` or `PAUSED_RESOURCE`. Infrastructure retries do not consume *product stagnation attempts* unless an actual candidate was materialized and independently evaluated, but infra recovery itself has finite backoff/circuit-breaker limits.

## 5. True 24/7 host and crash continuity

Use **one persistent authoritative state machine**, manually started by the owner at the beginning of each Windows session and kept running while the computer remains powered on. One foreground `serve` loop holds the exclusive host lease; its existing internal state/heartbeat writes are acceptable for crash consistency, but **do not create a separate health-check process, watcher, service or Task Scheduler task**. After a reboot, the owner manually starts `serve` again. On manual restart, recover from the last fully attested checkpoint and reconcile the existing reserved-call ledger, without resetting one-use claims. Two concurrent supervisors or `codex exec/resume` must still fail closed.

Records are append-only, SHA-chained where feasible: work item, attempt ID, provider role, prompt/input SHA, reserved-call ID, precise authorization ID, output SHA, estimated cost, outcome (including unknown), source before/after hashes, test/reviewer attestation, regression counter, task identity, checkpoint and stop/pause reason. No provider call may be submitted before its reservation is durably recorded. No retry on unknown outcome until reconciled; do not erase consumed claim/lease to force progress.

Automatic technical recovery actions permitted **within existing scope and authorization**:
- `error_max_turns` with changed allowed code → preserve partial patch → AST and scope checks → independent saved-code review without blindly re-calling implementer.
- Provider/CLI output formatting issue → reparse **saved exact output offline**; no fresh paid review.
- WMI/CIM hangs → read-only bounded liveness alternative; unknown state remains BLOCKED; never bypass active-task checks.
- Transient provider/network/rate limit → bounded exponential backoff and provider fallback only if explicitly authorized, exact call outcome known and no concurrent calls.
- Process/system restart → replay journal and reconcile reservations, not reset counters or one-time claims.

At every stop/pause/final readiness, produce a local `READY.signal.json`/status summary plus sealed private evidence bundle. Public GitHub artifacts may contain only sanitized facts, SHA and decisions, never raw credentials, chat logs or private paths. Notifications are optional; correctness must not depend on notification delivery.

## 6. Financial / permission boundaries are distinct from progress

**Critical separation:** Endless eligible product rounds **do not** imply endless paid provider requests. The existing very specific owner authorization of 2 additional Claude and 2 additional Codex calls, Claude estimated +$6 and unknown Codex dollar cost, is NOT expanded by this 24/7 goal statement. Based on current evidence, one continuation Claude (TURN_LIMIT, CLI-estimated $2.1939292) and one Codex salvage review have already been spent, leaving **at most the last one-Claude/one-Codex pair**, assuming exact existing claims remain valid. No new cloud/provider calls by this documentation change.

For permanent 24/7 operation, implement a separately owner-approved rolling spend/call entitlement and hard stop threshold; alert early before expiry. After exhaustion, `PAUSED_RESOURCE: AUTHORIZATION_REQUIRED` and preserve background supervisor/heartbeat, not `STOPPED_RECURSION`. The user may approve a future funding envelope/global policy once; its amount has **not** been provided and must not be inferred.

Likewise, no new file scope, provider model, cloud integration, native NF operations, generated code execution on an unproven host, PR merge or release without independent applicable authorization and gates.

## 7. Implementation architecture and migration

Reuse existing Native NW Self-Heal runner and shared persisted evidence where feasible. Introduce a single `NWContinuousSupervisor` controller with:
- `WorkItemStore` and `LeaseManager`, durable checkpoint/reservations (no parallel local owner).
- `ProviderAdapter` for implementer/reviewer; separate sessions/roles and independent exact-SHA review.
- `DeterministicGateAdapter` (AST, immutable regressions, negative control, sandbox), separate from LLM output.
- `ProgressEngine` (task identity, 3-round trend, immediate anti-cycle, four-attempt stagnation).
- `RecoveryEngine` that handles the exact observed TURN_LIMIT, wrong Markdown parser format and WMI/CIM timeout without spawning new ad hoc one-shot controllers.
- `ApprovalBudgetGate` independent from product progress, with cumulative calls/USD and unknown-cost handling.
- `AcceptanceGate`, `EvidenceSealer`, and `Status/Signal`.

**Migrate the existing Windows external lab as one work item:** import earlier 3×3 + 16-turn partial Claude + saved Codex FAIL (B1–B4, global NOT_REQUIRED) into the same append-only ledger **without modifying old evidence**, then execute only the existing authorized remaining pair. Do not wrap the single-use scripts in a forever loop or change their SHA pins to make them rerunnable.

## 8. Acceptance tests for the SUPERVISOR itself

The change is not complete until:
1. Offline simulation of **60+ independent rounds** with progress across checkpoints 3/6/9/... does **not** stop because of an iteration number.
2. No-progress four attempts on the same stable gate stops exactly that task; A→B→A source cycle and duplicated review SHA stop **immediately**; cosmetic edits do not reset stagnation; new unrelated task can proceed under separate proof.
3. Forced process crash before/after reservation, partial output write, provider timeout, OS restart and duplicate process startup **never replay an ambiguous billable call**.
4. An error_max_turns partial patch is preserved and independently reviewed first; existing Markdown bold B1–B4 review reparsed from exact saved SHA without calling Codex again.
5. WMI/CIM hanging and inaccessible Codex process return typed bounded UNKNOWN/BLOCKED, never false CLEAR.
6. Missing auth/budget/quota pauses with live heartbeat and unchanged ledger; progress checkpoint never grants model budget. A resumption after *new, specific* approved authorization continues from the exact previous SHA/state.
7. Generated tests only run in a separately attested sandbox with immutable regression gate and negative control; code review alone does not set DONE.
8. No out-of-scope mutation, native NF calls, merge or release in the external lab; release remains BLOCKED until all acceptance evidence and explicit owner GO.
9. Real Windows **manual foreground start** of `serve` and sustained execution across a representative owner-observed interval, followed by a manually initiated restart that verifies journal continuity and exclusive lease. **No automatic boot/reboot restart, Task Scheduler/service qualification or separate heartbeat monitoring is required.** Pure Python unit tests, GitHub source presence or one `tick` do **not** establish continuous execution.

## 9. Current truth / pending

This contract is persisted for review, **not an implementation of a working 24/7 supervisor**. The previously prepared final-pair salvage controller is a valid bounded recovery but cannot satisfy this broader goal alone. Development of the trusted IPC provider adapter and actual Windows runtime tests remains **PENDING**. Windows service, Task Scheduler, boot autostart and independent heartbeat health-check are explicitly **OUT OF SCOPE** by owner direction; retain the existing internal journal and `serve` loop. NF-native production/release `BLOCKED`.
