# Insurance Claims — M3 Stage 1

This checkpoint implements claim-aware runtime proposals, without telephony or
frontend integration. Calls, SIP provisioning, scheduling and carrier acceptance
remain Stage 2–4 work. Nothing here proves real telephone connectivity.

## Association and configuration

Use the existing project-authorized Claims API to register a claim, then create
a claim attempt using `POST /v1/projects/{project_id}/claims/{claim_id}/sessions`.
Supply the existing runtime session UUID and expected claim revision. This is a
business attempt, distinct from its runtime session. The existing service checks
project scope, runtime state and exclusive runtime association. No model tool can
create or replace this binding.

The pinned, published AgentVersion must explicitly enable the trusted catalog
tool `propose_claim_fields` in its `tools` bindings. A dashboard tool definition
alone does not grant claim access. Runtime sessions without a claim association
remain ordinary agent sessions; the capability denies execution when unbound.

The text API composition and database-backed voice worker bootstrap install the
server-bound adapter. Stage 1 tests use simulated model/audio providers only.
The voice adapter requires the existing database worker ownership guard whenever
a LiveKit room is present or the channel is telephony.

## Model-facing protocol

The runtime supplies fresh bounded schema, field state and authoritative progress
as a required message through the existing context budget assembler. A form over
the adapter's 28,000-character bound fails closed rather than being truncated.

Tool arguments contain only one atomic batch:

```json
{
  "proposals": [
    {"field_id": "incidentLocation", "value": "Fictional Oak Street"},
    {"field_id": "estimatedDamageAmount", "value": "125.50"}
  ]
}
```

No claim UUID, revision, actor, session UUID, status or confirmation evidence is
accepted from the model. The server captures the base form revision before model
execution. Submit at most one complete batch per turn. Different proposals under
the same turn receipt conflict; a new tool-call ID does not create a new write.

Only schema fields marked customer-editable can be proposed. In schema v1 this
excludes `policyNumber`. All values pass the existing deterministic form engine.
Parent fields apply before dependent fields, independent of argument ordering.
All changes and the operation receipt commit together, with one form revision
increment. Identical existing values do not reset evidence or advance revisions.

## Authorization and failure semantics

Each context load and proposal checks persisted project/runtime/attempt scope,
published tool approval, configuration pin, active turn receipt and its lease.
The registration user's current write membership must still exist. This is a
conservative initial revocation policy, not customer identity or impersonation.
Membership checks serialize with organization authorization changes. Runtime
receipts have no user actor ID and explicitly identify runtime, attempt and turn.

Voice writes run the worker generation guard inside the same transaction as the
claim write. Ownership and turn leases are checked again before commit. Model
execution/provider waits do not hold this transaction open.

A stale base revision cannot overwrite an operator correction. Errors return
sanitized codes; the next turn reloads canonical state. Exact same-turn replay
uses the durable claim operation receipt and returns current canonical form data.
It does not mutate the form again.

Cooperative cancellation and the adapter deadline are checked before commit;
cancelled handler tasks also signal their database thread to abort. Cancellation
after a committed proposal, subsequent TTS failure or transcript failure cannot
undo that committed business operation. An uncertain/ended turn cannot write or
automatically replay the operation. Subsequent attempts recover persisted form
state through their own authorized association.

## Confirmation and completion

Proposals never create confirmation evidence. Corrections invalidate existing
proof through the form engine. Explicit confirmation remains the existing
operator-review operation. Phone-based customer attestation is not implemented.
Required document requirements remain unmet; proposal collection does not imply
completed intake or submission to an insurer.

## Validation

Focused checks, from the repository root:

```powershell
.venv\Scripts\python.exe -m pytest tests/integration/claims tests/unit/api/test_claim_form_engine.py tests/unit/api/test_claim_lifecycle.py tests/unit/runtime tests/unit/tools tests/unit/runtime_worker -q
```

The Claims integration fixture verifies local PostgreSQL/pgvector on port 5433,
creates a uniquely named isolated database, migrates only that database, and
retains it for inspection. It never resets or migrates the development database.
This stage introduces no new migration and preserves `0031_claim_domain`.
