# Insurance Claims Assistant — backend foundation

## Scope and authority

This module implements persistent staff-operated insurance **assistance intake**.
Registration, operator review, and completion do not submit a claim to an insurer,
verify coverage/liability, establish customer identity, or schedule/place a call.
There are no frontend changes, customer links/authentication, live field events,
runtime tools, telephony, notifications, document uploads, recordings, or PDFs.

Existing JWT/project membership applies. Owners/admins/developers can mutate;
viewers can read. Only owners/admins may explicitly record **operator review** on
fields whose pinned schema permits that source. This is a deliberately named,
auditable staff-review workflow, never customer confirmation. No client-supplied
actor, source, status, authoritative revision, progress, or readiness is accepted.
Customer confirmation requires a future approved identity/evidence mechanism.

## Data and identifiers

- `claim_id`: UUID, stable for all attempts. `claim_reference`: opaque random
  `CLM-...` display reference, unique but never an access credential.
- `claim_session_id`: business attempt UUID, with monotonic attempt number.
- `runtime_session_id`: nullable existing Xymphony conversation UUID. Optional
  association only: no runtime execution starts here. A runtime session can be
  associated once, must belong to the project, and must not already be terminal.
- `schema_id` identifies an immutable schema row; `schema_version` is its form
  version. These are unrelated to `event_contract_version`.
- One form per claim. Fields are a typed JSONB aggregate, distinct from transcripts
  and memory. Claim/form/schema scope is constrained by composite foreign keys.
  Organization is resolved through the existing project, never client input.

Tables: `claim_requests`, `claim_sessions`, `claim_form_schemas`, `claim_forms`,
`claim_operations`. Users referenced as audit actors use `SET NULL` on deletion.
Project ownership follows existing cascade conventions; this is not a regulated
retention policy. Schema deletion is restricted while referenced. Runtime-session
deletion is restricted while linked to a claim attempt; deleting an associated
agent/session must account for this, rather than silently losing intake evidence.
The new attempt table also has a database trigger checking runtime project scope.

There is one explicit motor vehicle fixture, lazily installed in the same
registration transaction. No existing tenant is seeded or backfilled. Schema
updates are rejected by a database trigger (even before first use); publish a new
fixture version instead. Referenced schemas cannot be deleted. An existing
version whose definition differs from the fixture causes a conflict, not mutation.

## Field semantics and validation

Visible states match the provisional frontend: `pending`,
`awaiting_confirmation`, `confirmed`, `needs_correction`, `not_applicable`.
No second question-state machine is introduced. `needs_correction` is reserved for
a future explicit invalidation workflow; invalid writes currently return 422 and
leave committed state unchanged.

- `pending`: no committed candidate, including an explicit clear.
- `awaiting_confirmation`: valid committed candidate, not confirmed. For a field
  with `confirmation_required=false`, this valid candidate may satisfy progress
  without falsely labelling extraction as confirmation. The UI must inspect schema
  metadata before displaying a confirmation action.
- `confirmed`: explicit permitted operator review of an exact committed value.
- `not_applicable`: explicit operation allowed only when the schema enables it and
  its applicability condition is definitively false. Unknown is not false.

Missing `value` in a field-update request is invalid. JSON `null` explicitly
clears. Empty/whitespace-only strings are invalid, never a shorthand for clearing
or not-applicable. Dates use exact ISO `YYYY-MM-DD`. Phone input uses E.164.
Money is nonnegative decimal **text**, with schema currency (`USD` in the fixture),
digit limits and scale; floats/exponents/rounding are not accepted. Text, enums,
boolean and integer values are strictly validated without coercing bool into int.
Bounded equality conditions reference known fields and reject cycles/type errors;
there is no executable expression language or LLM-generated schema API.

Every correction/proposal invalidates prior confirmation. A controlling-value
change clears all transitive dependent fields and their proofs in the same form
transaction. Confirmation stores source, server-resolved actor, time, reviewed
value revision, resulting confirmed revision and value hash.

## Revisions, conflicts, retry receipts

All initial claim/form/field revisions are **1**, returned from persistence.
Each domain mutation increments claim revision. Field operations increment form
revision once and every affected field revision. Attempt operations increment
attempt revision and claim revision. Lifecycle/reopen operations do not rewrite
the form. No client chooses a resulting revision.

Existing organization authorization locking serializes writes; aggregate row
locks and expected-revision checks reject stale state. This favors correctness
over write concurrency at this milestone and is intentionally consistent with
existing project-write authorization. Reads assemble snapshots while holding the
claim root lock so a new form cannot be paired with an old claim revision.

All mutations require `Idempotency-Key` (1–128 printable non-space ASCII chars).
Keys are unique within a project; fingerprint includes action, target, typed input
and authenticated actor. Identical retries return the original committed result;
different input/actor/target returns `claim_idempotency_conflict` (409).
Authorization is rechecked before replay. State and receipt commit atomically.
Receipts store private canonical results and therefore contain personal data;
they are subject to the same project authorization, not public telemetry.

