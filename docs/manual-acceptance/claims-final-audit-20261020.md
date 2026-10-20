# Insurance claims reviewed checkpoint — 2026-10-20

## Verdict and publication boundary

**PARTIAL acceptance; reviewed local checkpoint, not production readiness.**
M1–M10 external acceptance remains incomplete; M11 is not implemented here.
No live calls, messages, paid generation, external audio upload, real recording,
provider setting changes, public exposure or tunnel were performed.

Initial branch `main`, HEAD `f71240d4fad38353f865d75a2236d7caf452b1d7`.
Initial index empty: 29 modified tracked files, 132 untracked files (161 paths).
Pre-existing implementation was preserved except one trailing-empty-line fix in
`apps/dashboard/app/lib/claims-state.ts`; operator guides gained audit links.
No feature logic or partner prototype work was overwritten. Exact classification and commit
membership: [file inventory](claims-final-inventory-20261020.md).

Configured origin is the repository identified in project documentation:
`https://github.com/saif2108/Xymphony-Voice.git`; upstream `origin/main`.
Local tracking metadata does not establish current server state. No fetch, pull,
merge/rebase, switch/checkout, reset, clean, stash, amend or force-push is permitted.
No currently agreed publication branch is identified in this request. A local
checkpoint on the existing branch is safe; publication to shared main is withheld.
Do not claim Person 2 has remotely available changes until an authorized normal
push actually succeeds. A remote feature-branch name must be explicitly agreed.

## File ownership and commit plan

Every changed path is claims implementation, test, operator documentation, a
synthetic fixture or a shared claims hook. No unrelated/temporary/sensitive path
was selected. Ignored secrets, logs, dumps, recordings and build caches remain out.
The three shared frontend files have only claims access/navigation/privacy hooks:
`auth-guard.tsx`, `dashboard-shell.tsx`, `next.config.ts`. No partner prototype
branch was fetched, checked out, copied or merged. Person 2 must review these hooks.

1. `feat: checkpoint insurance claims M1-M10 implementation` — 157 explicitly
   inventoried files. Includes migrations/models/routes/jobs/runtime integration,
   claims reference UI and contracts, existing claims tests, batch STT/preflight,
   fonts/license and their dependency lock changes. Cross-imports, schema head and
   runtime fences make one cohesive checkpoint safer than incomplete milestone
   fragments. Validated by unit, rollback acceptance, frontend, typing and lint.
2. `docs: package reviewed claims acceptance checkpoint` — 8 explicitly
   inventoried files: acceptance launcher and its tests, readiness/infrastructure
   guides, harmless PDF, scoped binary attributes, this audit and the inventory.
   Depends on commit 1.

Implementation commit created locally:
`892d07632a5fa618f90b49aff9c47597bbfd522e` (157 files).
The acceptance commit is identifiable by its exact message above in local Git
history. Neither commit is asserted to be available remotely; push is withheld
pending an explicitly agreed destination. No remote-reference update was performed.

No third-party prototype files, account configuration, real customer records or
private recordings are included. The one-page 1,599-byte PDF was parsed and its
synthetic/not-a-real-claim labels checked. Noto font binaries have their OFL license.
Existing environment values were checked against selected files without printing
them: no actual secret matches. Staged contents must be checked again before commit.

## Fresh implementation review

