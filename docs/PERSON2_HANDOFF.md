# Xymphony Voice — Person 2 Handoff

## Overview

Xymphony Voice is a browser-based insurance claim intake application. The monorepo contains a React/TypeScript dashboard, FastAPI API, PostgreSQL/pgvector and Alembic persistence, agent runtime, runtime and background workers, LiveKit/WebRTC voice, AssemblyAI STT, Groq LLM, and Sarvam TTS. Browser audio flows through LiveKit to the voice worker, STT, agent runtime/tool loop, LLM, TTS, and back to browser playback. Claims proposals are separate from customer review, editing, attestation, and submission.

## Current checkpoint

Branch: `codex/insurance-claims-integration`
Base before handoff checkpoint: `6f7b21b5be63c8ab088b79926b150d3aa3c79f36`
Remote: `origin` (`https://github.com/saif2108/Xymphony-Voice.git`)

This checkpoint includes the existing working tree: claims access/intake and runtime changes; local customer access issuance; dashboard claim and voice changes; worker and deployment changes; provider admission/cooldown diagnostics; LLM usage and duplicate tool-call accounting; migration and focused tests; and related docs. Review the complete commit diff before continuing. Person 1 owns backend/runtime/realtime/providers/contracts/infrastructure; Person 2 primarily owns dashboard/frontend. Coordinate shared contracts, API, migrations, dependencies, and integration tests.

## Groq work and known gaps

`runtime.py` aggregates synchronous main and summarization requests by turn, using actual provider usage metadata when present. Missing token counts remain unavailable. Identical tool calls in one model response are fingerprinted by normalized tool name and canonical JSON args; duplicates receive a structured failure. A normal answer generally takes one request; a tool follow-up requires another. Claims context and proposal schemas are conditionally included and repeated across follow-ups as required by stateless provider requests.

Background memory extraction can make a separate provider request after a successful turn when its policy is enabled and privacy filters permit it. That asynchronous request is **not included** in the runtime turn usage aggregate; add privacy-safe request/token/duration/failure accounting correlated to the source turn. The active agent version and its provider/model/fallback bindings have not been verified. The repository supports execution-controlled explicit fallbacks; verify the active configuration and ensure Groq investigation does not silently switch providers. The historical Groq 429 occurred on a tool follow-up in prior investigation; its quota category and exact token usage remain unknown. The historical HTTP 200 `tool_use_failed` cause remains unknown.

## Voice test status and prerequisites

The authorized one-time synthetic browser voice test was **not run**. At the last check, only the `postgres` Compose service was healthy; API, voice worker, background worker, and dashboard were unavailable. No grant, customer session, or attempt was created, and no external provider request was made. The full-stack workflow is documented in `docs/operations.md`; it requires private `.env.local`, migrations, API, workers, dashboard, and reachable LiveKit. Do not enable voice or run migrations as part of routine handoff. Verify the designated synthetic claim, revisions, access records, active agent configuration, and service health via supported interfaces before any separately authorized test. Do not submit or attest claims. `policyNumber` is staff-only.

## Environment and validation

Required local services and commands are in `docs/operations.md`. Environment variable names include `DATABASE_URL`, `VOICE_ENABLED`, `GROQ_API_KEY`, `ASSEMBLYAI_API_KEY`, `SARVAM_API_KEY`, `LIVEKIT_URL`, and optional `LIVEKIT_PUBLIC_URL`; credentials belong only in ignored local environment files. PostgreSQL was the only running application service at the last checkpoint. Its volume must be preserved.

Previously reported focused checks: 131 tests passed, then a 34-test recheck passed (overlapping, not additive); Ruff and targeted Mypy passed. These validate local code paths, not deployment health or live provider behavior. Background memory accounting and full end-to-end voice remain incomplete.

## Suggested continuation

Fetch and inspect the feature checkpoint, then branch for Person 2's work rather than pushing to `main`:

```powershell
git fetch origin
git switch --detach origin/codex/insurance-claims-integration
git show --stat --oneline HEAD
git switch -c person2/voice-handoff
git status --short
```

Before frontend changes, review the full claims and voice diffs, run focused dashboard tests, and coordinate contract/API changes with Person 1. Keep secrets, local database data, recordings, and customer information out of Git. Never force-push, bypass claim permissions, or silently fall back from Groq during rate-limit investigation.
