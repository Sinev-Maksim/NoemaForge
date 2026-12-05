# Night Watch progress checkpoint — three-round anti-loop gate (2026-12-05)

> **Status:** proposed/adapted external-lab controller contract. Does **not** authorize additional provider calls, remove security gates, merge, or release.

## Original protocol located in historical discussion

Prior Night Watch self-heal v2.2 discussion on **2026-08-14** distinguished **stagnation per stable task** from total traversal and iteration counts. Recorded settings: `stagnation_limit_per_task=4`, `traversal_depth_limit=0` (unlimited), `global_iteration_limit=0` (unlimited). A stable task was identified by a failed gate together with stable failing test/review IDs; a progress fingerprint (candidate/patch SHA and review/test outcome) distinguished real repair from repetitious retry. `POST_FIX_SAME_TASK=true` kept the stagnation counter instead of resetting it after cosmetic code changes. Terminal signal included `TASK_STAGNATION_LIMIT_REACHED`. **Provenance:** recovered earlier owner/assistant conversation summaries; this exact historic canonical source file was not reopened in the current repository, so avoid asserting that a live runtime still implements these defaults unchanged.

The new **three-round checkpoint interval** is the owner's 2026-12-05 requirement, not a claim that the 2026-08-14 default was three. The two rules serve different purposes:
- **Every three completed independent implementation+review rounds (3, 6, 9, ...):** verify measurable, non-cyclic development evidence before initiating the next batch.
- **Four consecutive no-progress attempts on the same stable failing task:** stop `TASK_STAGNATION_LIMIT_REACHED` even if code bytes or model responses changed. Transport/auth/control-plane failures do not count as successful product tasks and must remain a separately bounded control loop.

## Checkpoint contract

Inputs must be read from SHA-attested, immutable external-lab evidence, never model narration alone:
1. Sequence of round IDs and candidate file SHA256 (both allowlisted files, full-worktree inventory, exact base/source pin).
2. Independent reviewer raw `verdict.md` SHA256 + actual PASS/FAIL, stable failing IDs or a trusted legacy numeric summary, deterministic test/gate evidence when available.
3. Task identity `failed gate + stable failing IDs`, prior epoch/lease/sandbox status and a complete attempt ledger. Never reset a stagnant task merely because a new branch, prompt, or source SHA exists.
4. Approval ledger and *separate* model-call/time/cost authorization; checkpoint positivity cannot create model credits.

The checkpoint returns one of:
- `PROGRESS_EVIDENCED_NOT_ACCEPTED`: unique candidate and review hashes; for structured B1–B4 identifiers, independent outstanding blocker IDs strictly shrink with no reopening/new IDs; for the legacy 3-round set with no stable IDs, reviewer blocker counts decrease overall without intermediary regression. **Legacy numeric count is provisional evidence only**, not security proof.
- `BLOCKED_PROGRESS`: source hash cycle, reviewer replay, unchanged stable task over the 4-attempt stagnation bound, no verified decrease, churn/newly introduced failures replacing closed ones, mixed or absent stable IDs, invalid/unknown evidence or inconsistent chronology. Stop BEFORE any next model call.
- `CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED`: handled separately by the independent reviewer; not a native Windows test or release PASS.
- `BLOCKED_GLOBAL_DECISION`: any architectural/scope/permissions/cost boundary requires an owner decision, irrespective of progress.

**Immediate anti-loop checks:** After every independently attested failure, reject a previously seen two-file source fingerprint or identical reviewer SHA, even if the next triple boundary is not yet due. Separately apply the four-consecutive-stagnant-attempt limit immediately rather than waiting until the next third-round checkpoint. These checks do not automatically retry, reset a task identity, or authorize model calls.

At 3, 6, 9, ... the decision is saved as an immutable checkpoint with round count, reviewer and file fingerprints, reason, stagnant stable-task count, and `authorizes_additional_provider_calls=false`. A successful checkpoint is necessary but **not sufficient** to execute the next round. No unlimited recursion; the outer operator-approved provider-call cap remains enforced independently.

## Application to existing Windows AF_PIPE external run

- Original run `20261204T183722`; preserved SHA `899b5dfc55f1911aa4a8094db9cff6f5e60fce54`.
- First 3 independent fail reviews: blockers **6 → 5 → 4**, with verified digests `50f8b5d2...`, `56e0de34...`, `79652cbe...`; two allowed Python source/test paths changed per round and owner triage reported `FINAL_REVIEW_CHAIN=VERIFIED_3_OF_3`. This yields only **provisional progress**, not advisory PASS or verified native tests.
- The owner separately authorized at most **2 additional Claude+Codex rounds**, Claude CLI estimated **$3 per round / $6 new cap** (Codex dollar cost unknown). This approval **has not been expanded by the new checkpoint policy**; a sixth call or further triplet requires a new scoped authorization.
- New standalone continuation controller variant `NW-Continue-Repair-v2.py`, SHA256 `8bf5072b52e921874bf24ffc0417a2aee59c56b1965b887bf8362d250029af3d`, contains an integrated fail-closed read-only 3-round gate before the fourth call and reusable 6/9/etc validator. Its simulated-provider test artifact SHA256 `1b5caabe4882f4524ce97639fc962ba28b03d2afdd8806105cb784c14b6c7f62`. **39/39 local offline tests PASS**, `py_compile` and internal `--selftest` PASS. **No Windows live execution; no new model call from this preparation.** These two large files are delivered as conversation artifacts and are **NOT_PERSISTED as source code in the repository** at the time this note is written; do not claim a GitHub code change from this documentation-only commit.

## Safety and non-goals

This is external lab continuation only. It never certifies Win32 AF_PIPE DACL/peer identity, cancellation/handle ownership, native sandbox, ToolProxy capabilities, epoch/lease, CodeRabbit native review or successful runtime tests. Agent-written code and tests remain unexecuted on untrusted host; Code changes are checked against the allowlist **after** the provider call, not confined by a proven operating-system sandbox. All NF-native `model_calls_authorized=0` and `release=BLOCKED` gates remain unchanged.