| Area | Actual implementation / boundary | Current evidence or limitation |
|---|---|---|
| Claim schema/persistence | Pinned immutable schema, composite scope FKs and receipts | Existing DB tables/indexes inspected; API persistence cases pass |
| Lifecycle | Separate claim/business session/runtime/call lifecycles | API transition/preference tests pass; preference never implies dial |
| Form engine | Strict typed values, conditional requirements, monotonic revisions and review proofs | Unit and HTTP correction/validation cases pass |
| Runtime/tool | Server-bound claim context, admitted-turn receipts, project/version/worker fences | Actual runtime with fake LLM persists proposals and conversation |
| Agent/Groq | `provider_key` selects adapter; `intelligence.models.primary` overrides `llm` | Offline streamed function-call tests pass; no live generation |
| Structured output | Adapter does not send strict `response_format`; explicit requirement rejected | Tool JSON is deterministically validated; no strict generation claim |
| Calling | Durable request/attempt, readiness, signed hints, actual SIP adapter | SDK/unit coverage; no trunk/caller or real phone acceptance |
| Real-time UI | Metadata SSE, canonical refetch, draft conflict handling | Node tests/build pass; full multi-browser live campaign not repeated |
| Customer access | Single-use hashed grants, cookie principal, origin/CSRF/context checks | HTTP isolation/exchange/rotation cases pass |
| Messaging | Encrypted outbox, allowlists/budgets, Twilio adapter and signed callbacks | Fake transport SMS/WhatsApp cases pass; real delivery/config absent |
| Evidence | Strict PDF/PNG/JPEG validation, private DB bytes, real ClamAV port | Scan/review states tested with fake scanner; real scanner missing |
| Review/PDF | Revision-bound customer confirmation and immutable export snapshot | Actual local PDF rendering/download/historical/failure-retry assertions pass |
| Call history/recording | Consent/retention, private validated paths, real filesystem Egress adapter | Offline SDK tests; Egress/shared mount absent |
| Post-call STT | Two explicit gates, durable intent/hash/job-owner checks, resumed polling | Mock HTTP plus PostgreSQL segment/uncertainty persistence pass |
| Transcript/indicators | Runtime and audio sources distinct; speaker unknown unless authoritative | English lexical cues only; acoustic tone unavailable |
| Supervisor/takeover | Owner/admin queue, revisions, exclusive ownership, AI yield before SIP invitation | Offline helpers/SDK tested; real operator audio and cleanup not accepted |
| Launcher | Verified fixed acceptance target; no env writes; external gates false | Safety tests pass; provider profile is explicit manual opt-in |

Migrations 0031–0037 have a single head. Downgrades intentionally remove their
feature tables/constraints/functions; they are data-destructive rollback paths,
not safe operational cleanup. They were inspected but not executed. No unrelated
core table drop was found in these downgrade functions.

## Tests executed now

From repository root:

```powershell
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/unit -q --tb=short
# 952 passed, 2 dependency/API deprecation warnings
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/acceptance/test_post_call_persistence.py -q --tb=short
# 4 passed, 1 Starlette/AnyIO warning
.venv/Scripts/python.exe -B -m pytest -p no:cacheprovider tests/acceptance -q --tb=short
# 28 passed, 11 Starlette/AnyIO/HTTP-422 deprecation warnings
.venv/Scripts/python.exe -B -m mypy
# Success: 232 source files
.venv/Scripts/python.exe -B -m ruff check --no-cache .
# FAIL: 48 pre-existing findings in 8 unchanged files, listed below
git diff --check
# Passed (existing line-ending notices only)
```

Focused Ruff on the explicit modified/untracked Python file list passed. The full
48 findings are in unchanged HEAD files: migrations 0005/0006/0007/0008 (four import
findings), older `build-package.py` / `validate-package.py` (42 findings), and two
old runtime/tools unit modules (two import findings). Their contents were compared
to HEAD and are unchanged. No unrelated formatting churn was introduced.

From `apps/dashboard`:

```powershell
node --experimental-strip-types --test app/lib/claim-operation.test.mjs app/lib/claims-state.test.mjs app/lib/claims-proxy.test.mjs app/lib/call-history.test.mjs app/lib/handoff-state.test.mjs
# 22 passed; existing Node module-type warnings
npx tsc --noEmit --incremental false
# Passed
npm run lint
# 0 errors, 1 existing agents/[id]/voice/page.tsx:110 warning
npm run build -- --webpack
# Passed in the actual repository; claims/customer/supervisor routes present
```

Counts overlap. No live-provider test ran. Earlier reported 1,007/29/etc. results
are historical, not newly executed results. Tests requiring database creation,
drop, restore, migration or independently released/concurrent connections were
not run. SDK doubles do not establish real telephony or operator media.

