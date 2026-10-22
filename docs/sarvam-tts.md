# Sarvam TTS integration

Verified against official documentation on 2026-10-22. No live synthesis,
provider balance lookup, real audio upload, database migration or agent update
was performed during implementation. Existing external-action gates stay unchanged.

Current reliability follow-up: [voice repair and retest evidence](manual-acceptance/sarvam-voice-reliability-20261022.md).

## Configuration and version flow

ElevenLabs remains the default for new agents and unchanged published versions.
Agent Overview and Voice & Speech share the TTS selector. Changing provider
explicitly resets model, speaker and synthesis parameters to compatible values.
Changing Sarvam models resets the speaker; v3 short names are invalid on v4.
The current server-side catalog snapshot includes 222 official v4 persona IDs.
It is shared with the dashboard, packaged with the contracts, and requires no
provider request to populate the UI. Refresh this snapshot deliberately when
Sarvam changes its catalog; arbitrary pattern-matching is not voice validation.

The existing `tts` binding stores `provider_key`, `voice_ref` and `params` on
AgentVersion. No schema migration is needed. Save updates a draft or creates a
new draft; publish and create a **new session** to use the new configuration.
Existing sessions continue using their pinned version.

Recommended first configuration (a recommendation, not a listening comparison):

```json
{
  "locale": "en",
  "tts": {
    "provider_key": "sarvam",
    "voice_ref": "simran_en_customer",
    "params": {
      "model_id": "bulbul:v4-flash",
      "speed": 1.0,
      "output_format": "pcm_16000"
    }
  }
}
```

`sanchita_en_insurance` is another catalog option to audition. For the stable v3
alternative use `model_id: bulbul:v3` and a v3 speaker such as `shubh`.
`params.temperature` is optionally supported (0.01–1, default 0.6).
The agent locale is authoritative: `en` maps to `en-IN`, `hi` to `hi-IN`.
Unsupported locales are rejected when saving. The v4 catalog currently excludes
Malayalam/Odia; use v3 for those languages despite broader marketing language.

Configure **SARVAM_API_KEY** privately in the existing server secret environment
or operator-managed root `.env`. Never use a NEXT_PUBLIC variable or put a key
in an agent's params. This implementation does not edit `.env`. API and workers
must inherit the credential through the existing environment-loading launcher.
Missing credentials fail initialization with the variable name only. Production
voice startup requires LiveKit, AssemblyAI and at least one supported TTS key;
the provider chosen by each agent still requires its own key. No fallback to a
different paid provider occurs.

## Audio, latency and failure semantics

Registry -> version-derived TTSRuntimeConfig -> existing ProviderAdmission ->
AgentRuntime -> Sarvam adapter -> TTSOutputAudioResolver -> media bridge ->
existing browser/LiveKit output path. Admission preserves account-wide slots,
cooldown and request deadlines, as for ElevenLabs.

The default adapter now uses `POST https://api.sarvam.ai/text-to-speech/stream`
with server-only `api-subscription-key`, `output_audio_codec=linear16` and an
explicit 16,000 Hz sample rate. Binary PCM is aligned across arbitrary HTTP
boundaries and emitted as 20 ms mono int16 frames (640 bytes), as soon as it
arrives. It is HTTP audio streaming of a complete text segment, not incremental
LLM-token input. Unexpected content types, container headers, odd samples,
empty output and oversized responses fail safely. No replay/fallback occurs.

For explicit buffered compatibility, `tts.params.streaming=false` retains the
original base64/WAV REST endpoint and validates its 16 kHz mono int16 WAV header.
The runtime output contract remains unchanged for both paths. Existing ElevenLabs
configuration/streaming stays intact. The browser uses the existing media bridge.

Text segments are bounded at 2,500 characters. HTTP timeouts and existing global
provider deadlines remain; cancellation closes the active connection and clears
pending buffers. Streaming's first-frame/cancellation/ordering behavior has been
verified with mocked network boundaries. Real streaming latency and audible
smoothness still require the controlled browser retest described in the follow-up.
Sarvam also supports WebSocket streaming; no parallel WebSocket implementation
or new dependencies were introduced.

