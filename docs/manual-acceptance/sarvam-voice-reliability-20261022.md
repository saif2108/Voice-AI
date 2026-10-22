# Sarvam voice reliability investigation — 2026-10-22

## Failed live acceptance evidence

Agent `42c26413-fb60-4f4d-b01d-be50aed6190a`, published Sarvam version
`6992a5d0-788d-4b21-837f-005fdca98206`, runtime
`0e0bcb7d-6d72-481c-afe4-4cba0b9b755b`, business attempt
`caae40f4-9c93-4014-81de-46cf422753c9`.

The user reported accurate transcription but choppy/interrupted playback,
spontaneous pauses/disconnects, and repeated generic turn failures. This is a
failed voice acceptance test, not a successful end-to-end acceptance.

Read-only persisted telemetry: 44 successful STT observations; two cancelled STT
observations; five successful TTS observations (maximum 17,319 ms); seven successful
LLM calls and a cancelled call; provider observations included `rate_limit` and
`unknown`. Three tool executions succeeded. Five user/assistant message pairs
were committed. These numbers do not prove that all audio was audible or that
all intended turns succeeded. The form reached revision 7, but the expected
"Synthetic Orchard Road" location was not found in the persisted field state.
Location acceptance remains unverified.

Worker logs explicitly reported AssemblyAI "Unauthorized Connection: Too many
concurrent sessions (code=1008)". The adapter incorrectly discarded the SDK's
`message` attribute and categorized it as unknown; matching Unauthorized first
would also incorrectly treat account capacity as invalid credentials.

The runtime was already paused with no room when investigation began. Safe
launchers replaced only API/voice dispatcher, restoring all external-action gates
to false. No extra live provider requests, recordings or microphone captures
were made during repair. PostgreSQL/dashboard/background worker were retained.

## Code defects addressed

1. **LiveKit reader blocked on an entire assistant response.** Speech-end awaited
   the runtime finalizer, including STT termination, LLM, TTS and output. During
   that time incoming microphone frames were not consumed. Speech completion is
   now a bounded, tracked background task; the reader continues in real time.
   Shutdown cancels completion work and cannot start a new response from track
   teardown. Existing fake-transport synchronous semantics are unchanged.
2. **Provider streams were not explicitly closed on early returns.** Python's
   async-for does not guarantee immediate async-generator closure. Runtime STT,
   LLM and TTS streams now close before returning or starting another request.
   AssemblyAI cleanup survives turn cancellation and uses immediate socket close,
   avoiding a second graceful-termination wait. SDK connection retries are off;
   application admission/cooldown remains authoritative.
3. **AssemblyAI errors lost their real category.** The real SDK `message` is now
   normalized and concurrency rejection is classified before authentication.
   Sanitized `rate_limit` reaches the existing account-wide cooldown and UI.
4. **Queued playback survived interruption.** A genuine AgentInterrupted event
   now clears the LiveKit audio-source queue, rather than leaving already queued
   syllables to play after the turn was cancelled.
5. **Sarvam buffered the full response.** Default synthesis now uses the official
   HTTP streaming endpoint with explicit raw `linear16`/16 kHz, aligned 20 ms
   frames, cancellation and size bounds. Explicit `streaming=false` retains REST
   compatibility. No automatic retry or paid fallback was introduced.
6. **UI watchdogs paused sessions automatically.** A slow-turn watchdog now
   reports a warning without calling Stop voice. A stale status response from an
   earlier connection cannot disconnect a new connection after JSON parsing.
   Actual terminal server status and fatal microphone errors still stop audio.
7. Per-frame microphone diagnostic logging moved from INFO to DEBUG.

No speech-detector thresholds were guessed or increased, and no authentication,
claim authorization, provider quota, timeout or ownership guard was removed.

## Regression coverage and validation

- Mocked LiveKit stream keeps draining while speech completion is blocked.
- Shutdown cannot synthesize a final response or leak pending speech tasks.
- Genuine runtime interruption clears output; cancellation waits for closure.
- Real SDK-shaped capacity errors normalize correctly; cleanup closes immediately.
- Mocked Sarvam binary chunks yield PCM before HTTP completion, preserve sample
  alignment, reject malformed formats, and close on cancellation without retries.
