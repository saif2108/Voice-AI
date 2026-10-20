# Insurance Claims Assistant — M6 and M7

M6 is final review, customer confirmation and PDF generation. M7 is supporting
evidence and verification. This implements those two milestones together and
does not implement recordings, supervision, human takeover or M8–M11.

## Persistence and shared lifecycle

Migration `0035_claim_review_evidence` follows `0034_claim_notifications` and adds:

- `claim_evidence`: bounded private PostgreSQL `BYTEA` content, SHA-256, filename,
  detected/validated type, requirement identity, replacement link, scan/review
  states, revision and upload/reviewer provenance.
- `claim_final_snapshots`: one immutable customer-confirmed safe projection per
  claim/form revision, schema identity/version, content digest, confirming
  customer-session identity and timestamp. This row is both the final intake
  confirmation and its approved source snapshot; separate duplicate confirmation
  and snapshot tables are unnecessary.
- `claim_exports`: one PDF per confirmed snapshot; private bytes, content hash,
  queued/generating/ready/failed state and completion/error metadata.
- `claim_review_operations`: principal-bound exact-request fingerprints and
  durable operation receipts. Authorization is checked before receipt replay.

Composite foreign keys bind evidence/replacements, snapshots/customer sessions,
and exports to the correct project and claim. A partial unique index permits
only one current evidence version for each requirement. Old versions are kept.
Snapshot uniqueness and the aggregate lock prevent duplicate confirmations.

`ClaimService._snapshot` now supplies persisted evidence states to the existing
deterministic form engine. Required fields, operator field review, conditional
applicability and evidence all contribute to the same authoritative progress.
No mandatory requirement was added to the existing vehicle schema.

Claim revision, form revision, field revision, evidence revision, pinned schema
version and stream sequence remain distinct. Every evidence upload, scan result
and review advances claim revision and atomically appends an existing metadata
invalidation event. It does not advance form revision. Field changes retain their
existing revision semantics. Confirmation and export events advance stream
sequence without pretending a form value changed.

Final-review reads use a consistent locked aggregate. A customer confirms the
exact claim/form revisions and digest returned by final review, with the versioned
`final-intake-accuracy-v1` explicit statement. Missing fields, unreviewed fields,
missing/rejected/pending evidence and prohibited lifecycle states block it.
Registered, scheduled, completed and cancelled claims cannot be newly confirmed.

Customer accuracy attestations, operator field review, final intake confirmation
and insurer submission remain separate. Confirmation does not transition a claim
to `completed` and never submits to an insurer. Corrections remain possible on
editable claims. Any subsequent claim revision conservatively supersedes the old
confirmation. Existing snapshots and PDFs remain historical records; neither
their bytes nor their source JSON is rewritten.

## Evidence transfer, validation and verification

Uploads are a direct authenticated binary POST: authenticate/admit, read a bounded
stream outside the domain transaction, validate it, then reauthorize and atomically
persist its complete bytes, metadata, scan job, event and receipt. No external
object URL, user-selected storage key or filesystem path is accepted. Interrupted
or invalid requests create no accepted/partial evidence. PostgreSQL is the private
storage implementation, avoiding public directories, traversal and symlink paths.

Limits are 5 MiB per object, 20 evidence versions and 40 MiB of evidence per claim.
History counts toward these limits. There are at most 20 confirmed snapshots and
one bounded PDF per snapshot. The existing project job queue limit also applies.
The global API body limit still applies. Customer reads and writes retain the M4
database-backed session/IP admission limits.

Allowed content is PDF, PNG and JPEG. Extension, declared type, signatures and
parser results must agree. Empty, malformed, executable, archive, misleading
extension and traversal-style names are rejected. Images are verified with Pillow
and capped at 20 million pixels. PDFs are bounded to 100 pages and 20,000 traversed
objects; encrypted PDFs and resolved active-action/embedded-file/form names are
rejected. Parsed objects are inspected instead of matching arbitrary compressed
bytes. These checks are file validation, not malware detection.

Uploaded content begins `scan_status=pending`, `review_status=pending`.
`CLAIM_SCANNER_HOST` optionally configures a real ClamAV-compatible INSTREAM
endpoint; `CLAIM_SCANNER_PORT` defaults to 3310 and
`CLAIM_SCANNER_TIMEOUT_SECONDS` defaults to 10. Configure these in the deployment
environment; this work did not edit an environment file. The scanner is expected
to be a trusted private service with current signatures, restricted network
access and a server-side stream size limit at least as large as this upload cap.
TLS/authentication for a scanner across an untrusted network is not implemented.

