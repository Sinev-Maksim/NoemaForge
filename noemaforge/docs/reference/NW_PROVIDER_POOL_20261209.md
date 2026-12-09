# Night Watch: free-account CLI provider admission (2026-12-09)

Status: `DOCUMENTED_CANDIDATES_ONLY / LIVE_BLOCKED`. This is a research and
admission record, not runtime configuration, a provider grant or permission to
install software, authenticate, send a prompt or activate billing. Existing
Claude/Codex grant v1, executable pins and execution gates remain unchanged.
No CLI has been launched and no account-specific model or quota has been tested
in this pass. Free plan documentation is not account attestation.

## Candidate order

| Priority | Candidate | Documented access | Non-interactive interface | Restrictions / next evidence |
|---|---|---|---|---|
| P0 | Google Antigravity (`agy`), `gemini-4-hydrogen-medium` | Individual plan $0/month, weekly baseline agent quota, actual model list subject to account/capacity | `--input-format stream-json --output-format stream-json --model ...`; one bounded stdin user event; `agy usage` (v1.5.22+) and `agy models` for account evidence | Native Google-account route only. No Gemini API key, custom endpoint, ADC, paid credits or fallback. Gemini CLI free individual access ended June 18, 2026. Verify installed version, model, quota and clean one-turn response. |
| P0 | OpenCode, `opencode/deepseek-v4.1-flash-free` | Official model catalogue lists zero input/output price; limited-time offer; provider claims zero retention/no training for this model | `opencode run --model ... --format json`; verify installed CLI and input handling | Free-tier chat models must be used within official OpenCode, not via a compatibility proxy. Verify free availability in isolated CLI without credits/auto-recharge before admission; official Console general instructions also mention billing details. No paid fallback. |
| P1 | Mistral Vibe (`vibe`) | Free mode default for new accounts, account sign-in or Vibe-specific key; included monthly usage, actual balance unknown | `vibe --prompt ... --max-turns ... --output json` | Pay-as-you-go disabled; select exact entitled model. Programmatic default is auto-approve, so require restrictive agent/config, tool allowlist and native OS enforcement. No `&` remote session. |
| P1 | GitHub Copilot CLI (`copilot`) | Free plan includes limited AI Credits and CLI, auto model selection only | `copilot -p ...` | Documentation verifies free entitlement, not fixed model. Current strict grant cannot accept auto selection; keep manual/diagnostic candidate until approved model-policy design and actual identity/account evidence. Disable default/remote MCP and unneeded GitHub permissions; no automatic credit purchase. |
| P2 | Kilo Code (`kilo`) | Free account, `kilo-auto/free` and selected free models | `kilo run ...` | Auto Free can route to data-collecting/trial-only providers. Public/synthetic data only until specific free model, data terms, no-cost route and immutable identity are verified. No auto model in current grant. |
| P2 | OpenCode `opencode/hy4-flash-free` | Limited-time free; provider claims zero retention/no training | Same OpenCode adapter | Recheck availability and free route; not an independent quota/account lane from DeepSeek when using same OpenCode service. |
| P2 | OpenRouter free models via a compatible official CLI | Free account 50 requests/day, 20/min at documentation check; API key required | Supported CLI provider configuration | Separate free-API route, not native subscription mode. Explicit free model/provider, zero spend cap and no paid fallbacks; check current data terms. No top-up required for baseline allowance. |
| P1 offline | Existing local NF / Ollama or llama.cpp | No provider account or hosted quota for downloaded local weights | Local CLI/backend | Existing keep-display/one-heavy-worker contract, model weight digest, license, VRAM and local/no-egress qualification. Start with fitting 7-8B/14B quantized coder model; do not assume 30B fits in GPU VRAM. |
| NOT FREE NATIVE | Qwen Code OAuth | Legacy free OAuth allowance discontinued April 15, 2026 | CLI exists | Do not count as free account capacity. Local Qwen or separately documented free hosted route is a different provider. |
| NOT FREE NATIVE | DeepSeek direct API | Paid model token pricing | API clients / CLI harness | Free web chat is not free API authorization. Do not scrape web sessions or bypass access restrictions. |

## Qualification gate (applies independently to each provider/account route)

1. Review current official terms and plan eligibility for the proposed automated
   use, data retention and training. Limit free routes to explicitly approved
   public/synthetic inputs until data policy is verified. Public repository does
   not imply that local secrets, private context, logs or credentials are public.
