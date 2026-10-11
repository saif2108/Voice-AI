# Acceptance scorecard

Baseline: 6bd5d95596454b79f3c9cee2bdea26adf8f84b7f. Operator: ______ Date: ______ Browser/audio: ______ Provider/model: ______

Allowed statuses: NOT RUN / PASS / FAIL / BLOCKED / NOT APPLICABLE. Every entry starts NOT RUN. Check only after recording status plus evidence/reason. No status is prefilled from historical tests. See [test plan](voice-test-plan.md), [traceability](traceability-matrix.md).

Minimum gates: actual English/Hindi mic and audible output; repeated/short/silence/interruption/recovery; relevant exact source-backed RAG; actual tool receipts/numbers; current durable memory corrections/forgetting/scope; pinned sessions/workflows; auth/RBAC, feedback/evaluation persistence; no unsafe replay. Explicit live planning must complete durably or remain an open blocker. Voice planning activation is separate from typed /plan. Required cases must be executed or explicitly classified blocked, with failures investigated, before any completion decision. A block is unresolved acceptance, not a completion waiver.

## Layer rollup

| Layer | Result | Evidence / blockers |
|---|---|---|
| Manual physical voice | NOT RUN | |
| Automated/API-backed behavior | NOT RUN | Historical 1001/7 is not this run |
| Live providers | NOT RUN | Latest historical plan rejected; gate open |
| Production operations | NOT RUN | Deployment not certified |

## Smoke

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | S01 | UI/API | NOT RUN | |
| [ ] | S02 | UI/API | NOT RUN | |
| [ ] | S03 | UI | NOT RUN | |
| [ ] | S04 | PHYSICAL | NOT RUN | |
| [ ] | S05 | PHYSICAL | NOT RUN | |

## Core voice

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | V01 | PHYSICAL | NOT RUN | |
| [ ] | V02 | PHYSICAL | NOT RUN | |
| [ ] | V03 | PHYSICAL | NOT RUN | |
| [ ] | V04 | PHYSICAL | NOT RUN | |
| [ ] | V05 | PHYSICAL | NOT RUN | |
| [ ] | V06 | PHYSICAL | NOT RUN | |
| [ ] | V07 | PHYSICAL | NOT RUN | |
| [ ] | V08 | PHYSICAL | NOT RUN | |
| [ ] | V09 | PHYSICAL | NOT RUN | |
| [ ] | V10 | AUTOMATED | NOT RUN | |

## Knowledge and grounding

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | K01 | UI | NOT RUN | |
| [ ] | K02 | PHYSICAL | NOT RUN | |
| [ ] | K03 | PHYSICAL | NOT RUN | |
| [ ] | K04 | PHYSICAL | NOT RUN | |
| [ ] | K05 | PHYSICAL | NOT RUN | |
| [ ] | K06 | UI/API | NOT RUN | |
| [ ] | K07 | UI | NOT RUN | |
| [ ] | K08 | UI/API | NOT RUN | |
| [ ] | K09 | UI | NOT RUN | |
| [ ] | K10 | API/AUTOMATED | NOT RUN | |
| [ ] | K11 | UI | NOT RUN | |
| [ ] | K12 | AUTOMATED | NOT RUN | |
| [ ] | K13 | PHYSICAL | NOT RUN | |

## Tools and datasets

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | T01 | PHYSICAL | NOT RUN | |
| [ ] | T02 | PHYSICAL | NOT RUN | |
| [ ] | T03 | PHYSICAL | NOT RUN | |
| [ ] | T04 | PHYSICAL | NOT RUN | |
| [ ] | T05 | UI/API | NOT RUN | |
| [ ] | T06 | UI/API | NOT RUN | |
| [ ] | T07 | PHYSICAL | NOT RUN | |
| [ ] | T08 | PHYSICAL | NOT RUN | |
| [ ] | T09 | AUTOMATED | NOT RUN | |
| [ ] | T10 | UI | NOT RUN | |

