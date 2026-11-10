# Roadmap

## Verified status — 2026-11-02

The September schedule below is historical planning, not a statement that
the repository is still empty. The `ac97b37` acceptance baseline implements
agent/version management, tools, hybrid RAG, sessions, auth/RBAC, workflows,
deployments, evaluations, PostgreSQL durable jobs and the customer claims
workflow. These capabilities have different acceptance levels; implemented
does not mean production or live-provider accepted.

Current priorities:

1. Preserve the isolated acceptance environment and finish local regression
   and synthetic customer/staff browser acceptance.
2. Configure an approved published claims-agent mapping and securely supply
   LiveKit, AssemblyAI, Groq and Sarvam credentials to that environment.
3. After explicit bounded approval, verify real browser mic/playback,
   interruption, pronunciation, pause/resume and remote cleanup.
4. Separately approve any exact Twilio recipient/message and one durable
   synthetic intake submission. Offline submission tests do not authorize
   those operational actions.
5. Resolve remaining acceptance findings before declaring production ready.

Evidence and remaining gates: [local acceptance report](manual-acceptance/local-acceptance-20261102.md).

## Historical planning schedule — 2026-09-07

Times are **planning assumptions** for two engineers with heavy AI assistance — **not guarantees**.

| Horizon | Clock (approx) | Outcome |
| --- | --- | --- |
| **Current** | 2026-09-07 | Empty repo + Phase 0 docs |
| **Phase 0** | this documentation | Architecture frozen enough to implement |
| **Prototype 1** | 7–14 working days | Create agent, talk, barge-in. [prototype-1.md](prototype-1.md) |
| **Prototype 2** | +3–5 weeks | RAG, tools/MCP, inspector, more adapters, basic analytics |
| **Beta** | +6–10 weeks after P2 | Memory v1, versioning publish, workflows start, eval, HITL, OTel maturity |
| **V1** | ~4–6 months from start | Serious product: deploy channels, SDK, RBAC, routing, simulation |
| **Vision** | ~9–15 months | World-class platform slice |
| **Enterprise ecosystem** | ~15–24+ months | Governance, telephony, marketplace, on-prem |

Assumptions: both engineers full-time; vendors stable; no major LiveKit/protocol rewrite; scope discipline on P1.

---

## Feature mapping

See [product-spec.md](product-spec.md) tiers and [requirements.md](requirements.md) horizons.

---

## Checkpoints (git)

Tag: `phase-0-docs`, `proto-1`, `proto-2`, `beta`, `v1.0.0`.  
Do not tag “v1” for P1 playground.
