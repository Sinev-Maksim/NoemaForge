---
name: claude-codex-execution
description: Execute, inspect, recover, and review bounded Claude Code and Codex CLI coding loops on Windows or Linux, using independent implementer/reviewer roles, exact Git SHA, real tests, safe logs, and fail-closed gates. Use when asked to run or debug Claude/Codex consoles, orchestrate agent work, or investigate previous agent attempts.
---

# Claude ↔ Codex execution (alias `claude_codex_execution`)

This skill turns an **authorized, finite** coding task into an evidence-backed execution cycle rather than iterative speculative shell commands. It is guidance, **not** permission to make provider calls, spend money, push, merge, deploy, change NF runtime privileges, or remove safeguards.

## 0. Load context and assign roles

1. Read the user task, `CLAUDE.md` (Claude producer), `AGENTS.md` (Codex reviewer), `context.md`, `noemaforge/docs/reference/PROJECT_CONTEXT.md` and `noemaforge/docs/architecture/ARCHITECTURE.md` as relevant. For Night Watch/NWEV first read the latest root `NW_CONTEXT.md` from the agreed GitHub maintenance branch, not the possibly stale Project snapshot. Consult `Claude_stats.md` for model-routing/accounting. Resolve conflicting branch/version/language instructions against **current** verified owner decisions and exact branch; never silently combine legacy rules.
2. Default NF split: **Claude = implementer; Codex = independent reviewer/optimizer**. A June 2026 historical job used **Codex implementer → Claude reviewer** successfully; this inverse arrangement is allowed only if explicitly scoped for that task. One agent must not grade its own output as independent review.
3. Record task ID, deliverable, base SHA, platform, roles, allowed paths, forbidden side effects, test set, reviewer, max rounds, max turns, estimated budget, real timeout, and operator authorization. When a model or privileged action lacks permission, use **READ_ONLY_INSPECT / PLAN** and stop before CLI calls.
4. NF-specific gates stay distinct: external Claude/Codex developer CLI calls do **not** raise `NWEV21 model_calls_authorized=0`, prove Windows ToolProxy ACL/epoch/lease/sandbox, or clear `release=BLOCKED`. No WSL2/Ubuntu/VM as a Windows-native substitute. No access to degraded Debian disk.

## 1. Read-only preflight (no model calls)