Absent configuration, connection/protocol failure or deadline exhaustion produces
`unavailable`, never `clean`. Malware rejection produces `infected` and rejected
evidence. Downloads and acceptance remain blocked until a clean result exists.
An operator can explicitly enqueue a rescan after scanner recovery. Only a complete
terminated ClamAV `OK` response is accepted. No real scanner was available during
acceptance; tests use deterministic protocol/result adapters and missing-service
checks. Do not treat those adapters as a real malware scan.

Current schemas require owner/admin manual acceptance after a clean scan.
Developers may upload but cannot verify; viewers cannot perform mutations.
Future pinned schemas can explicitly set `document_review_required=false` for
automatic policy acceptance after a clean scan. The default true policy is omitted
from serialization to preserve existing schema hashes; no old schema is changed.
Customers cannot review their own evidence. Rejections require a bounded structured
reason. Review receipts preserve actor/time/decision history for staff; customer
projections omit that provenance. Replacement creates a new identity and retains
old bytes, hash and prior decisions. An older running scan cannot accept a
superseded version.

## Review, export and download API

Staff base: `/v1/projects/{project_id}/claims/{claim_id}`.
Customer base: `/v1/customer/claim` using the existing opaque customer cookie.

| Relative route | Method | Purpose |
|---|---|---|
| `/final-review` | GET | Safe persisted review, blockers, permissions, evidence/history and export status |
| `/evidence?requirement_id=…&expected_claim_revision=…&filename=…&replaces_id=…` | POST | Complete binary upload or explicit replacement |
| `/evidence/{id}/download` | GET | Authorized clean evidence attachment |
| `/evidence/{id}/review` | POST, staff only | Revision-bound acceptance/rejection |
| `/evidence/{id}/rescan` | POST, staff only | Retry an unavailable current scan |
| `/confirm` | POST, customer only | Explicit revision/digest-bound confirmation |
| `/exports` | POST | Request/retry the confirmed current revision's PDF |
| `/exports/{id}` | GET | Status and current/superseded revisions |
| `/exports/{id}/download` | GET | Authorized ready PDF attachment |

All mutations require `Idempotency-Key`. Customer mutations also require Origin,
CSRF and claim-context checks. Evidence review requires expected claim/evidence
revisions; export requests require expected claim/form revisions. Changed bodies
under an existing key produce a conflict. Exact successful retries return the
original receipt even after later state changes; callers refetch current status.
A new PDF retry after a definitive failure uses a new operation key and retains
the original snapshot/export identity. Duplicate requests cannot generate a second
export for the same snapshot.

Every access rechecks claim/project/principal authorization. Knowing an ID does
not authorize a download. Customer grant/session expiry or revocation blocks
subsequent downloads. Files are bounded buffered attachments with no-store,
nosniff, sandbox and no-referrer headers, with generated download names. Hashes are
verified before serving. No reusable public URLs or raw storage references exist.
Bytes already delivered to an authorized browser cannot be recalled by later
revocation; there is no long-lived streaming download permission.

## Jobs, recovery, events and PDF implementation

The existing background consumer explicitly handles `claim_evidence_scan` and
`claim_pdf`, with its existing heartbeat, lease, generation fencing and attempt
limit. Generic job consumers do not claim these kinds. Direct cancellation through
the generic job API is rejected with a document-specific explanation.

Prepare and publish transactions are short. Scanner network calls and PDF layout
run between them without holding database transactions or domain locks. Before
publishing, ownership is rechecked; scan publication also checks the evidence
revision. Superseded uploads cannot be resurrected by an old scan. Exhausted jobs
settle to unavailable scan or failed export status and emit an invalidation rather
than leaving the UI permanently pending. PDF recovery uses the persisted snapshot,
including after a worker lease takeover. A ready export is never overwritten.

PDFs are generated with ReportLab from the immutable safe snapshot, never client
HTML or mutable latest claim values. They include source revisions, confirmation
date, export request date, evidence references/hashes/status and the intake-only
statement. Uploaded files are not embedded. Operator-only field values are not
included in customer PDFs. Layout escapes markup, wraps long content and paginates.
Noto Sans, Arabic and Devanagari fonts and their OFL license are packaged with the
API. HarfBuzz shapes supported scripts; Arabic runs use bidi/reshaping and their
own right-aligned paragraphs. Unsupported glyphs are represented explicitly as
`[U+XXXX]`, never silently omitted. Arbitrary-language typography is not certified.
The API dependencies now declare ReportLab, Pillow, uharfbuzz, python-bidi and
arabic-reshaper. All rendering works offline after deployment installation.

SSE uses the existing sequence/watermark/resync infrastructure and carries only
domain invalidation metadata, never document bytes, storage paths, reviewer notes
or PDF content. The UI refetches authoritative state. It preserves dirty field
drafts with their original revisions/key in tab-scoped session storage across
refresh, and displays conflicts instead of rebasing them. Logout clears that
claim's saved drafts. Final-review acknowledgement is bound to its digest and
unchecks when the reviewed revision changes. Upload retries retain the exact
metadata, hash and key; the user must reselect the exact file after an ambiguous
result. File bytes are not stored in browser storage.

