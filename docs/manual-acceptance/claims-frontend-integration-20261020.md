# Person 2 claims frontend integration checkpoint

Base: published `origin/main` at `40dfaffc4031f0a309263f6c81e0796e4182f877`.
This checklist is preparation, not evidence that real-call acceptance passed.
The original prototype and uncommitted work remain in the original checkout.
Integration uses the newer backend's canonical snapshots, not prototype events.

## Access and routes

- `/` remains the existing authenticated Overview. No homepage redirect added.
- `/claim-management`: authenticated, project-scoped staff records and minimal
  registration. This is not a list of claims owned by the current customer.
- `/claim-management/{claimId}`: staff form, requirements, review, call requests,
  secure-link delivery and existing call-history components.
- `/claims/access`: existing single-use link exchange and recovery instructions.
- `/claims/current` and `/insurance-claims`: customer form for the one claim
  authorized by the HttpOnly customer session. No staff-token fallback.
- `/insurance-claims/new`: explains operator registration and secure access.
  Customer self-registration and a customer-wide claims list have no API yet.
- `/claim-supervision`: existing owner/admin monitoring and handoff queue.

## Contract map

Staff base is `/v1/projects/{selectedProjectId}/claims`; customer base is the
existing same-origin `/v1/customer/claim` proxy. Staff requests use the existing
bearer authentication. Customer writes use cookies, CSRF and X-Claim-Context.

| Workflow | Existing operation | Frontend behavior |
| --- | --- | --- |
| Staff records/intake | GET/POST staff base; GET staff base/{id} | Paged real records; name, E.164 phone and assistance preference; no call implied |
| Staff permissions | GET /v1/projects/{id}/memberships | Existing roles control registration and link-management presentation; server remains authoritative |
| Saved form/recovery | GET staff claim/live-snapshot; GET customer base | Canonical field revisions, schema, requirements and progress |
| Live changes | GET claim/events with Last-Event-ID | Validate ClaimChanged v1 metadata and claim identity; refetch snapshot on change/gap/resync; reconnect; stop on expired/denied access |
| Field correction | PATCH claim/form/fields/{field} | Expected form/field revisions and idempotency key; preserve dirty drafts/conflicts |
| Field accuracy | POST customer claim/attestations; POST staff claim/form/fields/{field}/confirm | Customer attestation and permitted operator review remain distinct |
| Agent setup | Existing agent/version create, patch and publish operations | Preserve intelligence policy/primary-model override and tool bindings; enable built-in propose_claim_fields; publish errors are real failures |
| Calls | GET/POST staff claim/calls | Published version, contact-consent reference and operator authorization; backend state only; retry_enabled=false |
| Call controls | POST calls/{id}/cancel or /reschedule | expected_revision, reason; schedule adds aware instant and IANA timezone; no invented expected_request_revision |
| Secure links | GET/POST claim/access-links; POST access-links/{id}/revoke or /resend; GET notifications | Existing recipient/policy, rotation and delivery states; queued/accepted never means delivered |
| Review | GET claim/final-review; POST customer claim/confirm | Backend blockers, digest, expected claim/form revisions, explicit customer confirmation |
| Evidence | POST claim/evidence with query metadata and raw bytes | PDF/PNG/JPEG, nonempty up to 5 MiB; preserve scan/review states; no fake upload percentage |
| Document decisions | Existing evidence/{id}/review and /rescan | Only server-permitted controls; unavailable scanner is not clean |
| PDF | POST claim/exports; GET exports/{id}/download | Current confirmed/ready server snapshot required for generation; authorized ready PDF bytes; historical exports labelled |
| Saved print | Browser print on Review | Saved values and requirement statuses only; explicitly draft/unconfirmed where applicable; no submission receipt implied |
| Call artifacts | Existing call-history, transcript, analyses and recording routes | Existing consent, availability, retention and role checks; runtime text is not audio transcription |
| Human assistance | Existing supervision/handoff operations | Retain pending/provider accepted/human joined/AI yielded distinctions; release never claims return to AI |

Edits and new operation receipts are kept in component memory, not used as
browser-storage persistence. Save fields before leaving. An ambiguous mutation
retry in the same mounted screen reuses its original body and idempotency key.
After reloading, inspect saved records/history before issuing a new operation.

## Safe automated checks

Run from `apps/dashboard` in the integration worktree:

```powershell
node --experimental-strip-types --test app/lib/claim*.test.mjs app/lib/call-history.test.mjs app/lib/handoff-state.test.mjs
npm exec next -- typegen
npm exec tsc -- --noEmit --incremental false
npm run lint
npm run build -- --webpack
```