400/422 become invalid-request errors; 401/403 authentication; 429 rate/credit
limit; 5xx/service failures provider errors. Responses, exception messages,
headers, claim text and audio are never included in normalized errors. Transport
timeouts and failures are sanitized without chained provider exception output.
There are **no automatic synthesis retries** (including ambiguous failures), no
implicit fallback, and no replay after partial audio. A failed synthesis does
not replace the existing runtime's error handling or conversation persistence.

## Model, price and credit recommendation

| Item | v4 Flash | v3 |
|---|---|---|
| Model | `bulbul:v4-flash` | `bulbul:v3` |
| Recommendation | Initial choice for Indian English claims conversations | Stable alternative; Malayalam/Odia coverage |
| Voice selection | Persona catalog; e.g. `simran_en_customer` | Short names; e.g. `shubh` |
| Published standard price | ₹20 / 10,000 characters (₹2 / 1,000) | ₹30 / 10,000 characters (₹3 / 1,000) |
| REST input | 2,500 characters/request | 2,500 characters/request |
| Starter REST limit | Default 60 requests/minute | Model-specific 30 requests/minute |

v4 is recommended by the official model/API docs, has customer-service personas
and a lower published standard price. Sarvam advertises under 250 ms first audio
for Flash; that is a **vendor claim**, not a measurement of this REST integration.
No promotional discount or account-specific pricing is assumed.

Official docs grant new users **₹100 signup credits**, shared across APIs and
non-expiring. This is a finite credit balance, not unlimited or recurring free
usage. Rate limits are per account, shared across its keys; check the account's
current plan. WebSocket limits are separate (documented Starter: 60 concurrent,
v3-specific 30), but this adapter uses REST.

