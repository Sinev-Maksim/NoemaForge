# Option A: real Windows host boundary — implementation contract

Status: PROPOSED / HOST_ATTESTOR_NOT_IMPLEMENTED / LIVE_DISPATCH_BLOCKED.
Owner selected existing native CLIs (A), not new paid API credentials. This
contract is not a host configuration script, a model grant, or an attestation.

## Verified baseline

- Operator full regression PASS: 151 tests, no failures/errors/skips, 30 pinned
  Git blobs, source aec83e5a9716d36ceba6d750bafccaa02ce78bc6. Synthetic transports.
- Prior actual Windows evidence: Job Object process-tree lifetime, synthetic
  AppContainer file canary, isolated --version for exact Claude 2.1.322 and
  Codex 0.162.1 binaries. No real credentials or network isolation tested.
- WindowsContainedEngine source blob c0c1f6f818d175d0893b380e2f8acb2375768a1c,
  NativeHostAuthority blob d4679488fd435f834d5e5b5f151011668c1a2e8d,
  launch contract blob a6c0ec8d1895f6e816afd7e13879d3f0184bdb11.
  Current engine grants internetClient (S-1-15-3-1) when enabled, but independent
  OsAttestor is missing. Internet capability is not provider-only egress.
- Keep WINDOWS_ENGINE_LIVE_ENABLED=False, provider_execution_enabled=False,
  trusted_native_adapter_attested=False, native_nf_model_calls_authorized=0.

## Scope of proposed configuration (requires separate owner authorization)

Two newly created, role-specific native AppContainer profiles; no modifications
to existing owner auth directories, no secret export, no global firewall policy
change, no administrator model process, no service/task scheduler/autostart,
no loopback exemption or new root CA. The host controller may need narrowly
scoped privileged setup of network filters; agent processes remain restricted.
No login or provider requests until separately authorized. Do not copy
existing OAuth files or put credentials in the ledger, prompt or logs.

Role profiles use the official CLI-supported configuration location, verified
against the exact pinned executable. A role configuration variable alone
does not demonstrate where its credentials are stored. Native login must be
supported for that CLI/account and its isolation boundary; use owner-controlled
official login rather than an alternate token exchange. If it cannot work,
stop for architecture decision; no fallback to owner-home access.

## Network policy candidate and safety requirements

Windows Filtering Platform (WFP) ALE package SID scoping is a candidate for
kernel enforcement of IP/protocol/port restrictions on IPv4 and IPv6, not an
implemented or qualified policy. Do not use global default-outbound changes,
permissive hard overrides, DNS/IP allowlists as proof of provider hostname
identity, or environment-only proxy configuration as a security boundary.
If provider-only hostname enforcement requires a transport proxy, it must be
separately reviewed, preserve normal TLS and native authentication, not export
tokens, and prove that direct socket, DNS, IPv6, loopback and shared-address
bypass are prevented. No approval of a proxy or additional API broker implied.

Dynamic WFP session objects disappear on session closure. Therefore a
dynamic deny rule alone is insufficient if supervisor termination could remove
restrictions before the Job Object has terminated its children. Require a
crash-safe deny baseline or an independently demonstrated equivalent. Ordinary
cleanup must terminate the Job Object and confirm all children gone before
removing role-specific restrictions. Verify effective filter arbitration,
including existing VPN/security policy, rather than treating installed rule
names or evidence hashes as proof. Exact configuration and rollback must be
reviewed before application. If effective provider-only egress cannot be
demonstrated, remain BLOCKED.

## Host attestor implementation/acceptance

The concrete OsAttestor must be a trusted host-side implementation, not JSON
flags, a test fixture, a hash of an unverified report, or a method that returns
success by default.

| Gate | Required independently observed evidence |
| --- | --- |
| H1 Role and filesystem | Actual SID and protected DACL/MIC, exact executable and flags, isolated auth roots, role-to-role and protected ledger/key/claims/source/test negative access tests. Implementer writable only allowed source; reviewer read-only. |
| H2 Actual engine | New engine's stdin read-only, explicit handles, separate bounded stdout/stderr, job memory/process limits, timeout and cleanup. Test inert fixture without enabling model execution. |
| H3 Network | Independently observed allow/deny evidence for approved endpoints and negative direct connections, IPv4/IPv6 and other protocols; no unexpected local or cross-role access. Crash-safe filter lifetime, drift stop, removal scoped to owned policy. |
| H4 Authentication | Native CLI login in isolated role profile after owner permission; local status and evidence hashes only, no raw tokens or account identifiers. Login success does not prove model entitlement or cost. |
| H5 ToolProxy | Real Windows pipe ACL + OS peer identity, fresh epoch, exclusive lease, role/action scope and replay/expired lease rejection. No broader exec.run permission. Existing B1-B4 product repair review not silently marked PASS. |
| H6 Owner grant | Authenticated owner key/grant held outside workers, scoped exact source/task and models/call limits/estimate caps, expiry, fresh one-use claim; actual billing remains unknown. Architecture selection is not grant issuance. |
| H7 Live round | Only after H1-H6 independently verified and explicit bounded owner grant: one implementer then independent reviewer with exact source and immutable test hashes. Reserve durably before launch. Unknown result stops without replay. No unapproved generated tests. |
| H8 Acceptance | Deterministic and native required evidence under reviewed sandbox; independent acceptance, no automatic merge/release. |

The initial host-only qualification package should consolidate H1/H2/H3/H5
safe synthetic cases in one manual command. It must not enable live provider
policy, use fake authority in production, run old completed probes again,
or change existing owner ledger. If privileged setup is needed, show exact
SID-specific changes and rollback, request explicit approval, then apply only
the approved scope. Test no privileged setup in the current turn.

## References (current documentation, not proof of pinned CLI behavior)

- https://learn.microsoft.com/en-us/windows/win32/fwp/filtering-conditions-available-at-each-filtering-layer
- https://learn.microsoft.com/en-us/windows/win32/api/fwpmu/nf-fwpmu-fwpmengineopen0
- https://learn.microsoft.com/en-us/windows/win32/fwp/filter-arbitration
- https://learn.microsoft.com/en-us/windows/apps/develop/communication/interprocess-communication
- https://code.claude.com/docs/en/network-config
- https://code.claude.com/docs/en/settings
- https://code.claude.com/docs/en/legal-and-compliance

No new model calls, owner ledger writes, profile installation or firewall
changes performed by this document. Release BLOCKED.