From its repository root run `git diff --check`. Tests mock fetch, cookies,
browser storage and download resources; no backend database or providers run.
The existing Node module-type warning is not a test failure. Do not change the
package type merely to suppress it.

## Local backend acceptance — not executed by this task

Person 1 must first designate a synthetic acceptance database and safe service
configuration. Do not point these tests at the normal development database.
Do not blindly run `scripts/acceptance-20261019.py`: launcher modes can migrate
or write admission/worker state. No migrations or launcher were run here.

1. With an approved local API already running, configure the dashboard's
   existing NEXT_PUBLIC_API_BASE_URL and CUSTOMER_API_BASE_URL consistently.
   Do not put secret provider configuration in NEXT_PUBLIC variables.
2. From this worktree's `apps/dashboard`, run
   `npm run dev -- --hostname 127.0.0.1 --port 3001` if that port is free.
   This checklist does not start services or assume another machine's localhost.
3. Sign in through the existing staff login/project context; inspect records,
   empty/error states and read-only viewer behavior at desktop and 375px width.
4. Only on the designated acceptance DB, register synthetic intake, resume it,
   correct fields and verify reload returns persisted values. Exercise 409
   conflicts with a second approved test client; keep a dirty field visible.
5. Disconnect/reconnect SSE and verify a canonical snapshot restores the latest
   state without regressing revisions. Test expired customer access and denied
   project membership without weakening authorization.
6. Use an already provisioned synthetic customer link to verify exchange,
   attestation, review blockers, operator-only redaction and claim isolation.
   Staff authentication alone must not open a customer claim.
7. With explicit permission for acceptance DB writes, upload synthetic evidence;
   verify unavailable/rejected/clean/accepted remain distinct. Confirm only an
   eligible saved revision, generate/download a real backend PDF and inspect
   multiple printed pages. Test 401/403/409/422/503 recovery.

Steps 4–7 write application data and require separate approval/configuration;
they are not authorized or performed as part of this code-only integration.

## External actions remain restricted

Do not click call submission, link queue/resend, recording-consent actions,
artifact retries or supervisor join/reconcile controls against live providers
for this checkpoint. These can trigger real calls, delivery or provider work.
Use mocked responses until Person 1 explicitly authorizes external acceptance.

Person 1 must provide authorized trunk/caller ID/destination/consent and cost
policy; messaging sender/template/delivery policy; scanner setup; shared private
recording storage/Egress permissions; and approved operator mapping as needed.
No public tunnels, audio uploads, recording/transcription gates or paid actions
were enabled here. Acoustic analysis and automatic return to AI are unavailable.

## Remaining decisions and acceptance

1. Decide whether customer-wide My Claims and self-registration are required;
   if so Person 1 must define authenticated ownership/list/create contracts.
   Do not reuse staff project membership as customer claim ownership.
2. Designate the safe acceptance DB and confirm local frontend/API origins.
3. Run browser/mobile, persistence, print/PDF and cross-role acceptance with
   synthetic data before external services are authorized.
4. Complete the remaining real-call, delivery, artifact and takeover campaign
   from the published readiness/final-audit/recording-infrastructure documents.

Frontend unit/mocked tests and a build do not establish M1–M10 acceptance.
M11 remains deferred. The initial checkpoint did not authorize publication;
the subsequent frontend-only publication request authorizes the integration
branch commit and push after the safe checks below pass.

## Frontend audit corrections

- Staff 409 responses contain domain-only claim/form snapshots. They update draft
  suggestions, not the live watermark or permissions; a canonical GET recovers
  current metadata. Failed recovery retains edits and offers Refresh saved claim.
- Out-of-order handoff context requests are ignored after selection/reset/unmount.
  Private call content is scoped to claim/attempt, media/transcript revisions and
  authorization; obsolete transcript, analysis and detail responses are ignored.
- New agent drafts preserve require_knowledge as well as tool/provider/policy data.
- Validation displays the application's sanitized details.errors field locations.
- Completed/cancelled record links open ?view=review; form/review switches retain
  local edits. Review and print include the saved per-field confirmation statuses.
- Secure grants distinguish expired, revoked and exchanged states. Expiration
  schedules a local refresh even if API polling fails; it does not imply revocation.
