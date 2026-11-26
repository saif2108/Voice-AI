# Consolidated live acceptance plan — 2026-11-02

Latest approved action: one actual Groq model-list GET returned 200 and included
`openai/gpt-oss-20b`. The existing local synthetic version is now published;
the matching fixture API/idle voice worker use the same isolated DB and mapping.
All live voice and messaging gates remain off. See the latest section of
[final-readiness-report-20261102.md](final-readiness-report-20261102.md) for
exact version/project IDs, returned models, 30 passing offline regressions and
remaining approvals. Earlier missing-draft/mapping statements are historical.

## Current configuration update — subsequent environment audit

Latest local continuation: see [final-readiness-report-20261102.md](final-readiness-report-20261102.md).
The pinned real ClamAV 1.5.4 engine passed a tightly limited test-signature
clean/EICAR adapter check, then was stopped. Full normal-signature malware
scanning remains blocked by memory; do not point application scanning at the
limited test database. The browser harness now supports `--voice-draft` via
module startup and creates a validated synthetic **draft** without provider
I/O. Publishing that Groq draft still requires the approved model-list request;
no published mapping or real voice readiness is implied.

This update supersedes credential-absence statements in the initial planning
baseline below. The credentials were in the original project-root `.env`,
not the separate acceptance-worktree root. Read-only inspection was explicitly
requested by the user. The original file was not modified. Only approved
provider keys were copied into the ignored acceptance-local `.env`.

LiveKit URL/key/secret, AssemblyAI, Groq, Sarvam and Twilio Account SID/Auth Token
are now present. The original `TWILIO_FROM_NUMBER` was mapped locally to the
actual application key `TWILIO_SMS_SENDER`; its E.164 format and SID/token lexical
formats pass local checks. Fresh Settings/MessagingSettings load these values.
The identified API and dispatchers were restarted in their safe/off profile;
API logs confirm LiveKit configuration and Sarvam presence. No credential was
authenticated against a vendor and no external provider request was made.

Twilio still lacks `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`, approved callback,
allowlist and budget configuration. A new acceptance-local outbox encryption
key was generated securely in ignored configuration; local cipher initialization
passed. The adapter deliberately uses
API-key credentials for outbound REST; Account SID/Auth Token alone do not
satisfy it. Do not change this policy to obtain a green readiness result.
The voice mapping remains empty and the designated acceptance DB has no agents
or versions. All live actions retain the same individual approval gates.