Stale writes return `claim_revision_conflict` (409) with a scoped canonical
snapshot in `details.snapshot`. Never automatically retry with newer revisions.
The client must keep its edit base revision separate from the latest observed
server revision. “Use suggestion” adopts server state. “Keep my edit” retains only
the local draft; applying it later requires explicit reconciliation against a
fresh snapshot and a new request key. No backend operation persists unsaved drafts.

## Requirements and lifecycle

Groups: `identity`, `contact`, `incident`, `damage`, `other_party`, `photos`,
`police_report`. Group definitions live in the pinned schema. Required fields must
be valid, applicable (or legitimately marked not-applicable), and reviewed where
configured. Optional review-free fields can complete without a confirmation.
Required applicable groups form the progress denominator; inapplicable groups
are reported separately. Percentage is an integer ratio, not a lifecycle state.

`fields_ready` and `ready_for_review` are distinct. Photos remain unmet because
evidence upload is deferred. Police report applies to theft; while incident type
is unknown, its applicability is unresolved and it remains pending. The standard
demo can complete all field groups but **cannot reach ready/completed while its
required photos have no implemented evidence path**. This is intentional, not a
mock success. There is no client switch to mark documents verified.

Claim transitions:

| From | Allowed targets |
|---|---|
| registered | scheduled, in_progress, cancelled |
| scheduled | registered, in_progress, cancelled |
| in_progress | awaiting_customer_confirmation, awaiting_documents, ready_for_review, cancelled |
| awaiting_customer_confirmation | in_progress, awaiting_documents, ready_for_review, cancelled |
| awaiting_documents | in_progress, awaiting_customer_confirmation, ready_for_review, cancelled |
| ready_for_review | in_progress, completed, cancelled |
| completed / cancelled | none |

Scheduled is a recorded business preference, not proof of a queued call. A request
must supply a future aware timestamp and valid IANA timezone to choose that state.
`awaiting_customer_confirmation` records waiting only; it does not claim that a
customer-confirmation mechanism exists. Readiness is checked on ready/completed
transitions. Active attempts must end before cancellation/completion. Field edits
to a staged ready claim return it to in_progress. Finalization is revision-bound.

Attempts: pending → in_progress/cancelled; in_progress → completed/failed/
disconnected/cancelled. Finished attempts are terminal; retry creates another
attempt under the same claim. Pending attempts resume through their in_progress
transition; an in_progress attempt is retrieved, not duplicated. Attempt outcomes
never silently complete/fail the claim or mutate the existing runtime session.

GET reopens the persisted view without mutation. POST reopen explicitly returns
an incomplete, nonterminal claim to in_progress and records a receipt; it does not
start/resume voice. Completed/cancelled claims are read-only.

## API contract

All paths have prefix `/v1/projects/{project_id}`. All writes require the request
key header; successful writes return `{snapshot, operation, claim_session}`.
`snapshot` contains `{claim, form}`; form contains schema definition, persisted
revisions, fields, requirement groups and authoritative progress. List endpoints
return bounded arrays using `limit` (default20, max100) and `offset`.

| Method/path | Body / response |
|---|---|
| POST /claims | Registration → mutation result (201, including identical replay) |
| GET /claims | Claim summaries |
| GET /claims/{id} | Canonical snapshot |
| GET /claims/{id}/form | Canonical form |
| GET /claims/{id}/progress | Authoritative progress |
| GET /claim-form-schemas/{schema_id} | Pinned schema metadata |
| PATCH /claims/{id}/form/fields/{field_id} | action proposed/corrected, value, expected_form_revision, expected_field_revision |
| POST /claims/{id}/form/fields/{field_id}/confirm | expected_form_revision, expected_field_revision |
| POST /claims/{id}/form/fields/{field_id}/not-applicable | Same expected revisions |
| POST /claims/{id}/transitions | target, expected_claim_revision |
| POST /claims/{id}/reopen | expected_claim_revision |
| POST /claims/{id}/sessions | expected_claim_revision, optional runtime_session_id → mutation result (201) |
| GET /claims/{id}/sessions | Business attempts |
| GET /claims/{id}/sessions/{claim_session_id} | One attempt |
| POST /claims/{id}/sessions/{claim_session_id}/transitions | target, expected_claim_revision, expected_attempt_revision |
| GET /claims/{id}/operations | Bounded operation metadata |
| GET /claims/{id}/operations/{operation_id} | Original committed mutation result |

Registration example (no policy/incident details required):

```json
{"requester_name":"Fictional Person","contact_phone":"+14155550128",
 "claim_type":"motor_vehicle","assistance_mode":"immediate"}
```

Proposal example:

```json
{"action":"proposed","value":"Fictional Oak Street",
 "expected_form_revision":1,"expected_field_revision":1}
```

Confirm using the returned revisions (normally both2 after that first proposal):

```json
{"expected_form_revision":2,"expected_field_revision":2}
```

