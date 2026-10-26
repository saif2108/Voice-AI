# Customer browser claim intake: frontend handoff

## Current implementation and boundary

The secure message opens `/claims/access#token=…`. The fragment is removed, the
existing one-use exchange authorizes a customer cookie, and `/claims/current`
fetches the current claim before rendering its reference, fields or controls.
No staff navigation or project credentials are used by this flow.

The authorized intake now displays a virtual assistant panel beside the existing
Claim Form / Requirements / Review sections (stacked on mobile). **Start Claim,
Pause, Resume, Interrupt response and End session cannot start real voice in this
revision.** No production customer voice adapter is installed. The UI explains
that voice is unavailable, keeps the microphone off and provides the existing
manual saved form and review. No microphone permission is requested on page load.
This is a customer intake interface and a tested frontend lifecycle boundary,
not live browser voice acceptance.

The staff Playground's `VoiceSession` is unchanged. Its authenticated project
session and token calls are not a customer authorization mechanism. The existing
staff browser-claim path (documented in `browser-claims-acceptance-20261022.md`)
binds a runtime session through `POST /v1/projects/{project_id}/claims/{claim_id}/sessions`.
It cannot be called with a customer link cookie. No staff credential fallback,
automatic agent selection, outbound call or automatic link sending was added.

## Actual interfaces reused

| Capability | Current implementation / classification |
| --- | --- |
| Secure link exchange | Available: `POST /v1/customer/access/exchange`, exact `{token}` body and `{authenticated:true}` response, existing origin and cookie policy |
| Authorized claim | Available: `GET /v1/customer/claim`; claim ID comes from this response, never URL proof |
| Saved form updates | Available: existing customer PATCH field routes, POST attestations/not-applicable; CSRF, X-Claim-Context, expected form/field revisions, idempotency receipts remain unchanged |
| Agent-driven structured changes | Available mechanism: validated ClaimChanged SSE metadata invalidates and refetches the canonical snapshot. Dirty values retain conflicting server suggestions. No assistant-text extraction |
| Confirmation metadata | Customer snapshot removes operator confirmation objects and redacts operator-managed values. Display server field status and customer attestation; no inferred provenance or confidence is fabricated |
| Requirements | Available: backend progress/requirements, including conditional document applicability and separate scanner/operator states |
| Review / evidence / PDF | Available: existing customer `/final-review`, `/evidence`, `/confirm`, `/exports` routes. The saved digest, revisions, explicit accuracy statement, dirty/pending gates remain authoritative |
| Insurer submission | No supported customer insurer-submission operation found. `/confirm` records intake accuracy only; it does not mark a business claim completed or submit to an insurer |
| Browser voice start/join | Missing customer authorization contract. Current `/v1/projects/{project_id}/sessions` and `/voice-token` are staff-authorized |
| Pause / resume / end | Staff session APIs exist, but no customer-scoped lifecycle, ownership and acknowledged media/processing guarantee exists |
| Manual interruption | Runtime has AgentInterrupted and output-queue clearing, but no inspected customer browser command/ack contract |
| Continuous microphone / barge-in | Existing LiveKit/worker media infrastructure is reusable by Person 1; customer authorization, full-duplex guarantees and real device behavior remain unverified |
| Transcript / playback signals | Runtime notice channel exists in staff voice. Customer-scoped ordered transcript identity, response cancellation identity and actual playback/readiness need an agreed adapter mapping |
| Spoken pause/resume/end | Missing runtime intent/control integration. The frontend does not run another recognizer |

## Smallest required contract: Person 1 / backend owner

These are **proposed semantics, not implemented endpoint paths or JSON schemas**.
Agree them before installing a production `CustomerVoiceAdapter`:

1. Authorize/start with the existing customer cookie, exact public origin, CSRF
   and X-Claim-Context. Request includes current claim revision and a stable
   operation key. Backend selects the eligible agent and binds one claim business
   attempt to one runtime session. Do not expose staff project tokens. Return the
   bound session/attempt identity, scoped expiring media credentials, ownership
   fence, capabilities and readiness status. Replays must recover the same
   session after an uncertain timeout; no silent replacement session.
2. Join/resume reauthorizes that same session. Validate expiry/revocation and
   ownership. Prove room, worker and microphone readiness separately. A signed
   token or participant presence alone is not readiness. Provide a canonical
   status/recovery operation so uncertain starts and refreshes can be resolved.
