# RAG upload and voice validation

Run commands from the repository root unless stated otherwise. Keep the API,
worker and dashboard in separate PowerShell terminals. Docker Desktop must be
running. Existing dependencies are installed with `uv sync` and, from
`apps/dashboard`, `npm ci`. On OneDrive set `$env:UV_LINK_MODE = 'copy'`.

## Startup

1. Repository root: `docker compose up -d postgres`
2. Repository root:
   `uv run uvicorn xymphony_api.main:app --app-dir apps/api/src --host 127.0.0.1 --port 8000 --reload`
3. Repository root: `uv run xymphony-runtime-worker --serve`
4. `apps/dashboard`:
   `$env:NEXT_PUBLIC_API_BASE_URL = 'http://localhost:8000'`
   followed by `npm run dev -- --webpack -p 3000`.

The API and worker load root `.env`. This development host uses Docker
PostgreSQL on `127.0.0.1:5433`; native Windows PostgreSQL on 5432 is separate.
Use the configured `DATABASE_URL`, `POSTGRES_PORT` and `AUTH_JWT_SECRET`.
Voice requires `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`,
`ASSEMBLYAI_API_KEY`, `GROQ_API_KEY`, `ELEVENLABS_API_KEY`, and a valid
`ELEVENLABS_VOICE_ID` (or an explicit configured voice reference).
The validated Groq model is `openai/gpt-oss-20b`.

Check `docker compose ps postgres` and
`Invoke-RestMethod http://localhost:8000/v1/ready`.
The worker logs `voice_worker_dispatched`, `worker_starting`, and
`livekit_connected` when a session requests voice. Its assignment and heartbeat
are stored in PostgreSQL; `--serve` discovers requests automatically.

The dashboard's API base URL is `NEXT_PUBLIC_API_BASE_URL`, with fallback
`http://localhost:8000`. Restart the dashboard after changing that variable.
Reload an old browser tab to discard a stale client bundle.

## Document behavior

`POST /v1/knowledge-bases/{id}/documents/upload` accepts multipart field `file`.
It uses the same membership/role checks and ingestion service as text documents.
TXT/MD must be UTF-8. PDF must contain extractable text and be unencrypted.
DOCX paragraphs are extracted from its bounded Word XML entry. No OCR is provided.
Uploads are limited to 10 MB; extracted text is limited to one million characters.
Original binary files are not retained; their name and extracted text are stored.
Extraction or embedding failures roll back the document and chunks.
Document responses include `indexed` and `chunk_count`, derived from stored chunks.

Indexing and queries use the same BGE-small model, normalized 384-dimensional
embeddings, pgvector cosine similarity, and PostgreSQL lexical search. Retrieval
requires the session's pinned AgentVersion KB association and matching project
and organization. Weak semantic matches without lexical matches are excluded.
Retrieved context enters the existing AgentRuntime LLM context assembler.
The `rag.retrieve` operation records chunk count and top score without document text.

Embedding initialization errors now fail explicitly instead of producing hash
vectors. The Windows scikit-learn dependency is constrained to the version range
verified on this host. If DLL initialization fails, repair the dependency
environment; do not disable Windows security policy.

Legacy documents indexed by the former hash fallback must be rebuilt after
repairing the model environment: `uv run python -m xymphony_api.reindex_knowledge`.
This administrative command replaces chunks transactionally per document; it
does not alter schema or agent/version associations. It was run for the existing
three development documents during this fix.

## Manual document checks

1. Sign in and open the intended project and agent.
2. Create/select a KB in Knowledge. Upload a TXT or text-based PDF containing:

   ```text
   The fictional project code is ZX-4821.
   The primary deployment region is Hyderabad.
   The maximum concurrent test voice sessions is 17.
   The verification phrase is blue-orbit-17.
   ```

3. Wait for upload/indexing success and the stored document's Indexed/chunk badge.
   Refresh the page and verify it remains present.
4. Attach the KB to an editable draft. Configure Groq `openai/gpt-oss-20b` and
   the intended AssemblyAI/ElevenLabs settings, then publish.
5. In Playground select the published version and create a **new** session.
   Existing sessions retain their original version; publishing does not repin them.
6. Ask the project-code question and the maximum-concurrent-sessions question.
   Expect ZX-4821 and 17. Ask whether the KB explains sourdough baking; it must
   not invent a document answer.
