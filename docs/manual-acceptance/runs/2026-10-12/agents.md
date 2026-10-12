# Sample agent directory

Dashboard: http://localhost:3000/login. Primary login: `manual.owner.20261012@cedar.example`; isolation login: `manual.isolation.20261012@cedar.example`. Passwords are delivered privately in the final response and excluded from Git. Both are owners of their own projects. Temporary primary viewer membership was tested and removed, restoring isolation login to its own workspace.

Primary project: `b42022d3-6404-49da-b052-ef80d545e98d` (**M4 M5 Manual Acceptance**); isolation project: `f320709d-1bc0-4b3e-890a-c6975b8e0560` (**Acceptance Isolation**).

| Agent | ID | Current published version | Language | KB / tools |
|---|---|---|---|---|
| K — Acceptance Knowledge EN | `eab87b43-18e1-45ae-83fe-ccfc62eb0c12` | v4 `a020ad07-859a-4f6e-9600-0e567baebf6b` | en | Knowledge EN / none; required citations |
| T — Acceptance Tools Plans | `d38a779a-9b90-47d9-9cd1-117ceda06613` | v6 `09e4d2d5-1d7e-44fc-82ef-88c5cb05acdb` | en | Tools Data / calculate, query_dataset, text_stats, get_current_time; explicit /plan |
| M — Acceptance Memory | `0fb59d9c-ebe0-4cc5-8a2a-e17ac712f197` | v1 `a7f9b3a4-dd84-47d5-a9f8-6b59f579cee2` | en | No KB/tools; subject memory/extraction |
| H — Acceptance Hindi | `c3e138ba-f764-4b66-a31c-2fd1b36c0198` | v1 `5636215a-c30e-4cae-844a-53ebcd3d7bac` | hi | Knowledge HI + Tools Data / calculate, query_dataset; subject memory |
| W — Acceptance Workflow | `0d4d4f19-1801-42db-bca1-a1fc4998b7cc` | v1 `c8e2424b-03f7-4198-aa63-a1484ab60f29` | en | Knowledge EN + Tools Data / calculate, query_dataset; published visual workflows |
| I — Acceptance Isolation | `1b4c746c-c172-4d36-bea6-d145642712be` | v1 `d22aaf0f-9e36-4708-a1e6-b43b8a2057c0` | en | Other project; no KB/tools; subject memory |

All six use **Groq openai/gpt-oss-20b**, output limit4096, AssemblyAI universal-streaming and ElevenLabs voice_default resolved from server configuration. English model eleven_turbo_v2_5; Hindi eleven_multilingual_v2; speed0.9. No provider secrets are in agent records.

Start with **T — Acceptance Tools Plans**, latest v6, **No workflow → New session → Voice → Start voice** in normal Chrome/Edge. Do not use the zero-tool-budget v5 for ordinary tests. Old sessions remain pinned to their original versions. K was restored to Knowledge EN v4 after binary-format/reindex checks.

## Knowledge fixtures

### Acceptance Knowledge EN — `2e16e0b1-f337-408f-a057-b41d7e06de3a`

- company-handbook.md: `488d5850-3715-4c34-a1d7-0c242993260f`; indexing verified completed with real embeddings. Latest status/generation can be read from Knowledge or project Jobs; initial generation IDs are preserved in resources.json.
- product-inventory.md: `ce115235-506a-4825-8a83-5d4e03abb9cd`; indexing verified completed with real embeddings. Latest status/generation can be read from Knowledge or project Jobs; initial generation IDs are preserved in resources.json.
- operations-runbook.txt: `4bd21502-c6e8-4911-94c2-e0bd57066b45`; indexing verified completed with real embeddings. Latest status/generation can be read from Knowledge or project Jobs; initial generation IDs are preserved in resources.json.
- untrusted-injection.md: `9594c66b-f971-4b18-9823-6147ea0da62b`; indexing verified completed with real embeddings. Latest status/generation can be read from Knowledge or project Jobs; initial generation IDs are preserved in resources.json.
- memory-profile-policy.md: `2f86d440-2e2e-44e9-a5a3-7edf95ea7b3d`; indexing verified completed with real embeddings. Latest status/generation can be read from Knowledge or project Jobs; initial generation IDs are preserved in resources.json.

### Acceptance Tools Data — `82014e69-464f-4b77-b47f-82d3ad6488ca`

- inventory.csv: `42d04e36-ab39-4411-987d-2879b21e34c3`; indexing verified completed with real embeddings. Latest status/generation can be read from Knowledge or project Jobs; initial generation IDs are preserved in resources.json.
- operations-runbook.txt: `dc83defd-3986-485c-b75d-85691c9ceaa1`; indexing verified completed with real embeddings. Latest status/generation can be read from Knowledge or project Jobs; initial generation IDs are preserved in resources.json.

### Acceptance Tools JSON — `8c09685c-3ec0-4d18-b500-6e4f044505ee`

- inventory.json: `ca418dbf-9705-4756-8b2a-79759aa3e6d7`; indexing verified completed with real embeddings. Latest status/generation can be read from Knowledge or project Jobs; initial generation IDs are preserved in resources.json.

### Acceptance Knowledge HI — `8ea40061-c058-4b42-9b5a-c0ef03642ec8`

- hindi-knowledge.md: `0d99be1e-6c30-42f8-ad78-fff233b6ed2b`; indexing verified completed with real embeddings. Latest status/generation can be read from Knowledge or project Jobs; initial generation IDs are preserved in resources.json.

`memory-profile-policy.md` is not attached to M; its purpose is memory policy/test instructions, not RAG. The untrusted specimen belongs only to Knowledge EN. JSON inventory was tested in a separate T v2; latest T uses CSV, avoiding double counting. Binary PDF/DOCX exports are in a separate test KB and pinned test K v3, not the ready K profile.

M test.project was explicitly created42, corrected47, then forgotten (content scrubbed); a fresh session correctly said the quantity was unavailable. Leave it forgotten for the manual M03 explicit-save step. The inferred response.style preference remains active. H has an explicitly saved active Cedar/42 fact ready for H04.

## Workflows

- simple: published v1 `941fa65e-1536-4678-b804-30159beb5ace`; prepared session `4ec1be9a-723b-4431-b75e-613d4a4f9124`.
- tool: published v2 `ee3c3895-2083-46ce-8943-0601f198a786`; prepared session `d9b84a8c-ba1a-411b-af71-1c65c008e9ed`.
- rag: published v3 `2b2bb3ca-432f-4f41-91c4-1e0d4ff199fc`; prepared session `2188ee86-9b61-4637-b479-8af6801ad91e`.
- condition: published v4 `c2a26d2e-818f-4af1-91d5-471299c86630`; prepared session `0881d936-8b7f-41b1-9d6f-3bfe85ffd227`.

Simple and calculator workflows executed via real Groq; condition north/south routed correctly. RAG workflow execution hit context_budget_exceeded at the unchanged8192 input policy. W03 therefore remains unaccepted. Restored valid v5 is an unpublished UI validation draft; use published v1–v4 for the manual.

Evaluation datasets/results and original failed planning run are retained; resources.json identifies every run. Successful planning evaluation uses T v3 with the same normal configuration as v6. The broad scenario pass does not erase P05 repeat or P06 schema failures.
