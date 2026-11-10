# Local acceptance evidence — 2026-11-02

## Decision and scope

**PARTIALLY READY.** Local customer/staff intake and offline regression checks
are verified as described below. Live voice, physical microphone/speaker,
Twilio delivery and an operational durable synthetic submission have **not**
been performed or approved. This report does not assert production readiness.
The original dated acceptance guides remain the detailed live-test procedures.

Baseline: detached `ac97b37c66188424d966409fcee4769d8acc2c40` in
`C:\Users\risha\AppData\Local\Xymphony-Voice\worktrees\voice-claim-acceptance`.
No branch/history changes, staging, commits or pushes are part of this run.
The original OneDrive checkout and previous integration worktree are excluded
from development, dependency installation and service execution.

## Implementation manifest

| Capability | Source of truth | Evidence / remaining acceptance |
| --- | --- | --- |
| Agents, published immutable versions, tools, hybrid RAG | `apps/api`, shared runtime/providers/tools/rag packages | Unit/API tests; no live knowledge/provider conversation this run |
| Sessions, runtime turns, workflows, deployments, evaluations | API services, runtime worker, contracts | Unit and selected API integration; not a claim of every product workflow being browser tested |
| Staff claim registration and inspection | `/v1/projects/{project_id}/claims`, `app/claim-management` | Browser staff login/list/detail and persisted customer correction visible |
| One-claim customer access | customer access routes, proxy, `AccessSettings` | Synthetic grant exchange, cookie-authorized load, refresh, CSRF save; isolation/revocation/expiry also tested offline |
| Fields, applicability, revisions and provenance | claims service/form engine, canonical snapshots, SSE | Unit/integration; browser saved correction and validation failure |
| Requirements and final review | review/evidence routes and `FinalReview` | Browser incomplete/conditional guards and saved-value review; offline confirmation/export/history tests |
| Customer browser voice | customer `/voice-token`, `/voice`, `/voice/messages`, `/voice-stop`, `/voice-end`; `CustomerConversation`, `VoiceSession` | Implemented and offline tested; live session and physical I/O **not tested** |
| Extraction, contextual turns, interruption, admission and teardown | runtime bridge, claim tool, AssemblyAI/Groq/Sarvam adapters | Fake-provider unit/integration/reliability evidence; no acoustic or vendor cleanup claim |
| Explicit platform intake submission | customer `/submit`, immutable review snapshot | Offline ASGI/transaction tests only; operational durable acceptance **requires approval**; never insurer filing |
| Calls, secure-link delivery, media, supervisor/handoff | existing gated telephony/messaging/media workers and routes | Mocked integration tests; no carrier, SMS, WhatsApp, egress, STT upload or human takeover performed |
| Durable background work | PostgreSQL `background_jobs`, process/assignment leases | Local worker health and leases; no Redis/ARQ dependency in the current implementation |

Automatic agent selection/link delivery is not inferred from a registration
preference. Existing operator configuration, published-version mapping and
consent are still required. Missing credentials are not replaced with fake
production providers.

## Isolated environment and database

- Python 3.13.6; new worktree-local `.venv`; all eight editable workspace
  packages point at this acceptance worktree.
- Locked install: `py -3.13 -m uv sync --locked --python 3.13 --link-mode copy`
  with `UV_PROJECT_ENVIRONMENT` set to this worktree's `.venv`.
- Dashboard: `npm ci --prefer-offline --no-audit --no-fund`; the existing
  bundled Node 24.22.1 is used for checks and service startup. The system Node
  22.20 produced an engine warning; no dependency version was changed.
- An ignored local `.env` selects only the dedicated acceptance database,
  loopback frontend origins and disabled external-action gates. It contains
  no real provider credential. API signing material is generated transiently
  for its process, not written into tracked files.
- Healthy existing PostgreSQL/pgvector container, host `127.0.0.1:5433`.
  The designated `xymphony_test_acceptance_20261019` did not exist. It was
  created empty, verified to have zero public tables, then migrated with
  `.venv\Scripts\python.exe -B scripts/acceptance-20261019.py migrate`.
  Final revision: `0037_claim_handoffs`, 85 public tables.
