"""Read-only package checks. No service, provider, migration or database calls."""

import csv
import ast
import json
import re
from pathlib import Path
from urllib.parse import unquote

from xymphony_api.evaluation_scenarios import Scenario
from xymphony_contracts.datasets import DatasetQuery
from xymphony_contracts.intelligence import IntelligencePolicy
from xymphony_rag.chunking import chunk_text
from xymphony_tools.builtins import CALCULATOR_PARAMETERS, CURRENT_TIME_PARAMETERS, TEXT_STATS_PARAMETERS
from xymphony_tools.handlers.calculator import create_calculator_tool

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent.parent
files = [p for p in ROOT.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
errors = []


def check(condition, message):
    if not condition:
        errors.append(message)


links = 0
for path in files:
    if path.suffix == ".py":
        ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    if path.suffix == ".md":
        for target in re.findall(r"\[[^\n]*?\]\(([^\n)]+)\)", path.read_text(encoding="utf-8")):
            if target.startswith(("https://", "http://", "#")):
                continue
            destination = unquote(target.split("#")[0].strip("<>"))
            links += 1
            check((path.parent / destination).exists(), f"Missing link {path.name}: {target}")

suites = json.loads((ROOT / "test-cases.json").read_text(encoding="utf-8"))
cases = [case for suite in suites for case in suite["cases"]]
ids = [case["id"] for case in cases]
check(len(ids) == len(set(ids)), "Duplicate test IDs")
check(len(suites) == 11, "Missing suite")
for case in cases:
    for field in ("phrase", "expected", "action", "evidence", "pass_criteria", "fail_criteria", "cleanup", "prerequisites"):
        check(bool(case[field].strip()), f"Missing {field} for {case['id']}")
    check(case["status"] == "NOT RUN", f"Premature acceptance {case['id']}")
plan = (ROOT / "voice-test-plan.md").read_text(encoding="utf-8")
score = (ROOT / "acceptance-checklist.md").read_text(encoding="utf-8")
check(set(re.findall(r"^\| ([A-Z]+\d+) \|", plan, re.M)) == set(ids), "Plan/JSON mismatch")
check(set(re.findall(r"^\| \[ \] \| ([A-Z]+\d+) \|", score, re.M)) == set(ids), "Scorecard/JSON mismatch")
for line in score.splitlines():
    if re.match(r"\| \[ \] \| [A-Z]+\d+", line):
        check("| NOT RUN |" in line, "Scorecard status not NOT RUN")
matrix = (ROOT / "traceability-matrix.md").read_text(encoding="utf-8")
features = re.findall(r"^\| (F\d+) \|", matrix, re.M)
check(len(features) == len(set(features)) == 85, "Feature count/uniqueness mismatch")
covered = set()
for line in matrix.splitlines():
    if re.match(r"\| F\d+ \|", line):
        row_ids = set(re.findall(r"\b[A-Z]+\d+\b", line.split("|")[4]))
        check(bool(row_ids), "Feature lacks cases: " + line)
        check(row_ids <= set(ids), "Unknown matrix test ID: " + str(row_ids - set(ids)))
        covered |= row_ids
check(set(ids) <= covered, "Tests missing from feature matrix: " + str(set(ids) - covered))
check("execution_control_rejected" in plan and "/plan" in plan, "Planning regression absent")
check(any("PHYSICAL" in c["method"] and re.search(r"[\u0900-\u097f]", c["phrase"]) for c in cases), "Hindi physical test absent")
check(any(c["id"] == "S04" and "PHYSICAL" in c["method"] for c in cases), "English physical test absent")

with (ROOT / "fixtures/inventory.csv").open(encoding="utf-8", newline="") as stream:
    csv_rows = list(csv.DictReader(stream))
for row in csv_rows:
    row["quantity"] = int(row["quantity"])
    row["unit_price"] = int(row["unit_price"])
json_rows = json.loads((ROOT / "fixtures/inventory.json").read_text(encoding="utf-8"))
check(csv_rows == json_rows, "CSV/JSON differ")
north = [r for r in csv_rows if r["warehouse"] == "North"]
check(sum(r["quantity"] for r in csv_rows) == 35, "Quantity total")
check(sum(r["quantity"] for r in north) == 30, "North quantity")
check(sum(r["quantity"] * r["unit_price"] for r in north) == 440, "North value")
check(sum(r["quantity"] * r["unit_price"] for r in csv_rows) == 460, "All value")
check(sum(r["unit_price"] for r in csv_rows) == 45, "Price total")
check(sum(r["quantity"] for r in csv_rows) / len(csv_rows) == 8.75, "Average")
prose = (ROOT / "fixtures/product-inventory.md").read_text(encoding="utf-8")
for row in csv_rows:
    check(row["item_id"] in prose and str(row["quantity"]) in prose and str(row["unit_price"]) in prose, "Prose record mismatch")
runbook = (ROOT / "fixtures/operations-runbook.txt").read_text(encoding="utf-8")
check(len(chunk_text(runbook)) > 1 and "OPS-TAIL-909" in runbook and "03:17 UTC" in runbook, "Multi-chunk fixture absent")
check("42" not in (ROOT / "fixtures/memory-profile-policy.md").read_text(encoding="utf-8"), "Memory fixture preseeds recall quantity")

schemas = json.loads((ROOT / "tool-schemas.json").read_text(encoding="utf-8"))
for name, canonical in [("calculate", CALCULATOR_PARAMETERS), ("get_current_time", CURRENT_TIME_PARAMETERS), ("text_stats", TEXT_STATS_PARAMETERS), ("calculator", create_calculator_tool().parameters)]:
    check(schemas[name] == canonical, f"Canonical tool schema mismatch: {name}")
query_schema = DatasetQuery.model_json_schema()
definitions = query_schema.pop("$defs", {})
check(schemas["query_dataset"] == {"type": "object", "additionalProperties": False, "$defs": definitions, "required": ["document_id", "query"], "properties": {"document_id": {"type": "string", "format": "uuid"}, "query": query_schema}}, "Canonical query_dataset schema mismatch")
DatasetQuery.model_validate({"operation": "sum", "aggregate_column": "quantity", "filters": [{"column": "warehouse", "operator": "eq", "value": "North"}]})
for scenario in json.loads((ROOT / "evaluation-scenarios.json").read_text(encoding="utf-8")).values():
    Scenario.model_validate(scenario)
for block in re.findall(r"```json\n(.*?)\n```", (ROOT / "setup-guide.md").read_text(encoding="utf-8"), re.S):
    value = json.loads(block)
    if "budget" in value:
        IntelligencePolicy.model_validate({"execution": value})
    elif "primary" in value:
        IntelligencePolicy.model_validate({"models": value})

labels = {
    "apps/dashboard/app/login/page.tsx": ["Create an account", "Create your workspace", "Create account"],
    "apps/dashboard/app/agents/[id]/overview/page.tsx": ["Instructions", "LLM model", "Conversation language", "Save draft"],
    "apps/dashboard/app/agents/[id]/voice/page.tsx": ["Model ID", "Speaking speed", "STT Provider", "Custom ElevenLabs Voice ID (Optional)", "Save voice settings"],
    "apps/dashboard/app/agents/[id]/tools/page.tsx": ["Attach to draft", "Detach from draft", "Create tool", "Configuration (JSON object)"],
    "apps/dashboard/app/agents/[id]/knowledge/page.tsx": ["Upload and index", "Attach knowledge base", "Create knowledge base", "Browse files"],
    "apps/dashboard/app/agents/[id]/intelligence/page.tsx": ["Explicit /plan tasks", "Save intelligence policy", "Load context evidence", "Create draft with this policy"],
    "apps/dashboard/app/agents/[id]/memory/page.tsx": ["Save explicit memory", "Save correction", "Confirm forgetting", "Provenance and revisions"],
    "apps/dashboard/app/agents/[id]/playground/page.tsx": ["New session", "Pause session", "Resume session", "End session"],
    "apps/dashboard/app/components/voice-session.tsx": ["Start voice", "Stop voice", "Try voice again", "Listening — speak naturally"],
    "apps/dashboard/app/workflows/page.tsx": ["Save draft", "Validate", "Prompt template", "Connection source"],
    "apps/dashboard/app/evaluations/page.tsx": ["Create dataset", "Add case", "Expected JSON", "Full grader result", "Run cases"],
    "apps/dashboard/app/components/feedback-inspector.tsx": ["Helpful", "Unhelpful", "Load response feedback"],
}
for file, expected_labels in labels.items():
    source = (REPO / file).read_text(encoding="utf-8")
    for label in expected_labels:
        check(label in source, f"UI label mismatch {label}: {file}")

patterns = [r"sk-(?:proj-)?[A-Za-z0-9_-]{20,}", r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}", r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", r"(?:postgresql|postgres)://[^\s/:]+:[^\s@]+@"]
for path in files:
    text = path.read_text(encoding="utf-8")
    for pattern in patterns:
        check(not re.search(pattern, text), f"Credential-shaped material in {path.name}; inspect privately")

if errors:
    raise SystemExit("\n".join(errors))
physical = sum("PHYSICAL" in c["method"] for c in cases)
fixture_count = len([f for f in (ROOT / "fixtures").iterdir() if f.name != "README.md"])
print(f"PASS: {links} local links, {len(cases)} unique cases ({physical} physical/mixed), {len(features)} features, {fixture_count} uploadable fixtures; blank scorecard, sums, schemas/scenarios, UI labels and credential-pattern checks.")
print("No application tests, providers, browser, migration or database operations were run by this validator.")
