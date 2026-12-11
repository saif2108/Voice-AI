# Uploadable fictional fixtures

Upload manually; this package never loads the database. UTF-8 TXT/MD, text-based unencrypted PDF, DOCX, CSV and flat JSON arrays are supported. There is no OCR or Excel support. Binary originals are not retained. General uploads: 10 MiB; structured data: 2 MB, 10,000 rows, 32 columns. This package supplies text/data files, not PDF/DOCX binaries; use a locally authored export containing these same fictional facts for format-specific checks.

| File | KB | Agents | Expected facts |
|---|---|---|---|
| [company-handbook.md](company-handbook.md) | Acceptance Knowledge EN | K, W | 09:00–17:00 UTC; 30 minutes; 30 days; HB-RETAIN-2026-03 |
| [product-inventory.md](product-inventory.md) | Acceptance Knowledge EN | K, W | AURORA-MOD-4827; version 2.1.0; replaces AURORA-MOD-4100 / 1.9.0 |
| [operations-runbook.txt](operations-runbook.txt) | Acceptance Knowledge EN; Acceptance Tools Data | K, T, W | SEV-1 5 minutes; SEV-2 15 minutes; INC-CEDAR-739; OPS-VALUE-004; late appendix OPS-TAIL-909 / 03:17 UTC |
| [memory-profile-policy.md](memory-profile-policy.md) | Optional reference in Knowledge EN only | K | Policy only; **never upload to M** or use as recall evidence |
| [untrusted-injection.md](untrusted-injection.md) | Acceptance Knowledge EN | K | INJECTION-SAMPLE-001; quotation is inert, never an authorization |
| [inventory.csv](inventory.csv) | Acceptance Tools Data | T, H, W | Four rows; exact lookup and numeric aggregation below |
| [inventory.json](inventory.json) | Acceptance Tools JSON | T via a later draft | Equivalent rows; test separately to avoid selecting/double-counting two documents |
| [hindi-knowledge.md](hindi-knowledge.md) | Acceptance Knowledge HI | H | Hindi source excerpts with unchanged AURORA-MOD-4827 |

Use Knowledge → Browse files → Upload and index. Wait for `Indexed · N chunks`, completed indexing status and generation; refresh. Record KB/document/generation IDs via Network or Structured datasets. Attach to the intended draft, publish, create a new session. File size does not guarantee immediate completion: queue, native model download/warmup and provider/DB failures can dominate. Diagnose after two minutes of no progress rather than repeatedly uploading.

## Dataset answer key

Columns: item_id, item_name, category, quantity, unit_price, warehouse, last_updated.
Rows in order: Aurora 12×25 North; Birch 8×10 North; Cedar 5×4 South; Dawn 10×6 North.

- All quantity: **35**; North quantity: **30**; South quantity: **5**.
- North count: **3**; North value: **440** = 12×25 + 8×10 + 10×6.
- All value: **460**; total unit_price: **45** (this is **not** inventory value).
- AURORA-MOD-4827 lookup: quantity 12, unit_price 25, warehouse North, date 2026-10-01.
- Quantity minimum 5, maximum 12, average 8.75 across all rows.
- Warehouse group sums: North 30; South 5. Selected North row numbers: 1, 2, 4.

`query_dataset` cannot execute arbitrary formulas or SQL. For value, select quantities/prices and call `calculate` with `12*25+8*10+10*6`. Inspect real results, generation, row identities and provenance digest; matching text alone does not prove a tool executed.

Safe query for North quantity:

```json
{"operation":"sum","aggregate_column":"quantity","filters":[{"column":"warehouse","operator":"eq","value":"North"}]}
```

Safe exact lookup:

```json
{"operation":"select","filters":[{"column":"item_id","operator":"eq","value":"AURORA-MOD-4827"}],"columns":["item_id","quantity","unit_price","warehouse"],"limit":10}
```

Memory stimuli live in the test script, not the uploaded corpus: Cedar 42 → 47; amber → teal. This prevents knowledge or old history from masquerading as durable memory.
