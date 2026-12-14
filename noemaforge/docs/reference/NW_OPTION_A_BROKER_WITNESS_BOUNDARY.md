# Option A: broker principal and independent rollback witness

Status: CANDIDATE / LOCAL_PROTOCOL_ONLY / HOST_CONFIGURATION_NOT_AUTHORIZED / LIVE_BLOCKED.

This extends the Windows host-attestation contract, not the Debian product
runtime. The existing H6.4–H6.8 disposable diagnostics remain valid on their
pinned sources. No previously completed native scenario is required again
without a relevant dependency or environment change. The production admission
gate continues to refuse a missing actual host attestor.

## Accepted evolution into NEC (2026-12-14)

The owner accepts [NoemaForge Evidence Chain (NEC)](../architecture/NEC_ARCHITECTURE.md) and Witness as its target Integrity Core. This contract remains normative for the current NW candidate until a verified migration preserves or strengthens every safety guarantee. Semantic compaction, searchable domain/task headers, accounting, signed cross-user reviews and later scoped consensus are additional evidence functions, not a replacement for synchronous PREPARE/COMMIT or independently protected local rollback/admission state. No batching of critical transitions, no legacy fallback in protected scope, no remote endorsement as local execution authority. No host configuration, network exchange, provider calls, merge or release authorized by this decision. See NEC-02 and NEC-07 acceptance gates; existing pending states remain pending.

## Threat and trust boundary

The current protected file policies grant OWNER and SYSTEM full control. The
qualified share guards are useful during their lifetime, but a second process
with the same unrestricted owner SID can modify many objects after close.
DPAPI under that SID is not a separate trust principal. A hash chain within a
restored database or ledger cannot distinguish a valid old prefix from the
latest state. Neither stronger local hashing nor another caller-controlled
boolean addresses these problems.

Candidate local-first split (not approval to create accounts):

| Principal | Responsibility | Must not have |
| --- | --- | --- |
| Interactive operator | Explicit provisioning, grant approval, recovery decision | Automatic live dispatch or a legacy path writing the protected stores |
| Dedicated non-administrative broker | Exact reviewed runtime, canonical writer, Job/ACL witnesses and state collection | Witness database write access, unrestricted provider credentials |
| Independent witness principal | Own pinned durable append-only journal and authenticated narrow admission protocol | Provider access, worker execution, general broker-state mutation |
| Two AppContainer workers | Previously constrained role-specific execution | Broker/witness secrets, state writes, witness endpoint access |

A different account SID is necessary for this candidate but insufficient on
its own. Qualify effective token/logon and privilege facts, protected executable
and configuration, controlled broker session, no alternate process with write
access, actual ACLs on directories and files (including ancestors/sidecars),
nondelegated handles, and peer identity on the IPC endpoint. Unrestricted code
under the broker SID is part of the trusted computing base unless stronger
isolation is implemented. Administrator/SYSTEM compromise is outside this
candidate threat model. Protect the witness from rollback of the **broker**
state. A rollback of the entire host including the witness cannot be detected
by this local store alone; an independently retained external/offline anchor
would be needed for that stronger model. Do not silently add cloud storage.

The existing protected key loader binds DPAPI and owner SID to the broker.
Moving it to another principal requires separate provisioning and a reviewed
owner-consent model. A symmetric HMAC verification key also permits its holder
to produce signatures; it is not evidence that a different human signed.
Do not export existing keys or copy provider auth files. Keep current owner
approval/grant limits; an asymmetric owner-signing split may be reviewed as
part of principal migration. No account/service/task installation, login,
firewall change, or live grant is authorized by this document.

## Implemented local protocol

`nw_rollback_witness.py` is the witness-side state machine, backed by an
explicitly provisioned separate SQLite file in tests. It has no network or
IPC server, no broker endpoint, and no integration with live execution. A
trusted witness process must own the database connection. The broker and
workers must never receive it. A trusted genesis pin is configured separately
and is not inferred on restart. The journal stores scope, generation, state
digests, unique operation IDs, and a hash of the one-use 32-byte ticket, not
its nonce. Each transaction is `BEGIN IMMEDIATE` with FULL/EXTRA synchronous
and a durable journal; the bounded journal is replayed and verified on every
operation. No automatic abort, reset, reinitialization, or ticket recovery.
A full journal refuses new operations and requires separately reviewed rotation.

`nw_rollback_snapshot.py` implements deterministic v1 serialization of the
existing `llm_leases` table and the scoped `events` rows (`_native_physical_fence`
and `_runtime` event types with `llm_lease_` prefix), exact ledger chain bytes
and the complete sorted launch claim inventory. It verifies the event sequence
is consistent with the scoped rows but does not bind unrelated global sequence
advances or other pipeline events/tables. It is not an OS
collector. A caller must supply a consistent actual SQLite transaction and
complete bytes from a trusted retained file inventory; semantic Supervisor
replay, actual grant verification, scope/epoch pins, OS identity and quiescence
must be checked separately. Do not accept worker digests or treat missing files
as an empty inventory. The witness stores only combined state digests, so it
cannot establish completeness, append-only transition semantics, or that a
particular change was authorized merely from a new hash. Those checks belong
in the trusted collector and transition adapter, before COMMIT.