- Existing development database `xymphony` remains at
  `0030_response_feedback`; it was not migrated or seeded.
- Claims integration creates fresh retained `xymphony_test_claims_*` databases
  using its existing guarded fixture. No existing generic `xymphony_test`
  database was truncated. The generic parent fixture requires exactly that
  existing name and truncates data, so it was not run against existing data.
- Reliability used a new empty `xymphony_test_voice_reliability_9efc23d4be17`,
  explicitly migrated to `0037_claim_handoffs` before its 18 tests.
- Browser harness created a separate retained synthetic claims database, not
  the development DB. It is intentionally not connected to a send worker.
  Restarting the harness creates a new retained fixture/one-use grant; it does
  not delete the earlier fixture database.
- Redis was not installed or started: current `production-architecture.md`,
  manifests and workers implement durable jobs/admission in PostgreSQL.

## Running services and repeatable commands

Commands run from this worktree only, using its Python and the bundled Node.
All new application listeners bind `127.0.0.1`. No tunnel was created and no
existing unrelated listener/container mapping was changed.

| Process | Command / address | Result |
| --- | --- | --- |
| API | `.venv\Scripts\python.exe -B scripts/acceptance-20261019.py api`, port 8000 | `/v1/health` and `/v1/ready`: 200; OpenAPI: 200, 147 paths |
| Voice dispatcher | `.venv\Scripts\python.exe -B scripts/acceptance-20261019.py voice` | Healthy active lease, gates disabled, no room created |
| Background worker | `.venv\Scripts\python.exe -B scripts/acceptance-20261019.py background` | Healthy active lease, zero queued/running jobs in designated DB |
| Production dashboard | `node .next/standalone/server.js`, `HOSTNAME=127.0.0.1`, `PORT=3000` | HTTP 200; API upstream 8000 |
| Synthetic fixture API | `.venv\Scripts\python.exe -B tests/manual/claims_browser_server.py`, port 8002 | Fresh isolated synthetic DB and one-use customer link |
| Browser-test dashboard | `npm run dev -- --webpack --hostname 127.0.0.1 --port 3002` | API base `http://localhost:8002`; customer proxy `http://127.0.0.1:8002` |

For the production standalone output, copy `.next/static` into
`.next/standalone/.next/static` and `public` into `.next/standalone/public`
after building, before starting its server. On Windows stop this identified
acceptance server before rebuilding: its working directory locks
`.next/standalone` and otherwise causes `EBUSY`. The port-3002 dashboard can
stay available. Do not stop unrelated processes because a port is occupied.

The first background start exited with a redacted `RuntimeError`. A bounded
12-second diagnostic run completed cleanly; the subsequent normal dispatcher
has a healthy lease. The original exception was not reproduced, so this is
recorded as a startup incident, not a diagnosed/fixed application bug. Remote
provider cleanup was not involved or proved.

## Configuration checklist and gates

