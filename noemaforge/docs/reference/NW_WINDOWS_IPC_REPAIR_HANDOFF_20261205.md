# Windows AF_PIPE IPC — autonomous repair continuation handoff (2026-12-05)

> Status: **PROPOSED / NOT AUTHORIZED FOR NEW PROVIDER CALLS**. Evidence-driven change pack for the existing Windows external Claude/Codex lab, NOT an NF-native approval. No code run, merge, or release approval.

## Provenance and state

- Original operator run: `20261204T183722`; source HEAD `899b5dfc55f1911aa4a8094db9cff6f5e60fce54`.
- Initial independent external review `codex-review-attempt-7eb2a3fe997143dfbf916ca1f23c335b` had advisory **FAIL**.
- Autonomous 3-round session `auto-repair-9d4d7c89a2b4481b960b6b77b565a8c0` reached **`MAX_ROUNDS_REACHED`**, 3 verified Claude results, 3 attested independent Codex FAIL reviews, and **no advisory PASS**. Estimated Claude cost from local operator report: USD **3.7982386**; Codex monetary cost not established.
- The owner-provided **read-only triage** attested `FINAL_REVIEW_CHAIN=VERIFIED_3_OF_3`. Review fingerprints: round 1 `50f8b5d2c253a0435cc3dd6ede48c1c6dd6903ddebe993212f4e582389672d8d`, round 2 `56e0de3423f955fa9d22d50040728fb4db958469f4c01853ef06e6f81acffee2`, round 3 `79652cbe7f5e71224a20513d8dfff74a0f9c292ac7598c6b25ed03e484b09b47`. Blocker counts by review: **6 → 5 → 4**. They are counts of new review findings, not proof of four or more discrete fixes.
- The private source and per-round evidence are in the user's **unchanged external lab worktree / LOCALAPPDATA evidence** and have **not** been copied to GitHub. Do not copy raw reports or private paths. No generated tests have been executed. `release=BLOCKED`, NF-native `model_calls_authorized=0`.
- The original `NW-Autonomous-Repair.py --run` approval covered exactly the now-consumed **3+3** external calls. DO NOT invoke it again. The new **cumulative** bound must be approved separately; the continuation controller must verify all previous reports and resume from the **last** attested FAIL rather than the original.

## Round-3 Codex blocking findings (sanitized, from owner's verified triage)

### B1 — Pipe listener/accept handle ownership race (security/liveness)
`stop()` can close the listener's queued handle concurrently with `accept()`, and a `GetOverlappedResult(True)` failure can lose ownership of a dequeued handle. Current shutdown may report `clean=True` after thread exit without proving handle reclamation.

**Required behavior:** make ownership explicit at every handoff from queue → overlapped accept → PipeConnection; close every handle exactly once on success/exception; no concurrent listener-close vs accept-dequeue. On timeout, report `clean=False` and preserve a safe repeated-stop path. No final clean status while owned IO/handles remain unaccounted for.

**Negative regression:** fault-inject stop during listener queue/accept ownership, failed overlapped completion and repeated `stop()`, including no extra client to wake accept. Check no hang, use-after-close, handle leak, false clean or privileged dispatch. Do not hardcode a success response from cleanup exceptions.

### B2 — Bind typed deny response to the actual request (integrity)
A locally validated `exec.run` request can receive `error/malformed_request` without `EXEC_RUN_DISABLED` and be accepted. A request that actually supplied `stream_id` can accept `missing_stream_id`; current tests only prove blocker validation for one `deny` path.

**Required behavior:** after authenticating the response, validate (response variant, error_class, blockers) against the **validated outbound action** and the **actual forwarded stream_id flag**, across all reject/error branches. On contradictory evidence, return a typed fail-closed protocol-validation failure, never an apparently trustworthy denial or authorization.

**Negative regression:** mismatched `exec.run` error response with missing `EXEC_RUN_DISABLED`; `missing_stream_id` when stream was sent; wrong blockers on malformed request; trusted-looking arbitrary `error`/`code` strings. Preserve `authorized=False` unconditionally.

### B3 — Bound the full preflight, not just serialized frame (memory/time)
For Python `int`, conversion to decimal before a size limit can cost unbounded resources if interpreter limits are disabled. `authkey` accepts oversized `bytearray` and copies before deadline/bounds.

**Required behavior:** reject integers beyond a conservative bit-length bound prior to any `str(int)`/JSON conversion; early check exact `authkey` length/type before bytes conversion or copying; apply typed frame budget to every value before large intermediate allocations; define a monotonic request deadline before expensive processing and avoid storing large copies. When the input is too large, reject prior to connecting or writing to the pipe.

