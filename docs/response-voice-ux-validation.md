# Response, overview, voice, language, knowledge deletion, and composer fixes

Validated on 2026-10-07. This report separates automated evidence from the user's browser checks.

## Changes and causes

1. **Response formatting:** Final model/workflow output previously went directly to the response event, persistence, and TTS. A shared Markdown parser now normalizes the complete final answer before those paths diverge. It removes presentation syntax while preserving identifiers, punctuation, numbers, links, code contents, and paragraphs. Partial model tokens are not sent to speech synthesis. Tests compare the final event, persisted answer, and TTS input.
2. **Overview:** The landing page contained placeholder statistics and an unconditional empty state. A small authenticated `/v1/projects/{project_id}/overview` endpoint now counts the existing project/organization rows independently of agent-list pagination. It returns total agents, total/active sessions, committed message count, and five recent agents. The UI has loading, retry/error, and genuine empty states. Message count is the supported usage metric; it is not billing usage.
3. **Voice recovery:** Synchronous ElevenLabs streaming could block the event loop. Unexpected SDK errors and unbounded STT/LLM/TTS operations could leave a turn active. Cooperative STT cancellation could leave a task waiting on an empty audio queue. The existing architecture now uses the official asynchronous ElevenLabs client with an owned, closed HTTP client; bounded stage/finalization deadlines; explicit STT task cancellation; provider-resource cleanup; late speech-end handling; and structured failure diagnostics. VAD caps continuous speech at 45 seconds. Browser stage watchdogs offer bounded reconnect/error behavior and a no-speech microphone hint. Providers and transport were preserved.
4. **Language:** The authoritative version already had `locale`, but creation did not expose it and the runtime prompt/TTS path did not consistently apply it. Creation/edit now offer English (`en`) and Hindi (`hi`). An optional initial version is created atomically with the agent. The pinned version supplies LLM instructions, AssemblyAI language preferences, and ElevenLabs language code. Existing English defaults and immutable published versions remain valid. No schema migration was needed. STT language preference is not a guarantee of recognition, and model instructions are not a deterministic output-language validator.
5. **Knowledge deletion:** There was no real delete operation/control. Authenticated project-scoped DELETE now returns 204, cascades documents/chunks/vectors and draft associations, and rejects immutable published references with 409. Project transaction locks serialize publication/attachment/deletion. This preserves pinned sessions. Cross-project/organization requests are rejected and viewers cannot delete. The UI confirms the destructive operation, reports success/error, and refreshes authoritative state.
6. **Composer:** The input was a small single-line control. A bounded vertically resizable textarea now preserves Enter-to-send, Shift+Enter newline, IME behavior, and the Send button. Voice history can also resize independently of microphone controls. Text sending is disabled while voice is active to avoid overlapping runtime turns.

## Validation actually performed

| Check | Result |
|---|---|
| Full existing and new pytest suite | **795 passed, 7 skipped, 0 failed**, 85.55 seconds |
| Focused recovery/provider/overview/deletion suite | **26 passed** |
| Live Groq English/Hindi language cases plus real audio RAG test | **3 passed**, 59.16 seconds |
| Expanded real audio repeated-turn test, isolated connection | **1 passed**, 122.48 seconds |
| Dashboard TypeScript (`npx tsc --noEmit`) | PASS |
| Dashboard ESLint (`npx eslint .`) | No errors; one existing warning in `app/agents/[id]/voice/page.tsx:114` |
| Dashboard production build (`npm run build -- --webpack`) | PASS |
| Ruff on changed/new Python files | PASS |
| Ruff formatting on changed/new Python files | PASS |
| `git diff --check` | PASS |
| API `/v1/health`, dashboard HTTP response | Both HTTP 200 |
| Mypy | **BLOCKED** by Windows Application Control denying an imported compiled module; not a pass |