Actual remaining credits were **not verified**. Sign in privately at
[Sarvam Dashboard](https://dashboard.sarvam.ai/) and open Billing/credits/usage.
For remaining balance B rupees, approximate standard-price TTS capacity is
`B × 500` characters on v4 or `B × 10,000 / 30` on v3. An untouched ₹100 pool
therefore corresponds to about 50,000 or 33,333 characters, respectively,
before other API usage/account-specific charges. These are estimates, not an
assertion about your current balance. Confirm current billing before a paid test.

## Safe operator procedure

1. Review the diff. Configure SARVAM_API_KEY privately; do not post it in chat.
2. At the next planned service restart, use the existing acceptance launcher and
   the acceptance DB (`xymphony_test_acceptance_20261019`, `0037_claim_handoffs`).
   The default safe launcher keeps voice and other external actions disabled.
   No migration or new dependency installation is required.
3. In a disposable agent, open Overview or Voice & Speech, explicitly select
   Sarvam, the recommended model/speaker and English. Save the draft, inspect
   Versions, then publish when authorized. Existing agents were not edited by
   this implementation.
4. **Live test remains deferred.** It requires separate authorization to consume
   STT/LLM/TTS credits and enable browser voice. Keep PSTN, messaging, recording,
   post-call uploads and handoff disabled. The launcher's `--provider-config`
   retains operator environment gates; inspect them before using that profile.
   Stop existing API/worker instances before restarting; do not start duplicates.
5. Once authorized, create a new browser-voice session pinned to the new version.
   Compare both providers with the same synthetic response: "Hello. I can help
   you complete your insurance claim. Please tell me what happened." Use no
   customer data. Compare intelligibility, pronunciation, pauses, cancellation,
   latency and repeat turns. Use a separately published ElevenLabs version and
   new session for comparison. Verify the selected provider in worker telemetry.

Do not infer live API/audio success from mock tests. No commits or pushes are
needed to run locally; no Git mutation commands were executed for publication.

## Offline validation commands (repository root unless stated)

```powershell
.\.venv\Scripts\python.exe -B -m pytest tests/unit/providers tests/unit/contracts tests/unit/runtime tests/unit/runtime_worker tests/unit/api/test_production_config.py tests/unit/api/test_configuration_redaction.py tests/unit/api/test_sarvam_agent_config.py -q
.\.venv\Scripts\python.exe -B -m mypy
```

From `apps/dashboard`:

```powershell
node.exe --test app/lib/tts-config.test.mjs
npm.cmd run lint
node.exe node_modules/typescript/bin/tsc --noEmit --incremental false
npm.cmd run build -- --webpack
```

## Change manifest

Paths below are relative to the repository root. Pre-existing claims frontend
changes, acceptance documents/tests and `.env` were preserved byte-for-byte.

Modified:

- `apps/api/src/xymphony_api/config.py`
- `apps/api/src/xymphony_api/provider_admission.py`
- `apps/api/src/xymphony_api/services.py`
- `apps/dashboard/app/agents/[id]/overview/page.tsx`
- `apps/dashboard/app/agents/[id]/voice/page.tsx`
- `apps/runtime-worker/src/xymphony_runtime_worker/bootstrap.py`
- `packages/contracts/src/xymphony_contracts/agent.py`
- `packages/contracts/src/xymphony_contracts/providers.py`
- `packages/providers/src/xymphony_providers/__init__.py`
- `packages/providers/src/xymphony_providers/registry.py`

Created:

- `apps/dashboard/app/components/tts-settings.tsx`
- `apps/dashboard/app/lib/tts-config.ts`
- `apps/dashboard/app/lib/tts-config.test.mjs`
- `packages/contracts/src/xymphony_contracts/sarvam.py`
- `packages/contracts/src/xymphony_contracts/sarvam_voices.json`
- `packages/providers/src/xymphony_providers/sarvam_tts.py`
- `tests/unit/api/test_sarvam_agent_config.py`
- `tests/unit/providers/test_sarvam_tts.py`
- `tests/unit/runtime_worker/test_sarvam_configuration.py`
- `docs/sarvam-tts.md`

The Voice & Speech save path also retains existing STT params, tool bindings,
knowledge-required flag and intelligence policy when cloning a published version.
This prevents a voice-provider edit from dropping unrelated agent configuration.

Validation includes mocked HTTP requests/errors, cancellation during requests,
base64/WAV parsing, sample-rate/channel/PCM framing, buffer bounds, registry and
admission selection, immutable version serialization, mocked API persistence,
runtime-to-media-bridge PCM output, and rendered React configuration controls.
These results do not constitute live provider or browser-audio acceptance.

### Initial integration results recorded on 2026-10-22 (historical checkpoint)

- Python provider/contracts/runtime/worker and selected API regression tests:
  **635 passed** (17.92 seconds).
- Dashboard library/component tests: **57 passed**, including three new TTS tests.
- Ruff over changed Python sources/tests: passed.
- Full mypy: passed, **234 source files**.
- Dashboard TypeScript (`--noEmit --incremental false`): passed.
- Dashboard ESLint: **0 errors, 1 existing warning** in Voice & Speech's
  load-data effect (`react-hooks/set-state-in-effect`); the same effect exists
  at HEAD and was not suppressed.
- Webpack production build: passed initially. A repeat in the OneDrive checkout
  hit `EPERM` unlinking `.next/server/app/agents`. The final sources were copied
  to an isolated temporary workspace outside OneDrive (excluding secrets and
  generated output), reusing installed dependencies; that production build
  **passed**, including TypeScript, all 19 static pages and standalone traces.
  No running development service was stopped and no build folders were deleted.
- `git diff --check`: passed. Original modified/untracked files and `.env`
  retain their baseline SHA-256 hashes. Scan found no existing secret values
  in changed/untracked source files.
- Existing API health/readiness and dashboard login: HTTP 200 after validation;
  both existing worker health probes exit 0. No service was restarted for this
  integration and active processes have not loaded the new backend code yet.
- SARVAM_API_KEY is **not configured** in the inspected process/root `.env`.
  Live synthesis, latency, account credits and real playback remain unverified.

## Official sources

- [Models](https://docs.sarvam.ai/api/getting-started/models)
- [Bulbul models and language coverage](https://docs.sarvam.ai/api/getting-started/models/bulbul)
- [REST API](https://docs.sarvam.ai/api-reference/text-to-speech/convert)
- [Voices and model compatibility](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/voices)
- [HTTP streaming](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/streaming-api/http-stream)
- [Official v4 announcement and price](https://www.sarvam.ai/blogs/bulbul-v4-flash)
- [Pricing (v3)](https://docs.sarvam.ai/api/getting-started/pricing)
- [Credits and rate limits](https://docs.sarvam.ai/api/getting-started/ratelimits)
- [Commercial licensing](https://docs.sarvam.ai/api/getting-started/commercial-licensing)
