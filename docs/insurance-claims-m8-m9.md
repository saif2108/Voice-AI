# Insurance Claims Assistant — M8 and M9

Extends the original M1–M7 implementation. M8 means recordings, transcripts and
history; M9 means supervisor monitoring and conversational indicators. M10 human
takeover and M11 production hardening remain future milestones. This document
does not certify production readiness or legal compliance.

## Architecture and identities

The existing `claim_call_requests` and `claim_call_attempts` remain authoritative.
A request can have up to two independently linked attempts under the existing M3
retry policy. Each attempt has its own claim session, runtime session, room and
provider correlation. None of those identifiers is interchangeable with a claim
reference. No second orchestrator, scheduler or agent framework was introduced.

Migration `0036_claim_call_media` follows `0035_claim_review_evidence`, adding:

* `claim_call_media`: one row per existing attempt, composite tenant/claim FK,
  recording consent, artifact lifecycle, private object metadata, transcript
  progress/revisions/hash, retention deadline and safe error code.
* `claim_transcript_segments`: stable source-message ID and sequence uniqueness.
* `claim_call_analyses`: immutable method/source revision results.
* `claim_call_media_operations`: idempotent operator actions and media access audit;
  composite project/attempt FK prevents disagreeing ownership.
* Indexed request/attempt cohorts, media polling, retention and analysis/audit reads.

Recording bytes never enter PostgreSQL. The migration is static DDL, does not
import mutable application models and performs no backfill. Downgrade would drop
new artifact metadata; do not downgrade a populated system without an explicit
preservation plan. No development migration was applied by this implementation.

## Consent and recording

Default recording is **disabled**. Existing call-contact consent does not grant
recording consent. Owner/admin operators separately record `requested`, `granted`,
`denied` or `withdrawn`; initial state is `unknown`. A grant requires a prior
request and the `recording_notice_v1` reference. The operator must actually give
the deployment's approved notice and obtain the customer's explicit decision.
The button attests that this happened; it does not obtain consent automatically.
Codes, actor, timestamp and idempotency receipt are retained; no free-text personal
details are accepted as an audit reason.

Lifecycle: not_requested / awaiting_consent / queued / processing / recording /
available / failed / unavailable / deleted / expired. Available requires a real,
bounded private artifact with a supported audio signature, content hash and size.
The artifact is not inferred from call completion or an egress callback alone.

`RecordingProvider` separates start/observe/stop. The real optional adapter uses
the installed LiveKit SDK's audio-only RoomCompositeEgress and OGG output to a
**shared private filesystem**. It is not a cloud object-store implementation.
Provider status is queried using authenticated SDK calls and matched to the
dedicated room, egress ID and server-selected output key. Existing signed LiveKit
participant/room callbacks remain reconciliation hints and cannot directly mark
an artifact available. No new unauthenticated artifact callback was added.

Start intent commits before network I/O. After an ambiguous start, workers only
observe; they never issue a second start blindly. Missing remote correlation
exhausts bounded observation retries and requires authorized reconciliation.
Withdrawing consent blocks reads immediately; the worker recovers the egress ID,
stops active egress and removes the private recording. Turning off recording also
stops an existing observed egress. Provider stop failure is an operational error,
not a successful withdrawal of remote recording; API access remains blocked.

## Configuration — operator review required

These settings use the existing Pydantic environment configuration. No `.env`
file was changed. Root `.env` is loaded by the established process entry points.

| Variable | Default / purpose |
|---|---|
| `CLAIM_MEDIA_ENABLED` | `false`; do not enable without approved recording policy and infrastructure |
| `CLAIM_MEDIA_ROOT` | unset; existing absolute private application-side mount |
| `CLAIM_MEDIA_EGRESS_ROOT` | unset; matching private mount as seen by self-hosted egress |
| `CLAIM_MEDIA_RETENTION_DAYS` | 30; configurable 1–365; technical default, not a legal retention period |
| `CLAIM_MEDIA_MAX_BYTES` | 64 MiB; configurable 1 KiB–128 MiB |

