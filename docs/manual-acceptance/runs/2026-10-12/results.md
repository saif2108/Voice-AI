# Acceptance results — 2026-10-12

Original expected outcomes are unchanged. PASS for controlled regressions means the tested behavior passed with isolated fixtures/providers; it is not physical or live-provider proof. API uploads were used; browser file-chooser upload was not exercised. Detailed synthetic evidence and resource IDs are in [evidence.json](evidence.json) and [resources.json](resources.json).

## Executed / nonphysical cases

| ID | Status | Actual / evidence |
|---|---|---|
| S01 | PASS | API health/ready200; Docker pgvector5433/head0030 and Linux background/voice probes pass; not provider proof |
| S02 | PASS | Browser sign-out and protected /agents redirect verified; generated account signs in; unauthenticated agents GET returns401 |
| S03 | PASS | Actual UI Create agent, edit, Save draft persisted after refresh; Groq20b confirmed API. K v2 Publish/keyboard expansion independently verified earlier; published immutability regression passes |
| V10 | PASS | Controlled STT/LLM/TTS failure and next-turn cleanup regression |
| K01 | PASS | Exact MD/TXT multipart uploads via supported API reached completed jobs, real embeddings/generations; actual Knowledge UI refresh showed Indexed and persisted chunk counts. Upload path tested via API, not browser file chooser |
| K06 | PASS | Source resolves; exact excerpt/citation and answer hash verified |
| K07 | PASS | PDF/DOCX exact handbook exports indexed; binary-only published version retrieved source and actual grounded LLM answer; extraction negative formats covered regression |
| K08 | PASS | Median, missing aggregate column and malformed JSON rejected 422; valid North sum 30 |
| K09 | PASS | Required-citation draft without indexed KB cannot publish (409); published old version untouched |
| K10 | PASS | Live handbook reindex completed to new generation; old published grounding source still resolves old generation. Controlled failed-reindex preservation regression passed |
| K11 | PASS | Only own empty disposable KB deleted; published-reference KB deletion rejected409 |
| K12 | PASS | Exact citations, altered IDs/unsupported quotes and one bounded repair regressions |
| T05 | PASS | Count 4, average 8.75, min 5, max 12, North 30; sort/pagination with generation provenance |
| T06 | PASS | JSON published separately; North sum30 and Aurora quantity12/price25 with pinned provenance |
| T09 | PASS | Arguments, permission, zero-budget, output bytes, timeout/uncertain no replay controls |
| T10 | PASS | Registered temporary calculator definition created/edited, draft-attached/detached and deleted via supported APIs; real published tools retained |
| M10 | PASS | Actual context and execution inspectors showed bounded estimates, selected sources and two completed calculator receipts; live memory contexts checked separately |
| M11 | PASS | Controlled SQL summary beyond recent window and required context retention; no live summary-provider claim |
| M12 | PASS | Delayed extraction fenced by explicit correction/forget privacy generation and stale revision conflict |
| P04 | PASS | Exact manual utterance in fresh live scenario: completed dependency plan, real calculator351/702 and final702; earlier failures retained |
| P05 | FAIL | First mixed-history typed plan completed702; required repeat rejected invalid model graph (no end node/terminal path); no unauthorized tool dispatch |
| P06 | FAIL | Fresh exact task safely rejected; actual error: Planner returned an invalid action plan: proposal did not match the action-plan schema |
| P07 | PASS | Completed plan cancel rejected409; recovery/replan budget and uncertain-no-replay verified controlled regressions |
| P08 | PASS | Invalid graph/arguments/step budget/model/tool deadline controls |
| W04 | PASS | north true branch -> North route; south false branch -> Other route; both completed checkpoints persist |
| W05 | PASS | Actual UI removed start edge, saved draft, Validate showed unreachable/no-terminal errors and Publish refused. Restored edge, Save and Validate succeeded; published versions unchanged |
| R02 | PASS | Actual older URL restored pinned v3/history30; selector disabled for existing session; pause/refresh/resume preserved pin; API new ready session uses selected v6 |
| R04 | PASS | New fictional uploads queued then completed with durable job/generation IDs; own reindex completed; eligible cancel/retry and stale-generation controls verified isolated regression. Old user failures retained |
| R05 | PASS | Same-key completion cache, changed-input conflict, takeover and cancellation controls |
| R06 | PASS | Zero tool budget produced {'code': 'execution_control_rejected', 'message': 'Aggregate tool_calls budget exceeded', 'request_id': '1afcf804-8f5e-435b-bb90-e9b64e1eef3a'}; no dispatch/invocations |
| R07 | PASS | Actual quota429 observed and actionable HTTP429 regression; capacity rejects tested without exhausting credits |
| X03 | PASS | Valid foreign session/source UUIDs denied404 under isolation project; unauthenticated401 verified |
| X04 | PASS | Actual K Playground with T session URL stripped invalid session and left composer disabled; no T history/action attached |
| X05 | PASS | Viewer scoped read200, agent/tool/memory/feedback writes403, owner private memories absent |
| X06 | PASS | Unexpected feedback policy fields and secret model params rejected with immutable config |
| X07 | PASS | CSV inaccessible under JSON-only published version (404); correct JSON query succeeds |
| F01 | PASS | UI Helpful/correctness persisted and reloaded; Unhelpful/tool updated same actor/message/turn; API confirms single updated rating |
| E01 | PASS | Actual tool_call and facts grades with persisted sessions/traces |
| E02 | PASS | Actual facts/exact/scenario grading including exact source/quote/citation; no normalization of expected answer |
| E03 | PASS | Actual isolated six-step memory scenario; step results retained |
| E04 | PASS | Fresh scenario after explicit no-tools synthesis instruction |
| E05 | PASS | Actual dashboard displayed preserved failing scenario, full grader result, uncertain final step, two completed receipts, pinned session and trace links. Controlled evaluator JSON/policy/budget cases passed |
| A01 | PASS | All95 original IDs retained; fresh live evidence, controlled regressions and physical NOT RUN separated. Resource/source/job/session identifiers persisted in this run directory. |
| A02 | BLOCKED | No production deployment/TLS/load targets, encrypted off-host backup or operator approval; local isolated restore regression is not production certification |
| A03 | PASS | Acceptance decision is PARTIAL: physical50 unrun, P05/P06 reliability failed and production gate blocked. M5 completion is not claimed. |

## Physical and mixed cases — remaining

| ID | Status | Actual / evidence |
|---|---|---|
| S04 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| S05 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| V01 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| V02 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| V03 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| V04 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| V05 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| V06 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| V07 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| V08 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| V09 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| K02 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| K03 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| K04 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| K05 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| K13 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| T01 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| T02 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| T03 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| T04 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| T07 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| T08 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| M01 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| M02 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| M03 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| M04 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| M05 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| M06 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| M07 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| M08 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| M09 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| P01 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| P02 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| P03 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| W01 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| W02 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| W03 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| W06 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| R01 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| R03 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| X01 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| X02 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| H01 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| H02 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| H03 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| H04 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| H05 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| H06 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| H07 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
| H08 | NOT RUN | Physical microphone/speaker operation not performed in this run. Any API-equivalent evidence is supplementary, not physical acceptance. |