## Required integration ordering

The following is the contract for the next implementation, not a claim that
these writers have already been migrated.

1. Authenticate the broker and independently verify the pinned witness head.
   Verify the actual current canonical state, existing durable fence, grant,
   and ledger replay. Acquire the sole writer barrier in a fixed documented
   lock order. No client can replace the witness head or supply its own store.
2. Witness PREPARE compares exact current state and generation, serializes
   concurrent attempts, durably records a unique operation and returns the
   memory-only ticket. If acknowledgment is missing, **do not mutate**.
3. Perform only the explicitly authorized transition. For each durable ledger,
   logical lease, physical fence, or claim mutation, independently collect the
   durable post-state under the same writer barrier, validate the semantic
   transition (including unchanged history prefixes and immutable claims),
   then witness COMMIT with the same ticket. No new operation may start while
   a prior one is pending. Reusing an old complete checkpoint is rejected.
4. Before Resume, all applicable LAB_RESERVE, OPEN, permanent claim and BOUND
   changes must have their witness commits; independently reverify protected
   objects and exact current head. Keep all existing native fences and host
   checks; a witness match is not process-drain evidence.
5. After verified drain/host teardown, the CLOSED transition also requires
   witness PREPARE and COMMIT. Even if SQLite has committed CLOSED, every
   production lease acquisition, release/preempt, and dispatch entry must
   refuse while the independent witness is pending. Migrate or exclude every
   other canonical writer before making this mandatory. A post-COMMIT check
   cannot roll back an already committed SQLite transaction.
6. On crash before/after a state mutation but before witness COMMIT, keep
   PREPARE pending indefinitely; stop new execution. Inspect only. Unknown
   acknowledgment after COMMIT is not a replay permit. Any recovery must be
   an explicitly authorized reconciliation with independent evidence, not
   a TTL, recreated ticket, restored file, or automatic reblessing.

Two stores are intentionally not one atomic transaction. This protocol favors
safety over availability at every crash cut. It does not repair ambiguous
operations or guarantee progress after a lost ticket. The sole writer barrier
must span all sources used by the snapshot; separate file reads without it
are not a consistent observation. The witness must independently authenticate
requests and either observe the actual state through an authorized reader or
accept only a trusted, isolated broker collector under an explicitly reviewed
threat model. Existing OWNER/SYSTEM-only ACLs do not grant the witness reader
access: do not expand them implicitly. A concrete authenticated transport,
collector trust decision, complete writer inventory, and migration are pending.

## Acceptance before live use

- Qualify distinct broker and witness principals against the actual Windows
  host, including negative same-interactive-owner/worker/legacy writer access
  and witness-store access. Exact account and host changes, and rollback steps,
  require prior owner approval; no service or scheduled task by default.
- Qualify actual ledger/claim/DB collection, transition checks, grant/key
  migration, lock order and every mutation path, including crash before/after
  each witness acknowledgment and after physical CLOSED. Restore only fresh
  disposable broker state while retaining the independent witness. Prove denial
  for stale, partial, substituted or pending state. Qualify independent witness
  durability, authenticated IPC, loss/unavailability and restart behavior.
- Prove actual role credential/egress/ToolProxy/host attestation separately.
  Keep live flags disabled and release blocked until all required evidence and
  explicit bounded owner authorization exist. This Windows external-lab work
  does not imply target Debian acceptance or production release evidence.

## Implemented transition-adapter candidate (2026-12-14)

`nw_witnessed_transitions.py` wraps the existing atomic logical lease and
physical fence transactions with a pinned witness client. It holds a trusted
caller-supplied all-writer barrier across observation, PREPARE, the actual
mutation, post-observation, exact transition validation, COMMIT and independent
head readback. The current and post observations read the scoped SQLite rows
under BEGIN IMMEDIATE and the supplied retained file inventory; schema and
history-prefix checks are not replaced by a digest comparison. The adapter
checks exact lease row deltas, the expected audit event and payload, existing
fence ticket/root/phase, and unchanged ledger/claim bytes. Separate structural
validators require exactly one ledger event append or one claim addition
without rewriting/removing history. They do not yet invoke semantic Supervisor
replay or the existing ledger/claim writers.

Predictable lease-busy, duplicate, pending physical-fence and root/scope
refusals are checked before PREPARE; the underlying mutation still revalidates
its own transaction. An unexpected error after PREPARE, lost acknowledgment,
invalid post-state, uncertain barrier teardown or witness readback failure
faults the current client. An already committed SQLite change is **not**
rolled back by a later witness/metadata failure. In witnessed physical mode,
metadata is also checked after SQL COMMIT but before witness COMMIT; failure
leaves witness PREPARE pending. A fresh client may inspect a committed current
head, but must never retry the same operation as a new authorized dispatch.

