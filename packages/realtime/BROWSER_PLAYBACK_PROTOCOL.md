# Playback evidence contract for main frontend integration

Worker event `WorkerAudioQueueDrained` replaces misleading `AudioPlayoutComplete`.
It means ONLY the worker LiveKit AudioSource queue drained. Existing runtime
`local_playout_completed` receipts remain local evidence; browser observations do
not upgrade them. No signal establishes full remote playback or human audibility.

After drainage the worker optionally sends a reliable targeted packet on
`xymphony.runtime` to its explicitly configured browser participant:

```json
{"type":"BrowserPlaybackAcknowledgementRequested","session_id":"<runtime UUID>","turn_id":"<turn UUID>","output_generation":"<same turn UUID>","assignment_generation":"<decimal string>","connection_id":"<room name>","participant_identity":"<bound browser identity>","ack_id":"<random one-use token>","observation":"audio_element_playing"}
```

Browser validates session/room/assignment/turn/output generation and participant;
only process packets from the worker participant. With current generation playback
ready, attached remote audio element unpaused, unmuted, volume > 0 and readyState
>= 2, copy the EXACT received JSON, change ONLY type to
`BrowserPlaybackAcknowledged`, and publish reliable bytes on `xymphony.playback`.
Prefer target worker identity. This observes browser media element state at that
instant; continuous WebRTC tracks cannot establish per-turn completion from it.
Never report on rejected autoplay, stale session/generation or missing audio.

Worker uses SDK-authenticated packet participant identity (never trusts identity
in JSON), exact scope/token/observation equality, 4096 byte cap, one pending
request, five second timeout, and invalidation on clear/new output/disconnect/
reconnect/participant leave. Missing a bound browser disables ack requests.
Bridge retains execution-owner, interruption, assignment and shutdown fences.
Requests are background evidence and do not delay/upgrade turn completion.

On valid observation the bridge broadcasts `BrowserPlaybackAcknowledged` with
the five scope keys above plus observation `audio_element_playing`; token and
participant_identity are omitted. On timeout it broadcasts
`BrowserPlaybackUnconfirmed`, observation `unconfirmed`, with the same scope.
Cancelled/superseded/unowned observations are suppressed. Worker queue events
carry the same five scope keys. All generations are JSON strings.

Main owns voice-session.tsx; this worker has not edited frontend or providers.
The frontend contract above is stable and was confirmed in task commentary.

## Validation and limits

Offline validation command:

```
.venv/Scripts/python.exe -m pytest tests/unit/realtime tests/unit/runtime -q --tb=short
```

447 passed. New focused suites:

- `tests/unit/realtime/test_browser_playback_ack.py`: targeted packet publication,
  all scope/token mismatches, authenticated sender/topic checks, malformed and
  oversized JSON, timeout, cancellation, duplicate/replayed token, request
  replacement, clear/new output/reconnect/disconnect/participant departure,
  publication failure, SIP/no-browser refusal, and packet-vs-clear race.
- `tests/unit/runtime/test_browser_playback_evidence.py`: worker-drain event,
  nonblocking browser evidence, unchanged local receipts, valid/absent/timeout
  reports, shutdown/supersession/assignment/owner/interruption fences.
- `tests/unit/realtime/test_vad_dc_fixtures.py`: deterministic 16 kHz PCM fixture
  metrics, quiet AC onset with DC bias, DC-only end boundary, partial/empty PCM.

Ruff and strict mypy pass for the three modified source files. Existing onset,
interruption, ownership, output ordering and capture lifecycle tests also pass.
Only synthetic speech fixtures using physically constant sample values were
changed to alternating PCM, preserving their amplitude and timing assertions.

VAD change is frame-mean removal before energy gating, with no threshold or
provider parameter increase. Eight synthetic negative fixtures: false starts
4/8 before, 1/8 after. Three quiet/normal AC signal surrogates: misses 0/3 before
and after. These are engineering metrics, not recorded speech accuracy. Loud
sustained hum remains a false start; identical near-end/echo samples remain
indistinguishable. No actual laptop, microphone, browser WebRTC or provider
validation was performed. Browser evidence is transient status, not durable
receipt evidence. The browser implementation and real media validation belong
to main; no hardware/noise/echo fix or human audibility is claimed.