- UI watchdog warning and stale-connection guards.
- Broad Python regression suite: **686 passed**. Mypy: **234 source files passed**.
- Ruff on repaired Python modules/tests: passed. `git diff --check`: passed.
- Dashboard library tests: **59 passed**. TypeScript passed. ESLint: no errors,
  one existing effect warning in the agent voice settings page.
- Isolated Webpack production build: passed (19 static pages). The isolated
  workspace avoids existing OneDrive `.next` locks without deleting build data.

API and voice dispatcher were subsequently restarted with the repaired code and
the authorized voice-only profile for a controlled human browser retest. All
other external-action gates remain false. API health/readiness and dashboard
login returned HTTP 200; both worker health commands exited 0. No microphone
or new provider request was initiated by the repair process. Human retest is
pending; audible quality and the new live streaming endpoint are not yet accepted.

## Remaining live acceptance

### First repaired-code retest: failed

The human tester again reported transcripts followed by a generic turn failure.
Logs at 08:15–08:16 UTC show repeated AssemblyAI concurrent-session rejections.
Inspection of the installed SDK establishes that `RealTimeError` subclasses
`Exception` and stores its text in exception arguments, with no `message`
attribute. The earlier test used an inaccurate stand-in with a `message`
attribute; it did not cover the actual exception class. The adapter now handles
exception text, and the regression uses the installed SDK's real error type.
A separate offline regression verifies that this normalized failure activates
admission cooldown and blocks a second connection attempt without provider I/O.

Handled STT/TTS errors had also incorrectly left their operation summaries marked
`ok`. They now record the sanitized failure code; both stages have regression
coverage. Existing historical observations are not altered.

One LLM/TTS turn started successfully, but speech-start cancelled playback about
150 ms after the first published frame. The tester used laptop speakers and
reported no other voice client. Acoustic feedback is suspected, not proven;
there is no captured audio evidence establishing whether that speech boundary
was echo, background noise or intentional speech. No VAD thresholds or barge-in
semantics have been changed. A headphones-versus-speakers comparison is pending.
Read-only checks after Stop showed zero requested runtime rooms, zero active
provider admission slots and zero active cooldowns locally. Those checks cannot
measure external account-wide sessions or prove provider capacity is available.

Provider capacity remains an external constraint; these fixes do not create
AssemblyAI slots or Groq quota. The precise cause of the earlier Groq `unknown`
observation was not retained in sufficient detail and must not be invented.

### Subsequent busy-message retest: Groq rate limit confirmed

At 08:30 UTC (11:30 Asia/Riyadh), the worker recorded Sarvam synthesis starting
and completing for one turn. A later turn reached Groq, executed the claim tool,
and then Groq rejected the continuation with `RateLimitError`, vendor code
`rate_limit_exceeded`. A subsequent LLM attempt was rejected by local admission
cooldown. This is a Groq LLM capacity failure, not evidence of failed microphone
capture or a Sarvam authentication failure. The retained evidence does not
identify whether requests, tokens or a daily quota caused the vendor limit.
Audible clarity and the speaker/headphone comparison remain unverified.

The runtime was stopped/paused with no room or active local admission slots.
API and voice dispatcher were returned to the documented **safe profile**, all
external-action gates disabled. Dashboard, PostgreSQL and background worker
were retained. No provider probes or automatic retries were made. Resume live
acceptance only after reviewing the Groq account's limits for the pinned model;
do not change providers, buy quota, or weaken guards without authorization.

Use one voice tab for the controlled retest and avoid another client using the
same STT account concurrently. Test greeting/playback first. If it fails, stop
there and retain the exact error. Then test the synthetic location proposal,
tool execution/persistence, continuity, interruption and repeat turns. Confirm
audible speech with the human tester; mock PCM tests do not prove listening
quality. Stop voice and restore the safe launcher profile afterward.

The original ElevenLabs version/session and both claim bindings are preserved.
No migrations, account/credential changes, commits or pushes are part of repair.