## Test-wrapper issues found and corrected

The new `tests/acceptance/test_claims_review_checkpoint.py` imports selected
original assertions under a verified existing-DB outer transaction/savepoints:

* Its first HTTP session wrapper used `Session.begin()`, incompatible with the
  upload route's deliberate authorization rollback before reading streamed bytes.
  The wrapper now matches production session lifecycle; no production workaround.
* Two attempted handoff imports require pool checkout count zero and independently
  released connections. A rollback wrapper intentionally holds one connection;
  those cases are excluded explicitly, not weakened or marked passed.
* Customer admission uses a separate production session. The wrapper now routes
  that factory into the same outer rollback as the HTTP dependency. Early runs
  retained bounded hashed admission counters in the acceptance DB; none were
  manually deleted. This is test metadata, not a user/claim/provider artifact.
  A subsequent isolated customer-access test passed and verified the admission
  counter count remained 41 before and after the corrected wrapper.
* Reviewing the complete staged diff found an extra blank line at EOF in the
  previously untracked `claims-state.ts`, invisible to the earlier unstaged check.
  Removed only that blank line; all six state-helper tests passed again, and the
  staged whitespace check passed. No frontend behavior changed.
* The small ReportLab PDF was treated as text under the Windows/global Git
  attributes, risking CRLF conversion on checkout and producing false whitespace
  errors. Added one exact-path binary rule in `.gitattributes`; no other file's
  attributes change. PDF bytes/content and staged blob identity were verified.

Initial wrapper result was 19 passed / 7 failed. After correcting test isolation
and excluding the two incompatible pool tests, its original assertions pass:
24 passed. Combined rollback suite: 28 passed. No verified production regression
required a code change during this audit. No assertions were weakened.

## Database and safety evidence

Positive read-only identity checks: local host 127.0.0.1:5433, server port 5432,
`current_database()`. Normal `xymphony`: revision `0030_response_feedback` and
vector 0.8.6; not modified. Acceptance `xymphony_test_acceptance_20261019`:
`0037_claim_handoffs`, vector 0.8.6. Source graph: one head, 37 revisions.
31 `claim_*` tables inspected; no declared model index missing.

After tests: zero acceptance users, claims and jobs. There are 41 hashed customer
admission counters from local API testing (no raw links, transcripts or customer
content). No database was created/dropped, no migration or truncate was run, and
no manual SQL cleanup was performed. Root `.env` remained byte-identical.

## Acceptance gaps and Person 2 handoff

Real PSTN, generation/STT/TTS, SMS/WhatsApp receipt, private recording/playback and
operator audio acceptance remain incomplete. Missing trunk/caller, sender/template,
approved HTTPS callbacks/origin, scanner, Egress/shared storage and operator mapping
remain gates. No provider account was reconfigured or external gate enabled.
Batch STT is US-endpoint-only, default disabled, and needs explicit upload policy.
Vendor artifact deletion is not automated; local deletion cannot claim remote
deletion. Evidence/PDF retention/deletion and actual backup+media recovery remain
separate limitations. No insurer submission/approval or acoustic emotion claim.

Person 2 should inspect `claims/contracts.py`, `media_contracts.py`,
`telephony/contracts.py`, handoff DTOs/routes, `/live-snapshot`/SSE invalidation,
customer proxy/CSRF/context, raw evidence upload contract and final-review digest.
Preserve revision/idempotency receipts and distinguish accepted vs delivered,
invited vs human joined, operator review vs customer final confirmation. Integrate
the prototype deliberately against these APIs; current reference UI is not proof
that the separate prototype is integrated. Call-create/schedule/cancel controls,
role-aware review/media/supervision and error/conflict paths need frontend review.

Next publication step: explicitly agree a destination branch and authorize a
read-only remote-ref check. Then a normal non-force push may publish these local
commits without switching this checkout. No shared-main push is inferred here.