The actual LiveKit URL/API key/secret continue to come from existing settings.
No provider credentials are exposed through artifact APIs. Provision egress,
network access and mount mapping separately. This run did not provision or call
an egress server. The storage root must not be inside dashboard `public/`, exposed
by a static web server, or readable by unrelated OS users. Configure restrictive
Windows NTFS ACLs (or equivalent container/host permissions). Application code
rejects non-server keys, traversal and symlink/junction paths. Storage is trusted
infrastructure; an OS administrator replacing mounts concurrently is outside the
application authorization boundary. Do not put recording storage in OneDrive.

The storage reader supports bounded OGG and PCM WAV validation. WAV is exercised
by deterministic test adapters. It is not an arbitrary-file upload endpoint.
Private audio is fetched with a staff JWT into a revocable browser object URL;
tokens never appear in playback URLs. Responses use no-store/private/nosniff.
An authorized download cannot subsequently be retracted from the recipient.

## Transcript provenance and indicators

The available persistent source is **runtime_conversation**, assembled from
committed user/assistant text parts in the attempt's runtime session. This is not
an independent audio transcript or proof that speech was heard. System/tool
messages and internal reasoning are excluded. No acoustic timestamps, confidence,
language detection or diarization are invented. Audio start/end and language are
null when absent. The implementation currently does not call an external audio
transcription provider.

A separate `TranscriptionProvider` port is connected to the same fenced job and
private recording bytes. Its validated audio transcript batches have stable
source IDs/sequence, monotonic provider revision, bounded segments and optional
provider-supplied speaker/timing/language/confidence. These persist under
`audio_transcription`, independently of `runtime_conversation`; one source never
silently overwrites the other. The API's `source` selector and UI dropdown expose
this distinction. Repeated revisions deduplicate, older revisions cannot replace
newer ones, and conflicting equal revisions fail safely. There are at most three
audio transcription calls before authorized retry. Completed results are cached
against the recording content hash. Consent withdrawal denies audio-transcript
reads immediately and removes that source's segments during cleanup.

No real post-call STT adapter is configured. The default worker leaves audio
transcription unavailable. The integration test injects a deterministic,
explicitly named `test_fixture_stt` adapter into the real job workflow, validates
the input PCM bytes/hash and exercises partial-to-final publication, confidence,
timing, source separation and deduplication. Its predefined transcript is not
actual speech recognition. A future real adapter must implement the same port,
enforce its own bounded network timeout and be passed by the worker composition
root after provider/consent configuration review. Current M9 lexical analysis
uses runtime text only; audio transcripts are viewable but are not silently fed
into that analysis under a different source identity.

Each job consumes at most 500 new runtime messages, deduplicating by persisted
message ID. Segment text is bounded at 16,000 characters. Interrupted/truncated
sources, non-completed calls, batches still catching up and analysis windows
beyond 2,000 segments remain partial. A completed orchestration call with a
fully consumed source can become complete; that means complete **runtime text**,
not complete coverage of audio. No messages yields pending/unavailable honestly.

`transcript-lexical-en-v1` is a transparent English-only lexical method. It looks
for explicit phrases such as “I am frustrated”, “please repeat” and “what do you
mean”. Repeated clarification needs two matching user segments. Analysis requires
a complete source, at least two user segments and twelve user words; otherwise
it reports insufficient_evidence. Unsupported languages are not inferred to be
emotionally neutral; absence of these English cues is not absence of frustration.

Every result retains source revision/hash, method/version, creation time, coverage
and evidence segment IDs, without duplicating transcript excerpts. Updating the
source supersedes earlier results; old results are visibly stale and cannot be
reviewed as current. Acoustic tone analysis is explicitly unavailable. The method
does not diagnose emotions, infer accent or fraud, assess credibility, adjudicate
a claim, or change any claim fields/status. Owner/admin review appends an
acknowledge/dismiss operation with a bounded reason; it never rewrites evidence.
Free-text supervisor notes and live takeover are not implemented.

## Existing worker, recovery and retention

Run the existing background worker:

```powershell
Set-Location 'C:\Users\mdsai\OneDrive\Desktop\Xymphony voice\Xymphony-Voice'
uv run --no-sync python -m xymphony_runtime_worker.background
```

