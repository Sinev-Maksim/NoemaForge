# Night Watch — salvage Codex review format gate (2026-12-06)

> Status: VERIFIED_OPERATOR_OUTPUT (outer Windows process) + SOURCE_INSPECTED (controller) + OFFLINE_TESTED (read-only diagnostics), **NOT** accepted advisory review. Draft PR only. No new provider calls or release operations.

## Actual Windows operator output

The user's Windows `NW-Recover-TurnLimit-v2.py` run reported:
- `PROCESS_CHECK=CLEAR_NO_EXEC_RESUME`;
- `PREDECESSOR=3_OF_3; CLAUDE_TURN_LIMIT_ATTESTED=16_TURNS`, original CLI-estimated partial Claude cost `$2.1939292`;
- two prior allowed Python files preserved; previous 3x3 lineage verified;
- `STATUS=SALVAGE_CODEX_RESERVED → CODEX_REVIEW_RESERVED → CODEX_REVIEW_RUNNING → CODEX_EXITED → BLOCKED_SALVAGE`;
- `FAIL_CLOSED=REVIEW_MISSING_DISPOSITION_B1`;
- private evidence session `turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35` under the original `20261204T183722` run.

## Source-inspected failure boundary

The exact pinned controller `NW-Recover-TurnLimit-v2.py` (SHA256 `5ecd7454b85fe195cc6db9fe3115469433be2672e8af0c8a76065301a4573262`) calls `mod.verify_continuation_verdict()` only **after** confirming:
- Codex subprocess completed `rc=0`, was not timed out;
- `round-04-review-partial/verdict.md` exists and is not a symlink;
- Codex log within size policy;
- current full worktree inventory and two-file source hashes unchanged during read-only review.

`NW-Continue-Repair-v2.py` (SHA256 `8bf5072b52e921874bf24ffc0417a2aee59c56b1965b887bf8362d250029af3d`) requires each review line `^\s*(?:[-*]\s*)?B[1-4]\s*:`, plus exact `GLOBAL_DECISION` line and other structural checks. `REVIEW_MISSING_DISPOSITION_B1` proves **only** that the report did not match the first mandatory pattern, not that B1 is fixed or absent in all semantic forms. The exact local verdict **has not been inspected in the assistant environment**.

The code reserved and spent **one new Codex reviewer call** inside the owner-approved 2 Claude+2 Codex continuation authorization; the prior first Claude attempt exited with `TURN_LIMIT` and changed both files. **Remaining allowance (not a new grant): at most 1 Claude and 1 Codex**, only after the saved review and scope evidence support continuation. Codex dollar charges unknown; Claude new cumulative estimated cap remains $6 with $2.1939292 already reported. No new Claude was run during this salvage.

## Safe next action

A new **read-only, no-model-call diagnostic** `NW-Inspect-Salvage-Review.py` (downloadable ChatGPT artifact SHA256 `aaefa7fe208efff5a3bf21f2cd05b430c2ff9c5eb4fadf5a1695a2fae7ccaf4a`) inspects the exact preserved session, terminal state, raw review SHA256, existing review first line, `GLOBAL_DECISION`, B1–B4 strict/Markdown-alternative line placement, and expected unchanged two-file source hashes. Optional `--excerpts` prints only capped/redacted text, never raw provider logs, credentials or command lines. Python `py_compile` and internal `--selftest` PASS; **8/8 simulated offline tests PASS**. Host Windows execution of this diagnostic is **not yet verified**; source/test code exists only in the conversation, **NOT_PERSISTED as GitHub source**.

After inspection:
1. If all four dispositions and global decision are present in an unambiguous alternative Markdown format, propose a strict **offline parser fix** that retains identical security semantics, validates the unchanged original review SHA and uses the existing Codex evidence. Do not silently downgrade FAIL to PASS, omit B1, or infer unverified checks were completed.
2. If any disposition is missing or contradictory, remain `BLOCKED_SALVAGE`; present the specific missing evidence/global decision to owner before any additional provider action.
3. No repeat of old `--run`, no deletion of `nw-turn-limit-salvage-20261205-single-use` claim, no restart that silently doubles reviewer spend, no execution of generated tests, no merge/release, and no NF-native calls.

`release=BLOCKED`, NF-native `model_calls_authorized=0`.