- Inspect the **existing** run ledger, status, worktree and log before any retry. A failed Claude run may already have incurred cost; never infer zero bill from a clean worktree or missing usage. Preserve locks/evidence until ownership and PID/liveness are checked; never delete active state by default.
- **Confirmed Windows reviewer failure, 2026-12-04:** saved Codex review for run `20261204T183722` classified `MODEL_NOT_FOUND`, with a logged attempt and **no review file/verdict**. Launcher invoked `codex exec` without `--model`, so selected model came from CLI configuration/default. Never infer the account's accessible models from sign-in or a public catalog, and do not blindly try alternative names. Extract the failed model label from saved log with an opt-in sanitized local diagnostic; use interactive Codex `/model` to select an account-available model, then explicitly pass it as `--model`/`-CodexModel` to a **separately approved, fresh review attempt**. Existing run's duplicate-review guard must remain intact; a previous `model_not_found` error is not proof of implementation failure.
- If Codex review stops with a generic nonzero exit or missing `--output-last-message` artifact, **do not call Codex again automatically**: first inspect the existing private `codex-recovery.log` and `recovery-review-report.json` with the read-only, sanitized `windows_native_codex_failure.py --run-id <run_id>` where available. Prior `model_not_found`, auth, sandbox, rate-limit and CLI-argument errors require different remedies. Preserve the original review attempt, source SHA and file hashes; lack of verdict means `REVIEW_BLOCKED`, not FAIL on the implementation itself. Never paste raw logs or repeat paid attempts merely to obtain a better error message.
- If Claude stops with `error_max_turns`/`TURN_LIMIT`, this is an **incomplete attempt, not NO_DIFF**: record reported turns, API duration and CLI cost estimate, then inspect the **original existing worktree** for generated and untracked files before any fresh invocation. Validate paths and Python syntax with `ast.parse` **without running agent-written tests** on an unattested Windows sandbox. Review partial edits with independent read-only Codex only after explicit authorization; do not throw away two already-written files or create another worktree. Run the existing recovery gate `Invoke-NW-Windows-PartialRecovery.ps1` where present; preserve exact hashes/attempts and avoid duplicate model costs.
- Verify `git status --porcelain --untracked-files=all`, `git rev-parse HEAD`, expected **40-character SHA**, known healthy disk, and no competing agent/lease. Avoid dirty main checkout. Do not fetch/install/download or switch SHA unless necessary for the task.
- Check command availability and installed versions: `claude --version`, `claude auth status`, `codex --version`, `codex login status` and actual local supported options. Auth success does not prove a specific model is available: the Nov 2026 Codex runs returned `model_not_found` for explicitly selected models. No speculative paid model-probing.
- An exit-0 `claude auth status` checks stored-login metadata, **not** whether a later OAuth refresh will succeed. With Claude Code v2.1.318+ inspect `loginExpiresAt` when present; a known-past date must block **before** worktree creation. If Claude `-p` returns `Failed to authenticate: OAuth session expired and could not be refreshed`, classify `AUTH_OAUTH_SESSION_EXPIRED` / upstream `authentication_failed`, preserve the old run, and require **operator-interactive** `claude auth login` or `/login`. Do not delete credentials, silently switch to a paid API key, auto-retry, or trust `subtype=success` when `is_error=true`. After explicit re-login, confirm auth and execute only an already-authorized bounded task; never treat `0 API ms / 0 tokens / $0 estimated` as proof of provider billing.
- **Authentication transcript hygiene:** after a successful interactive `claude auth login`, verify once with `claude auth status --text`; do not launch a second OAuth login without a demonstrated failure. CLI output can include an account email and an OAuth authorization URL with a per-session `state`/`code_challenge`: treat those as sensitive console evidence, never paste them into public issues, Git history, or model review prompts. A sign-in expiry in the future does not prove access to a selected reviewer model or guarantee successful future refresh.
- `claude --help` is **not a complete flag registry**. Documented `--max-turns` may be absent from help while supported. Confirm vendor docs and keep turn/budget limits; unsupported **required security** flags must BLOCK, not be silently removed.
- In Windows PowerShell 5.1, redirecting native CLI stderr while `$ErrorActionPreference='Stop'` may raise `NativeCommandError` on informational text (e.g. Codex prints `Logged in using ChatGPT`). Temporarily scope preference to `Continue` for the invocation, log stdout/stderr privately, restore `Stop`, and enforce the **numeric exit code**. Independently validate Claude JSON `is_error`.
- Never print/upload unredacted provider logs: prompts, paths, auth tokens, tool data and private results may appear. Evidence directories belong **outside Git**, access-restricted.

## 2. Bounded execution contract

1. Create a fresh isolated worktree from the **exact pinned SHA** only if there is no resumable run. Save a report with `run_id`, SHA, host, role, attempts, provider version, evidence paths, exit codes, parsed provider result, diff, tests, reviewer and stop reason. Use atomic writes when implemented. A textual status without real evidence is not acceptance.
2. **Implementer only** edits allowlisted files. Run one bounded provider call with explicit prompt, tool/permission restrictions, documented turn cap, estimated USD cap, and supervisor timeout. For Claude prefer `claude -p` plus `--output-format json`; for an *explicitly authorized* Codex implementation `codex exec -C ... -s workspace-write ...`, only where OS sandbox is effective. Historical commands in `noemaforge/docs/reference/CLAUDE_CODEX_EXECUTION_EVIDENCE.md` are NOT standing authorization.
3. **Validation separate from reviewer**: require exit code **and** structured model result. Claude: only an actual top-level `type=result` with `subtype=success` and `is_error=false` counts as provider success. `subtype=success` with `is_error=true` is an **error even on exit 0**. Missing/partial JSON means BLOCKED, never PASS. A model's claim that tests passed is not a test artifact.
4. Check scope, actual diff and **untracked** files. `NO_DIFF` on an implementation task is not successful implementation. Include new files in review surface (e.g. `git add -N` in an isolated worktree, never stage secrets). Reject out-of-scope paths. Run targeted compile, JSON/YAML parse, unit tests and hygiene checks, then broader CI when appropriate. Windows CI does not prove native NF ToolProxy or Debian target acceptance.
5. The **independent reviewer** reads real diff, exact base SHA and deterministic test results. Prefer Codex read-only review (`codex exec --sandbox read-only --output-last-message ...`) when Claude implemented. If Codex implemented, use separately authorized Claude review. A read-only reviewer cannot be credited with tests it did not run. Require a clear PASS/FAIL verdict with concrete file/line blockers; malformed or missing verdict = `REVIEW_UNKNOWN`.
6. If critical findings remain, return only those to implementer in a **sequential** second round; never concurrent writes. Cap rounds/spending. Address every actionable CodeRabbit/Codex finding rather than treating a green CI badge as waiver. Distinguish PASS, `PASS_WITH_BLOCKERS`, `NO_DIFF` and `REVIEW_UNKNOWN`.
7. Stop after evidence and review by default. **Never** automatically commit/push/merge, change release/version or start model/runtime services without new task-specific permission. July 2026 historical auto-merge was explicitly approved then and is **not** reusable authorization. Some `codex/**` pushes may dispatch version-bump workflows; use safe isolated staging for NW.

