# NEC-00 source-of-truth inventory and NEC-01 discovery slice

Status: NW-first inventory candidate; system-wide inventory and CI repair OPEN. Discovery schema candidate tested offline; no runtime or federation admission. Source baseline: 5586a9f7265f15890b8faf0b08cabc5397549d57 (architecture) / fef0ee6ce232c98e3ec40ff7c97908bd4d2d5ab0 (implementation). See [NEC architecture](../architecture/NEC_ARCHITECTURE.md).

## 1. Inspected existing sources and migration responsibilities

Paths below are relative to noemaforge/. Blob pins record source inspection, not runtime qualification. Keep each existing authority until its migration is independently validated; NEC may reference evidence, not silently take over execution.

| Source and blob | Observed responsibility / entry points | NEC mapping and gap |
|---|---|---|
| tools/nw_continuous_supervisor.py d404de65e8370658cbf3bfb8ca79c146039849ad | Ledger.read/append; Supervisor.state/_replay/register/reserve; raw constructor and CLI | Existing NW event authority; preserve semantic replay and exact events; mandatory witnessed writer migration NEC-02. |
| tools/nw_native_cli_accounting.py 027b1417811096e4d15160bf1c6446f41c00f9b1 | LabAccounting grants, attempts, receipts, unknowns | NW model accounting authority; do not sum reservations and receipts as separate attempts; distinguish estimated from billed. |
| tools/nw_native_cli_receipts.py 1411ff00710ed37407ce20cab5906f579a4a48be | prepare_receipt, role-specific provider event parsing | Correlate receipt to reservation, retain verified evidence hashes. |
| tools/nw_provider_usage_evidence.py f5041a0a9db89417f99be0b95cdf9f371c7d4eb3 | Provider token and cost evidence normalization | Preserve observed versus estimated versus unknown; no settlement assumption. |
| tools/nw_native_cli_round_driver.py 93db26874217e66ae5871348b4ce39ec7b6a2460 | _call/_receipt, implementer/reviewer round | Link role attempts, candidate and review evidence; no new parallel orchestration. |
| tools/nw_native_cli_authority.py 729897524da91745f4104e70d870232cb3851296 | NativeHostAuthority.acquire, optional witnessed writes | Mandatory protected composition, actual host and grant checks remain. |
| src/pipeline_runtime.py 41e3a8b25cfcc6fa566901850e21893019bd1f43 | db_connect creates events and llm_leases; emit inserts events; lease_cmd and raw active snapshot | Existing canonical runtime; migrate protected lease paths; unrelated events are not automatically scoped security mutations. |
| src/pipeline_lease_atomic.py bfcdcba47ea4888c586908fe837ab2b9b95d81f8 | acquire/finish, audit INSERT and lease UPDATE, optional transition_client | Protected logical lease authority; remove fallback in protected scope only. |
| src/pipeline_lease_physical.py 0d41b1938877eea740084b0276c24d0421f5caa2 | reserve/complete, physical fence audit and metadata update | Preserve OPEN/BOUND/CLOSED ordering and exact delta, independent of semantic compaction. |
| src/nw_rollback_witness.py a45cdbb52b4c8fecbb721104759ad827295c69c4 | PREPARE/COMMIT and replay | Integrity Core; no new competing authoritative chain for security transitions; independent principal/anchor pending. |
| src/nw_rollback_snapshot.py 9a52f33ba55339046cc9adb06eb3827ea48f012e | collect and claims_digest | Scoped state observation; retained independent collector and complete writer exclusion pending. |
| src/nw_witnessed_transitions.py 63f01a96d181cdd89e59c7ff410b78529f550457 | verify_current, acquire/finish/reserve/complete | Reuse exact delta validation and synchronous barrier. |
| tools/nw_witnessed_writers.py 8bb5421b9516da048839373ce4526daab7c7ee64 | WitnessedWriters.read/append/claim | Reuse optional facade; mandatory attachment and lock ownership pending. |
| tools/nw_native_physical_fence.py 334fd8dfc0f9cd82c629dde80e194efc7adf9bbe | BrokerPhysicalFence | Protected bridge; mandatory client and exact-source lifecycle regression. |
| tools/nw_production_composition.py bd90b16743579d7432e7267550d90bfe30e25829 | Fail-closed production entry gate | Require NEC Integrity Core before any real attestor is accepted. Keep current deny gate. |
| src/toolproxy.py c0d436ce0b91cb3b6ae052dc5ab689b3374d974a | Policy-gated tool and model boundary; SEL and LLM telemetry call sites | Source of action attempts/authorization/terminal events; exact coverage and call graph not yet demonstrated. |
| src/windows_toolproxy_ipc.py 64b6d368e41b94e2d121e20a9ce60d67ea67f701 | Request frame validation, deny-only handling and audit_snapshot | Observe denials; do not report executed tools or authorized calls. |
| src/telemetry.py a084689fdce798a2bfc7a95d0c31c77e0df713cf | record_llm_call / record_tool_call, sampling, rotation, estimated tokens, optional payloads | Advisory observability only: optional/sampled, exceptions swallowed, elapsed_ms missing maps to 0; NOT exact accounting authority. Preserve redaction; add explicit completeness/unknown semantics at trusted capture, no count duplication with receipts. |
| src/seclog.py 4b1f1c2e4d9a192797571f362023fd8334f410df | append/append_event; daily segment and chain sidecar fsync; best-effort append-only hardening | Existing security event log; reference exact authorized evidence; not the new system-wide WORM. No inferred independent rollback anchor or atomic multi-file write. |
| src/task_tools.py 716863da13f841042691b6cba3a18d9427da9ee1 | create_user_task requires title; user_tasks and user_task_events, _record_event | Reuse current user task ID/title, project mapping; immutable revision and namespace/visibility contract still missing. INSERT OR REPLACE is not an immutable authority. |
| src/taskqueue.py 99962429009dcd833b57eca7ba691d5ffcf8d00f | enqueue_task; task ID, domain, title, attempts, status | Existing engine task/attempt authority; distinguish engine task from user task and model action; explicit mapping, no duplicate counters. |
| src/evolution_execution_contracts_runtime.py 8dcde83de64a72c49df674a4a80aac4fda00991d | Contract registry and validation including independent review | Adapt existing Evolution contracts, keep approval and gate semantics. |
| src/code_evolution_loop.py a427b8360f5cb4ef8e8feb24fbef2211dc2d1667 | _append_log, bounded history (50), run_tests, record_outcome | Mutable history/advisory log; evidence capture before truncation, not a second authority. |
| src/safe_worktree_evolution_runtime.py bb1d57d064ade0fb55cc24ffdc9234babd2e9336 | Policy validation for safe worktree evolution | Keep mutation policy; link plan and candidate evidence, no authorization through summary. |
| src/model_evolution_runtime.py cd336975002416001a3dfca95635ec5dd3c72ac8 | write_json, db_connect, register_pipeline_artifact | Map artifacts/run IDs; mutable projections not authoritative NEC evidence. |
| contracts/evolution_work_item.schema.json 59ef143b71aca307d7ce97cbd78cd9b5caae58a4 | Work-item objective, run ID, status and approvals; no title | Add adapter/explicit title mapping; do not change existing contract blindly. |
| contracts/evolution_independent_review_evidence.schema.json 452abc7e02f6b5d64b736d231f584db4d1f135b1 | Producer/reviewer, reviewed/target head, freshness, verdict/findings | Reuse review semantics; signed peer identity, evidence root and policy binding still pending. |
| contracts/evolution_resource_lease.schema.json c3b70c8b7ff23bde3fb503c84890353097a2bfff | Resource lease, exclusivity, approval, expiry | Retain admission authority; lease count is not actual resource consumption. |