The full suite includes upload/indexing/retrieval, tools, workflows, sessions/resume, deployment/version pinning, authentication, RBAC, and project isolation regressions. Seven opt-in tests were skipped in the default suite; the provider-backed tests listed above were run separately with their opt-in flag.

The expanded live test synthesized real input audio, sent it through LiveKit/VAD/AssemblyAI, called Groq with retrieved document context, generated ElevenLabs response audio, received audio through LiveKit, and checked persisted messages. It exercised seven turns on one connection followed by stop/resume and an eighth grounded turn. This is transport/provider evidence; it does not itself prove a person's physical microphone or speakers.

One expanded run failed after two successful turns with AssemblyAI `Too many concurrent sessions (1008)`. Database operation timestamps showed a development browser voice session producing STT calls concurrently with the automated test. After the user stopped that session, the isolated eight-turn run passed. Provider account concurrency limits remain external constraints; the failure was not converted into a fake success.

## Browser evidence and limitations

The user was asked to check Overview counts/navigation/refresh, disposable KB deletion, composer resizing, repeated English voice with a document question, and a newly published Hindi version/session. The user replied **"all passed"** to the browser-check question. This is user-reported manual verification, not an independently recorded automated browser trace.

Codex browser automation could not provide independent visual verification because its tab was an inaccessible error/data page and a browser security policy rejected access. That denial was not bypassed. Narrow/mobile viewport layout was not separately documented by the user. Mypy remains unverified until the Windows policy/import issue is resolved through the normal environment administration path.

No providers were replaced. No migrations, `.env` edits, database schema changes, mock production responses, or fabricated dashboard totals were introduced. Automated integration data stayed in the isolated test database. The development worker was restarted with the final implementation after the user stopped Voice; API and dashboard were reused.

## Exact changed files

The complete file list is included below and can also be obtained from the commit with `git show --name-only`.

- `apps/api/src/xymphony_api/main.py`
- `apps/api/src/xymphony_api/routes/knowledge_bases.py`
- `apps/api/src/xymphony_api/routes/overview.py`
- `apps/api/src/xymphony_api/schemas.py`
- `apps/api/src/xymphony_api/services.py`
- `apps/dashboard/app/agents/[id]/knowledge/page.tsx`
- `apps/dashboard/app/agents/[id]/overview/page.tsx`
- `apps/dashboard/app/agents/[id]/playground/page.tsx`
- `apps/dashboard/app/agents/new/page.tsx`
- `apps/dashboard/app/components/voice-session.tsx`
- `apps/dashboard/app/lib/languages.ts`
- `apps/dashboard/app/page.tsx`
- `apps/runtime-worker/src/xymphony_runtime_worker/bootstrap.py`
- `docs/response-voice-ux-validation.md`
- `packages/agent-runtime/pyproject.toml`
- `packages/agent-runtime/src/xymphony_runtime/response_text.py`
- `packages/agent-runtime/src/xymphony_runtime/runtime.py`
- `packages/contracts/src/xymphony_contracts/agent.py`
- `packages/providers/pyproject.toml`
- `packages/providers/src/xymphony_providers/assemblyai_stt.py`
- `packages/providers/src/xymphony_providers/elevenlabs_tts.py`
- `packages/realtime/src/xymphony_realtime/activity_detector.py`
- `tests/integration/test_agent_language.py`
- `tests/integration/test_live_rag_voice.py`
- `tests/integration/test_overview_and_knowledge_delete.py`
- `tests/unit/contracts/test_agent_version.py`
- `tests/unit/providers/test_assemblyai_stt.py`
- `tests/unit/providers/test_elevenlabs_tts.py`
- `tests/unit/realtime/test_activity_detector.py`
- `tests/unit/runtime_worker/test_language_configuration.py`
- `tests/unit/runtime_worker/test_phase3_step8_integration.py`
- `tests/unit/runtime_worker/test_voice_worker_integration.py`
- `tests/unit/runtime/test_response_text.py`
- `tests/unit/runtime/test_voice_recovery.py`
- `uv.lock`