**Negative regression:** an integer with `sys.set_int_max_str_digits(0)`, oversized mutable authkey, one giant string or nested container, and timing/bounded-memory assertions performed in a safe isolated test environment (never on the owner's untrusted Windows host).

### B4 — Make JSON decoder validation symmetric with encoder (protocol integrity)
`json.loads()` can accept valid exponent notation whose parsed Python float is infinite. Its recursion constraints and finite/depth policy are not aligned with the outgoing encoder. `parse_constant` alone does not reject exponent overflow.

**Required behavior:** finite-number check on decoded output (including every nested float) and parser-side `parse_float` / bounded parse policy as appropriate; enforce the same maximum nesting and allowed types for incoming and outgoing frames; map malformed/overdeep/nonfinite frames to `FRAME_BAD_JSON` rather than ordinary `deny`. Bound raw frame before parsing.

**Negative regression:** `1e10000`, `-1e10000`, `NaN`, `Infinity`, deeply nested `args`, and otherwise valid bounded JSON. Keep protocol framing and existing reject response stable.

## Owner authorization 2026-12-05 — specific additional external lab budget

**OWNER_DECISION / NEW AUTHORIZATION:** Continue from the **last** attested FAIL of the completed 3+3 loop (round-3 review SHA256 `79652cbe7f5e71224a20513d8dfff74a0f9c292ac7598c6b25ed03e484b09b47`). Up to **two more sequential Claude implementation + independent Codex review calls**, no intermediate operator confirmations; new estimated Claude cap **USD 6 total, USD 3 per round** (client estimates, not guaranteed billing); reviewer `gpt-6.2-astra` with `xhigh`, Codex dollar cost unknown. No added file scope, generated tests execution, merge, or release. The owner participates only for final candidate or genuinely global decisions. This does **not** authorize NF-native model calls, privileged APIs, sandbox bypass, architecture expansion or release.

**PREPARED, NOT WINDOWS-RUN:** A standalone local `NW-Continue-Repair.py` has been prepared as a ChatGPT downloadable artifact, SHA256 `fefeafe85f641b6887f1b06b9970c3208df87e2faf04d52b8c09671dc0c3b51b`, alongside standalone offline test `test_nw_continue_repair_offline.py` SHA256 `391314fbe70736100b37ee49ab2cdf155b8e7910c0b604a6be11db0eb185a161`. Python bytecode compile PASS; native controller `--selftest` PASS; **17/17 fake-provider/offline scenario tests PASS**. These source and test artifacts have **NOT** been committed into this GitHub branch; only this owner decision and contract are persisted here. Do not claim code is source-present in GitHub or that Windows runtime was executed.

The continuation must attest all three predecessor `state.json` rounds, manifests, prior review hashes, full current worktree inventory, two-file SHA256 lineage, `MAX_ROUNDS_REACHED` stop, total prior 3+3 calls, and no active reviewer `exec`/ `resume` process before a *single* authorized local `--run`. It must reserve a permanent non-reusable authorization claim before any new provider call, save per-call attempt state before dispatch, and fail closed on unknown provider outcome or scope divergence. New reviewer output must cover B1–B4 individually and explicitly indicate `GLOBAL_DECISION: REQUIRED` / `NOT_REQUIRED`; a global decision stops unused rounds.

Completion means **advisory-only candidate**, never live Windows/OS sandbox acceptance. A checked out or downloaded script is not itself proof of safety: model-directed file edits are **monitored and rejected after the call**, not prevented by a certified OS sandbox; generated code/tests remain unexecuted.

## Next bounded iteration design — awaiting owner's renewed budget

1. **Preflight / no model calls:** verify original source SHA, existing clean diagnostic checkout, terminal previous `state.json` with exactly 3 attested review results and matched SHA256; inspect the original private run worktree in-place; inventory and fingerprint exactly two modified files plus all other files and paths. Never re-run `prepare` or overwrite any previous review. Confirm no active implementer/reviewer calls; do not infer idleness from process-name presence.
2. **Implementer:** give Claude **all four B1–B4 simultaneously** and demand actual patch + static validation only. Keep strict allowlist:
   - `noemaforge/src/windows_toolproxy_ipc.py`
   - `noemaforge/tests/test_windows_native_toolproxy_ipc.py`
   Any additional source, policy or architecture changes require a **global owner decision**, not autonomous path expansion.
3. **Independent Codex security reviewer:** inspect the same precise after-state and the explicit B1–B4 regression matrix. Do not accept a generic `PASS` if earlier blockers were skipped; reviewer must answer for all four and flag newly introduced failures, with file/line evidence.
4. **Outcome:** stop on **advisory PASS** for owner acceptance, on inability to prove the previous ledger/source identity, on a provider failure with unknown result, any out-of-scope write, or renewed global architecture/budget dependency. Keep external advisory and NF-native acceptance separate: no generated test execution until a trustworthy Windows sandbox / separate controlled approval; no commit/push/merge/release.
5. **Budget suggestion (not approval):** at most **2 additional sequential Claude + Codex rounds**, Claude CLI estimated **USD 3 each / USD 6 new ceiling** (not guaranteed billed), Codex costs unspecified. A further failed review after those rounds requires owner reconsideration. No new call may be submitted until the owner authorizes these new bounds.

## Evidence needed for actual readiness

- Approved continuation run ID, newly reserved attempts and immutable predecessor links; exact source and changed-file hashes.
- All B1–B4 dispositions with independent reviewer path:line evidence; separate static / real Windows native runtime tests (only after isolation is established) and fault injection for stop/accept/overlapped handles.
- Native Windows AF_PIPE DACL/identity and sandbox isolation remain **UNVERIFIED**. Passing this advisory review cannot authorize ToolProxy capabilities, epoch/lease changes, an NF-native model call, or release.