- Existing staff POST claim/transitions supports explicit ready_for_review and
  completed actions with expected_claim_revision and an idempotency key. Only
  writable staff views expose these controls; dirty/incomplete intake is blocked
  locally and the server additionally checks revisions, roles and active attempts.
  Completion is read-only and needs explicit confirmation in the UI. These business
  transitions change revisions and can supersede customer confirmations/PDFs;
  they neither confirm on the customer's behalf nor submit anything to an insurer.

Lifecycle transitions and publication are not exercised against a real backend
by this correction pass. Customer-wide listing/self-registration still require
new ownership contracts; no such contract is guessed here.

## 2026-10-21 frontend publication verification

The integration branch is `codex/insurance-claims-integration`, based on
`40dfaffc4031f0a309263f6c81e0796e4182f877`. A read-only remote query confirmed
that `main` still points to that base before publication. The original checkout
and its protected untracked migration were not modified.

Checks executed from `apps/dashboard`:

- The documented Node test command above: **51 passed, 0 failed**. Coverage
  includes API response envelopes, customer headers/proxy separation, revision
  conflicts and dirty edits, SSE parsing, controlled out-of-order responses,
  idempotent retries, review status, grant expiration and download cleanup.
  Fetch, browser storage/cookies and downloads are mocked in these tests.
- `npm exec tsc -- --noEmit --incremental false`: passed.
- `npm run lint`: passed with zero errors and the existing warning at
  `app/agents/[id]/voice/page.tsx:110`.
- `npm run build -- --webpack`: passed, including production TypeScript and
  page generation. No dependency installation or manifest changes were needed.
- Repository-root `git diff --check`: passed.

The final review also corrected the operation guard: cancelling business
completion does not acquire the lock, and both customer and staff claim forms
own a guard shared with their review panel. A regression test covers cancelled
acquisition and subsequent availability. Document decisions are visibly disabled
for stale review revisions or another pending form/review operation. Link history
has an initial loading state and an explicit refresh action.

Safe checks against the existing local application:

- `/insurance-claims/new` rendered its secure-access instructions and Resume link.
- Resume opened `/insurance-claims` and displayed **Customer access is not
  configured**, with Retry and Request access controls.
- Opening `/claim-management` without a staff browser session redirected to
  `/login`, which rendered the existing sign-in form.
- API `/v1/health` returned 200 with `database: not_checked`.
- A staff claims GET without credentials returned 503 `auth_not_configured`.
- The customer proxy GET returned 503 `customer_access_unavailable`.

These are backend configuration blockers for authenticated browser acceptance.
No login credentials were supplied, and no claim was created, changed or sent.
Database-backed acceptance, actual SSE reconnects, authorized evidence/PDF
operations, mobile claim editing and cross-user isolation remain unverified.
No call, message, recording or provider action was triggered. These limitations
must accompany the publication; compilation does not prove end-to-end behavior.

### Exact frontend publication file set

Paths below are relative to the integration worktree root. The documentation
file is this frontend acceptance/handoff note; all other files are dashboard
source or frontend tests.

```text
apps/dashboard/app/agents/[id]/overview/page.tsx
apps/dashboard/app/claim-management/[claimId]/call-history.tsx
apps/dashboard/app/claim-management/[claimId]/call-requests.tsx
apps/dashboard/app/claim-management/[claimId]/claim-workspace.tsx
apps/dashboard/app/claim-management/[claimId]/link-management.tsx
apps/dashboard/app/claim-management/[claimId]/page.tsx
apps/dashboard/app/claim-management/page.tsx
apps/dashboard/app/claim-supervision/handoff-queue.tsx
apps/dashboard/app/claims/components/claim-form.tsx
apps/dashboard/app/claims/components/final-review.tsx
apps/dashboard/app/components/auth-guard.tsx
apps/dashboard/app/components/dashboard-shell.tsx
apps/dashboard/app/insurance-claims/new/page.tsx
apps/dashboard/app/insurance-claims/page.tsx
apps/dashboard/app/lib/call-history.ts
apps/dashboard/app/lib/claim-async.test.mjs
apps/dashboard/app/lib/claim-download.ts
apps/dashboard/app/lib/claim-operation.test.mjs
apps/dashboard/app/lib/claim-operation.ts
apps/dashboard/app/lib/claim-request-guard.ts
apps/dashboard/app/lib/claim-workflow.test.mjs
apps/dashboard/app/lib/claim-workflow.ts
apps/dashboard/app/lib/claims-api.test.mjs
apps/dashboard/app/lib/claims-state.ts
apps/dashboard/app/lib/claims.ts
apps/dashboard/app/login/page.tsx
docs/manual-acceptance/claims-frontend-integration-20261020.md
```
