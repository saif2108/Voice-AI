"""Rebuild documentation tables from cases-source.txt; no application/DB calls."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
suites = []
for line in (ROOT / "cases-source.txt").read_text(encoding="utf-8").splitlines():
    if line.startswith("# ") and ";" in line:
        name, duration, dependency, cleanup = line[2:].split(";", 3)
        suites.append(dict(name=name.strip(), duration=duration.strip(), dependency=dependency.strip(), cleanup=cleanup.strip(), cases=[]))
    elif line and not line.startswith("#"):
        values = line.split("~")
        assert len(values) == 9, line
        case = dict(zip(["id", "subsystem", "agent", "method", "prerequisites", "phrase", "expected", "action", "evidence"], values))
        case.update(status="NOT RUN", pass_criteria="All stated outcomes and listed evidence match. Physical replies must be heard clearly unless intentionally stopped/denied.", fail_criteria="Wrong/missing outcome, fabricated success, duplication, lost state, unsafe action or absent evidence. Unavailable safe dependency/control is BLOCKED, not PASS.", cleanup=suites[-1]["cleanup"])
        suites[-1]["cases"].append(case)

headers = ["Test ID", "M4/M5 subsystem", "Agent", "Setup prerequisites", "Exact phrase to speak / explicit non-voice action", "Expected response/behavior", "Expected tool/memory/RAG/planning action", "Expected persisted evidence", "PASS criteria", "FAIL criteria", "Cleanup/reset"]
plan = ["# Spoken test script and acceptance matrix", "", "All cases start NOT RUN. Execute in order within each suite. PHYSICAL requires your real microphone/speakers. UI/LIVE and evaluations use text providers. API/AUTOMATED cases have no spoken trigger. See [setup](setup-guide.md), [diagnostics](diagnostics.md), [fixtures](fixtures/README.md), and [scorecard](acceptance-checklist.md).", "", "Record the actual STT transcript, including punctuation, not only intended words. Wait for Listening between turns except interruption tests. A guessed matching answer is not tool/RAG/memory proof. Safe rejection can pass a negative security case but not a positive planning case. Each expected-behavior cell supplies the specific PASS conditions in addition to the common evidence rule. BLOCKED is never PASS.", ""]
score = ["# Acceptance scorecard", "", "Baseline: 6bd5d95596454b79f3c9cee2bdea26adf8f84b7f. Operator: ______ Date: ______ Browser/audio: ______ Provider/model: ______", "", "Allowed statuses: NOT RUN / PASS / FAIL / BLOCKED / NOT APPLICABLE. Every entry starts NOT RUN. Check only after recording status plus evidence/reason. No status is prefilled from historical tests. See [test plan](voice-test-plan.md), [traceability](traceability-matrix.md).", "", "Minimum gates: actual English/Hindi mic and audible output; repeated/short/silence/interruption/recovery; relevant exact source-backed RAG; actual tool receipts/numbers; current durable memory corrections/forgetting/scope; pinned sessions/workflows; auth/RBAC, feedback/evaluation persistence; no unsafe replay. Explicit live planning must complete durably or remain an open blocker. Voice planning activation is separate from typed /plan. Required cases must be executed or explicitly classified blocked, with failures investigated, before any completion decision. A block is unresolved acceptance, not a completion waiver.", "", "## Layer rollup", "", "| Layer | Result | Evidence / blockers |", "|---|---|---|", "| Manual physical voice | NOT RUN | |", "| Automated/API-backed behavior | NOT RUN | Historical 1001/7 is not this run |", "| Live providers | NOT RUN | Latest historical plan rejected; gate open |", "| Production operations | NOT RUN | Deployment not certified |", ""]
for suite in suites:
    plan += ["## " + suite["name"], "", f"Estimate: {suite['duration']}. Prerequisites: {suite['dependency']}. Order: " + " → ".join(c["id"] for c in suite["cases"]) + ".", "Cleanup: " + suite["cleanup"], "", "| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * 11) + "|"]
    score += ["## " + suite["name"], "", "| Done | ID | Method/layer | Status | Evidence IDs / notes / reason |", "|---|---|---|---|---|"]
    for case in suite["cases"]:
        cells = [case["id"], case["subsystem"], case["agent"], case["prerequisites"] + "; " + case["method"], case["phrase"], case["expected"], case["action"], case["evidence"], case["pass_criteria"], case["fail_criteria"], case["cleanup"]]
        plan.append("| " + " | ".join(v.replace("|", "\\|") for v in cells) + " |")
        score.append(f"| [ ] | {case['id']} | {case['method']} | NOT RUN | |")
    plan.append("")
    score.append("")

for name, value in [("test-cases.json", json.dumps(suites, ensure_ascii=False, indent=2) + "\n"), ("voice-test-plan.md", "\n".join(plan).rstrip() + "\n"), ("acceptance-checklist.md", "\n".join(score).rstrip() + "\n")]:
    (ROOT / name).write_text(value, encoding="utf-8")
print(f"Built {sum(len(s['cases']) for s in suites)} cases in {len(suites)} suites. This resets the packaged blank scorecard; keep actual results outside Git.")