3. Separate interruption, pause, resume and end commands. Bind commands to the
   session/fence and idempotent receipt; acknowledge the operation and response
   identity. Interrupt must stop queued audio and generation without dropping new
   speech. Pause must gate server processing as well as local capture/playback.
   Resume must retain context; end must close the runtime/claim attempt as
   appropriate without confirming or submitting the claim.
4. Normalize authorized events with session ID, connection generation, monotonic
   sequence, response ID, transcript segment ID/revision/finality/speaker. Signals
   for synthesis or generated text must not be mapped to actual playback. Only
   actual media delivery/playback changes the panel's speaking indicator. Claim
   values continue to arrive through the canonical claim snapshot and SSE.
5. Define errors for denied/expired access, already-owned sessions, readiness or
   worker/provider failures, capacity/rate limits (with retry instructions), lost
   connections and unacknowledged controls. An ambiguous start cannot be retried
   with a fresh key. An adapter can allow a fresh start only if it establishes
   that no server operation occurred (for example a permission failure before
   dispatch). A browser abort does not prove backend cancellation.
6. Confirm audio-processing consent and privacy copy with the product/backend
   owner. Microphone permission is not consent to recording or another provider
   use. Recording/transcription gates are not enabled by this frontend work.

## Frontend lifecycle and ownership

`app/lib/claim-conversation.ts` is an internal adapter interface, not a duplicate
backend contract or transport. It has no HTTP requests, SDK initialization or
media capture. `CustomerVoiceAdapter.open` must resolve with verified worker,
transport and capture readiness. Person 1's integration adapter must validate
actual wire data, use existing LiveKit infrastructure, release all tracks and
listeners on abort/close, and preserve operation receipts after uncertain outcomes.

The controller handles ready → connecting → listening/thinking/speaking,
interrupting → listening, pausing → acknowledged paused, explicit same-session
reconnection and ending → acknowledged ended. Failures turn off local media and
enter error; an unacknowledged control is never shown as paused or ended. Local
stop failure explicitly asks the customer to close the page. A late start/resume
cannot reactivate capture after cancellation. Old connections, response IDs,
sequences and transcript revisions cannot replace current state. Transcript is
bounded in memory and cleared on unmount; it is not stored or logged.

The React panel creates/disposes a controller per authorized claim. Hiding the tab
requests an acknowledged pause; a pending connection is cancelled. Showing the
tab does not restart voice. Long pauses require an explicit same-session resume
and fresh readiness. There is no automatic reconnect loop. No adapter means no
connection, media access or control request. Form state stays in the existing
ClaimForm; changing sections never replaces it. Existing FinalReview owns its
request/submitting/confirmation states. It blocks confirmation/export while a
voice interaction is active or its server outcome is uncertain; only an
acknowledged pause/end releases that gate. Customer confirmation is not business
completion or insurer submission.

## Safe validation and manual procedure

Offline tests use synthetic IDs/text and deterministic adapter doubles. They
exercise duplicate start/control clicks, readiness, mic denial, stale events,
streamed transcript replacement, pause/interrupt/end acknowledgements, cancellation,
late resume, device/playback errors and same-session recovery. Existing regression
tests cover secure-link exchange, authorization-context forwarding, claim events,
dirty edits, revisions, evidence and final confirmation. Rendering tests check
the real unavailable panel and pre-authorization loading state. They do not prove
browser permissions, keyboard/focus interaction, layout on devices or live runtime
authorization/persistence.

With an approved synthetic claim and an already configured test application:

1. Open its secure link. Verify generic link entry, fragment removal and no
   claim details before exchange. Invalid/expired/revoked links must not expose
   details or obtain staff credentials.
2. Open the authorized claim. Inspect Complete your claim, the correct reference,
   Start Claim disabled, voice-unavailable explanation and Microphone off. No
   browser permission prompt or provider call should occur.
3. At 320, 375, 768 and desktop widths, inspect the stacked/two-column layout,
   keyboard focus and readable controls. Use Claim Form to edit an allowed field;
   save then refresh and verify the authoritative value. In a second authorized
   staff view change a dirty field: the local edit must survive with suggestions.
4. Inspect Requirements and Review saved claim. Use Return to Claim Form to
   correct data, preserving edits. Confirm only when backend readiness, saved
   revisions and the explicit accuracy statement allow it. Verify that success
   says confirmation was recorded, never insurer submission. Existing evidence,
   authorized PDF and historical-revision behavior must remain intact.
