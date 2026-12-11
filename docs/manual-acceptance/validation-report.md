# Package validation — 2026-10-11

Starting repository: clean `main`, HEAD `6bd5d95596454b79f3c9cee2bdea26adf8f84b7f`. Changes are confined to this new manual-acceptance folder. No runtime, frontend, configuration, migration or database data changes. No service was started or stopped and no browser/provider acceptance test was run while authoring the package.

Executed checks:

- `python docs/manual-acceptance/validate-package.py` using the existing workspace interpreter: **PASS**. Checked 73 local Markdown links at this checkpoint, 95 unique cases across 11 suites, all 95 scorecard entries NOT RUN, all cases represented among 85 feature rows, 50 physical/mixed cases, eight uploadable fixtures, English/Hindi and live planning regression coverage.
- CSV/flat JSON identical typed rows; quantity total 35, North 30, North value 440, all value 460, unit-price total 45, average quantity 8.75: **PASS**. Product prose references match the sample records. Runbook uses actual default chunking and spans multiple chunks with appendix facts.
- Five tool parameter schemas compared with actual approved catalog/contract definitions; three evaluation scenarios validated against current Scenario schema; setup model/execution JSON validated against IntelligencePolicy: **PASS**. Grounding scenario UUID sentinels intentionally require operator substitution.
- Actual dashboard labels checked in 12 frontend files; manual source review checked routes, latest-draft tool attachment behavior, policy controls, model defaults, literal planning activation, narrow memory extraction, supported workflow types and evidence visibility: **PASS at documentation inspection layer**, not UI execution.
- Eight PowerShell fenced snippets parsed with the PowerShell AST parser without executing their commands: **PASS**.
- Helper Python syntax parsed; credential-pattern scan over all package text including helper scripts: **PASS**. No real credentials or customer data supplied.
- `git diff --check` and staged `git diff --cached --check`: **PASS** after removing generator-produced blank EOF lines. Reviewed additions and verified scope before commit.

No application unit/integration tests, lint, TypeScript build, paid provider calls or physical voice tests were rerun for this documentation-only change. The 1001/7 and 165-file mypy results in the README are explicitly historical checkpoint evidence. Current manual outcomes remain NOT RUN. Latest live planning rejection, physical voice gate, Windows native dependency restriction and production gates remain open.

To reproduce package validation from repository root: `uv run --no-sync python docs/manual-acceptance/validate-package.py`. The validator reads contracts/source and documents only; it does not connect to the DB, apply migrations, invoke providers, upload data or exercise the browser. The table builder intentionally rewrites only package tables/JSON and resets the blank scorecard; keep real operator records separately.