## 3. Host-specific patterns

**Windows native (PowerShell 5.1):** inspect the exact SHA and actual CLI compatibility of `noemaforge/tools/Invoke-NW-Windows-AgentLane.ps1`; dry-run before opt-in. The experimental launcher is NOT a certified OS sandbox or NF-native runtime. For stopped runs, use `Inspect-NW-Windows-AgentRun.ps1 -RunId ...` and the read-only `windows_native_claude_result.py --log <saved-log>` before retrying. Do not assume files exist in every checkout.

**Linux historical evidence, NOT permission to run:** `codex -a never exec -C "$PWD" -s workspace-write -o "$RESULT" - < "$BRIEF"` with captured exit and private log; independent `claude -p "$(cat "$REVIEW_PROMPT")"`. On 2026-06-26 this pattern reportedly produced real code, compile and test passes. In July 2026 sequential reviews were important: do **not** carry the old `AUTO_MERGE=1` setting into new tasks.

**All hosts:** handle quoting, stderr/stdout, exit codes, timeout and process ownership per host. Use argument arrays, not shell concatenation of untrusted data. Do not broad-`pkill -f` unrelated sessions; verify PID/owner/liveness.

## 4. Stop/recovery decisions

| Observation | State | Next safe action |
| --- | --- | --- |
| Auth exit 0 plus informational stderr | `AUTH_OK` | Continue, do not treat stderr as failure |
| Codex `model_not_found` | `MODEL_UNAVAILABLE` | Inspect supported models/auth without speculative model call |
| Claude `subtype=success` + `is_error=true` | `PROVIDER_RESULT_ERROR` | Classify **private** `result`, record safe class/cost, preserve run |
| Claude nonzero exit, invalid or missing JSON | `CLI_OR_RESULT_ERROR` | Save exit/attempts/logs; fail closed |
| Zero edited files on implementation | `NO_DIFF` | Do not claim code produced |
| Codex read-only reviewer did not run tests | `REVIEW_ONLY` | Cite separate test evidence, never invent PASS |
| Green tests, open blocking CodeRabbit comments | `REVIEW_BLOCKED` | Fix or reasoned response; no ready/merge |
| Harness parsing issue (`JSONDecodeError`) or stale lock | `HARNESS_DEFECT` | Repair harness, do not replay paid stages |
| Production/target host unavailable | `TARGET_BLOCKED` | Offline lab evidence only, not target acceptance |

## 5. Evidence and output contract

Report concisely **in Russian** with real `run_id`, branch/base/head SHA, platform, CLI version/auth, agent roles, requested and **attempted** provider calls (distinguish provider delivery/billing UNKNOWN), cost estimate provenance, edited-file count, real tests/skips, independent reviewer verdict and review SHA, CI run/ref, blockers, next permitted action.

Use status vocabulary precisely: `VERIFIED_OPERATOR_OUTPUT`, `VERIFIED_CI`, `SOURCE_PRESENT`, `HISTORICAL_CHAT_REPORT`, `UNVERIFIED`, `BLOCKED` and `NOT_PERSISTED`. For Night Watch, update the **same** `NW_CONTEXT.md` after material evidence/decision on its authorized maintenance branch and verify GitHub read-back. If write fails, say `NOT_PERSISTED` with exact patch. Never invent evidence, repeat finished cycles, hide failed CI, or push private logs.

## References

Read `noemaforge/docs/reference/CLAUDE_CODEX_EXECUTION_EVIDENCE.md` for cross-chat history, commands, limitations and provenance. Recheck installed CLI syntax against https://code.claude.com/docs/en/cli-reference and https://developers.openai.com/; don't silently replace historical commands with plausible new ones.