5. After Person 1 supplies and validates the customer adapter, repeat with real
   permission denial/allow, continuous mic, actual speaker playback, interruption,
   pause during speech, long pause/resume, background-tab behavior, connection
   loss, device removal, duplicate clicks, token expiry and ownership rejection.
   Inspect backend evidence for actual processing/cancellation guarantees. Use
   approved synthetic data and authorized provider settings; never infer a live
   pass from the mocked tests. Spoken control commands remain a separate runtime
   dependency until implemented.

No services, migrations, messages, provider requests or real voice sessions are
started by the offline verification commands:

```powershell
node --experimental-strip-types --test --test-reporter=spec app/lib/*.test.mjs
npm exec tsc -- --noEmit --incremental false
npm run lint
npm run build -- --webpack
git diff --check
git diff --cached --check
```

## Integration release verification (2026-10-26)

The integration target was fetched and checked at `d4670d8`. The frontend uses
the existing backend routes; no customer voice endpoint, automatic agent routing,
automatic delivery trigger or staff-credential fallback was added. Manual form,
review, applicability, request cancellation and link-recovery changes are ready
for integration. The conversation controller is an **incomplete, tested adapter
foundation**: production supplies no adapter, Start Claim remains disabled, and
its mocked lifecycle tests do not establish real media or server guarantees.

The initial link page now shows "Checking your secure link" until it reads and
scrubs the fragment. It does not offer Resume while a new token awaits exchange.
This prevents premature navigation; it does not authorize a browser or repair a
missing cookie. A later observed 401 had a separate cause: the one-use fixture
link had been consumed in the verification browser, while a different browser
opened `/claims/current` without that session. Cookie authorization is specific
to the browser and hostname. Successful verification in one browser does not
authorize another browser.

For an unused, documented local browser fixture:

1. Open `http://localhost:8002/browser-fixture` in the browser used for testing.
2. Follow **Open isolated customer claim**, wait for link detection, then select
   **Open my claim**. This performs the normal exchange through the dashboard.
3. Continue at `http://localhost:3002/claims/current` in that browser, using
   `localhost` consistently. The fixture page link is single-use. Refreshing the
   token-free access page cannot recover its fragment, and a consumed link cannot
   authorize another browser. Use the documented fresh-database harness when a
   new independent fixture is needed; retain previous databases and data.

Browser verification during this development session observed exchange 200,
claim and final-review GET 200, an authorized SSE connection, and successful
refresh/resume in the verification browser. The user subsequently reported
opening the fresh isolated customer fixture successfully. The user's current
authorized browser is not exposed to the available automation; a save/refresh
interaction in that browser and full claim-form mobile/keyboard checks remain
manual acceptance items. The public customer access page was checked at 375 CSS
pixels: its document width matched the viewport without horizontal overflow.

Additional API verification used only the claims integration fixture, which
creates and retains a uniquely named local database and overrides the generic
parent fixtures. It does not truncate, migrate or seed an existing database:

```powershell
.\.venv\Scripts\python.exe -B -m pytest -q tests/integration/claims/test_customer_delivery.py -k 'customer_exchange_projection_csrf_edit_attest_and_staff_denial or invalid_exchange_is_generic or concurrent_exchange_and_session_expiry or exchange_replaces_browser_identity_and_rejects_old_tab_writes or link_creation_idempotency_replays_after_claim_revision_changes'
```

Result: **7 passed, 37 deselected, 3 existing deprecation warnings**. These tests
exercise actual API/database exchange, CSRF/origin checks, edit/reload persistence,
attestation, stale revisions, single-use/expiry, old-tab claim-context rejection
and exact-request replay after revision changes. They do not prove frontend
browser interaction, delivery, scanning or PDF processing. No provider execution,
real message, call, scanning job or PDF job was started for this selection.

The final audit also added a response-ID guard and regression test so a late
playback-completion event for an older response cannot clear a newer response's
thinking/speaking state. This only exercises the disabled adapter foundation.

Frontend release checks: 118 helper/render tests, TypeScript, ESLint and webpack
production build. ESLint retains the existing voice-page effect warning. Review
readiness remains backend-owned; customer attestation, final accuracy confirmation,
business completion and insurer submission remain distinct. Scanner/PDF worker
acceptance and all real customer voice behavior remain outstanding.
