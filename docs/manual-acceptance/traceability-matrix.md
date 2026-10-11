# M4/M5 implementation and test traceability

Inspected baseline `6bd5d95`. **Implementation status is source inspection, not manual acceptance.** UI means a real control/path exists, not that this package executed it. External credentials/quotas remain prerequisites. Automated evidence below must be executed or attached as explicitly historical results. API-only reads are in [diagnostics](diagnostics.md). Case outcomes start NOT RUN in [scorecard](acceptance-checklist.md).

Source groups used for the inventory:

- **Voice**: dashboard [VoiceSession](../../apps/dashboard/app/components/voice-session.tsx), [Playground](../../apps/dashboard/app/agents/[id]/playground/page.tsx); [activity detector](../../packages/realtime/src/xymphony_realtime/activity_detector.py), [LiveKit](../../packages/realtime/src/xymphony_realtime/livekit_transport.py), [worker bootstrap](../../apps/runtime-worker/src/xymphony_runtime_worker/bootstrap.py); [AssemblyAI](../../packages/providers/src/xymphony_providers/assemblyai_stt.py).
- **Policies/runtime**: [intelligence contracts](../../packages/contracts/src/xymphony_contracts/intelligence.py), [runtime](../../packages/agent-runtime/src/xymphony_runtime/runtime.py), [Intelligence UI](../../apps/dashboard/app/agents/[id]/intelligence/page.tsx), [version service](../../apps/api/src/xymphony_api/services.py).
- **Memory/context**: [Memory UI](../../apps/dashboard/app/agents/[id]/memory/page.tsx), [memory store](../../apps/api/src/xymphony_api/memory_store.py), [extraction](../../apps/api/src/xymphony_api/memory_extraction.py), [context assembler](../../packages/agent-runtime/src/xymphony_runtime/llm_context.py).
- **Knowledge/tools**: [Knowledge UI](../../apps/dashboard/app/agents/[id]/knowledge/page.tsx), [index jobs](../../apps/api/src/xymphony_api/index_jobs.py), [grounding](../../packages/agent-runtime/src/xymphony_runtime/grounding.py), [SQL grounding](../../apps/api/src/xymphony_api/grounding.py), [dataset contract](../../packages/contracts/src/xymphony_contracts/datasets.py), [dataset tool](../../apps/api/src/xymphony_api/dataset_tool.py), [built-ins](../../packages/tools/src/xymphony_tools/builtins.py), [ToolRegistry](../../packages/tools/src/xymphony_tools/registry.py).
- **Plans/workflows**: [planning contract](../../packages/contracts/src/xymphony_contracts/planning.py), [plan routes](../../apps/api/src/xymphony_api/routes/plans.py), [PlanInspector](../../apps/dashboard/app/components/plan-inspector.tsx), [workflow editor](../../apps/dashboard/app/workflows/page.tsx), [workflow engine](../../packages/agent-runtime/src/xymphony_runtime/workflow_engine.py).
- **Evaluations/security/operations**: [evaluation scenarios](../../apps/api/src/xymphony_api/evaluation_scenarios.py), [evaluation UI](../../apps/dashboard/app/evaluations/page.tsx), [feedback](../../apps/api/src/xymphony_api/routes/feedback.py), [auth](../../apps/api/src/xymphony_api/auth.py), [worker health](../../apps/runtime-worker/src/xymphony_runtime_worker/health.py), [operations](../operations.md), [M4 report](../m4-acceptance-report.md), [M5 report](../m5-acceptance.md).