The existing JobLedger owns `claim_call_media`: leases, heartbeats, fencing,
retry backoff and maximum three attempts. No connection survives provider/file
I/O. Publication checks both job ownership and the current media revision, so a
concurrent consent/deletion change fences stale publication. Short transactions
follow organization → claim locking; metadata SSE contains identifiers, sequence
and change category only. No transcript, phone or recording URL is emitted.

Every 30 seconds a bounded fair sweep admits up to 100 attempts using the existing
ledger. This bootstraps historical attempts and recovers missed intents. Terminal
job failures are not endlessly recreated; a supervisor must fix the cause and
retry the same artifact. Current UI metadata polls real APIs every 15 seconds;
the existing claim form continues to consume claim metadata SSE. These are
independent of real media capture, not simulated success timers.

Retention expires from attempt creation, not from last playback. Reads enforce
the deadline even before cleanup runs. Explicit deletion requires an ended,
reconciled call, avoiding destruction of an active conversation's context.
Deletion/expiry removes private audio, transcript segments, analyses, dedicated
runtime messages, rolling summaries and context snapshots, and clears response
text from retained turn receipts. Session/claim/call metadata and content-free
audit receipts remain. Generic runtime messages/context/workflow inspection is
also guarded for these call sessions; it cannot bypass supervisor authority or
the media tombstone. Recovery can purge late-written runtime messages again.

Storage deletion failure leaves expired/deleted data inaccessible and records a
processing error for authorized retry. Cleanup latency includes the sweep queue,
leases, retries and storage/provider availability; at large call volumes a sweep
takes more than 30 seconds. Stopping the worker prevents physical cleanup but not
API expiry enforcement. Providers may retain independent copies; stop/deletion
of the shared local artifact is not deletion from provider backups. Database/WAL,
filesystem snapshots, authorized downloads and backups need separate documented
retention/restore controls. Business claim records and independently retained
project memory are separate records, not purged by a call-artifact deletion.

## API and supervisor permissions

Staff project members can read call-history metadata. Owner/admin membership is
required for consent, recordings, full transcripts, analysis, retry/deletion and
supervisor aggregates/details. Authorization is rechecked on each operation and
again after file I/O. Customer cookies never authorize these staff endpoints,
including after a grant has been revoked. Composite FKs protect attempt scoping;
all reads resolve the authoritative project and claim before artifact IDs.

Base `/v1/projects/{project_id}`:

* `GET /claims/{claim_id}/call-history` — paginated requests and distinct attempts.
* `GET /claims/{claim_id}/call-history/{attempt_id}/detail` — linked IDs, safe
  event kinds/received times and bounded audit history.
* `GET .../{attempt_id}/recording?download=true|false` — private bytes, audited.
* `GET .../{attempt_id}/transcript` — paginated segments and source/revision.
* `GET .../{attempt_id}/analyses` — latest twenty immutable analyses/reviews.
* `POST .../{attempt_id}/commands` — typed revision, action, reason, optional
  analysis ID; required Idempotency-Key; changed payload/key replay conflicts.
* `GET /supervision/metrics` — scoped SQL aggregation.
* `GET /supervision/calls` — bounded filtered attempts, linked to claim detail.

No arbitrary path, external URL, organization override or recording-content
upload is accepted. API projections use explicit response models. Transcript
text is rendered as React text, never interpreted as HTML. No customer recording
sharing policy is implemented; customer access is denied.

## Metric definitions and UI

`/claim-supervision` is linked from staff claim history for owner/admin roles.
Ranges are aware, UTC-normalized, half-open `[start,end)`, at most 90 days; default
API range is seven days. A cohort means requests **created** in that range and
all their attempts. It is not a count of calls scheduled in that range.

* Requests count distinct persisted requests, grouped by current orchestration state.
* Attempts count independently persisted legs, grouped by state.
* Connection rate = attempts with verified connected_at / attempts.
* Completion rate = currently completed requests / requests.
* Failure rate = currently failed requests / requests (busy/no_answer/cancelled
  are separately visible, not silently reclassified as failed).
