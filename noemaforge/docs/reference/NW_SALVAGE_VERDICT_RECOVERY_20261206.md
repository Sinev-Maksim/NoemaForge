# 2026-12-06 Windows ToolProxy AF_PIPE: saved salvage Codex FAIL review recovered

> **Status:** exact private artifact SHA attested from user-uploaded zip and independently parsed; **no additional provider calls** during this analysis. The saved verdict is **FAIL with all four blockers** and cannot be promoted to PASS. Native Windows tests, DACL/identity and sandbox remain unverified. NF-native calls 0; release BLOCKED.

## Evidence provenance, no private paths

Owner supplied a ZIP copy of the exact previously blocked salvage session `turn-limit-salvage-d82b4ca6c042450fbb3539aeb4108a35`. The archive contains 6 entries including `state.json`, `start-from-partial-turn-limit-inventory.json`, `round-04-review-partial/verdict.md` and `codex.log`. They were **read as data only**, not executed.

| Archived entry | Raw bytes | SHA256 |
| --- | ---: | --- |
| `state.json` | 1,564 | `e552f648ca7ce572975ca75fb2eaef2dc41e26872d065c58df6b867bd8235bb4` |
| `start-from-partial-turn-limit-inventory.json` | 296,852 | `44de32a15ce6dd9635148ac295b3231f7f2b88c7d02ceca6311bfb42ecfde58d` |
| `round-04-review-partial/verdict.md` | 9,796 | `da77c989f4fef5c1a457c664f1a4c7758293b01e96f277488fb812d303f42924` |
| `round-04-review-partial/codex.log` | 259,668 | `6f3c6609bf9778127c3e0c4866d3b34c024c6460d7fd8c0588f13e5ba9419be8` |

`state.json` confirms `BLOCKED_SALVAGE` / `REVIEW_MISSING_DISPOSITION_B1`, one Codex attempt with exit 0 and no timeout, no new Claude attempts in salvage. The raw saved reviewer begins `Verdict: FAIL`; it provides explicit `- **B1: blocking.**`, `- **B2: blocking.**`, `- **B3: blocking.**`, `- **B4: blocking.**` and ends `GLOBAL_DECISION: NOT_REQUIRED`. Strict parser in `NW-Continue-Repair-v2.py` expected each at start of line `B1:` or optional `- B1:` and therefore failed on Markdown bold. **This is a parser-format false negative, not reviewer success.** Do not rerun or overwrite the already paid Codex call.

## Exact remaining findings, sanitized

1. **B1 blocking — pipe handle ownership:** CPython `Finalize` may close a queued pipe handle outside the adapter's lock during teardown; a failed explicit listener close can be suppressed and lead to a false clean stop.
2. **B2 blocking — request mutation between validation and serialization:** validated action from `req.get('action')` can differ from a later value read/converted for the outgoing frame, allowing acceptance of an inconsistent typed refusal.
3. **B3 blocking — fully bounded resource/deadline handling:** another thread may grow a mutable `bytearray` between length check and copy; re-serialization invokes potentially overridden container methods; the request deadline may not be checked before returning a response.
4. **B4 blocking — decoder/encoder symmetry:** unpaired Unicode surrogate codepoints in decoded strings and object keys can reach an ordinary typed deny even though the encoder would reject them. Valid surrogate pairs and existing finite-number/depth boundaries need to remain accepted.

Codex explicitly concluded these can be fixed in the two allowed Python source/test files; **no global architecture decision is currently required**. The reviewer did not execute generated code or tests and did not verify native Windows DACL/peer identity, cancellation, privileged capabilities, epoch or lease. Advisory FAIL persists.

## Single-use bounded continuation prepared

Standalone **chat artifact** `NW-Resume-Salvage-From-Review.py`, SHA256 `4a0ae9610e4c9596ec69303c3a33f8c7bdc0ee42cd2a4b9f5e5e9468981a85e2`, alongside `test_nw_salvage_review_resume_offline.py`, SHA256 `b427c073802a0337d805b08100c5d9b8dd62c83c25ab59a82ce7228db11763ca`. **These Python source files are NOT_PERSISTED as GitHub source** in this documentation-only change; they are downloadable from this conversation. No live Windows model/CLI calls in this preparation.

The continuation depends on exact sibling `NW-Recover-TurnLimit-v2.py` SHA256 `5ecd7454b85fe195cc6db9fe3115469433be2672e8af0c8a76065301a4573262` and `NW-Continue-Repair-v2.py` SHA256 `8bf5072b52e921874bf24ffc0417a2aee59c56b1965b887bf8362d250029af3d`. It re-attests original 3+3, the failed Claude 16-turn JSON (client-estimated USD 2.1939292), original/consumed one-use claims, archived prior salvage claim and exact raw saved SHA/state, current full worktree inventory + two source SHA + AST before new calls, then checks native Windows Codex liveness. It NEVER changes prior claims or raw reviews; its new claim `nw-salvage-review-resume-20261206-single-use` is reserved once and cannot be reused.

It accepts the saved **FAIL** `**B1: blocking.**` etc as evidence only, records a new separate attestation, and dispatches at most the **last already approved Claude + Codex pair**. Claude turn cap is 20 instead of the earlier 15 (which produced `error_max_turns`), while client estimated **USD 3 per-call** and **USD 6 cumulative newly authorized** remain unchanged. The original 2 Claude+2 Codex approval now has 1 Claude and 1 Codex attempt already consumed; no new model budget is granted. Codex remains `gpt-6.2-astra` `xhigh`, dollar charges unknown. No blind retry on error/timeout; no newly generated tests executed, no git index write/push/merge/release.

**Classifier trust verification:** `windows_native_claude_result.py` is pinned by its verified **Git blob SHA-1** (not misidentified as SHA256) and the clean pinned checkout, supporting only byte-for-byte identical source or Windows Git CRLF/LF normalization. This was separately regression-tested; all other source changes are rejected.

The controller has fail-closed checks for out-of-scope writes, repeated code/review hashes, missing/contradictory B1–B4 disposition, global decision, authorizations, candidate AST, and nonzero model exit. An advisory PASS leads only to owner final review, NOT a release. Post-model worktree monitoring is NOT an OS sandbox guarantee.

## Offline validation

- `python -m py_compile` PASS for controller and its dedicated test suite.
- Controller pure `--selftest` PASS.
- Exact ZIP fixture review/state SHA and all four Markdown blocker dispositions validated.
- `python -m unittest -q test_nw_continue_repair_v2_offline test_nw_turnlimit_salvage_v2_offline test_nw_salvage_review_resume_offline`: **81/81 OFFLINE simulated-provider and parser tests PASS**, including replay/duplicate, claim reuse, global decision, cost overshoot, out-of-scope writes and both final FAIL and advisory PASS outcomes.
- The script has **NOT been executed on the owner's Windows host** and no new provider calls have been made. The ZIP is historical evidence; preflight must check the actual live local files.

## Owner action

One local PowerShell block: verify exact SHA of the downloaded new script, run default inspection (no models), only on success call `--run`. Do **not** retry any old `NW-Recover-TurnLimit-v2.py --run` or delete the original authorization claim. Keep `release=BLOCKED`, NF-native model calls 0.