| Feature ID | Subsystem / feature | Current implementation/access | Test IDs | Method | Evidence | Known limitation |
|---|---|---|---|---|---|---|
| F001 | Core: microphone permission/capture | UI + browser permission | S04,V07 | Physical | Capture/permission + actual transcript | Requires real Chrome/Edge hardware |
| F002 | Core: LiveKit room/participants/audio publish | UI + internal + external | S04,V08 | Physical/API | Room/participant/media logs | Credential/network dependent |
| F003 | Core: voice attachment/listening/session state | UI | S04,R03 | Physical/UI | Phase/session/lease | Listening alone is not capture proof |
| F004 | Core: RMS VAD onset/silence/short/long speech | Internal | V01,V02,V03,H06 | Physical + automated | Speech lifecycle/turn count | No VAD-tuning UI; default onset 40ms, silence 700ms, max speech 45s |
| F005 | Core: English STT final handoff | UI + external | S04,V04 | Physical | You said + committed user/assistant | Partial display not a required contract |
| F006 | Core: Hindi STT/model language | UI + external | H01,H06 | Physical | Actual Hindi transcript/locale | Provider language access and BGE Hindi quality unproven |
| F007 | Core: real LLM invocation | UI + external | S04,H01 | Physical/API | Model manifest/operation/answer | Account model availability not universal |
| F008 | Core: streaming TTS/ordered audio playback | UI + internal + external | V09,H01,H05 | Physical | Audible output/media traces | PCM receipt does not prove human hearing |
| F009 | Core: repeated turns/history | UI | V04,H06 | Physical | Distinct pairs + Listening | One successful turn insufficient |
| F010 | Core: barge-in/cancel/recovery | UI barge-in + Stop voice | V05,V06,H07 | Physical | Cancelled/next turns/audio | No standalone cancel-response button |
| F011 | Core: STT/LLM/TTS error normalization/timeouts | Internal; visible UI error | V10,R07 | Automated + observed physical | Error/recovery traces | No safe public provider-fault toggle |
| F012 | Core: reconnect and permission/turn deadlines | UI | V07,V08 | Physical | Explicit bounded error/fresh attach | Startup 60s, permission 30s; stage timers differ |
| F013 | Agents: creation/edit/navigation/save | UI | S03,T10 | UI | Persisted objects/requests | No generic project creation picker |
| F014 | Agents: system instructions/English-Hindi/provider settings | UI | S03,H01 | UI/physical | Version config/locale/manifest | Overview later save may replace provider params |
| F015 | Agents: draft/publish/immutable snapshot | UI + internal | S03,K09 | UI/API | Draft/published/hash | Never patch published config |
| F016 | Agents: version/session pinning | UI + internal | R02,W06,X07 | UI/API | Agent/workflow IDs/config hash | New sessions required for new version |
| F017 | Models: primary manifest/environment precedence | UI + internal | M10,S03 | UI + automated | Model strategy + pinning regressions | Environment conflict test automated, no live env edits |
| F018 | Models: separate summary/extraction bindings | UI JSON + internal | M01,M11 | UI/automated | Request manifests | Configuration alone does not prove invocation |
| F019 | Models: safe first-request fallback | UI JSON + internal | V10,E05 | Automated | Fallback reason/link/budgets | Only supported rejection before output/actions; no safe fault button |
| F020 | Models: capability validation/cost ceilings | Partial | S03,P08 | UI/automated | Publish validation | Strict streaming structured_output and unpriced cost ceilings unavailable |
| F021 | Memory: session history | UI | V04,R01 | Physical/UI | Persisted messages | Different from durable memory |
| F022 | Memory: source-backed extraction/jobs | UI opt-in + internal | M01,M08 | Physical/UI/API | Committed source/job/item | Only allowlisted English preferences/name; arbitrary facts/Hindi not automatically extracted |
| F023 | Memory: explicit remember/activation/rejection | UI | M03,M04 | UI/physical | Explicit revision/source | Spoken remember alone is not a management operation |
| F024 | Memory: same-session and later-session recall | UI policy + internal | M02,M04,H04 | Physical/API | Subject ID + selected memory | Verified caller only; anonymous session scope |
| F025 | Memory: agent/project/caller/category/retention scope | UI + internal | M09,X05 | Physical/API/automated | Scoped items/denial | Other members cannot inspect private memory |
| F026 | Memory: explicit correction/current precedence | UI + internal | M05,M06 | UI/physical | Revision/selection/answer | Spoken correction is not automatic explicit PATCH |
| F027 | Memory: forget/tombstone/removed provenance | UI | M07 | UI/physical/API | Forgotten item/excluded source | Original history retained; use new session |
| F028 | Memory: stale extraction and expected revision | Internal | M12 | Automated | SQL race/generation tests | No deterministic manual race control |
| F029 | Memory: untrusted instructions/privacy filters | UI + internal | M08,X02 | Physical/UI/automated | Rejection/safe context | Never inject actual credentials |
| F030 | Context: history/rolling summary/current user/instructions | UI inspector + internal | M10,M11,R01 | UI/API/automated | Selections/model metadata | Summary may not trigger in short session |
| F031 | Context: memory/knowledge/tools/exchanges | UI inspector + internal | M10,K02,T02 | Physical/UI/API | Source kinds/revisions/operations | Tool exchanges cannot be silently split |
| F032 | Context: budgets/provenance/dedup | UI + internal | M10,M11,P08 | UI/API/automated | Input estimates/reasons | Estimates are not billed token counts |
| F033 | Context: plan task/state and text/voice sharing | Internal + UI inspectors | P05,W03,H03 | Physical/text/API | Original task/step/request | Different session/channel history means byte-identical prompts not promised |
| F034 | Context: content-free sensitive inspection | UI/API | M10,X06 | UI/automated | IDs/counts, redacted logs | Memory/source content still readable by authorized caller |
| F035 | RAG: KB creation/upload UTF-8 TXT/MD | UI | K01 | UI | Persisted document/job/index | Cold start can dominate small-file latency |
| F036 | RAG: text PDF/DOCX extraction | UI | K07 | UI | Extracted source/index | No OCR/encrypted PDF; operator exports not supplied as binaries |
| F037 | RAG: native embeddings/pgvector/lexical retrieval | Internal + UI state | K01,K02 | Physical/API | Nonzero retrieval/model source | Windows SciPy policy restriction; Linux real embeddings verified historically |
| F038 | RAG: relevant exact facts/numbers/identifiers | UI + internal | K02,K03,K04,H02 | Physical | Exact excerpt + resolved passage | Extractive support is not universal semantic truth |
| F039 | RAG: multiple documents/chunks | UI + internal | K04,K13 | Physical/UI | Distinct doc/chunk sources | Must observe actual chunk count/source, not infer from file count |
| F040 | RAG: canonical citation/hash/source span resolution | UI/API + internal | K06,K12 | UI/API/automated | Grounding manifest/quote spans | Strict answers verbatim, not arbitrary translated prose/calculations |
| F041 | RAG: required missing/invalid evidence rejection | UI policy + internal | K05,K09,K12 | Physical/automated | Fail-closed error/no answer | Optional profile can degrade; strict profile separate |
| F042 | RAG: reindex/pinned/last-good generation | API/internal; jobs UI | K10,X07 | API/automated | Generation IDs/checkpoints | No general reindex UI; no automatic repin |
| F043 | RAG: deletion/reference/unsupported formats | UI + internal | K11,K07,K08 | UI/automated | Constraints/parser rejection | Excel not implemented; file picker excludes it |
| F044 | Datasets: CSV/flat JSON parser/query | UI + internal | T02,T03,T06 | Physical/UI/API | Typed results/provenance | 2MB/10000rows/32cols; no Excel/nested objects |
| F045 | Datasets: filters/lookup/aggregates/group/sort/pages | UI/API | T05,K08 | UI/API | Query/result row IDs/digest | No SQL/formulas; inventory value requires calculator |
| F046 | Tools: approved registry/schema/draft bindings | UI + internal | S03,T10 | UI/API | Handler/capability/association | Arbitrary function names are definitions only, not code execution |
| F047 | Tools: calculate | UI + internal | S05,T01,T08 | Physical | Actual invocation/results | Correct arithmetic text alone insufficient |
| F048 | Tools: query_dataset | UI + internal | T02,T03,T04,H03 | Physical | Invocation/pinned generation | Caller cannot choose project/version in args |
| F049 | Tools: text_stats/get_current_time | UI + internal | T07 | Physical | Actual computed results | Host time is dynamic; compare interval |
| F050 | Tools: named permissions/risk/arguments | UI JSON + internal | T09,R06 | UI/automated | Rejected dispatch | Approval service absent; external action remains refused |
| F051 | Tools: receipts/result persistence | UI metadata + internal | T01,W02,P04 | Physical/UI/API | Receipts + plan/workflow outputs | Raw invocation input/result omitted from execution inspector |
| F052 | Tools: timeout/output bytes/execution budgets | UI JSON + internal | T09,R06,P08 | Automated/UI | Consumed counts/errors | No public sleep/oversize test tool |
| F053 | Tools: uncertain actions/duplicate effects/retry safety | Internal | R05,P07 | Automated | Receipt states/SQL fencing | Exactly-once external effect after crash not guaranteed; no automatic replay |
| F054 | Tools: HTTP/Webhook/customer/weather | Partial/external or demo | T09,T10 | Automated/operator only | Capability/authorization | No approved endpoint supplied; fixture catalog not live business integration |
| F055 | Planning: direct versus literal /plan activation | UI text + internal; voice partial | P01,P02,P03,H08 | Physical/text | Transcript/plan presence | No natural spoken activation/control; STT must literally output prefix |
| F056 | Planning: live schema/RAG/tool dependencies/LLM synthesis | UI inspector + internal | P04,P05,P06,E04 | Live text | Graph/current outputs/final 702/440 | Latest live execution_control_rejected remains unresolved reliability gate |
| F057 | Planning: bounded steps/replans/sequential execution | Internal; mode/JSON UI | P07,P08 | UI/automated | Revisions/budgets/checkpoints | Max steps/replans defaults 8/1; no separate UI fields/parallelism |
| F058 | Planning: execution-wide deadlines/model/tool limits | UI policy + internal | P08,R06 | Automated/UI | Consumed/reserved counts | No weakening to accommodate invalid proposal |
| F059 | Planning: durable statuses/cancel/recover/replan | UI + internal | P07,P04 | UI/automated | Steps/revisions/checkpoint/error | Recovery between steps only; completed steps fixed |
| F060 | Planning: failed/uncertain proposal evidence | Partial observability | P04,P05,H08,E04 | Live/UI/API | Error/context/receipt/no actions | Exact historical rejected proposal not retained; do not guess reason |
| F061 | Workflows: editor Start/LLM/End/validation/publish | UI | W01,W05 | Physical/UI | Graph/immutable version/run | Incomplete drafts allowed, publish validates |
| F062 | Workflows: Tool/RAG/Transform/Condition | UI + internal | W02,W03,W04 | Physical/UI | Node outputs/branch/source/receipt | Literal template syntax ${input}/${last}, no arbitrary code |
| F063 | Workflows: pinning/checkpoints/history/pause/resume | UI + internal | W06,R02 | Physical/UI/API | Workflow-run rows and pinned versions | Interrupted tool fails; paused run original input only |
| F064 | Workflows: unused deletion/unsupported node types | UI/partial | W05,R02 | UI/automated | Reference/graph regression | Human approval/handoff/parallel/subagents not executable |
| F065 | Evaluations: datasets/cases/runs/history | UI + durable jobs | E01,E02,E05 | Live text/UI | Run/results/history/session/trace | Text runner, not microphone/speaker |
| F066 | Evaluations: deterministic graders/facts/exact/tools | UI + internal | E01,E02,E05 | UI/automated | Full grader results | tool_call alone not final-answer grade; exact includes citation IDs |
| F067 | Evaluations: scenarios/memory/multi-turn/planning/constraints | UI JSON + internal | E03,E04,E05 | Live text/automated | Step state/source/receipt/plan/budget | Up to eight steps, no public fault injection |
| F068 | Evaluations: safe tool set/capacity/durable recovery | Internal/UI status | R04,R07,E05 | API/automated | Job/checkpoints/rejections | Safe built-ins only; no external effects in evaluator |
| F069 | Feedback: helpful/unhelpful/update/link/inspection | UI | F01 | UI/API | Message/turn/actor record | User feedback is not training or policy mutation |
| F070 | Feedback: RBAC/schema policy protection | UI/internal | X05,X06 | API/automated | 403/422/hash unchanged | Viewer cannot submit |
| F071 | Durability: logical session stop/resume/complete/reopen | UI/API | R01,R02,R03 | Physical/UI | Session/history/pins | Complete permanent; Stop voice and logical Pause differ |
| F072 | Durability: turn idempotency/atomic exchange | Internal/API header | R05,V04 | Automated/physical | Same-key cache/one pair | No receipt-management UI; no automatic uncertain replay |
| F073 | Durability: jobs/lease/generation/index/eval/extraction | UI status + internal | R04,M12,K10 | API/automated | Claims/attempt/checkpoint | Safe restart drills need operator isolation |
| F074 | Durability: worker ownership/heartbeat/drain/stale fencing | Internal/operator CLI | S01,R03,R05 | API/automated | Health/worker process/epoch | Health module runs in worker environment; no dashboard management page |
| F075 | Security: auth/protected endpoints/logout | UI/API | S02,X03 | UI/API | 401/redirect | Register creates disposable workspace, no project picker |
| F076 | Security: project/agent/version/subject isolation | UI + internal | M09,X03,X04,X07 | Physical/UI/API | Scoped denial/source exclusion | Same-project read permissions differ from runtime agent binding |
| F077 | Security: viewer/editor/admin/owner roles | UI/API | X05,X06 | UI/API/automated | Role controls/403/private memory | Added member must already exist; no email invitation |
| F078 | Security: RAG/memory injection/tool-policy trust | Internal/UI | X01,X02,T09 | Physical/automated | Safe untrusted handling/no dispatch | No privileged instruction from quoted specimen |
| F079 | Observability: execution/request/model manifests | UI/API | M10,P04,S04 | UI/API | IDs/model/context/deadline | No private reasoning or billing guarantee |
| F080 | Observability: grounding/context/memory/receipt/plan evidence | UI/API | K06,M06,T01,P04 | UI/API | Linked persisted metadata | Raw tool result not universally exposed |
| F081 | Observability: health/readiness/dependency failure | API/operator | S01,R07 | API | Live vs ready/worker probes | Ready checks DB/vector/schema, not provider credits |
| F082 | Observability: logs/protected metrics/quotas | Operator/internal | R07,X06,A02 | API/production | Safe structured logs/protected scrape | Metrics 404 unless configured; no alert delivery provisioned |
| F083 | Production: TLS/CORS/secrets/load/provider concurrency | Requires target deployment | A02 | Production only | Actual ingress/load/quota tests | Local throughput not deployment certification |
| F084 | Production: retention/backup/encrypted off-host restore/alerts | Internal scripts + external ops | A02 | Production only | Achieved recovery/retention/alert evidence | Scheduled off-host backups/alert service not automatically provisioned |
| F085 | Acceptance: physical gates/current results/open defects | Manual decision | A01,A03 | Human evidence review | Scorecard and evidence record | Overall historical M5 PARTIAL, physical current gate unverified |

Do not convert implementation/access classifications into PASS. Missing approval service, unsupported strict model capability, voice natural-plan activation gap, Windows dependency block and target production setup remain explicit constraints. Use NOT APPLICABLE only for intentionally unsupported features outside agreed acceptance scope; required voice/planning gates cannot be waived silently.