The existing `pipeline_lease_atomic.command` accepts an explicit trusted
`transition_client` for status/acquire/release/preempt. This mode never falls
back on errors; witnessed release/preempt requires an explicit lease ID.
`BrokerPhysicalFence` accepts the same exact client type only with its strict
DB Guard. It routes reserve, bind, verify and complete through that client.
The current native authority and pipeline runtime do **not** supply this
client yet. The default legacy routes are unchanged; this is a staged
migration, not mandatory production enforcement. The endpoint, complete
file reader and barrier are trusted host dependencies, not authenticated or
OS-independent in these tests. Do not construct them from a worker request.

### Known writer inventory at the reviewed candidate

The following was inspected at c964f4441f7d7549bd0e93982d72d30493f8fa85.
Line numbers are for that source revision and this is not an exhaustive audit
of installed executables, old checkouts, scheduled jobs or direct SQL users.

| Source / route | Required migration or exclusion |
| --- | --- |
| `pipeline_runtime.py` 435/440 schema, 462 active snapshot, 3157 CLI command | Existing logical API; explicit command mode implemented, runtime caller and all non-CLI consumers must share the broker-owned client. Provisioning/schema mutation is separate from runtime admission. |
| `pipeline_lease_atomic.py` acquire/finish/active_snapshot and command | Exact transition client implemented; raw calls remain legacy and must be excluded from the protected canonical store. |
| `pipeline_lease_physical.py` reserve/bind/verify/complete | Wrapped without changing the physical transaction functions. |
| `nw_native_physical_fence.py` broker bridge | Explicit witnessed strict mode implemented; no fallback if provided. |
| `nw_native_cli_authority.py` 191/193 broker construction, 198 claim writer | Wire the same protected client and trusted file-writer path before enabling production. |
| `nw_continuous_supervisor.py` 161/169 Ledger.append, 370/377 LAB append, 452/470/486/505/517/553/584 | All ledger events, not just LAB_RESERVE, must go through one witnessed writer with actual semantic replay and exact durable post-state. |
| `nw_native_cli_round_driver.py` 182 ledger lease, 210/216/220/232/238 LAB append | Ensure reserve/receipt/round commits and admission share the same witness, with no nested acquisition of the existing ledger lease. |
| `nw_ipc_execution_gate.py` 148 IPC_HANDOFF append | Migrate via the same ledger writer; no direct append bypass. |
| `nw_native_cli_grant.py` 80 claim_launch | Exact claim addition and immutable history check must be integrated; no automatic removal or reissue. |

Proposed lock order for actual composition: existing supervisor exclusive lease
when required by the round, then the one broker-owned transition barrier,
then scoped broker SQLite observation/mutation and independent witness
transactions. Do not hold a broker SQLite write transaction across IPC to a
witness collector that needs its own conflicting DB lock; the all-writer
barrier spans the separate transactions. A process-local test mutex is not
proof of exclusion of other processes. The final collector/endpoint design
must establish completeness and trusted semantic authorization before COMMIT,
and qualification must cover independent broker/witness principals and all
writer paths. Production gate still denies the missing actual host attestor.

### Explicit witnessed Supervisor and claim writer composition

`WitnessedWriters` attaches to an existing, exact `Supervisor`/`Ledger` with a
clean witnessed state while the caller holds the original supervisor lease.
It requires an existing ledger, claim directory and canonical WAL database;
it does not create, provision, recover or migrate these stores. Its ledger
facade preserves the existing `read`, `append` and `lease` interface. All
Supervisor/round/IPC callers using that attached facade share its transition
client. The outer supervisor lease is required for writes, belongs to its
current thread, and cannot be reentered. Uncertain or suppressed lease
teardown faults the client. The transition barrier remains inside this lease.

The facade compares the actual ledger and claim inventory with the observed
state. Before PREPARE it checks the exact prospective event via the existing
Supervisor semantic replay. After the original `Ledger.append` it verifies
the actual returned record, one-event append delta and semantic replay again,
with database and claim history unchanged. LAB policy flags remain unchanged.
The facade does not replace caller-side authorization: replay is not proof
of owner consent, real process execution or receipt authenticity.

Claim creation checks the existing UNKNOWN_RESERVED accounting record, task,
role, recorded grant digest and exact OPEN marker and audit matching the
in-memory physical ticket. It calls the original exclusive `claim_launch`,
retains the exact claim via the host guard, verifies the single addition and
unchanged other state, and rechecks DB/claim/artifact guards before witness
COMMIT. No deletion, automatic retry or rollback of a written claim occurs.
`NativeHostAuthority` accepts this explicit writer composition only with its
existing protected key, native Job witness, physical DB, claim and artifact
pins. It requires the same Supervisor, canonical DB and claim root, checks
ledger root against the host binding, and passes the same transition client
to the strict physical bridge. It rejects mixed attached/legacy ledger modes
at construction and during the session, including before fence completion.

These are local candidate interfaces, not an installed independent endpoint.
The injected collector/barrier and caller-held lease at attachment remain
trusted prerequisites; comparing actual file bytes does not itself retain
all ledger/claim handles or prove OS writer exclusion. Legacy/direct writers
and the default pipeline runtime paths have not been disabled or migrated.
A raw write can still happen before a subsequent witnessed check detects
drift. The production composition continues to refuse actual host admission;
no grant issuance, live provider authorization or Windows setup is implied.