* Retry rate = requests having an attempt number > 1 / requests.
* Duration = non-negative ended_at − connected_at; uncertain or missing evidence
  is excluded. Mean and measured/total coverage are returned. These are observed
  connection/termination times, not carrier-billed seconds or invented ring time.
* Artifact counts group effective recording/transcript states, including expiry;
  uninitialized attempts are reported separately until the worker creates metadata.
* Reconciliation count is attempts in uncertain state. Provider health is
  unavailable; call failures do not constitute a provider availability probe.

Empty denominator means null/unavailable, never fake zero or 100%. Claim ID or
exact reference and date filters scope the cohort. Attempt-state and recording-
processing filters apply to the detail listing, not the summary; UI states this
explicitly. The only existing provider/channel are LiveKit SIP/telephony and are
shown as fixed metadata. Pages are bounded at 100, segment pages at 200. No N+1
call-history lookup or browser-side whole-dataset aggregation is used.

## Validation and operation

Focused checks and the established safe regressions (repository root):

```powershell
.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider tests\unit\api\test_call_recording_adapter.py tests\integration\claims\test_call_media.py tests\integration\claims\test_call_media_migration.py -q --tb=short
.venv\Scripts\python.exe -B -m pytest -p no:cacheprovider tests\unit\api tests\unit\runtime tests\unit\tools tests\unit\runtime_worker tests\unit\realtime tests\integration\claims tests\integration\m3_regression -q --tb=short
.venv\Scripts\mypy.exe
.venv\Scripts\ruff.exe check apps/api/src apps/runtime-worker/src packages tests/integration/claims tests/manual tests/unit/api/test_call_recording_adapter.py
git diff --check
```

The claims fixtures create uniquely named local test databases on Docker port
5433, assert pgvector, migrate only those databases and retain them for inspection.
The M8 migration test explicitly upgrades a fresh M7 database and verifies a
baseline row and new FK/index/column contracts. Do not replace these fixtures with
the generic integration fixture that may truncate a shared test database.

Dashboard terminal:

```powershell
Set-Location apps/dashboard
node --experimental-strip-types --test app/lib/claim-operation.test.mjs app/lib/claims-state.test.mjs app/lib/claims-proxy.test.mjs app/lib/call-history.test.mjs
npx tsc --noEmit
npm run lint
npm run build -- --webpack
```

The explicit browser harness creates a separate synthetic database and private
temporary PCM directory, disables real calling/messaging/LLM providers and uses a
test-only silent PCM recorder. It is never registered by the production app:

```powershell
# Terminal 1, repository root
.venv\Scripts\python.exe -B -m tests.manual.claims_browser_server --call-media
# Terminal 2, apps/dashboard
$env:NEXT_PUBLIC_API_BASE_URL='http://localhost:8002'
$env:CUSTOMER_API_BASE_URL='http://localhost:8002'
npm run dev -- --webpack --port 3002
```

Use the disposable staff fixture account defined in the test harness. Open Claims,
the synthetic claim, Call history, then Supervisor monitoring. This is a test
recording and synthetic conversation, never evidence of a real customer call.

For processing failures inspect the existing job diagnostic API/ledger using the
attempt ID, kind `claim_call_media`, status, attempt/generation and error_category.
History exposes safe error codes. Check worker heartbeat, private mount/ACLs,
file bounds/codec header, matching egress room/key/ID, LiveKit credentials and
egress service availability. Never log raw transcripts or provider exception text.
After fixing configuration, use owner/admin Retry artifact processing with the
current media revision and a stable idempotency key. An ambiguous start remains
observe-only. Do not delete rows or reset start intent to force another recording.

## External acceptance still required

Local persistence, API, job, SDK-contract and deterministic PCM tests do not prove
real SIP recording or external STT. Before enabling production recording, validate
the shared mount and egress infrastructure with approved synthetic calls,
notice/consent/withdrawal, connection failure, duplicate signed hints, interrupted
calls, remote stop failure, final artifact decoding and retention across backups.
Independent audio transcription, acoustic analysis and customer artifact access
are not enabled with real providers/policy. The separate audio-transcript port
and its test adapter are implemented; no real post-call STT adapter is configured.
The delivered transcript-derived method is not a
substitute for acoustic analysis. No real telephony, messaging, recording or paid
analysis provider was enabled or exercised in this task.