| Area | Required configuration | Current acceptance profile |
| --- | --- | --- |
| Database | `DATABASE_URL`, PostgreSQL + vector, correct migration head | Dedicated local DB verified |
| API/auth | `AUTH_JWT_SECRET`, `XYMPHONY_ENV`, `CORS_ORIGINS` | Local development; transient signing key; loopback origins |
| Dashboard | `NEXT_PUBLIC_API_BASE_URL`, server-side `CUSTOMER_API_BASE_URL` | Distinct 8000 production and 8002 fixture upstreams |
| Customer security | `CUSTOMER_PUBLIC_ORIGIN`, `CUSTOMER_COOKIE_SECURE`, one-claim grants/cookies and CSRF | HTTP cookie exception limited to localhost/development; use `localhost` consistently in browser |
| Customer voice selection | `CUSTOMER_VOICE_VERSIONS` project-ID to published-version-ID mapping | Empty; no published fixture agent configured |
| LiveKit | `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, approved reachable deployment | Absent from acceptance configuration; no live probe |
| STT | `ASSEMBLYAI_API_KEY`, supported model; `ASSEMBLYAI_SESSION_STARTS_PER_MINUTE`, `ASSEMBLYAI_SESSION_START_SCOPE` | Key absent; limit 5, shared scope `server` |
| LLM | `GROQ_API_KEY`, enabled provider and exact supported agent model | Key absent; live provider list empty |
| TTS | `SARVAM_API_KEY`, published Sarvam/Bulbul binding | Key absent; not validated against vendor |
| Messaging | Twilio account/auth credentials, approved sender/template, messaging encryption keys, destination/country allowlist, budgets and explicit consent | Real credentials absent; messaging disabled; harness uses only synthetic encryption material and never sends |
| Telephony | trunk/caller configuration, destinations, country/time/budget policy and consent | Disabled; no call requested |
| Evidence | permitted PDF/PNG/JPEG, bounded size/count, `CLAIM_SCANNER_HOST`/port for real malware scan | Validation tested; no real ClamAV configured; scanner unavailable must not imply clean |
| Recording/STT upload | private `CLAIM_MEDIA_ROOT`, egress path/settings, consent, retention; separate STT authorization | Gates disabled; no real recording or upload |
| Workers | PostgreSQL job/process leases, heartbeat and health commands | Local process health and empty queue verified |

Supply missing provider credentials only through the ignored acceptance-local
configuration or process environment, never in chat, source, screenshots or
logs. Do not copy the original checkout's environment. Do not turn gates on
merely to test whether a credential works.

## Defects corrected

1. Claims/rollback test settings inherited local `.env` and dotenv-populated
   process variables. Safe `VOICE_ENABLED=false` caused mocked telephony/media
   setup failures; local CORS and missing JWT also affected offline API checks.
   Test fixtures now explicitly choose their synthetic signing/voice/CORS
   configuration, ignore `.env`, and pass matching CORS to app construction.
   Bootstrap composition explicitly uses a non-routable synthetic LiveKit
   configuration with fake media/STT/LLM/TTS. Real application gates unchanged.
2. Customer form/review overflowed at 375/390px due to intrinsic minimum width,
   long claim references and file input width. Scoped container wrapping and
   bounded file inputs remove horizontal overflow without hiding content.
3. Conversation and review siblings shared the claim UUID as a React key.
   Entering review triggered duplicate-key console errors. Their keys are now
   namespaced, retaining conversation identity across tab changes and replacing
   claim-specific children when the claim changes.
4. Two existing unit-test import-order lint failures were sorted; the touched
   handlers test was formatted. No provider/runtime production logic changed.

New regressions exercise both synthetic settings fixtures under a deliberately
disabled dotenv/process profile and render the actual ClaimForm parent tree
to check sibling identity across form/review and claim changes. Responsive
regression evidence is a browser measurement, not a CSS-class snapshot test.

## Automated results from this run

Run Python commands with `.venv\Scripts\python.exe -B`; frontend commands from
`apps/dashboard` with the existing Node 24 runtime first on PATH.

| Command | Final result |
| --- | --- |
| `-m pytest tests/unit -q -p no:cacheprovider --tb=short --show-capture=no` | 1,139 passed; 2 deprecation warnings |
| `-m pytest tests/integration/claims -q -p no:cacheprovider --tb=short --show-capture=no` | 225 passed; 28 warnings; retained fresh databases |
| `-m pytest tests/reliability -q -p no:cacheprovider --tb=short --show-capture=no` with explicit isolated URL | 18 passed; 1 warning |
| `-m pytest tests/unit/api/test_claim_fixture_configuration.py tests/acceptance/test_post_call_persistence.py tests/acceptance/test_claims_review_checkpoint.py -q -p no:cacheprovider --tb=short --show-capture=no` | 32 passed; 11 warnings; outer SQL rollback, mocked external transports |
| `node --test app/lib/*.test.mjs` | 87 passed; includes new parent-key regression; Node module-type warnings retained |
| `npm exec next -- typegen` then `npm exec tsc -- --noEmit --incremental false` | Passed; clean checkout initially lacked generated `LayoutProps` types |
| `npm run lint` | 0 errors; existing agent voice page effect warning at line 88 |
| `npm run build -- --webpack` | Passed, 19 static pages plus dynamic routes; one intermediate build failed with the identified Windows standalone directory lock |
| `-m mypy --no-incremental` | Passed, 237 source files |
| `-m ruff check apps/api/src apps/runtime-worker/src packages tests --output-format concise` | Passed after scoped import corrections |
| `-m ruff format --check` on the six touched Python files | Passed |
| Broad `ruff format --check --output-format concise apps/api/src apps/runtime-worker/src packages tests` | **Not clean:** 37 untouched existing files would reformat; no blanket style rewrite performed |
| `git diff --check` | Passed after removing documentation trailing whitespace |

Counts overlap: the two new fixture tests occur in both the unit and 32-test
acceptance command. Do not sum table rows as unique tests. The initial full
claims run had 32 failures/36 errors; after the fixture correction it narrowed
to two failures (CORS/bootstrap), then the final 225-test run passed. Intermediate
rollback-wrapper auth failures were corrected with a synthetic signing key.
No assertions were removed and no tests were disabled to obtain these results.

## Browser evidence and boundaries

Automated with the normal customer pages and the documented loopback harness:

- Fixture link -> `/claims/access` -> deliberate **Open my claim** ->
  cookie-authorized `/claims/current`: succeeded. Raw one-use token is never
  included in this report; fragment is scrubbed by the access flow.
- Customer microphone remained off. No Start Claim, real call, real message,
  audio upload or final submission was clicked.
- Incident-location correction saved through the real API; full reload and a
  new same-browser tab retained authentication and the canonical saved value.
- Invalid E.164 value produced a backend schema-validation error; successful
  data was retained. Review showed the saved value and explicit field statuses.
- Conditional police-report upload was disabled while applicability was
  unknown. Missing/unconfirmed fields blocked confirmation/export/submission.
- Staff login with the documented disposable harness account succeeded.
  Overview, claim list, detail, revision-backed customer correction, call
  configuration and access-grant history rendered. Call action stayed disabled
  without an agent and consent. Queued notification was not represented as
  delivered; no send worker was attached to the fixture database.
- Customer review measured at 375x812, 390x844, 768x1024, 1366x768 and 1920x1080
  had document widths no larger than their viewport after the layout fix.
  Staff detail was inspected at desktop width; mobile staff controls were not
  independently dimension-verified. No exhaustive accessibility certification.
- A fresh customer page entering review emitted no duplicate-key error after
  the key correction. Earlier console warnings are retained as defect evidence.

Screenshots are local ignored artifacts under `.venv/acceptance-evidence/`:
`customer-review-mobile.jpg` and `staff-claim-desktop.jpg`. They contain only
synthetic fixture data. They are evidence of rendering, not of live voice.

Browser-negative cross-customer/expired/revoked workflows were not all repeated
interactively. Their assertions are in the isolated API tests. Browser print,
real PDF download from a completed operational claim, production cookie/TLS,
physical keyboard/device accessibility and live SSE loss/reconnect under a
network outage remain separate manual acceptance items.

## Live acceptance plan — not executed, approval required

Credentials and a published synthetic project/version mapping are prerequisites.
Do not enable recording, telephony, transcription upload or messaging for voice
testing. Use only the dedicated acceptance DB and a synthetic customer grant.

Proposed bounded voice pilot: one browser session, at most two minutes and four
spoken turns, using LiveKit, AssemblyAI STT, Groq and Sarvam Bulbul. No automatic
retry; stop on the first authentication/configuration/rate/cleanup error, wrong
claim mutation, feedback loop, or missing playback. Budget for at most four STT
utterance starts, up to two minutes audio and bounded LLM/TTS usage; the shared
five-starts/minute ledger remains authoritative. Provider billing rates/account
allowances have not been checked, so cost is **not established**: confirm an
account-specific cost estimate/spending ceiling before requesting execution
approval. Persistent cross-utterance STT is not implemented at this checkpoint.

After approval, the user deliberately clicks Start Claim, allows the chosen
microphone and speaks fictional answers/corrections. Check initial response,
form extraction, contextual follow-up and interruption; then pause/resume/end.
Verify database assignments/reservations, worker settlement, actual speaker
playback and remote provider closure/acknowledgement. Local expiration or a
process exit alone does not prove remote closure. Pronunciation/echo require
the user's physical listening confirmation. A larger matrix needs a separately
bounded approved follow-up, not unbounded retries within this pilot.

Twilio remains blocked pending exact approved recipient, sender/template,
message body, count, cost and callback/cleanup plan. The fixture contains a
queued synthetic notification: never start a send worker against that DB.
No public callback tunnel has been created.

Durable submission remains a separate gate: propose one synthetic intake in
the isolated DB, exact reviewed revision, one explicit confirmation/submission,
idempotent replay observation, and preserved audit record. Seek specific user
approval before operational submission. Offline tests with mocks/rollback are
not evidence that this acceptance step was performed.

## Browser handoff

Open `http://localhost:8002/browser-fixture`, select **Open isolated customer
claim**, then **Open my claim**. Use localhost consistently; the dashboard is
on `http://localhost:3002`. A grant is single-use. Refresh the authorized claim
page using the same browser cookie session; do not reopen a consumed link.
The final handoff should leave a fresh unconsumed fixture link for the user.
Claim registration/editing in this harness is synthetic; do not enter real
customer information, start microphone/calls or submit the intake.

General production dashboard: `http://localhost:3000`; it points to the separate
designated acceptance API at `http://127.0.0.1:8000`. Fixture staff credentials
are only for the fixture API/port-3002 dashboard, not for port 3000.

## Preservation and remaining issues

Original checkout: expected nine tracked modifications, 234 untracked files;
protected migration remains untracked. All four recovery stash identities and
the earlier integration worktree must remain unchanged. Final verification is
recorded with Git status; no environment/lockfile/manifests are staged.

Final preservation verification found the original checkout still at `09749fa`
with 9 unstaged tracked modifications, 234 untracked files and no staged files;
its protected migration's SHA256 remained
`88a3213aaab8ee43f52d0fccdf9972bf303e8f7693a649f79495fd22c47d9e7b`.
The previous integration worktree remained clean at `83cf4e4`. The four stash
identities were unchanged. The acceptance worktree has 9 modified tracked and
3 new untracked source/documentation/test files, zero staged files:

```text
apps/dashboard/app/claims/components/claim-form.tsx
apps/dashboard/app/claims/components/final-review.tsx
apps/dashboard/app/lib/claim-form.test.mjs (new)
docs/architecture.md
docs/roadmap.md
docs/manual-acceptance/local-acceptance-20261102.md (new)
tests/acceptance/test_post_call_persistence.py
tests/integration/claims/conftest.py
tests/integration/claims/test_runtime.py
tests/unit/api/test_claim_fixture_configuration.py (new)
tests/unit/runtime/test_runtime_media_bridge_voice_output.py
tests/unit/tools/test_handlers.py
```

No application backend/runtime/provider source, schema/migration, dependency
manifest or lockfile changed. A focused high-confidence scan of tracked diffs
and new source/docs found no private keys, provider key strings or JWTs; this
is not a substitute for a complete security assessment. Conflict-marker scan
found none. The local ignored environment, venv, node_modules, build output and
screenshots are not staged.

The final fresh browser harness database is
`xymphony_test_claims_79c6e7274c124ba0`. Its grant was left unconsumed for the
user; the earlier browser database is retained with the tested correction.

Remaining: external credential/version configuration and approvals; physical
voice acceptance; real scanner/storage operational acceptance; the unlocalized
first background exit; pre-existing broad formatting drift and one frontend
lint warning; generic truncating suite not run against existing data; exhaustive
browser/security/load/production deployment acceptance not asserted.