2. Obtain separate owner approval for installation/login and bounded cloud probe.
   Pin official executable(s), dependencies/interpreters, version, settings and
   model ID. Never run a remote installer pipe, auto-updater or arbitrary PATH
   executable inside a qualified worker. Use isolated provider account/profile
   and clean working directory. Credentials never leave the approved route.
3. Verify entitlement (free plan/no prepaid spending or overage, zero-cost route,
   exact available model, current quota, no BYOK/alternate endpoint/paid fallback).
   Keep account evidence redacted; never export tokens. Metadata/network checks
   are separate from prompt execution. No inference of allowance from a name.
4. Review headless permissions and model-selection behavior. Explicitly disable
   unneeded tools, plugins, MCP, subagents, remote control and background tasks.
   CLI flags are not an OS boundary. Reuse H1-H6 host lease, role process binding,
   ACL/MIC, authenticated IPC and provider-specific egress/credential proofs.
5. After a separate exact owner grant and durable reservation, send one small
   synthetic prompt, bound time/output, verify actual peer/job drain, status,
   model identity and usage; independently verify free accounting/no charge.
   An unknown result is not a free retry. Stop on quota or identity drift.
6. Only independently qualified providers may enter the scheduling pool. Role
   (implementer/reviewer/researcher) is independent of provider identity. Preserve
   one active heavy/model worker unless approved policy changes it. Different
   models behind one gateway/account may share quota and trust boundary. Do not
   evade limits through duplicate accounts or undocumented endpoints.

## Grant/accounting evolution (not yet implemented)

Keep v1 grant semantics unchanged. A future version must explicitly bind each
allowed provider ID, executable/dependency/version pins, selected model, account
route, credential-profile and egress/ACL policy digest, role, task/epoch/lease,
call limits, timeout/output caps, quota evidence and permitted data class.
No paid route unless separately approved. Zero price in documentation is not
actual billing evidence. A quota exhaustion event may route to another preapproved
provider only after definitive settlement of the original reservation. An
ambiguous/UNKNOWN_RESERVED outcome still stops the lane. Do not widen existing
signed grants, issue a real grant or enable provider execution in this change.

## First offline adapter

`noemaforge/tools/nw_antigravity_probe.py` builds only a fixed synthetic plan with
one stdin user event, pinned requested model and caller-supplied executable
hash/version, 60s CLI timeout and 75s required external watchdog. No process
creation or arbitrary prompt. Bounded NDJSON classifier requires clean job
termination, empty stderr, review permission mode, one init/result, same
conversation, allowlisted step types, successful exact synthetic response,
one turn and explicit token counters. It fails on ambiguous/truncated output.
A matching transcript is `RESPONSE_OBSERVED_NO_PROVIDER_ADMISSION`, not proof
of actual model, free account, bill, sandbox or authorization. The classifier
is intentionally strict; actual CLI-version schema must be independently tested.

## Official sources (checked 2026-12-09)

- Google transition: https://github.com/google-gemini/gemini-cli/discussions/28017
- Google CLI current scope: https://github.com/google-gemini/gemini-cli
- Antigravity plans: https://antigravity.google/pricing
- Antigravity headless: https://antigravity.google/docs/cli/headless/
- Antigravity model selection: https://antigravity.google/docs/models/
- Antigravity quota: https://antigravity.google/docs/cli/commands/usage/
- OpenCode catalogue, free offers and privacy: https://opencode.ai/docs/console/models/
- OpenCode CLI: https://opencode.ai/docs/cli/commands/
- Mistral account/CLI setup: https://docs.mistral.ai/vibe/code/cli/
- Mistral programmatic use: https://docs.mistral.ai/vibe/code/cli/work-with-cli
- Mistral Free/pay-as-you-go: https://docs.mistral.ai/admin/billing-usage/subscriptions
- Copilot Free entitlement: https://docs.github.com/en/copilot/get-started/plans
- Copilot CLI: https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference
- Kilo free: https://kilo.ai/docs/getting-started/using-kilo-for-free
- Kilo CLI: https://kilo.ai/docs/code-with-ai/platforms/cli
- OpenRouter free: https://openrouter.ai/collections/free-models
- Qwen OAuth discontinued: https://github.com/QwenLM/qwen-code/blob/main/docs/users/support/tos-privacy.md
- DeepSeek direct pricing: https://api-docs.deepseek.com/quick_start/pricing/
- Local model sizes: https://ollama.com/library/qwen3