## Observed implementation validation

* Combined backend unit/runtime/tool/realtime, isolated claims and M3 regression
  suite: **978 passed**, 29 dependency/deprecation warnings, zero failures.
* Focused M8/M9 SDK-contract, persistence/API/security and M7-to-M8 migration
  suite: **22 passed**, zero failures. These are a subset of the broad suite.
* Mypy: **225 source files**, no issues. Ruff check passed; changed Python sources
  follow the repository formatter.
* Dashboard Node checks: **18 passed** (claim operation/state/proxy plus call-media
  helpers). TypeScript check passed. ESLint has zero errors and one preexisting
  warning in `agents/[id]/voice/page.tsx:110`; M8/M9 files have no lint warnings.
* Webpack production build passed from a source-identical temporary snapshot
  outside OneDrive. The latest in-place build failed twice with Windows `EPERM`
  unlinking a OneDrive reparse directory in `.next/server/app/claim-supervision`.
  App/public source hashes were compared before the snapshot build; the same
  Next config and installed dependencies were used, without copying credentials
  or changing repository configuration. This environment problem remains in the
  original build location. The isolated API wheel build passed. An initial
  no-build-isolation wheel attempt lacked Hatchling in the application venv; the
  declared isolated build succeeded without adding it to application dependencies.
* Actual isolated browser checks: sign-in/navigation, expanded claim history,
  persisted runtime transcript, stale indicators, supervisor acknowledgment,
  private PCM decode/playback, filtering/empty/restored supervisor results,
  separate `audio_transcription` source with explicit test-provider disclosure
  and supplied timing, processing metrics; inspected browser logs had no warnings
  or errors. Silent fixture audio is not a real telephony recording.
* New isolated databases were migrated through 0036; previous-head data survived.
  Read-only development check remained `0030_response_feedback` at
  `127.0.0.1:5433`, vector 0.8.6. Development records were not migrated/changed.
* Branch/HEAD remained `main` / `f71240d4fad38353f865d75a2236d7caf452b1d7`.
  No commit, push, fetch, branch operation, reset, clean or stash was performed.

The temporary browser API/dashboard processes on 8002/3002 were stopped after
verification. Original development services were not stopped. Isolated databases
and fixture files are intentionally retained outside the repository for inspection.

## Files introduced and extended

New files in this task (repository-relative):

```text
apps/api/alembic/versions/0036_claim_call_media.py
apps/api/src/xymphony_api/claims/call_history.py
apps/api/src/xymphony_api/claims/call_recording.py
apps/api/src/xymphony_api/claims/media_contracts.py
apps/api/src/xymphony_api/claims/media_jobs.py
apps/api/src/xymphony_api/claims/media_models.py
apps/api/src/xymphony_api/claims/transcription.py
apps/api/src/xymphony_api/routes/call_history.py
apps/dashboard/app/claim-management/[claimId]/call-history.tsx
apps/dashboard/app/claim-supervision/page.tsx
apps/dashboard/app/lib/call-history.ts
apps/dashboard/app/lib/call-history.test.mjs
tests/integration/claims/test_call_media.py
tests/integration/claims/test_call_media_migration.py
tests/unit/api/test_call_recording_adapter.py
tests/manual/call_media_fixture.py
docs/insurance-claims-m8-m9.md
```

Existing files extended: README index; API Alembic metadata import, main router
registration, job routing/terminal effects, health source head, generic session
content authorization; existing telephony models' FK target constraints/indexes;
existing background worker; staff claim detail composition; packaging source-head
assertion; claims/access-backup/review-migration/backup-restore/M4 migration head
assertions; isolated browser harness; M6/M7 documentation follow-on link. These
changes integrate with the preexisting uncommitted work rather than replacing it.
M8/M9 added no application dependencies or `.env` changes.
