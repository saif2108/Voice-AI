# WhatsApp to mobile claim intake acceptance

Worktree: `C:\Users\risha\AppData\Local\Xymphony-Voice\worktrees\claims-frontend-integration`.
Branch: `codex/insurance-claims-integration`, integration baseline `d4670d8`
(original guide prepared at `4d430be`).
This guide separates mocked frontend checks from real customer/provider acceptance.
No message, call, upload or database mutation was performed to prepare this guide.

## Call routing and delivery automation boundaries

At `d4670d8`, `telephony/contracts.py:CallCreate` requires an explicit
`agent_version_id`. `CallService.create` checks project ownership, published
status and enabled `propose_claim_fields`; it does not select an agent. The
dashboard filters version choices using those same publication/tool rules
(including the backend's default-enabled binding semantics), but staff still
chooses the agent and version. This is a configuration filter, not automatic
routing or a guarantee that telephony/provider policy will allow a call.
There is no routing failure/assignment response to fabricate. Call responses
identify the selected version and actual lifecycle state. Preparation and
execution after an accepted immediate/scheduled request belong to the backend.

Contact consent, reason and explicit operator approval remain required. The
dashboard sends the existing UTC instant/IANA timezone pair for a scheduled
request; immediate requests omit that pair. Retries remain disabled. Request
teardown aborts the browser request but does not cancel a call already accepted
by the backend; use the authorized cancellation action and inspect history.
Call receipts remain in memory. After an uncertain outcome, retain the page and
retry the original operation; after losing that receipt, investigate before
requesting another call. A call idempotency conflict does not clear its receipt.

`claims/notifications.py:LinkRequest` requires a channel, reason, consent
reference and expected claim revision. `MessagingSettings.policy` owns channel,
destination and budget authorization. No public capability endpoint exposes
eligible channels, and no claim-requirement event automatically queues delivery.
Consequently the dashboard starts with no channel selected and requires an
explicit authorized staff request. Listing SMS/WhatsApp does not claim either
is enabled. No consent, delivery reason, default channel or automatic trigger is
inferred from a claim's existence, requirements, refreshes or SSE events.

Access/delivery history continues to refresh every ten seconds. The duplicate
call-history request and display were removed from the access panel; dedicated
call requests/history panels remain. Registered recipient displays use only the
staff snapshot's existing `contact_phone`, masked to its final four digits;
customer snapshots do not gain this field. No access secret is returned or stored.
The existing tab receipt and exact-input recovery rules below remain in effect.

Controlled browser acceptance should verify explicit channel/consent selection,
claim-capable published-version filtering, immediate/future request timing,
double-click exclusion, cancelled/stale requests, and truthful lifecycle states.
Use synthetic claims with provider execution disabled; this guide does not
authorize a real message or call. Automatic routing, channel discovery and
automatic delivery triggering remain unsupported by the current API.

Validation for these controls (2026-10-26):
`node --experimental-strip-types --test --test-reporter=spec app/lib/*.test.mjs`
passed 86 tests; `npm exec tsc -- --noEmit --incremental false` passed;
`npm run lint` passed with the existing voice-page effect warning;
`npm run build -- --webpack` completed successfully (19 static pages);
`git diff --check` passed. The component render test uses the actual components
and preloads Next's CommonJS Link before the test TSX loader. No assertion was
removed to accommodate that loader. These are mocked/helper/render checks,
not browser interaction or live backend/provider acceptance.

## Existing implementation and boundaries

| Step | Implementation and evidence | Acceptance status |
| --- | --- | --- |
| Staff requests information | Project-scoped `POST /v1/projects/{project_id}/claims/{claim_id}/access-links`; `LinkRequest` in `claims/notifications.py` requires channel, expected claim revision, reason and consent reference | Implemented; frontend mocked requests tested |
| Claim/customer binding | Grant stores claim/project/generation and hashes its random token; destination is the claim's registered contact phone, not editable form contact data | Backend statically verified; live isolation needs designated test DB |
| Delivery | `claims/notification_jobs.py` builds `{CUSTOMER_PUBLIC_ORIGIN}/claims/access#token=...`; encrypted outbox dispatched by background worker | Implemented; no live dispatch in this task |
| WhatsApp provider | `TwilioMessaging.send` in `claims/messaging.py` posts to `https://api.twilio.com/2010-04-01/Accounts/{AccountSid}/Messages.json`, with approved `ContentSid` and full URL in template variable `1` | Provider code exists; account/template/device receipt unverified |
| Delivery evidence | Signed `POST /v1/webhooks/messaging/twilio?attempt=...`, plus provider lookup; queued/accepted/sent/delivered/read/failed/cancelled/uncertain kept distinct | Frontend status presentation tested; real callbacks unverified |
| Open on phone | `/claims/access` scrubs the fragment into memory and explicitly exchanges at `/v1/customer/access/exchange`; response is `{authenticated:true}` plus customer cookies | Mock exchange/proxy tested; real phone acceptance required |
| Load correct claim | `/claims/current` uses `GET /v1/customer/claim`; no URL claim identifier or staff credential fallback | Implemented; authorization bound in backend to one grant/session |
| Save fields | Customer PATCH field route with expected form/field revisions, idempotency key, CSRF and `X-Claim-Context` | Existing request/conflict tests pass; live DB not exercised here |
| Evidence | Customer POST `/v1/customer/claim/evidence` with raw bytes and requirement/revision query; private authorized download route | Existing binary/proxy tests pass; live scanner/upload acceptance required |
| Review/confirm | GET `/final-review`, POST `/confirm` with current revisions, snapshot digest and `final-intake-accuracy-v1` | Server readiness and customer confirmation implemented; not insurer submission |
| Staff updates | Staff live-snapshot and metadata SSE invalidate/refetch saved form/requirements; review polls server evidence state | Existing event/conflict tests pass; live persistence/SSE acceptance required |

The API intentionally **does not return a raw customer link** in the staff create,
list or resend response. It returns grant/notification metadata. Tokens cannot be
reconstructed from stored grant hashes; encrypted outbox material is short lived.
There is no existing frontend copy-link or `wa.me` contract. Do not expose encrypted
tokens or invent a link retrieval endpoint. Manual sharing would require a separately
agreed backend capability. Configured Twilio delivery is the supported workflow.

Rotation revokes the previous grant and its sessions. Expiration is separate from
revocation. Opening a link consumes it once; an already exchanged link cannot open a
second browser. A customer may resume their existing session in the same browser
until it expires or is revoked. Interrupted exchange may have consumed a token;
retry does not silently substitute some other previously authorized claim.

## Access-request recovery after navigation

`NotificationService.command` scopes keys to the project and fingerprints the
actor, claim, grant, action and validated request body. `create` checks replay
before checking claim revision; `revoke` also checks replay before revoking.
The exact original request can therefore be retried even after the claim changes.
An abort or timeout does not establish that the transaction was rolled back.

The frontend now writes a tab-scoped sessionStorage receipt **before** dispatch:
operation kind, grant ID where needed, channel, original revision, random key and
SHA-256 body fingerprint. The storage key includes API/project/claim and staff
user ID. No token, secret customer URL, authorization credential, reason or consent
text is stored. The latter inputs must be re-entered exactly to recover a request.
Navigation/refresh preserves this receipt. A pending request blocks new create,
resend and revoke operations for this claim in that tab. Mismatched inputs or
unreadable/unavailable storage fail closed rather than generating a fresh key.

GET access-links/notifications returns only the latest 100 metadata records;
neither includes a request key or a command fingerprint. History may help an
operator investigate, but cannot establish which ambiguous command committed.
History refresh therefore does not clear a pending receipt. A successful replay
does. Revision/superseded/cooldown/budget rejections checked after replay lookup
also clear it; auth, unknown failures and idempotency conflicts retain it.

This mitigates same-tab navigation/refresh retries, not exactly-once delivery.
Closing/clearing the tab, another tab/browser/device or legacy memory-only
requests are outside this receipt's lifetime. The backend has no command-by-key
lookup endpoint. If inputs or the receipt are lost, stop and have an authorized
operator investigate history/provider evidence before issuing a new request.
Other existing form/review/call operations retain their existing revision and
idempotency checks; this change does not add durable receipts to all commands.

Controlled acceptance should additionally interrupt each create/resend/revoke
response, navigate away and back, and refresh. Expect the recovery panel, disabled
new-operation controls and the same request body/revision/key on retry. Changed
reason/consent must not send a request. Test denied/corrupt tab storage, 401/403,
409 revision vs idempotency errors, and account/project changes. Use synthetic
claims and mocked delivery; do not send messages merely to exercise recovery.

## Compatibility review at d4670d8

- Staff field updates use PATCH, customer attestations use POST `/attestations`;
  both send form/field revisions and idempotency keys. Customer writes also send
  CSRF and `X-Claim-Context`. Domain-only staff 409 snapshots update dirty-field
  suggestions; only a canonical live GET replaces watermark/permissions.
- Field applicability now mirrors `form_engine.condition_value`: pending,
  needs-correction and not-applicable controller values are unknown, even when
  their stored value equals the condition. Unknown applicability disables edits
  and document uploads. Awaiting confirmation is still a valid controller value,
  matching the backend; it is not labelled confirmed by the frontend.
- Evidence stays raw bytes, not multipart. Replacements include `replaces_id`;
  scanning and operator acceptance remain separate. Downloads are authorized API
  requests. Mutation/download cancellation now propagates on form/review unmount;
  file reading/hash work checks cancellation before upload dispatch.
- Final accuracy confirmation uses digest, claim/form revisions and the backend
  text version. Business transitions use their own staff endpoint and revision.
  A completed business record can make confirmations/exports historical. Neither
  customer confirmation nor business completion means insurer submission.
- Ordinary requests retain the 30-second deadline. SSE remains a separate
  metadata-only stream: claim events invalidate/refetch snapshots, resync resets
  the stream, access expiry clears claim content, and unmount aborts the stream.
  Form, review and access-history refreshes now discard obsolete failures as
  well as obsolete successes. A late old 401 cannot clear a newer valid snapshot;
  a current authorization failure still propagates to the existing denial UI.
- The integrated Sarvam settings and voice capture/watchdog behavior were
  inspected and their frontend tests are included. No provider/runtime changes
  were made in this compatibility pass.

The helper tests mock API responses using the inspected backend envelopes. They
do not establish live authorization, database persistence, scanner behavior,
Twilio callbacks or browser/mobile interaction. A listener on local port 8000
was found during inspection, but no designated synthetic acceptance claim or
provider-disabled configuration was established. No live workflow was exercised.

## Configuration supplied by Person 1

Use an approved synthetic database already at the required tracked schema and a
controlled recipient. Do not run migrations against a normal development database
just to perform this checklist. Use this integration worktree's environment, whose
editable packages refer to this checkout, rather than the original checkout's venv.

Required configuration names, with values deliberately omitted:

| Purpose | Names and requirements |
| --- | --- |
| API/staff access | `DATABASE_URL`, `AUTH_JWT_SECRET`, `CORS_ORIGINS`; CORS must permit the operator dashboard origin |
| Customer session | `CUSTOMER_PUBLIC_ORIGIN` is the exact public HTTPS **dashboard** origin, without a path; `CUSTOMER_COOKIE_SECURE=true` for a phone; `CUSTOMER_LINK_SECONDS`, `CUSTOMER_SESSION_SECONDS` set the lifetimes |
| Frontend proxy | Server-only `CUSTOMER_API_BASE_URL` points to this API; `NEXT_PUBLIC_API_BASE_URL` is the staff API URL and is public, never a credential |
| Outbox protection | `MESSAGING_KEYS` (JSON key-ID to Fernet secret), `MESSAGING_KEY_ID`; keys must be independently managed, not staff JWT secrets |
| Activation | `MESSAGING_ENABLED`, `MESSAGING_PROVIDER=twilio`, `MESSAGING_CHANNELS` including `whatsapp`; default activation is false |
| Recipient and cost policy | `MESSAGING_DESTINATIONS`, `MESSAGING_ALLOWED_COUNTRIES`, `MESSAGING_RESERVE_MICROUNITS`, `MESSAGING_DAILY_BUDGET_MICROUNITS`, `MESSAGING_CHANNEL_BUDGET_MICROUNITS`; registered recipient must be authorized and budgets sufficient |
| Twilio account | `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, `TWILIO_AUTH_TOKEN` |
| WhatsApp | `TWILIO_WHATSAPP_SENDER`, `TWILIO_WHATSAPP_CONTENT_SID`; approved sender/business account/template and language, with template variable `1` accepting the full secure URL |
| Status callbacks | `MESSAGING_CALLBACK_URL` is the canonical public HTTPS API callback URL ending `/v1/webhooks/messaging/twilio`; no preexisting query or fragment; signatures use that exact URL plus the attempt query |
| Retry/observation | `MESSAGING_COOLDOWN_SECONDS`, `MESSAGING_MAX_ATTEMPTS`, `MESSAGING_DELIVERY_SECONDS` |
| Document scanning | `CLAIM_SCANNER_HOST`, `CLAIM_SCANNER_PORT`, `CLAIM_SCANNER_TIMEOUT_SECONDS`; supply these in the service process environment (`EvidenceSettings` has no `.env` loader); missing scanner stays unavailable, never clean |

See `docs/insurance-claims-m4-m5.md` and `docs/insurance-claims-m6-m7.md` for
backend configuration and privacy details. Real WhatsApp requires a supported,
approved Twilio/WhatsApp setup; this task did not verify credentials, business
approval, account funding, sender or template configuration.

Do not enable telephony, recording or transcription to test this form workflow.

## Exact local startup commands

Use separate PowerShell terminals. These commands assume dependencies and the
approved test database/configuration are already prepared. Use free ports; do not
replace or duplicate existing services. No services are started by this document.

API, from this integration worktree:

```powershell
Set-Location 'C:\Users\risha\AppData\Local\Xymphony-Voice\worktrees\claims-frontend-integration'
& '.\.venv\Scripts\python.exe' -m uvicorn xymphony_api.main:app --host 127.0.0.1 --port 8002
```

Dashboard, from the same checkout (development is intentional so its public API
configuration is compiled with these values):

```powershell
Set-Location 'C:\Users\risha\AppData\Local\Xymphony-Voice\worktrees\claims-frontend-integration\apps\dashboard'
$env:NEXT_PUBLIC_API_BASE_URL = 'http://127.0.0.1:8002'
$env:CUSTOMER_API_BASE_URL = 'http://127.0.0.1:8002'
npm run dev -- --webpack --hostname 127.0.0.1 --port 3002
```

For controlled **actual** sending only, after Person 1 has verified pending work,
activation, recipient consent, keys, budgets and provider setup, the existing
background sender command is:

```powershell
Set-Location 'C:\Users\risha\AppData\Local\Xymphony-Voice\worktrees\claims-frontend-integration'
& '.\.venv\Scripts\python.exe' -m xymphony_runtime_worker.background
```

Do not start this sender during mocked checks. It can process other pending jobs;
it is not required just to render the frontend. Use approved TLS routing to expose
the dashboard on `CUSTOMER_PUBLIC_ORIGIN` and the API on its callback URL. The
phone's `127.0.0.1` points to the phone, not this Windows computer. Plain HTTP on
a LAN IP fails the current secure-cookie/origin policy. Do not turn that policy
off for phone testing. Same-origin customer requests go through the dashboard
proxy to loopback API; the phone does not need direct access to API port 8002.

## Phone acceptance procedure and expected results

1. Open the operator dashboard at `http://127.0.0.1:3002`; sign in using an
   approved staff test account/project. Open Claim management and identify a
   synthetic claim or register one with fictional requester information and the
   **controlled recipient's** authorized E.164 number. Registration is separate
   from initiating a phone call. Record the claim reference.
2. Open that claim. In **Request customer information**, choose WhatsApp, enter
   a reason and the recorded consent reference. Submit once. Expected: real
   server grant metadata and notification state appear. A disabled pending
   control prevents double submission. A network retry reuses its original
   request/body/key. After navigation or refresh, use the pending-request panel
   and re-enter the original reason/consent; new operations remain blocked.
3. Observe notification history: queued means waiting; accepted/sent is not
   delivery. With the authorized sender running, inspect actual device receipt
   and the authenticated callback history. Expected delivered/read only when
   the provider reports it. If status is uncertain, do not blindly resend.
4. Tap the link in WhatsApp on the controlled phone. Expected: HTTPS
   `/claims/access`, no staff login; token fragment disappears from the address
   bar. Tap **Open my claim**. Expected: `/claims/current` shows the reference
   recorded in step 1, not another claim. Do not copy the private link into logs,
   screenshots, analytics or bug reports.
5. At widths 320, 375 and 430 CSS pixels, and on actual iOS Safari/Android Chrome
   where available, inspect labels, phone/date keyboards, long descriptions,
   status text, buttons and file controls. Expected: no horizontal page scroll;
   controls remain readable/tappable; staff navigation is absent.
6. Change a customer-editable field and tap **Save field**. Expected: server
   success only after a successful response. Reload the phone page and the staff
   page; both show the saved value. Leave a different field dirty and update it
   from staff: expected preserved local draft with explicit conflict resolution,
   not silent overwrite. Invalid server values show field-level validation.
7. Open Requirements then **Open documents and final review**. Upload a harmless,
   valid PDF/PNG/JPEG up to 5 MiB to a named document requirement. Expected: the
   same claim's evidence record, separate scan/review states, and staff access
   to that evidence. An infected/unavailable scan or pending operator review
   must not show the requirement complete. Test empty, oversized and invalid
   files; expect actionable errors, never fake success. Rename files using the
   backend's allowed simple filename characters if necessary.
8. Review saved values. Customer field attestation does not replace required
   operator review. Have authorized staff review required fields/documents in
   the same test claim, then wait for customer review/requirements to refresh.
   Missing information, dirty edits and stale revisions must block final
   confirmation as prescribed by the backend.
9. When eligible, check the accuracy statement and select **Confirm reviewed
   revision** once. Expected: persisted current-revision confirmation, not an
   insurer submission or business completion. Reload both clients and verify
   confirmation and requirements from the backend. Authorized PDF generation
   and download remain separate operations; historical revisions stay labelled.
10. Reopen the same used link: expected generic unavailable/already-used guidance,
    with same-browser Resume as an explicit separate option. Try an invalid
    synthetic fragment; no claim data should appear. For expiry use a short
    allowed lifetime on a newly issued **test** grant, then wait; do not edit DB
    timestamps. Revoke from staff and retry: the customer must lose access and
    existing content must clear. Rotation must invalidate the old session/link.
11. For isolation, use two designated test claims/customer browser profiles.
    Customer URLs do not accept an arbitrary claim ID. An old tab attempting a
    write after switching the cookie to the other claim must receive the
    backend's context rejection; no write may land on that other claim. A
    customer cookie alone must not authorize staff project routes.
12. Simulate a browser connection interruption: retry retains inputs while safe,
    save failure never claims persistence, SSE reconnect refetches canonical
    data. An ambiguous link exchange might have consumed the token; use the
    existing session only if the displayed reference matches, otherwise ask for
    a replacement link. Never infer the intended claim from an old cookie.

## Troubleshooting

- `auth_not_configured`: Person 1 must configure staff auth for the intended API.
- `customer_access_unavailable`: check exact HTTPS public dashboard origin and
  secure cookies, plus proxy target; do not add staff-token fallback.
- `customer_origin_invalid`: browser Origin must equal `CUSTOMER_PUBLIC_ORIGIN`.
- Invalid/expired/revoked/used access: generic failure is intentional. Request a
  replacement; do not reconstruct tokens or disable expiration.
- Link remains queued: verify the background sender and its job/DB access. The
  frontend cannot deliver the message itself.
- Messaging policy/budget/encryption errors: inspect the named configuration
  with Person 1 without exposing secrets. Do not repeatedly create new requests.
- Accepted but no receipt: check Twilio/provider evidence, approved WhatsApp
  template/full-URL variable and callback reachability/signature configuration.
- Scanner unavailable: configure real scanning; upload success is not acceptance.
- Confirmation blocked: resolve backend blockers/operator review and reload the
  current saved revision; do not force a completed status in the browser.

## Automated checks and remaining evidence

From `apps/dashboard`:

```powershell
node --experimental-strip-types --test app/lib/claim*.test.mjs app/lib/call-history.test.mjs app/lib/handoff-state.test.mjs
npm exec tsc -- --noEmit --incremental false
npm run lint
npm run build -- --webpack
```

From the worktree root: `git diff --check`.
Tests mock network and provider outcomes; they do not prove database durability,
actual authorization enforcement, real scanner results, device delivery, callback
reachability or full phone interactions. Existing backend integration evidence
is in `tests/integration/claims/test_customer_delivery.py` and
`test_review_evidence.py`; these require a designated disposable test DB and
were not run as part of this frontend task. No real WhatsApp message was sent.

Validation on 2026-10-22: 63 frontend tests passed; TypeScript and the webpack
production build passed; full ESLint had zero errors and the existing warning at
`app/agents/[id]/voice/page.tsx:110`. A temporary local frontend launch for browser
checks was rejected before process creation by the tool's automatic approval
check with the reason `blocked by policy`. Browser/mobile acceptance therefore
remains unverified; compilation is not evidence of phone end-to-end success.

Latest compatibility validation at `d4670d8` (2026-10-22):

- `node --experimental-strip-types --test --test-reporter=spec app/lib/*.test.mjs`:
  80 passed, zero failed/skipped. Includes link recovery through recreated storage
  wrappers, changed-input blocking, create/rotate/revoke replay, deadlines,
  storage denial/corruption, actor/project scope, conditional form applicability,
  download cancellation and obsolete snapshot failures. All network outcomes in
  these tests are mocked; they do not establish browser interactions or live DB
  enforcement. Node emits existing module-type/experimental mock-timer warnings.
- `npm exec tsc -- --noEmit --incremental false`: passed.
- `npm run lint`: zero errors, existing `react-hooks/set-state-in-effect`
  warning at `app/agents/[id]/voice/page.tsx:88`. Focused link-management lint
  after the recovery form adjustment also passed without warnings.
- `npm run build -- --webpack`: passed, including compilation, TypeScript,
  static page generation and build traces.
- `git diff --check`: passed. No services, database operations, messages,
  calls or provider requests were initiated. Live backend, browser, phone,
  scanner and delivery acceptance remain unverified in this pass.