## Frontend and Person 2 integration

The existing staff `/claim-management/[claimId]` and customer `/claims/current`
forms share `claims/components/final-review.tsx`. They support uploads/replacements,
scan/review visibility, document history, authorized attachments, staff decisions,
customer confirmation and current/historical PDF status/download. The customer
proxy preserves binary bytes with its own size bound and strips staff credentials.
Readiness is supplied by the server. Registered/scheduled claims expose an authorized staff Begin / resume intake review control using the existing revision-bound reopen endpoint; this action does not place a call. Viewer upload/export controls follow the backend permission flags. These final control refinements passed the focused API tests and rebuilt dashboard; the Begin/resume button was not separately clicked in the browser harness. No Person 2 branch was switched, fetched or
merged; that prototype remains a separate integration task.

## Deployment, backup and retention

The development database was not migrated. Deployment must deliberately apply the
full source migration chain before this API/worker version is used. M6/M7 require
the existing API, dashboard, PostgreSQL and background worker; a clean scanner is
also required to accept mandatory evidence. The real-time voice worker is not
required for final review, uploads or PDFs. Real telephony/SMS/WhatsApp acceptance
remains outside this validation and no real sends/calls occurred.

PostgreSQL backups now contain the private evidence/PDF bytes and additional PII
in confirmed safe snapshots. Protect dumps, restrict DB/backup access, provide
encrypted disks/backups and include these tables in restore/retention planning.
No legal retention period is invented: evidence, snapshots, exports and receipts
are retained with no automatic purge. Quota exhaustion requires operator handling;
an administrative retention/purge workflow is deferred. There is no cloud object
store, scanner provisioning, OCR or insurer document authenticity checking.

Downgrading 0035 destroys evidence bytes, confirmation snapshots, exports and their
receipts. It is not an operational rollback strategy. Prefer a forward fix and
verified backup; drain workers before code/schema changes. Restore DB content and
keys/configuration consistently, then check hashes, principal access and pending
job recovery before reopening customer access. Previous migrations' documented
rollback risks still apply.

## Validation record

Only uniquely named isolated PostgreSQL databases on verified localhost port 5433
were migrated. Development PostgreSQL was read-only inspected. Focused lifecycle,
security, recovery, concurrency, real PDF and backup/restore tests are automated;
scanner clean/infected results are explicit fakes. Browser acceptance uses
`tests.manual.claims_browser_server --review-evidence`, a synthetic fixture with
providers disabled and a clean scanner test adapter confined to that harness.

### Executed automated checks (17 October 2026, Asia/Riyadh)

From the repository root:

```powershell
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit/api tests/unit/runtime tests/unit/tools tests/unit/runtime_worker tests/unit/realtime tests/integration/claims tests/integration/m3_regression -q --tb=short
# 955 passed, 0 failed/skipped, 23 deprecation warnings, 134.24 seconds.

.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/integration/claims/test_review_evidence.py tests/unit/api/test_claim_documents.py tests/integration/claims/test_review_migration.py -q --tb=short
# Final focused run: 41 passed, 0 failed/skipped, 8 warnings, 35.21 seconds.

.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit/api/test_claim_documents.py -q --tb=short
# After the final not-applicable display refinement: 8 passed, 1 warning.

.venv/Scripts/python.exe -B -m mypy
# Passed: 218 source files.

.venv/Scripts/python.exe -B -m ruff check --no-cache apps/api/src/xymphony_api/claims/contracts.py apps/api/src/xymphony_api/claims/form_engine.py apps/api/src/xymphony_api/claims/service.py apps/api/src/xymphony_api/claims/review.py apps/api/src/xymphony_api/claims/review_jobs.py apps/api/src/xymphony_api/claims/review_models.py apps/api/src/xymphony_api/claims/evidence_files.py apps/api/src/xymphony_api/claims/summary_pdf.py apps/api/src/xymphony_api/routes/claim_review.py apps/api/src/xymphony_api/jobs.py apps/api/src/xymphony_api/routes/jobs.py apps/api/src/xymphony_api/main.py apps/runtime-worker/src/xymphony_runtime_worker/background.py apps/api/alembic/env.py apps/api/alembic/versions/0035_claim_review_evidence.py tests/manual/claims_browser_server.py tests/unit/api/test_claim_documents.py tests/integration/claims/test_review_evidence.py tests/integration/claims/test_review_migration.py tests/integration/claims/test_access_backup.py tests/integration/job_helpers.py --output-format concise
# Passed.

uv build --package xymphony-api --wheel --out-dir 'C:/Users/mdsai/AppData/Local/Temp/xymphony-m6-m7-render-xykt_zlv/wheel'
# Passed; zip inspection confirmed all three fonts, OFL, routes and renderer.

git diff --check
# Passed; Git prints existing LF/CRLF conversion notices.
```