7. Inspect Execution for the session's `rag.retrieve` operation and nonzero
   chunk count. Refresh Playground and verify the conversation persists.
8. Repeat with the pasted-text ingestion form in a separate KB and new session.

## Manual physical voice checks

1. Keep the actual worker dispatcher running. Open the KB-enabled published
   version in Playground, create a new session, and select Voice.
2. Click Start voice, allow microphone permission, and verify Listening.
   The worker must appear in the same LiveKit room and maintain its lease.
3. Speak the KB project-code question. Confirm the transcript, grounded answer,
   `rag.retrieve` operation, and audible ElevenLabs response.
4. Speak a short utterance; confirm it transcribes. Check normal conversation
   and a configured tool request using the same session.
5. Stop voice and restart. Verify a fresh connection works and the prior
   assignment is released. End the session while voice is active; verify cleanup.
6. Deny microphone permission and simulate network loss. Verify an actionable
   error and a usable retry control. Startup is bounded to 60 seconds, microphone
   permission to 30 seconds, and reconnection to 30 seconds.

## Automated checks

Focused tests:
`uv run pytest tests/integration/test_document_upload.py tests/integration/test_rag.py tests/unit/runtime/test_rag_retrieval.py tests/unit/runtime/test_live_voice_pipeline.py tests/unit/runtime_worker tests/unit/providers/test_assemblyai_stt.py`

Real LiveKit connection:
`$env:LIVEKIT_INTEGRATION='1'; uv run pytest tests/integration/test_livekit_connectivity.py`

Real provider audio loop (uses paid provider calls):
`$env:LIVE_RAG_VOICE_INTEGRATION='1'; uv run pytest tests/integration/test_live_rag_voice.py`
This uses real synthesized speech and LiveKit audio, actual VAD/AssemblyAI/Groq/
ElevenLabs, stored KB retrieval, persistence and two stop/restart cycles. It
does not verify physical microphone hardware or audible browser speaker playback.

Default suite: `uv run pytest tests/unit tests/integration`.
Frontend, from `apps/dashboard`: `npx tsc --noEmit`, `npm run lint`, and
`npm run build -- --webpack`. Run production builds when the dev server is idle.

## Verification recorded during this fix

- Browser: real TXT upload, KB attachment, draft publishing, new session, Groq
  answers ZX-4821 and 17, unrelated-question refusal, and refresh persistence.
- Integration: real pgvector indexing/retrieval, project isolation, unbound
  version exclusion, indexing rollback, and retrieved context entering the LLM request.
- Opt-in audio integration: actual LiveKit audio, VAD, AssemblyAI transcription,
  Groq `openai/gpt-oss-20b`, retrieved fact, ElevenLabs audio received by a peer,
  persisted conversation, and two stop/restart cycles with assignment cleanup.
- Physical microphone capture and audible browser speaker playback: NOT TESTED
  during this fix; follow the manual checks above.
- No development schema or migration changes. Three legacy documents were
  reindexed; a disposable browser audit agent/KB/session remains for review.
- Model initialization was repaired in the local dependency environment. A
  transient Windows LiveKit DLL load failure subsequently passed real connection
  and audio verification without disabling OS security policy.

### Changed files

API: `apps/api/pyproject.toml`, `apps/api/src/xymphony_api/document_extraction.py`,
`reindex_knowledge.py`, `repositories.py`, `routes/documents.py`, `schemas.py`,
`services.py`, `text_turn.py`.

Dashboard: `apps/dashboard/app/agents/[id]/knowledge/page.tsx`,
`apps/dashboard/app/components/voice-session.tsx`.

Worker: `apps/runtime-worker/src/xymphony_runtime_worker/bootstrap.py`, `main.py`.
Runtime: `packages/agent-runtime/src/xymphony_runtime/bridge.py`,
`observability.py`, `runtime.py`.
Providers: `packages/providers/src/xymphony_providers/assemblyai_stt.py`.
RAG: `packages/rag/pyproject.toml`, `packages/rag/src/xymphony_rag/embeddings.py`.
Transport: `packages/realtime/src/xymphony_realtime/livekit_transport.py`.
Dependencies: `uv.lock`.

Tests: `tests/integration/test_document_upload.py`, `test_live_rag_voice.py`,
`tests/unit/api/test_document_extraction.py`, `test_embedding_failure.py`,
`tests/unit/providers/test_assemblyai_stt.py`,
`tests/unit/realtime/test_livekit_timeout.py`.
Documentation: this file.
