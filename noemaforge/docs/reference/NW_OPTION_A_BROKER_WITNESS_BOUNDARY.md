# Option A: broker principal and independent rollback witness

Status: CANDIDATE / LOCAL_PROTOCOL_ONLY / HOST_CONFIGURATION_NOT_AUTHORIZED / LIVE_BLOCKED.

This extends the Windows host-attestation contract, not the Debian product
runtime. The existing H6.4–H6.8 disposable diagnostics remain valid on their
pinned sources. No previously completed native scenario is required again
without a relevant dependency or environment change. The production admission
gate continues to refuse a missing actual host attestor.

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
