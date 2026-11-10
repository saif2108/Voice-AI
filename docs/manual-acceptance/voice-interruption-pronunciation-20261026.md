# Voice interruption and pronunciation follow-up — 26 October 2026

Continuation of [the 22 October checkpoint](voice-reliability-20261022.md).
**Voice acceptance remains NOT PASSED. No live test was authorized or conducted
in this follow-up.** Historical listening results are not new validation.

## Findings: proven versus unresolved

| Finding | Evidence and disposition |
|---|---|
| Streaming gaps incorrectly changed interruption policy | **PROVEN code defect, reproduced offline.** `queued_duration == 0` was treated as no assistant output even while synthesis continued. The output-time 120 ms confirmation then fell back to the listening-time 40 ms onset. A 40 ms transient in that gap could interrupt an unfinished answer. |
| Stale speech-start replay | **PROVEN missing guard, reproduced offline.** Ends were checked against the current utterance ID, but an old duplicate start could cancel a newer turn. The bridge now ignores IDs in a bounded 64-utterance recent history. This is not an unlimited replay ledger or replacement for transport ownership. |
| Laptop-speaker echo caused the historical interruption | **UNPROVEN.** The human reported an unintended interruption using laptop speakers. No retained audio or synchronized actual capture-settings record identifies its acoustic cause. The code defects above are possible contributors, not a retroactive explanation of that event. |
| Residual sustained echo versus genuine speech | **UNRESOLVED architecture limit.** Identical residual speaker PCM and near-end user PCM have identical RMS decisions. A deterministic test explicitly demonstrates that sustained echo can still cross the boundary. No claim that the system recognizes intent. |
| Overlapping input/output streams or cancellation race caused the historical event | **UNPROVEN.** Existing identity/track admission, utterance/generation fencing, output serialization, cancellation and per-stream Sarvam cleanup are retained and regression-tested. No historical stream capture proves that one of these caused the reported failure. |
| Browser echo cancellation was effective | **UNPROVEN.** The app requests echo cancellation, noise suppression and automatic gain through LiveKit/WebRTC. Requested settings are not effective settings, and effective settings are not proof of acoustic removal. The next test can inspect browser-reported settings in the UI. |
| “vehicle” was misspelled by Groq | **Not supported by the existing evidence.** The previous checkpoint verified correct spelling in the actual synthesis input. Incorrect TTS pronunciation is plausible; exact phonetic behavior still requires listening evidence. |
| Latest provider-busy origin | **UNCHANGED / UNCONFIRMED.** Historical summaries retain normalized LLM `rate_limit`, not enough information to establish the latest vendor HTTP code or local admission origin. No quota probe or automatic retry was issued. |

### Actual path

1. `apps/dashboard/app/components/voice-session.tsx` asks LiveKit to enable the
   microphone with WebRTC echo cancellation, noise suppression and automatic gain.
   It now reads only those three booleans from the actual track's `getSettings()`.
   No device/group IDs, labels or audio are retained by this diagnostic.
2. LiveKit publishes microphone audio to the owned room. The worker admits the
   expected browser identity and one input track; the existing WebRTC transport
   is unchanged.
3. `LiveKitMediaTransport._consume_remote_audio` converts received frames to the
   existing PCM contract, buffers onset and asks `AudioActivityDetector` for a
   sustained activity boundary. Silence/low noise creates no input turn.
4. Listening onset remains **40 ms**; output-time confirmation remains **120 ms**;
   RMS floor **250**, endpoint silence **700 ms** and maximum interval **45 s**
   are unchanged. Candidate activity is logged separately from a sustained
   boundary. Neither is authoritative evidence of intentional speech.
5. On a new, nonduplicate boundary, the bridge immediately cancels the old turn.
   Local cancellation invalidates its output, cancels the pipeline and clears
   the LiveKit source queue before asynchronous receipt settlement.
6. A new STT input retains the onset frames. Old utterance-end callbacks cannot
   finalize it; an old duplicate start no longer cancels it.
7. Ordered TTS output stays marked active through source-queue gaps. Final local
   playout, explicit clear or teardown ends that state. An epoch fence prevents
   an old playout waiter from clearing the replacement turn's state.

