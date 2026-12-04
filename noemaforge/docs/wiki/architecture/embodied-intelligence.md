# Embodied Intelligence and Physical Device Orchestration

Status: owner-approved roadmap direction (2026-12-04); implementation and live acceptance pending. This is a design reference, not a deployed capability or release-evidence claim.

## Scope and motivation

NoemaForge should support physical interfaces to a common local-first intelligence without creating a second agent runtime. A robot, a desktop voice terminal and a smart-home endpoint are different device classes, not separate identities or independent sources of authority. The Rocky hexapod demonstration is a useful feasibility signal: a home computer can in principle combine speech recognition, visual-language inference, speech synthesis and a dedicated motion controller. The exact software stack and offline autonomy of that particular demonstration are not independently established, and its complete source has not been verified. This track does not depend on obtaining its code.

Reuse the existing Sense Layer, media adapters, media capture privacy and telemetry contracts, SmartHome Local Control, Edge/TinyML/OTA, model routing, ToolProxy, immutable Contract Epochs, resource policies and the evaluation framework. Existing offline validation contracts are foundations, not proof of working live devices. The live-media backend selection gate remains in force. See [canonical project context](../../reference/PROJECT_CONTEXT.md) and [package architecture](../../architecture/ARCHITECTURE.md).

## Architecture and trust boundaries

A device produces scoped, timestamped observations. The perception layer normalizes these into typed events with provenance, uncertainty, consent and freshness. NF maintains context, routes models and proposes high-level intents. Any role-to-tool action passes through ToolProxy with an epoch-bound capability and a bounded action contract. The selected adapter translates approved commands into device-specific requests and returns observed state; observations, model output and adapter replies are untrusted inputs, not authority. Audio/video capture defaults to off, requires explicit consent and visible capture state, and uses bounded retention with no hidden network egress.

An independent device-side controller owns real-time motion, limits, watchdog, fail-safe state, local emergency stop and human override. A model must never send raw motor/servo commands. Loss of NF, connectivity or inference must not disable local safety. Expired actions are not replayed after reconnection; motion cannot resume automatically following a safety trip. For actual hardware, the safe state depends on the device and hazard assessment; a software simulation is not physical safety certification. Distributed terminal enrollment and revocation must not bypass existing capability or privacy boundaries.

```text
Microphone / camera / sensors -> Perception events -> NF context / model router
                                                         |
                                                    Intent proposal
                                                         |
                                                  ToolProxy / epoch
                                                   /              \
                                           Speech / expression   Device adapter
                                                                      |
                                                          Local device controller
                                                                      ^
                                                         Independent safety / E-stop
```

## Delivery and dependencies

The nine tasks are tracked in the [canonical TODO](../../TODO.md#embodied-intelligence--physical-device-orchestration). P1 is the foundation: EMB-01, EMB-02, EMB-03, EMB-06 and EMB-08. Begin with contracts, simulation and replay; the safety design and testbench precede any physical actuation. P2 adds EMB-04 (adapter), EMB-05 (optional ROS 2 bridge, after EMB-04/06/08) and EMB-07 (world context, after EMB-01). P3 adds EMB-09 after privacy and action boundaries are established. These priorities are relative within this strategic track, not release blockers or a commitment to a specific version.

The first PoC uses prerecorded/synthetic media, a virtual device and local inference only when separately authorized; a live webcam/microphone/voice terminal follows explicit media selection and consent. No robot purchase is needed. Report end-to-end and per-stage p50/p95 latency, resource use, cancellation, stale-event rejection, blocked egress and fail-safe behavior. Set hardware-specific numeric budgets before target validation rather than claiming a universal latency or stop-time guarantee. Include negative tests for prompt injection through audio/visual observations, untrusted terminal identity, out-of-scope capabilities, dropped link, duplicate command and revoked consent. Preserve the default one-heavy-worker rule, no hidden autostart, display safety and explicit approval for live/heavy actions.

## Candidate technologies and evidence

- STT: [Whisper](https://github.com/openai/whisper), [Faster Whisper](https://github.com/SYSTRAN/faster-whisper).
- VLM/router candidate: [Gemma](https://ai.google.dev/gemma); benchmark the selected model and license, do not pin a backend solely from a demo.
- TTS: [Kokoro](https://github.com/hexgrad/kokoro), [Piper](https://github.com/OHF-Voice/piper1-gpl); verify engine and voice-specific licenses. [XTTS v2](https://huggingface.co/coqui/XTTS-v2) is research-only pending licensing review.
- Device transport: existing local MQTT/SmartHome interfaces and optional [ROS 2](https://docs.ros.org/).
- Design references: [Deadpohl hexapod project](https://community.dfrobot.com/makelog-318903.html), [Reachy Brain](https://github.com/phola/reachy-brain), [Rocky distributed terminal](https://github.com/lahirumaramba/rocky), [Desk Robot](https://github.com/cgro00/desk-robot), [By Your Command](https://github.com/pondersome/by_your_command). These are research leads, not verified or approved dependencies.

No code, weights or hardware firmware are imported by this documentation change. Validate provenance, licensing, model quality, target resource use and security before adding any dependency.