The authenticated owner/admin is the operator-review actor. Never send a customer
actor/source assertion. Retrieve the snapshot again to demonstrate persistence.
Swagger exposes the full response schema at `/docs` on a migrated API instance.

Stable failures include claim_revision_conflict, claim_idempotency_conflict,
claim_unknown_field, claim_invalid_value, claim_not_applicable_forbidden,
claim_confirmation_forbidden, claim_confirmation_invalid, claim_invalid_transition,
claim_attempt_invalid_transition, claim_not_ready, claim_terminal and scoped404.
Field errors never echo submitted values. No contact/form data is added to logs.

## Future change boundary and frontend handoff

`ClaimChanged` v1 is **metadata only, not a live transport**. It carries a stable
change ID (operation ID), claim ID/revision, nullable business/runtime session IDs,
nullable turn ID, form ID/revision, schema ID/version, action, changed field IDs/
revisions/statuses and timestamp. It has no contact/field values or claimed
customer identity. `claim_revision` orders committed operations for one claim
across attempts; it is unrelated to runtime conversation sequence numbers.

Each receipt lists all field changes caused by that operation. Consumers should
deduplicate by change ID and recover from gaps/out-of-order events with an
authorized GET snapshot. No delivery/replay guarantee, SSE, WebSocket or broker
is implemented. Receipt replay returns the original result, which may be older
than current state; GET is the current source of truth.

Person2 must resolve the demo `[sessionId]` route's claim-ID meaning, load actual
revisions instead of zero, preserve a separate edit base revision, read schema
constraints/editability, and render server progress. The API currently serves
staff, not authenticated customers. The demo ClaimFieldUpdated payload is not a
finalized contract; transport wiring, customer access and PDF remain separate work.

## Migration and validation

Revision `0031_claim_domain` follows `0030_response_feedback`; no old migration
was edited. The exact-head readiness/backup/packaging assertions move with it.
Before applying, verify the target is the intended Docker development database
on host5433, not native Windows PostgreSQL5432 or any valuable/production DB:

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
docker exec xymphony-postgres pg_isready -U xymphony -d xymphony
docker exec xymphony-postgres psql -U xymphony -d xymphony -c "SELECT current_database(); SELECT version_num FROM alembic_version;"
# Only after verifying the configured DATABASE_URL targets that intended database:
uv run --no-sync python -m xymphony_api.migrate
```

Direct Alembic alternative: from `apps/api`, with the verified DATABASE_URL
injected so root configuration cannot be missed, `uv run --no-sync alembic upgrade
head`, followed by `uv run --no-sync alembic current`. Prefer the root one-shot
runner because it resolves its own configuration and serializes migration owners.
The current development DB was not migrated during this implementation.

Focused validation:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/api/test_claim_form_engine.py tests/unit/api/test_claim_lifecycle.py tests/integration/claims -q
.\.venv\Scripts\mypy.exe
.\.venv\Scripts\ruff.exe check apps/api/src/xymphony_api/claims apps/api/src/xymphony_api/routes/claims.py tests/integration/claims tests/unit/api/test_claim_form_engine.py tests/unit/api/test_claim_lifecycle.py
git diff --check
```

The claims integration fixture verifies local port5433 and pgvector availability,
creates a new `xymphony_test_claims_<random>` DB, applies baseline0030, preserves a
baseline record through0031, and uses unique tenant fixtures without truncation.
It never migrates/seeds/resets existing development or test databases. Created DBs
are intentionally retained for inspection; cleanup is a later operator decision.
Platform regression tests are re-exported under these same safe fixtures.

No complete live voice, browser integration, document/PDF workflow, production
deployment or regulated insurance compliance acceptance is implied by these tests.

### Execution evidence (2026-10-15)

- `pytest tests/unit/api tests/unit/contracts tests/integration/claims -q --tb=short`:
  **219 passed**, 16 upstream deprecation warnings, 10.50s on the final run.
- Strict workspace mypy: **183 source files passed**.
- Ruff on the claim module/router/migration/metadata registration and new tests:
  passed. Tracked diff whitespace check passed.
- Alembic source graph: one head, `0031_claim_domain`, parent0030.
- The first demonstration passed through FastAPI TestClient and real PostgreSQL:
  register → propose → operator review → retrieve → correct → reopen → two attempts.
  Independent transaction tests proved stale-write rejection and duplicate
  concurrent registration returning one committed claim/receipt.
- The standard fixture remained blocked by missing photos after all field groups
  were complete. A separate **test-only** version2 schema without documents proved
  revision-bound ready/completed transitions and preserved the original version1
  claim unchanged. The actual fixture still requires photos.
- The existing development database was read-only checked at0030. Neither it nor
  the pre-existing `xymphony_test` DB was migrated or truncated. New dedicated test
  databases are retained with their random names for inspection.
- Backup/restore and container packaging test source head assertions were updated
  but those suites were not executed: they create/drop databases or build images,
  beyond this scoped non-destructive validation. No dashboard build/lint or live
  provider/voice tests were run because those implementations were not changed.
- No commit or push was performed. The implementation remains uncommitted for review.