Local playout completion is not browser-speaker completion. WebRTC jitter buffers,
device latency and room reverberation can outlast it. This patch does not add a
fabricated client playback acknowledgement or a speculative echo-tail delay.
The architecture has no independent speech/echo classifier or acoustic reference
canceller on the server; browser WebRTC processing remains the actual AEC path.

## Code changes in this continuation

| File | Change |
|---|---|
| `packages/realtime/src/xymphony_realtime/livekit_transport.py` | Track active output independently of queue occupancy, fence completion by output epoch, clear on cancellation/teardown, and log candidate versus sustained activity without PCM/transcript content. |
| `packages/agent-runtime/src/xymphony_runtime/bridge.py` | Ignore duplicate recent utterance starts. Announcements also finish the local playout lifecycle and clear output on failure; no live telephone test was performed. |
| `packages/agent-runtime/src/xymphony_runtime/runtime.py` | Correct the announcement generator return annotation so deterministic `aclosing` is type-safe; no business/runtime dispatch semantics changed. |
| `apps/dashboard/app/components/voice-session.tsx` | Read-only “Microphone processing (last capture)” details show effective browser booleans or “not reported”; no fake AEC-success state. |
| `packages/contracts/src/xymphony_contracts/sarvam.py` | Add optional, validated `dict_id` to the existing shared version/adapter validator. |
| `packages/providers/src/xymphony_providers/sarvam_tts.py` | Forward optional dictionary ID on existing REST and HTTP-stream paths; include an ID digest in the effective profile. |
| `tests/unit/realtime/test_output_activity.py` | New deterministic queue-gap/transient, quiet/noise, genuine-input/onset, sustained-echo limitation, stale playout and announcement lifecycle cases. |
| `tests/unit/runtime/test_reliability_boundaries.py` | Extend old-turn regression to cover duplicate stale starts as well as ends. Existing blocked-settlement/immediate-clear and stale-output checks retained. |
| `tests/unit/providers/test_sarvam_tts.py` | Dictionary model/path forwarding, original-text preservation, candidate “vehicle” entry, invalid values, null compatibility, config hash/profile and rejected-dictionary no-retry tests. Existing cancelled/overlapping stream tests retained. |
| `apps/dashboard/app/lib/voice-session.test.mjs` | Effective settings versus unavailable settings; device identifiers must never appear in rendered diagnostics. |
| `docs/sarvam-tts.md` | Optional dictionary configuration, compatibility and limitations. |
| `docs/manual-acceptance/voice-reliability-20261022.md` | Add dated continuation link; preserve historical results and limitations. |
| This document | Findings, actual validation and proposed controlled experiments. |

All other starting modifications/untracked files are preserved. No Git sync was
necessary; branch remains `main`, HEAD `d4670d8559d851775c77f07815217d09274a6f81`.
Nothing was staged, committed or pushed.

## Sarvam API contract and implementation boundary

Checked against official sources on 26 October 2026:

- [Dictionary creation reference](https://docs.sarvam.ai/api-reference/pronunciation-dictionary/create):
  `POST /text-to-speech/pronunciation-dictionary`, multipart `file`, returns
  `dictionary_id`. Explicitly documents v3 and v4 Flash, 10 dictionaries per user,
  100 words per dictionary, 1 MB maximum.
- [HTTP-stream request reference](https://docs.sarvam.ai/api-reference/text-to-speech/convert-stream)
  and [REST reference](https://docs.sarvam.ai/api-reference/text-to-speech/convert):
  optional string/null **`dict_id`**, explicitly supported by `bulbul:v3` and
  `bulbul:v4-flash`. Existing endpoints and request codecs remain unchanged.
- [Dictionary guide](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/pronunciation-dictionary):
  top-level `pronunciations` maps BCP-47 language codes to word/replacement strings.
  Only the matching language's entries apply. **Documentation conflict:** its
  limits table still says “v3 only,” while the endpoint references explicitly
  include v4 and the same guide's examples use v4. The integration follows the
  endpoint contracts; actual v4/account acceptance and audible effect are untested.

The adapter accepts an existing dictionary resource ID, not an inline dictionary,
file path, upload or dictionary-management command. Omitted/null IDs leave existing
requests unchanged. Nonstring, empty, whitespace/control/non-ASCII and IDs over
256 characters fail locally before HTTP. The 256-character/printable-ASCII bound
is an application input constraint, not a claimed vendor ID schema. No vendor
prefix or undocumented parameter was inferred from an example.

No ID existence, account ownership or dictionary language/content is checked by
this local validator. A rejected configured dictionary fails normally, with no
retry that silently removes it. Optional `dict_id` is included in the immutable
agent config hash. The effective speech profile stores only an ID digest;
**this is not a content/version hash**. Vendor dictionaries can change under the
same ID, so a listening campaign must retain its reviewed contents separately.

Candidate upload-file shape used as an offline fixture:

```json
{"pronunciations":{"en-IN":{"vehicle":"vee uh kuhl"}}}
```

This is an illustrative plain-text dictionary replacement, **not an approved
pronunciation or a proven fix**. Ordinary synthesis/display text remains “vehicle.”
No phonetic spelling, SSML or inline substitution was injected into user/LLM text.
The mock verifies request forwarding and text preservation, not sound. No dictionary
was created/uploaded, no resource ID obtained, and no voice/model/pace changed.
There is no new dictionary-management UI; configuration uses the existing Sarvam
`tts.params.dict_id` path after separate authorization to prepare a test version.

## Fresh validation — do not reuse the old totals

| Command/check | This continuation |
|---|---|
| Pre-edit narrow baseline: provider + realtime + interruption/bridge suites | **127 passed**. |
| Narrow dictionary/output/runtime cases, before final announcement case | **97 passed**. |
| Final narrow cases | **98 passed**. |
| `pytest tests/unit -q --tb=short` | **1,115 passed**, 2 existing deprecation warnings. |
| `pytest tests/reliability -q --tb=short` with explicit isolated URL | **18 passed**, 1 existing deprecation warning. |
| `node --test app/lib/voice-session.test.mjs` | **15 passed**. |
| `node --test app/lib/*.test.mjs` | **74 passed**. |
| `npx tsc --noEmit --incremental false` | Passed. |
| `npm run lint` | No errors; same pre-existing effect warning in agent voice settings at line 88. |
| Production build: `npm run build -- --webpack` | Passed, TypeScript and 19 static pages included. |
| `mypy --no-incremental` | Passed, 236 source files. |
| Scoped Ruff, `git diff --check` | Passed. |

Counts overlap. One new announcement fixture initially lacked the required room
name; fixed before its passing rerun. Mypy initially rejected `aclosing` on a
generator annotated only as `AsyncIterator`; the annotation now reflects its
actual `AsyncGenerator` return. No broad error suppression was introduced.

No acceptance-DB suite was run: its rollback fixtures still perform transient
writes, which this task forbids. The existing separate
`xymphony_test_voice_reliability_20261022_155346` was verified read-only at
`0037_claim_handoffs` before use. Reliability tests insert unique synthetic rows
only there and retain them. No database creation, migration, truncation or reset.
No normal-development or acceptance records were edited.

The build used a fresh temporary monorepo copy outside OneDrive, excluded `.env`,
and reused installed dependencies through a junction. No installation or deletion
of the checkout's build data. Historical temporary build folders were retained.

At inspection, no API/dashboard/voice/background service process was present on
the expected application ports; PostgreSQL host port 5433 was listening. Nothing
was restarted or enabled. The last verified operational profile remains the
historical safe/off profile; absence of processes is not a live gate-value probe.
No microphone, paid provider probe, audio upload, call, message or public exposure.

## Proposed experiment A: false interruption and speaker feedback

**NOT RUN. Requires explicit authorization before services/gates or live voice.**

1. Review provider quota in the provider account dashboard without a generation
   probe. Agree on a maximum **four synthetic user turns** across this experiment;
   stop the whole campaign on the first busy/rate-limit, authentication or startup
   failure. Do not repeat probes or change quotas/cooldowns/providers.
2. After authorization, check current services/PIDs and the synthetic session's
   eligibility. Use the safe acceptance launcher and coherent updated API/worker/
   dashboard. Enable only browser voice; keep calling, messaging, media, post-call
   uploads and handoff off. No claim rebinding or replacement session without
   authorization. Capture stdout/stderr to private local logs before testing.
3. Use one Chrome/Edge tab, a quiet room, the same microphone, same browser and
   pinned Groq/AssemblyAI/Sarvam version. Leave voice/pace unchanged. Record the
   three **actual** processing labels after capture starts; absent reporting is
   “unknown,” not enabled. No audio recording/upload added for diagnosis.
4. **Condition A, headphones:** turn off laptop speakers. Ask “Introduce yourself
   in one sentence.” Stay silent while it speaks. Observe candidate/onset logs,
   audio clarity, completeness, return to Listening and message status. If clear,
   use one further synthetic turn that requests a longer reply; intentionally say
   “Stop” during output and stay quiet. Note when the user intentionally spoke.
5. Stop voice, then **Condition B, laptop speakers:** use the identical microphone
   placement and agreed fixed speaker volume. Repeat the same two-turn pattern.
   Do not adjust VAD thresholds, gain or provider configuration between conditions.
   Do not add dictionary changes during the acoustic comparison.
6. Record per-condition starts, unintended interruptions, intentional interruption
   response, exact errors, session/turn identifiers and local timing observations.
   No false turn/clear while silent is required. A genuine interruption must clear
   old output promptly, never resume its tail, and leave the UI/capture recoverable.
   A manual observation cannot establish a 200 ms p95/p99 latency target.
7. False interruptions only on speakers would support an acoustic-feedback
   hypothesis, not prove its mechanism. Failures on headphones require further
   VAD/event/capture diagnosis. Both clean conditions are a small-sample result,
   not proof of production echo robustness. Any unintended cancellation is FAIL.
8. Stop voice, verify settled state/no active request, then restore safe gates.

For deterministic noise coverage this patch already tests silent/low-energy input,
brief 40 ms transients, and sustained input. **Do not** treat that as a recorded
real echo test. A learned VAD alone would still classify speech-shaped echo as
speech; a replacement DSP stack or arbitrary threshold increase is not justified.

## Proposed experiment B: pronunciation only

**Separate authorization and budget required; do not combine with experiment A.**

1. Agree on the intended pronunciation with the listener. Review the candidate
   dictionary contents/language before any external creation or upload. The sample
   above is not automatically suitable for the desired accent.
2. Only after authorization, obtain one approved dictionary ID through Sarvam's
   documented dictionary resource flow, or use an already approved resource.
   Confirm account ownership and the `en-IN` entry without exposing credentials.
3. Use two separately prepared immutable synthetic configurations, preserving the
   current ElevenLabs and Sarvam versions: A has no dictionary; B differs only by
   `tts.params.dict_id`. Keep `bulbul:v4-flash`, `simran_en_customer`, `en-IN`,
   `pcm_16000` and pace 0.95 identical. Publishing/model availability checks can
   themselves use providers and need inclusion in that separate authorization.
4. Prefer a bounded direct TTS-only listening comparison with identical synthetic
   text, “The vehicle is parked safely.” This isolates Sarvam from LLM variation
   and microphone echo. A dashboard test instead must verify **identical persisted
   synthesis text** before comparing audio; changed LLM wording invalidates it.
5. Expected: requests differ only in optional dictionary ID, ordinary text remains
   spelled “vehicle,” audio remains ordered/clear, and B audibly matches the agreed
   pronunciation without altering neighboring words. Have the listener identify
   the word without being told which configuration was used.
6. **PASS** only with actual vendor acceptance, confirmed dictionary use and
   listener-approved pronunciation. Unchanged bad pronunciation, new distortion,
   wrong-language matching or false success is FAIL. Vendor rejection/limit or
   absent dictionary is BLOCKED, never an automatic fallback or PASS.
7. Make at most the agreed two syntheses; no automatic retry. Do not upload real
   call/customer audio. Retain safe metadata and operator feedback, not secrets.

## Exact next action

Keep voice stopped. Review provider capacity and then explicitly authorize the
bounded **headphones-versus-speakers** experiment if ready. Pronunciation resource
creation/listening is a separate approval. No live test is started by this report.

**Voice acceptance remains NOT PASSED.**