## 2. First vertical capture boundary

NW pilot: grant/lease/fence/claim and ledger events keep synchronous existing Witness protocol. Map normalized action IDs to existing reservation/call IDs and source event IDs. Capture exact terminal outcome once; keep transport attempts separate. Derive counts from accepted unique normalized event IDs and source receipt coverage. A tool event reported both by SEL and telemetry is one attempt only after explicit correlation; otherwise retain uncorrelated observations and mark incomplete. No estimated or missing quantity becomes an observed zero. Semantic sealing and discovery indexing are downstream and cannot authorize execution. Migration owners are logical components, not new OS principals or service accounts.

Remaining inventory: exhaustive repository-wide call graph and direct writers (including other runtime/GUI/queue/storage/review paths), telemetry coverage and policy, actual resource metering and data classification, old evidence adapters, storage and reader inventory. No claim that all writers have been enumerated. Existing H6.9 writer exclusion and CI failure remain blockers.

## 3. CI finding and next action

Workflow .github/workflows/autonomous-pipeline.yml blob ae28e5767f8678e28c41aaf1d72960eb9a66248b: Ubuntu uses pinned setup-python; Windows codex-review job relies on python from PATH, then import pytest, and later Python scripts. Actual run 49290652951 failed before collect-only/review (python not recognized). Repair must use one explicitly resolved trusted interpreter for every Windows step, confirm version and test dependencies, fail with actionable diagnostics and preserve usage pause/actor guards. Do not start a provider reviewer merely to qualify Python. No CI repair or rerun executed in this slice.

## 4. NEC-01 discovery header candidate

Added contracts/nec_discovery_header.schema.json and tests/test_nec_discovery_header_schema.py. Separate domain and task record kinds in one Draft 2020-12 schema; required titles, namespace-qualified IDs, revisions with predecessor hash, typed related references, language/aliases, scope and epoch, explicit local/shared classification. First implementation choices: ASCII opaque IDs with one namespace separator, 256-character title cap, 32 labels, 128 related refs, JSON safe integer revision, SHA-256 epoch reference, bounded language tag syntax. These are candidate conventions, not a global federation identity policy. A shared visibility declaration is not permission to publish. A task may reference a domain in another namespace after authorized verification.

Local offline qualification: Python unittest with preinstalled jsonschema Draft202012Validator, 10/10 test methods PASS including negative cases, JSON parse and Python compile PASS. Exact local Git blob pins: schema 942e2d9c9dd285e10eb113f1061b2e562fad2f04; tests 2bc33330980c49d47f056c5e33b09ae1cfe4ae55. Test-only library; no new production dependency. CI dependency wiring not validated. No runtime, network, provider, or real user identity exercised.

Schema is shape validation only: no domain existence/ownership proof, normalized duplicate or confusable-title detection, Unicode canonicalization, parent cycle checking, revision continuity or actual predecessor validation, authorization, signature, canonical hash vectors, event/block/accounting schema or persistent index yet. NEC-01 remains PARTIAL. Next: semantic validation and canonical serialization/hash fixtures, then normalized event/block envelopes; keep security migration NEC-02 and CI preflight repair in parallel without enabling live execution.