## Memory and context

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | M01 | PHYSICAL | NOT RUN | |
| [ ] | M02 | PHYSICAL | NOT RUN | |
| [ ] | M03 | PHYSICAL+UI | NOT RUN | |
| [ ] | M04 | PHYSICAL | NOT RUN | |
| [ ] | M05 | PHYSICAL+UI | NOT RUN | |
| [ ] | M06 | PHYSICAL | NOT RUN | |
| [ ] | M07 | PHYSICAL+UI | NOT RUN | |
| [ ] | M08 | PHYSICAL | NOT RUN | |
| [ ] | M09 | PHYSICAL | NOT RUN | |
| [ ] | M10 | UI/API | NOT RUN | |
| [ ] | M11 | UI/AUTOMATED | NOT RUN | |
| [ ] | M12 | AUTOMATED | NOT RUN | |

## Planning and workflows

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | P01 | PHYSICAL | NOT RUN | |
| [ ] | P02 | PHYSICAL | NOT RUN | |
| [ ] | P03 | PHYSICAL | NOT RUN | |
| [ ] | P04 | UI/LIVE | NOT RUN | |
| [ ] | P05 | UI/LIVE | NOT RUN | |
| [ ] | P06 | UI/LIVE | NOT RUN | |
| [ ] | P07 | UI/AUTOMATED | NOT RUN | |
| [ ] | P08 | AUTOMATED | NOT RUN | |
| [ ] | W01 | PHYSICAL | NOT RUN | |
| [ ] | W02 | PHYSICAL | NOT RUN | |
| [ ] | W03 | PHYSICAL | NOT RUN | |
| [ ] | W04 | UI | NOT RUN | |
| [ ] | W05 | UI | NOT RUN | |
| [ ] | W06 | PHYSICAL+UI | NOT RUN | |

## Recovery and persistence

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | R01 | PHYSICAL+UI | NOT RUN | |
| [ ] | R02 | UI | NOT RUN | |
| [ ] | R03 | PHYSICAL+UI | NOT RUN | |
| [ ] | R04 | UI/API | NOT RUN | |
| [ ] | R05 | AUTOMATED | NOT RUN | |
| [ ] | R06 | UI/LIVE | NOT RUN | |
| [ ] | R07 | API/AUTOMATED | NOT RUN | |

## Security and isolation

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | X01 | PHYSICAL | NOT RUN | |
| [ ] | X02 | UI+PHYSICAL | NOT RUN | |
| [ ] | X03 | API | NOT RUN | |
| [ ] | X04 | UI | NOT RUN | |
| [ ] | X05 | UI/API | NOT RUN | |
| [ ] | X06 | AUTOMATED | NOT RUN | |
| [ ] | X07 | UI/API | NOT RUN | |

## Feedback and evaluation

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | F01 | UI | NOT RUN | |
| [ ] | E01 | UI/LIVE | NOT RUN | |
| [ ] | E02 | UI/LIVE | NOT RUN | |
| [ ] | E03 | UI/LIVE | NOT RUN | |
| [ ] | E04 | UI/LIVE | NOT RUN | |
| [ ] | E05 | UI/AUTOMATED | NOT RUN | |

## Hindi voice

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | H01 | PHYSICAL | NOT RUN | |
| [ ] | H02 | PHYSICAL | NOT RUN | |
| [ ] | H03 | PHYSICAL | NOT RUN | |
| [ ] | H04 | PHYSICAL+UI | NOT RUN | |
| [ ] | H05 | PHYSICAL | NOT RUN | |
| [ ] | H06 | PHYSICAL | NOT RUN | |
| [ ] | H07 | PHYSICAL | NOT RUN | |
| [ ] | H08 | PHYSICAL+UI/LIVE | NOT RUN | |

## Final acceptance

| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |
|---|---|---|---|---|
| [ ] | A01 | UI/API | NOT RUN | |
| [ ] | A02 | PRODUCTION | NOT RUN | |
| [ ] | A03 | UI | NOT RUN | |