From `apps/dashboard`:

```powershell
node --experimental-strip-types --test app/lib/claims-state.test.mjs app/lib/claims-proxy.test.mjs app/lib/claim-operation.test.mjs
# 14 passed, no failures/skips; three existing module-type warnings.
npx tsc --noEmit
# Passed.
npm run lint
# 0 errors; one preexisting warning in agents/[id]/voice/page.tsx:110.
npm run build -- --webpack
# Passed, including TypeScript, static generation and build tracing.
```

The 41-test focused run followed the final review contract/index changes. The
new previous-head migration test was added after the broad run had collected its
tests, so its separate result is not included in the 955 count. Real PostgreSQL
backup/restore tests passed in the broad run, including new nonempty evidence,
confirmation, export and receipt tables and restored PDF SHA-256 verification.

Earlier development runs exposed test-import/Windows test-ID mistakes and a raw
PDF-byte matching false positive; these were fixed. The first broad run had
951 passes and one embedding initialization failure after `uv add` attempted a
workspace sync and hit a Windows access-denied error partway through removing
scikit-learn. The persisted job category was `embedding_initialization_failed`;
direct initialization established `ModuleNotFoundError: sklearn.metrics`. The
existing locked scikit-learn 1.7.2 installation was restored with a targeted
no-dependency reinstall. The affected real-embedding backup regression then
passed, followed by the successful 955-test run. No application fallback or
embedding configuration was changed to obtain that result. Subsequent new PDF
dependencies were installed individually; no further workspace sync was run.
ReportLab's optional `rlbidi` package was unavailable in the registry; Arabic
layout instead uses declared python-bidi/arabic-reshaper dependencies.

### Browser and PDF acceptance

An isolated API on 8002 and Webpack dashboard on 3002 demonstrated:

- Customer upload through the actual binary proxy; clean scan adapter still left
  the requirement pending until staff acceptance.
- Staff sign-in/navigation and acceptance; customer progress refetched to 100%.
- Explicit customer confirmation, queued PDF, ready status and actual download.
- Downloaded PDF parsed as two pages with claim revision 21, the fictional saved
  statement and intake-only disclaimer; operator-only policy value was absent.
- Confirmation/export persistence after refresh.
- Unsaved customer correction survived refresh; saving it changed the claim/form
  revisions, blocked review again, marked the earlier confirmation/PDF superseded
  and retained historical PDF download access.
- No customer browser warning/error logs were captured during those checks.

Production malware scanning was not involved. Scanner TCP protocol tests are a
synthetic loopback server, and browser scan results are a harness-only clean
adapter. Real external scanner acceptance remains outstanding.

Poppler rendered the long synthetic PDF and its layout was visually checked,
including multilingual glyphs, literal markup, page wrapping and footer. The
downloaded browser PDFs and render images contain fictional data only and were
kept outside the repository. Acceptance API/dashboard processes were stopped
before the build. Original development services were not stopped.

The final read-only development check returned `0030_response_feedback`, vector
installed, host `127.0.0.1`, port 5433. Source has one Alembic head,
`0035_claim_review_evidence`. Test databases were retained except generated restore
targets that the existing backup fixture safely removes. No development database
mutation, environment-file edit, real provider send/call, Git ref operation,
commit or push occurred.

### Inventory

New files: `claims/review_models.py`, `review.py`, `review_jobs.py`,
`evidence_files.py`, `summary_pdf.py` beneath the API source; three Noto TTFs and
`claims/fonts/OFL.txt`; `routes/claim_review.py`; migration 0035; dashboard
`claims/components/final-review.tsx`; `tests/unit/api/test_claim_documents.py`;
`tests/integration/claims/test_review_evidence.py`, `test_review_migration.py`;
this document.

Existing working-tree files extended: API claim contracts/form engine/service,
Alembic metadata imports, API router registration, job terminal handling/routing
and readiness head, API Python dependencies/lockfile, background consumer,
dashboard claim form/state/request/proxy helpers and tests, claims/backup/migration
assertions, isolated browser harness, packaging head assertion and the M4/M5
follow-on note. Other preexisting M1–M5 changes were preserved. No Person 2
prototype work was merged or overwritten.

The subsequent [M8/M9 implementation](insurance-claims-m8-m9.md) adds attempt-scoped
call media, retention, history and supervisor monitoring without replacing this
review/evidence workflow. Its source migration head is 0036; the historical
validation results in this M6/M7 document remain results of that earlier run.