India routing is account-dependent, not established by phone syntax. Current
[Twilio India guidelines](https://www.twilio.com/en-us/guidelines/in/sms)
distinguish international ILDO routing (no DLT registration) from domestic
routing (DLT/company/sender registration). The latter also requires applicable
approved templates; sender presentation can change on the international route.
Do not select a route based only on the configured number. Verify account/route,
recipient permissions, consent and template eligibility before approving a send.
No recipient, exact generated link body or monetary estimate is approved yet.

Real ClamAV remains unavailable. Local memory headroom was about 1.3 GiB during
the audit; the official [Docker requirements](https://docs.clamav.net/manual/Installing/Docker.html)
recommend at least 3 GiB. No scanner was installed under that resource pressure.
See [environment-and-testing-report-20261102.md](environment-and-testing-report-20261102.md)
for current tests, process reloads and outstanding operational requirements.

## Initial planning baseline (historical; update above takes precedence)

## 1. Executive decision

**NOT READY to start live acceptance. No external actions authorized or executed.**
Local services and schema are healthy; credentials, agent mapping, SMS sender,
callback connectivity, approved recipient and real scanner are missing. No
current account balance, quota, billing rate or provider authentication has
been verified. Configuration presence, adapter tests and local HTTP health
are different evidence levels. This document is a proposal, not approval.

## 2. Current state and preservation

Working directory: `C:\Users\risha\AppData\Local\Xymphony-Voice\worktrees\voice-claim-acceptance`.
Detached HEAD: `ac97b37c66188424d966409fcee4769d8acc2c40`.
Starting state rechecked: 9 modified tracked files, 3 untracked files, empty
index, four unchanged recovery stashes. No original checkout/integration
worktree commands, Git synchronization or source edits were needed this run.
This plan is the only file added during this task.

Current checks: API 8000 `/v1/ready` **200**, fixture API 8002 readiness **200**,
production dashboard 3000 **200**, test dashboard 3002 access page **200**.
Read-only SQL confirms `xymphony_test_acceptance_20261019` at
`0037_claim_handoffs`; zero agents, agent versions, claims and customer
sessions. Voice/background process leases are active and unexpired. Older
stopped worker rows are historical, not additional active workers.

The distinct synthetic harness DB is
`xymphony_test_claims_79c6e7274c124ba0`. It has one registered claim and an
unconsumed, unrevoked, unexpired grant at inspection. Do not mix its cookies,
agent/project identifiers or upstream with the designated acceptance DB.
The existing fixture page is `http://localhost:8002/browser-fixture`; it
opens the port-3002 dashboard. Port 3000 instead uses API 8000.

Previous run's 1,139 unit / 225 claims / 18 reliability / 87 frontend passes,
typecheck, build, 237-file mypy and Ruff lint are historical evidence from
this same worktree, not newly executed full suites in this planning task.
Fresh command this task: `.venv\Scripts\python.exe -B -m pytest
tests/unit/api/test_claim_documents.py tests/unit/api/test_claim_fixture_configuration.py
-q -p no:cacheprovider`: **10 passed, 2 deprecation warnings**. These tests
are offline and do not prove scanner/provider acceptance. Broad formatting
still has the previously reported 37 existing files; dashboard lint had one
existing warning. Final `git diff --check` is required after this document.

## 3. Authoritative evidence and configuration boundary

Read alongside the complete existing guides:

- `voice-customer-intake-20261026.md`: customer authorization, submission,
  AssemblyAI admission/cleanup and test boundaries.
- `voice-interruption-pronunciation-20261026.md`: separate headphone/speaker
  and dictionary experiments, acoustic limits and physical evidence.
- `sarvam-voice-reliability-20261022.md`: historical failed acoustic test;
  do not reuse its agent/session IDs as this environment's configuration.
- `local-acceptance-20261102.md`, `../architecture.md`, `../roadmap.md` and
  `../production-architecture.md`: current local evidence versus old planning.

Presence inspection merged only this worktree's ignored `.env` with inherited
process variables and used settings classes where needed. No values were
printed. Running process gates were not enabled or changed. Arbitrary OS
process environments cannot be conclusively reconstructed from parent values;
the API previously logged safe/off state, and no current mapped agent exists.
Recheck the exact API/worker profile before any approved execution.

## 4. Provider readiness matrix

All rows: connectivity **not verified**, authentication **not verified**,
live functional integration **not verified**. Existing adapter/offline tests
verify code paths, not account permission or successful remote cleanup.

| Provider | Configuration / credential presence | Application implementation | External request needed | Bounded usage / blocker |
| --- | --- | --- | --- | --- |
| AssemblyAI | API key missing; no published STT binding | `assemblyai_stt.py`, PostgreSQL provider admission | Yes, streaming connect after approval | Reuses one healthy connection across turns in a runtime; a new connection/start reservation is needed after failure or binding change. Vendor account capacity remains unknown. |
| Groq | API key missing; no configured agent model | `groq_llm.py`, provider concurrency/cooldown | Yes; publishing also performs model-list request | One model-list request and bounded conversation completions; exact model approval missing |
| Sarvam | API key missing; no published model/speaker profile | `sarvam_tts.py`, shared `sarvam.py` validator | Yes, synthesis after approval | At most four response turns in pilot; dictionary experiment excluded |
| LiveKit | URL, API key and secret missing | server-owned room/token, transport, voice dispatcher | Yes, room/control and WebRTC traffic | One browser connection campaign plus explicit resume/recovery; deployment unselected |
| Twilio | Account SID, API-key SID/secret, auth token, SMS sender, callback URL absent; encryption keys, allowlist and budgets absent | `claims/messaging.py`, encrypted notification outbox, signed callback | Yes, one send plus bounded status observations | Recipient/account type/country/segment cost unknown; loopback callback cannot receive vendor callbacks |

AssemblyAI specifics: alias `universal-streaming` resolves locally to SDK
`universal_3_5_pro`; do not silently substitute models. SDK connect timeout
15s, connection retries zero. Existing shared start budget defaults to five
starts/minute, scope `server`, separate from concurrent slots. Failed starts
consume a rolling reservation for 60s; closing does not refund it. Use the
same DB/scope for all processes sharing an account. Expiring a local slot is
not proof of vendor closure. Cancellation cleanup retains/quarantines an
uncertain connection and its lease; verify transport close code and vendor
termination acknowledgement where available. Account capacity remains unknown.

Groq specifics: SDK 30s timeout and zero SDK retries; model-list check 8s,
zero retries. Model/output token limits come from the immutable binding and
runtime request; none can be reported as effective with no agent. Keep
context budget and tool policy explicit; typed retryable errors do not
authorize operator retries. Proposed `openai/gpt-oss-20b` must be explicitly
selected/approved, then verified via the publish-time check; it is not a
current configured model or a claim of present vendor/account availability.

Sarvam specifics: local default `bulbul:v4-flash`, default speaker
`simran_en_customer`, language `en-IN`, 16 kHz mono linear16 PCM, aligned
20ms streaming frames; buffered REST only when explicitly configured.
Defaults are not evidence of an active version. HTTP timeout 20s; no automatic
retry/fallback. Preserve the approved pace; do not assume historical 0.95
is configured now. Validate any dictionary ID separately; its local validation
does not prove ownership, contents, vendor acceptance or pronunciation.

LiveKit specifics: customer supplies a connection UUID, not an agent/runtime
selection. Server creates the bound room, issues short-lived authorization
and dispatches to the polling worker. Compare room/assignment generation on
pause/end; old connections must not clean up newer rooms. Local LiveKit server
is not currently configured. Select the approved deployment and validate browser
reachability, TLS and TURN policy before execution; do not create a tunnel.

Twilio specifics: `MessagingSettings.live()` requires an HTTPS callback and
both send API credentials and webhook auth token. Trial-account status and
verified-recipient restrictions are **unknown**, not assumed absent. Verify
sender registration, destination country and account restrictions through
operator account information, not a speculative send.

## 5. Published agent mapping — invalid because absent

`CUSTOMER_VOICE_VERSIONS` is empty; the designated acceptance DB has zero
agent versions. There is no version UUID to validate or reuse. Do not use
historical versions from another database or automatically pick an agent.

`apps/api/src/xymphony_api/claims/intake.py:CustomerIntake.prepare` requires
a mapping from the actual claim project UUID to a version in that project,
status `published`, with enabled `propose_claim_fields`. The claim creator
must still have owner/admin/developer membership. An unmapped, unpublished,
foreign or tool-ineligible version fails closed as `customer_voice_unavailable`.
The worker registers the real validated claim tool; model prose is not authority.

Before live approval: prepare/select a synthetic tenant/project and draft in
the designated DB, review instructions and required operator-review rules,
pin explicit AssemblyAI/Groq/Sarvam bindings and available tools/workflow,
approve the exact provider model-list publishing request, then publish one
test version. Record agent ID, version UUID, config hash, project ID and tool/
workflow references. Set the matching mapping in the isolated API and worker
profile only. No production version changes. No mapping was invented here.

## 6. Ordered voice acceptance cases

Common preconditions: exact synthetic claim/project/version approved; valid
one-claim cookie, CSRF and Origin; appropriate customer public origin; API and
worker share DB, provider credentials, account admission scope and mapping.
Enable browser voice only, keeping SMS/PSTN/media/recording/STT upload/handoff
off. Private logs must omit tokens, raw audio and customer/provider payloads.
Each case stops on the global conditions in section 10. Preserve the current
claim and original operation receipt on any ambiguous outcome.

| Case / objective | Exact steps and expected result | Evidence | Usage, failure and cleanup | Physical action |
| --- | --- | --- | --- | --- |
| A Startup/duplicate protection | Open fresh synthetic link, deliberately exchange, click Start Claim once. Observe permission; attempt a quick second click only while the UI is pending. One authorized bound runtime/room, correct pinned version, no duplicate creation. | Redacted request status, claim attempt/runtime IDs, config hash, room owner/generation and worker pickup; no token values | One startup, no automatic retry. Wrong agent/room or duplicate means STOP; end exact owned room and verify settlement. | User clicks and grants chosen mic |
| B Basic conversation | Headphones, quiet room: say 'Hello. Help me record a fictional vehicle claim.' Wait silently for complete response. | STT/LLM/TTS success and turn receipt, actual audible complete reply, effective mic processing labels | One STT utterance, bounded LLM/tool loop and response TTS. No transcript/playback or unsolicited interruption is failure. End on failure. | Speak and confirm hearing |
| C Extraction/follow-up/correction | Say 'The incident was on 1 November 2026 at Synthetic Orchard Road. It was a vehicle collision.' After answer say 'Correction: the location is Synthetic Cedar Road.' Observe canonical field revisions/provenance and a question about genuinely missing info; review prior answers aren't repeatedly solicited. | Authorized form snapshot and SSE refetch, saved messages, tool receipt, newer correction revision | Two utterances, max two response turns. Stale overwrite/false confirmation is STOP. Keep fields awaiting appropriate confirmation. | Speak fictional answers |
| D Interruption | During the third response, say 'Stop. Please summarize only the incident location.' Verify stale output queue clears and new turn owns response; no old tail resumes. | Turn cancel/output fencing logs plus listener timing notes | Fourth utterance/response. Delay should be measured, not asserted as a p95 target. End if stale tail or inconsistent field change. | Deliberate interrupt |
| E Echo/audio | Throughout B–D remain silent during response except D. Note loops, duplicate transcript/playout and glitches. A separate speaker comparison repeats a controlled two-turn pattern with unchanged mic/volume/config. | Actual AEC/noise/AGC reported or unknown, unintended onset counts, headphone vs speaker notes | Headphone observation included in pilot; speaker comparison separately adds two utterances, max two response turns and 2min. Stop feedback immediately; no threshold tuning mid-comparison. | Switch output and listen |
| F Pronunciation | In pilot listen for synthetic road names, date and 'vehicle/insurance'. Record exact word and desired pronunciation. If defective, separate approved TTS-only A/B: identical 'The vehicle is parked safely.' with baseline vs reviewed dictionary ID. | Effective model/speaker/language/pace profile, ordinary synthesis text, listener judgment | Pilot adds no standalone synthesis; optional A/B max two syntheses of identical text. Dictionary upload requires separate approval. No silent model/dictionary removal. | Listener reports intelligibility |
| G Pause/resume | After response, click Pause; verify capture/playback off. Click Resume deliberately; confirm same bound runtime and a fresh connection identity, retained canonical form. | UI state, room identity, assignment fence, admission counters | Include one resume in pilot; opening SDK on resume must be counted if it occurs. No extra speech beyond four turns. Stale room ownership fails. End exact current room. | Click pause/resume |
| H Recovery | Separate extension: after saving state disconnect the test browser connection, reconnect/reload the same authorized session and resume once. Reject stale ownership/status completions. No replacement claim/session without investigation. | Before/after cookie-authorized snapshot, assignment generation, settled prior room, no duplicate active attempts | One recovery connection, at most two extra utterances/response turns, 2min. STOP rather than reconnect repeatedly after uncertain cleanup. | Controlled browser disconnect/reconnect |
| I Settlement | Click End conversation and review. Wait for backend worker settlement before reviewing. Verify input/output tracks gone, ended attempt and no active assignment/concurrent slot; rolling start reservations may remain until expiry. | Worker stop/room cleanup, DB leases, local closed transport versus separate vendor close acknowledgement, persisted form/messages | No new synthesis intended. Unconfirmed remote close is STOP/BLOCKED, not pass after local TTL. Restore safe gates after observations, without abandoning pending cleanup. | End and confirm audio stopped |

Smallest first live test: cases A–D with passive E/F, one G and I, **one
browser campaign, four utterances, maximum four minutes wall-clock** (including
60-second rate-budget waits if needed), at most two minutes microphone audio.
Do not rush natural conversation past the five-start limit. Any resumed SDK
opening consumes the same budget; stop before a fifth utterance. This pilot
does not pass the separate speaker comparison, controlled disconnect recovery
or dictionary A/B. Those are separately approved extensions, not hidden extras.

## 7. SMS acceptance — not dispatch-ready

No recipient selected. User must supply exact test recipient and confirm
authority/consent, account type, destination country and approved SMS sender.
Use one synthetic grant, SMS channel only, **one outbound message**. Do not
start a worker that can consume the existing fixture notification or another
queue. Create a reviewed isolated send scope/empty queue and inspect queued
rows immediately before enabling it; if scope cannot be confined, stop.

Actual adapter body, from `claims/messaging.py:TwilioMessaging.send`:

> Your claims assistance form is available securely: [fresh approved secure customer URL]

The prefix and generated URL are the entire body; do not invent different
marketing text. No token is printed in this plan. After an approved public
customer origin exists, generate the grant and preview the complete body
privately for recipient/body/count/cost approval **before dispatch**. This is
not yet exact-message approval: the URL and recipient are still unknown.
A localhost link is not useful on a remote phone. No public exposure/tunnel is
authorized; an approved existing HTTPS deployment/callback is a prerequisite.

Set `TWILIO_ACCOUNT_SID`, `TWILIO_API_KEY_SID`, `TWILIO_API_KEY_SECRET`,
`TWILIO_AUTH_TOKEN`, `TWILIO_SMS_SENDER`, `MESSAGING_CALLBACK_URL`, encryption
`MESSAGING_KEYS`/`MESSAGING_KEY_ID`, exact `MESSAGING_DESTINATIONS`, countries,
channels and reserve/day/channel budgets. Keep `MESSAGING_ENABLED=false`
until exact approval. Review consent reference/reason and claim revision.

Create link via existing staff `POST /v1/projects/{project_id}/claims/{claim_id}/access-links`
with the existing request contract and one retained Idempotency-Key. Verify
encrypted outbox/grant and one fenced send intent. Replaying the same request
must not issue another grant/send. Track accepted/queued separately from
delivered. Verify signed callback with the actual configured callback URL,
account/attempt correlation and monotonic state; duplicate callbacks must not
duplicate sends. Permit at most two status observations in this proposal.
An ambiguous provider send must be observed/reconciled, never blindly retried
under a new key. An unrecoverable request receipt requires operator investigation.
Do not test failure by sending a second SMS; offline tests cover rejection and
callback ordering. At end revoke the synthetic grant/session and disable sending,
retaining sanitized notification audit. Delivery without recipient observation
is not proof of a usable link.

## 8. Durable synthetic submission — prepared candidate, not ready

Existing isolated harness candidate (synthetic only): claim
`a9caf069-87fb-4869-a3b7-1ad7fdcb626d`, project
`aeae3e53-aa42-4894-9645-f0c99d413231`, database
`xymphony_test_claims_79c6e7274c124ba0`, currently registered revision 1.
No fields were completed or submitted this task. The designated acceptance
DB has no claim; do not transfer the fixture IDs/mapping into it. Before approval
choose this candidate with matching API 8002 or explicitly prepare a fresh
designated-DB fixture. The approved claim identity must be pinned, not inferred.

Prerequisites: fill fictional values using authorized field routes, complete
operator-only reviews, real evidence scan/review or legitimate applicability,
end/settle all voice attempts, load canonical final review and capture current
claim/form revision and snapshot digest. No hard-coded historical revisions.
Do not weaken requirements to manufacture ready status. Browser review and
customer field attestations are not business completion or insurer filing.

Exact endpoint: `POST /v1/customer/claim/submit` (`routes/claim_review.py:customer_submit`).
Normal claim-scoped cookie, Origin, CSRF and `X-Claim-Context`, retained
Idempotency-Key; body: `expected_claim_revision`, `expected_form_revision`,
`snapshot_digest`, `text_version="final-intake-accuracy-v1"`,
`authorize_submission=true`. `CustomerIntake.submit` locks the claim, rejects
active attempts/unsettled voice, reuses `ReviewService.confirm` validation,
persists immutable snapshot/confirmation and an `intake_submit` operation
receipt plus `intake_submitted` event. Result is state `submitted`, destination
`claims_review`. Do not assert a new claim status enum or dedicated submission
table: the durable receipt/snapshot is the implemented submission representation.

Approval request, once ready: submit this exact identified synthetic snapshot
once to platform review; then perform one same-key identical replay and one
different-key identical replay to prove no duplicate submission. No provider
cost expected. Verify committed `claim_final_snapshots`, `claim_review_operations`,
event stream and staff final-review submission metadata after a new DB connection
and browser reload; customer editing becomes read-only. A changed digest must
conflict; test that offline rather than modifying the approved snapshot live.
Do not show success on 409/5xx. Preserve receipt on timeout and query canonical
review before retry. No insurer receives anything.
Cleanup: retain clearly identified synthetic audit; revoke its grant/session
after acceptance. No delete/drop/reset is proposed; retention/deletion needs
a separately reviewed procedure.

## 9. Document/scanner acceptance

Source: `claims/evidence_files.py`, `review.py`, `review_jobs.py`,
`review_models.py`, `routes/claim_review.py`, frontend `final-review.tsx`.
Real ClamAV INSTREAM service absent; `CLAIM_SCANNER_HOST` not configured.
Configure a trusted private scanner using `CLAIM_SCANNER_HOST`,
`CLAIM_SCANNER_PORT` (default 3310), `CLAIM_SCANNER_TIMEOUT_SECONDS` (default
10). Do not use the harness's explicit fake-clean scanner option for acceptance.

Evidence accepts PDF/PNG/JPEG, <=5 MiB/file, <=20 versions, <=40 MiB/claim.
PDF: strict parse/signature/EOF, 1–100 pages, no encryption; reject active
content, actions, embedded files, AcroForms and bounded excessive objects.
Images: validate actual format and decoding, reject decompression bombs or
>20 million pixels. Extension, declared MIME and content must agree; reject
traversal/double-extension names. No OCR/semantic claim-field extraction from
evidence is implemented here; RAG document ingestion is a separate capability.
Evidence/private PDF bytes live in authorized DB records; recording filesystem
storage is separate. Upload is neither clean scan nor operator acceptance.

Proposed files/effects, requiring separate scanner-test approval:

| Synthetic case | Expected result | Current evidence / physical need |
| --- | --- | --- |
| `acceptance-damage.png`, generated fictional diagram <100KiB | Authorized upload, private stored bytes, actual scanner clean, then staff review; canonical requirements update | Local validator tested; real scanner/storage/browser upload pending |
| `acceptance-report.pdf`, one inert fictional page <100KiB | Strict validation, real scan, authorized review/download | PDF parser tested; operational path pending |
| `acceptance-photo.jpg`, generated image <100KiB | Same; mobile picker usable | Decoder tested; iOS/Android physical picker/camera needs user action, no real document |
| empty/oversize, wrong MIME/signature, encrypted/active PDF, oversized image | Sanitized 422; no partial accepted evidence | Offline cases; inspect named test coverage before claiming each automated |
| conditional police report without established applicability | Upload blocked; no contradictory requirement completion | Offline/browser guard previously verified |
| scanner unreachable | `unavailable`, never clean; rescan only after restored service | Offline/mock behavior; real outage test pending |
| wrong customer/revoked grant/download | Unauthorized, no bytes leaked | Isolated API coverage, repeat real browser negatives if approved |

Bound operational test to three small benign files, one upload each, one
authorized download each and one denied download; no malware signatures or
real customer documents. Record content SHA256, MIME/size, evidence/version
revision, actual scanner verdict, review decision and authorization outcomes.
Retain synthetic data/audit, no destructive cleanup. Browser camera/capture
is separate approval and cannot be inferred from a desktop upload. No scanner
container or external definition update was started in this planning task.

## 10. Usage, costs, stop conditions and cleanup

No verified account rates/balances are available. **No numeric price or free
tier guarantee is asserted. Monetary approval is not execution-ready.** Obtain
account-dashboard rates, currency, billing minimums and available quota without
generation probes; then present an exact estimated total/approved ceiling.
Local application budgets are admission controls, not a guaranteed vendor bill cap.

| Campaign | Proposed maximum use | Provisional cost calculation |
| --- | --- | --- |
| Readiness/publish auth | One Groq model-list request; no generation probe | Account terms unknown; separately authorize exact request |
| Voice pilot | One campaign, 4 utterance STT starts plus any evidenced resume start (respect rolling cap), <=4min wall-clock /2min captured audio; <=4 response turns, budget <=16 LLM completions if tool loops, <=12k aggregate input and 2k output tokens, <=4k synthesized characters | LiveKit connected minutes + actual billable STT minimum/session time + token rates + TTS character/audio rates; amounts unknown; approved runtime budgets must enforce compatible bounds or pilot stays blocked |
| Speaker comparison | One further campaign, <=2min/2 utterances, <=2 response turns | Same formula, separately budgeted |
| Recovery extension | One controlled reconnect, <=2min/2 utterances, <=2 response turns | Same; do not repeat if cleanup uncertain |
| Optional pronunciation A/B | Two identical-text TTS syntheses; zero dictionary creates unless separately approved | Two syntheses plus any approved dictionary resource cost |
| SMS | One outbound message, actual billable segments calculated from final Unicode body/URL; <=2 status observations | Country/sender/segment rates, carrier fees/taxes and account terms unknown; one message is not necessarily one segment |
| Submission | One snapshot submission plus two idempotent replays | No provider request intended; local DB/storage effects only |
| Scanner | Three files, <=300KiB total, 3 authorized +1 denied download | Local compute/storage; any new hosted scanner/definition-download terms reviewed first |

Limits are proposals, not claims that current agent budgets already enforce them.
No arbitrary provider switch or automatic retry is part of approval.

Global immediate STOP conditions and response:

- Unexpected charges/quota/rate error: observe typed error/reservations and account
  usage; stop new starts, retain cooldown, no credential rotation to evade limits.
- Unauthorized room/agent, duplicate runtime: compare pinned IDs/hash and active
  DB attempts/assignments; stop local capture, investigate exact ownership before
  cleanup. Never delete another customer's room.
- Uncertain remote cleanup: retain quarantine/lease, stop campaign; provider
  acknowledgement/transport evidence required. TTL/process exit is insufficient.
- Sensitive logs/cross-customer exposure: stop interaction and new traffic,
  restrict evidence, revoke only the approved synthetic access; no raw payloads
  in report. Preserve incident evidence privately.
- Unexpected message/submission: stop new dispatch and mutations, inspect durable
  receipts/callback history; don't retry, delete audit or claim external recall.
- Stale overwrite/inconsistent fields: freeze edits, retain revisions and dirty
  draft, refetch canonical authorized snapshot; no compensating guessed writes.
- Provider failure: end the exact connection if safe, retain committed turns,
  record error category, restore safe gates after managed cleanup is observed.

## 11. Secure configuration and physical actions

Supply missing credentials through the **ignored acceptance-worktree `.env`
or process environment**, not chat, tracked files, screenshots or original
checkout. Required names: `LIVEKIT_URL`, `LIVEKIT_API_KEY`,
`LIVEKIT_API_SECRET`, `ASSEMBLYAI_API_KEY`, `GROQ_API_KEY`, `SARVAM_API_KEY`;
Twilio values/policies in section 7 only if approving SMS. Select exact
published binding, mapping and stable AssemblyAI account scope. Technical
owner handles startup/review; user supplies only private account details,
recipient/consent, spending decisions and physical observations.

Physical voice: open the approved claim in one Chrome/Edge tab, select mic and
headphones, deliberately Start Claim and allow microphone, speak B–D phrases,
report exact audible errors, click pause/resume/end when prompted. Speaker
comparison, device capture and dictionary listening are separate steps/gates.
No microphone was accessed during preparation.

## 12. Approval matrix and execution order

| Action | Readiness | Requires my approval? | Exact approval needed |
| --- | --- | --- | --- |
| Inspect local configuration | Completed, presence only | No | None |
| Verify local services | Completed, local 200/leases | No | None |
| Verify database mapping | Completed; absent/invalid | No | None |
| Provider authentication requests | Blocked by credentials | Yes, externally observable | One Groq publish-time model-list request for approved model/account; any further provider request separately scoped |
| Live voice session | Blocked by credentials/version/quota/cost | Yes | Pilot A–D/G/I, one campaign, 4 utterances, 4min wall-clock/2min capture, listed providers and final priced cap; optional extensions separately |
| Physical microphone test | Not run | Yes | Deliberate Start Claim, chosen mic/headphones and permission; exact phrases above |
| Twilio SMS | Blocked; recipient/body URL/cost/callback unknown | Yes | Final exact recipient, complete private body, sender, one message/segment estimate, monetary cap and callback/cleanup scope |
| Durable synthetic submission | Candidate exists but incomplete | Yes | Exact candidate DB/claim, current snapshot digest/revisions; one submit +2 idempotent replays, retained review audit |
| Scanner synthetic tests | Validator tests pass; real scanner absent | Separate approval required for proposed operational uploads/service setup | Three named benign fixtures, bytes/storage/download/review effects above; physical camera separately |

Order: (1) supply private configuration/account constraints; (2) approve one
publish-time availability request and synthetic version selection; (3) verify
mapping/profile without a voice probe; (4) approve priced headphones pilot and
physical interaction; (5) inspect settlement before any speaker/recovery extension;
(6) separately provision/approve real scanner tests and satisfy review prerequisites;
(7) approve the exact durable synthetic snapshot submission; (8) SMS only after
approved reachable HTTPS origin/callback, recipient, full body and final cost.
SMS may remain independent of the local voice campaign. Never unblock it by
exposing this workstation publicly under this planning authorization.

Known gaps: no account/provider authentication or live audio evidence, no
eligible version, no real scanner, no public callback/customer origin, no
operational submitted snapshot, no verified phone capture/TLS deployment. The
initial prior-run background RuntimeError was not reproduced; current health
doesn't explain that incident. Historical acoustic failures and documentation
disagreement about pronunciation dictionaries remain unverified against current
accounts. Live acceptance must record actual results rather than inherit old PASS.
