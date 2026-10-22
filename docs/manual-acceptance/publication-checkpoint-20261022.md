# Claims and Sarvam publication checkpoint — 2026-10-22

This is a verified source checkpoint, **not completed M1–M10 live acceptance**.
M11 remains deferred. No provider configuration, external-action gate, credential,
database schema or existing acceptance record was changed for publication.

## Git audit and integration scope

- Starting `main`: `4d430beb0184af8c66e0e798739e1681cf0f30ed`.
- Refreshed `origin/main`: `40dfaffc4031f0a309263f6c81e0796e4182f877`.
  Local main was ahead by one, behind by zero; normal publication is a fast-forward.
- Claims M1–M10 checkpoint `892d076` and reviewed package `40dfaff` already exist
  in shared main. Existing `4d430be` adds the integrated dashboard claims workflow.
- `origin/person2/backend-tools` (`3ec7325`) is an ancestor of main.
- Older `origin/person2/dashboard` (`ac2835f`) and
  `origin/person2/insurance-claims` (`09749fa`) are not ancestors. Their branches
  are preserved. They contain earlier Playground/overview UX and a mock claims UI;
  current main has evolved real backend integration. No blind merge, branch
  deletion or claim that those exact commits were merged is made here.

## Included work

- Claims request deadlines preserve ambiguous idempotent operation receipts;
  conditional evidence uploads reflect saved backend applicability.
- Sarvam selection/validation in Overview and Voice settings, shared model/voice
  catalog, server credential handling, worker configuration and provider admission.
  ElevenLabs remains supported; existing pinned versions remain unchanged.
- Sarvam binary HTTP streaming with aligned 16 kHz mono PCM, bounded buffering,
  cancellation, sanitized errors and explicit buffered REST compatibility.
- Voice capture continues while responses finish; shutdown cancels pending work,
  interrupted playback queues clear, and provider streams close on early exits.
- Actual AssemblyAI SDK exception classification activates existing cooldown.
  Handled STT/TTS failures are recorded as errors rather than successful spans.
- Slow-turn UI watchdog warns without automatically pausing; stale connection
  responses cannot disconnect a newer room.
- Browser-claim binding regression and browser/telephony/Sarvam acceptance guides.

## Validation executed for publication

- `python -B -m pytest tests/unit -q --tb=short`: **1,029 passed**, two
  dependency deprecation warnings.
- `python -B -m pytest tests/acceptance/test_claims_browser_voice.py
  tests/acceptance/test_claims_review_checkpoint.py -q --tb=short`: **26 passed**,
  11 deprecation warnings. Existing dedicated acceptance database only; outer
  transactions roll back. All provider/audio/carrier boundaries are synthetic.
- Dashboard `node --test app/lib/*.test.mjs`: **59 passed**.
- Dashboard `tsc --noEmit --incremental false`: passed.
- Dashboard ESLint: zero errors, one existing set-state-in-effect warning in
  `app/agents/[id]/voice/page.tsx:88`; no suppression added.
- Mypy: **234 source files passed**. Ruff on all changed Python files: passed.
- Dashboard production `npm run build -- --webpack`: passed, including TypeScript
  and 19 static pages, in an isolated temporary workspace reusing installed
  node_modules. Existing running dashboard and OneDrive `.next` were untouched.
- Whitespace and publication secret checks: passed. `.env` remains ignored and
  excluded. No database dumps, recordings, local logs or generated builds included.

Counts overlap historical runs and should not be added as unique test coverage.
No real provider generation, microphone capture, live call or public exposure was
performed for this publication verification.

## Acceptance state and remaining work

See [voice reliability evidence](sarvam-voice-reliability-20261022.md) for the
actual failed browser attempts. AssemblyAI concurrent-session rejection and Groq
`rate_limit_exceeded` were observed. One later Sarvam synthesis completed, but
audible smoothness and the speaker/headphone comparison remain unaccepted.
The exact Groq quota dimension is not retained in the logs; do not invent it.

Services were most recently verified with the safe launcher: API health/readiness
and dashboard returned 200; voice/background health probes exited zero. All
external-action gates were false. These are time-bound checks, not guarantees
about a later checkout. Use `scripts/acceptance-20261019.py check`, `health-voice`
and `health-background` to inspect the existing environment before resuming.

Do not retry paid providers, enable voice, change models or quotas, create/rebind
sessions, or initiate calls without the operator's applicable authorization.
Real telephony, messaging, recording, post-call transcription and human takeover
are not accepted by these offline checks. Scanner and recording infrastructure
requirements remain as documented in the separate runbooks.

## Person 2 synchronization

Preserve your working tree before integrating shared main. Fetch origin and
review `git log --left-right --oneline HEAD...origin/main` and the changed files.
If your main is clean and can fast-forward, use `git switch main` followed by
`git merge --ff-only origin/main`. If your working branch is dirty or diverged,
retain that work and integrate through your normal reviewed branch/PR workflow;
do not reset, clean or force-push. Do not merge the older mock UI over the
integrated claims routes. Repeat the relevant offline checks after integration.
