import assert from "node:assert/strict";
import test from "node:test";
import { registerHooks } from "node:module";

// Node's TS runner requires extensions; Next resolves these source imports itself.
registerHooks({ resolve(specifier, context, next) { try { return next(specifier, context); } catch (caught) { if (caught.code === "ERR_MODULE_NOT_FOUND" && specifier.startsWith(".") && !/\.[a-z]+$/i.test(specifier)) return next(`${specifier}.ts`, context); throw caught; } } });
const { claimBase, claimRequest, claimFile, watchClaim, ClaimError } = await import("./claims.ts");
const { newDraft, reconcileDraft, reconcileConflictDrafts } = await import("./claims-state.ts");
const { claimCallBody } = await import("./claim-workflow.ts");
const { memoryOperationStorage, resolvePendingOperation } = await import("./claim-operation.ts");

const claimId = "11111111-1111-4111-8111-111111111111";
const snapshot = { claim: { claim_id: claimId, status: "registered", revision: 3 }, form: { form_revision: 4, fields: {} }, watermark: 2 };
async function mockBrowser(fetch, run) {
  const original = { fetch: globalThis.fetch, document: globalThis.document, localStorage: globalThis.localStorage, window: globalThis.window };
  globalThis.fetch = fetch;
  globalThis.document = { cookie: "xymphony_claim_csrf=synthetic-csrf" };
  globalThis.window = {};
  globalThis.localStorage = { getItem: (key) => ({ xymphony_project_id: "synthetic-project", xymphony_access_token: "synthetic-staff" })[key] ?? null };
  globalThis.window.localStorage = globalThis.localStorage;
  try { await run(); } finally { Object.assign(globalThis, original); }
}

test("staff list/create/detail use existing project URLs and preserve authoritative responses", async () => {
  const seen = [];
  await mockBrowser(async (url, options) => { seen.push(url); assert.equal(options.headers.get("authorization"), "Bearer synthetic-staff"); assert.equal(options.cache, "no-store"); return Response.json(options.method === "POST" ? { snapshot } : url.includes("?limit") ? [] : snapshot); }, async () => {
    const base = claimBase(claimId);
    assert.match(base, /\/v1\/projects\/synthetic-project\/claims\//);
    assert.deepEqual(await claimRequest(base.replace(`/${claimId}`, "") + "?limit=20&offset=0"), []);
    assert.deepEqual(await claimRequest(base), snapshot);
    assert.deepEqual(await claimRequest(base.replace(`/${claimId}`, ""), { method: "POST", headers: { "Idempotency-Key": "synthetic-idempotency" }, body: JSON.stringify({ requester_name: "Synthetic", contact_phone: "+12025550123", assistance_mode: "immediate" }) }), { snapshot });
  });
  assert.equal(seen.length, 3);
});

test("customer corrections keep cookie, CSRF and claim context without staff credentials", async () => {
  await mockBrowser(async (url, options) => { assert.equal(url, "/v1/customer/claim/form/fields/incidentDate"); assert.equal(options.headers.has("authorization"), false); assert.equal(options.headers.get("x-csrf-token"), "synthetic-csrf"); assert.equal(options.headers.get("x-claim-context"), claimId); assert.equal(options.credentials, "same-origin"); assert.deepEqual(JSON.parse(options.body), { expected_form_revision: 4, expected_field_revision: 2, action: "corrected", value: "2026-10-01" }); return Response.json(snapshot); }, async () => {
    await claimRequest(claimBase() + "/form/fields/incidentDate", { method: "PATCH", headers: { "X-Claim-Context": claimId, "Idempotency-Key": "synthetic-correction" }, body: JSON.stringify({ expected_form_revision: 4, expected_field_revision: 2, action: "corrected", value: "2026-10-01" }) }, true);
  });
});

test("validation, permission, revision and download errors remain real failures", async () => {
  for (const status of [401, 403, 409, 422, 503]) {
    await mockBrowser(async () => Response.json(status === 422 ? { code: "validation_error", message: "Request validation failed", request_id: "synthetic-request", details: { errors: [{ type: "string_pattern_mismatch", loc: ["body", "contact_phone"], msg: "Invalid value" }] } } : { code: "synthetic_failure", message: "Denied or unavailable", details: { snapshot } }, { status }), async () => {
      await assert.rejects(() => claimRequest(claimBase()), (error) => error instanceof ClaimError && error.status === status && (status === 422 ? error.message.includes("contact_phone") : error.snapshot.claim.revision === 3));
      await assert.rejects(() => claimFile(claimBase() + "/exports/synthetic/download", true), ClaimError);
    });
  }
});

test("a stalled claims mutation times out and retains an ambiguous operation receipt", async () => {
  const { memoryOperationStorage, resolvePendingOperation } = await import("./claim-operation.ts");
  const receipts = memoryOperationStorage();
  const operation = resolvePendingOperation(receipts, "save", '{"value":"Synthetic"}');
  const original = AbortSignal.timeout;
  const deadline = new AbortController();
  AbortSignal.timeout = (milliseconds) => { assert.equal(milliseconds, 30_000); return deadline.signal; };
  try {
    await mockBrowser(async (_url, options) => {
      assert.ok(options.signal, "Every bounded claims request needs an abort signal");
      return await new Promise((_resolve, reject) => {
        options.signal.addEventListener("abort", () => reject(options.signal.reason), { once: true });
        deadline.abort(new DOMException("Deadline exceeded", "TimeoutError"));
      });
    }, async () => {
      await assert.rejects(() => claimRequest(claimBase(), { method: "POST", body: operation.body }), /timed out/i);
      assert.deepEqual(resolvePendingOperation(receipts, "save", '{"value":"Changed"}'), operation);
    });
  } finally { AbortSignal.timeout = original; }
});

test("caller cancellation remains distinct from a claims request deadline", async () => {
  const controller = new AbortController();
  controller.abort(new DOMException("Cancelled", "AbortError"));
  await mockBrowser(async (_url, options) => {
    assert.equal(options.signal.aborted, true);
    throw options.signal.reason;
  }, async () => {
    await assert.rejects(() => claimRequest(claimBase(), { signal: controller.signal }), (error) => error.name === "AbortError");
  });
});

test("authorized document download propagates caller cancellation through the request deadline", async () => {
  const controller = new AbortController();
  await mockBrowser(async (_url, options) => {
    assert.equal(options.headers.has("authorization"), false);
    controller.abort(new DOMException("Review closed", "AbortError"));
    assert.equal(options.signal.aborted, true);
    throw options.signal.reason;
  }, async () => {
    await assert.rejects(() => claimFile("/v1/customer/claim/evidence/synthetic/download", true, controller.signal), (error) => error.name === "AbortError");
  });
});

test("call creation/cancel/reschedule keep server state and actual expected_revision payload", async () => {
  const seen = [];
  await mockBrowser(async (url, options) => { seen.push({ url, body: JSON.parse(options.body) }); assert.ok(options.headers.has("Idempotency-Key")); return Response.json({ call_request_id: "synthetic-request", state: url.endsWith("cancel") ? "ending" : "scheduled", revision: 5 }); }, async () => {
    const base = claimBase(claimId) + "/calls";
    const body = claimCallBody({ id: "synthetic-version", status: "published", tools: [{ tool_name: "propose_claim_fields", enabled: true }] }, 3, "synthetic-contact-consent", "Synthetic call", true);
    const result = await claimRequest(base, { method: "POST", headers: { "Idempotency-Key": "create" }, body: JSON.stringify(body) });
    assert.equal(result.state, "scheduled");
    assert.equal((await claimRequest(base + "/synthetic-request/cancel", { method: "POST", headers: { "Idempotency-Key": "cancel" }, body: JSON.stringify({ expected_revision: 5, reason: "Synthetic cancellation" }) })).state, "ending");
    await claimRequest(base + "/synthetic-request/reschedule", { method: "POST", headers: { "Idempotency-Key": "schedule" }, body: JSON.stringify({ expected_revision: 5, reason: "Synthetic schedule", scheduled_at: "2030-01-01T00:00:00Z", timezone: "UTC" }) });
  });
  assert.equal(seen[0].body.retry_enabled, false); assert.equal(seen[1].body.expected_revision, 5); assert.equal(seen[2].body.timezone, "UTC");
});

test("an interrupted call request forwards cancellation and retains the original operation for retry", async () => {
  const storage = memoryOperationStorage();
  const body = JSON.stringify(claimCallBody({ id: "synthetic-version", status: "published", tools: [{ tool_name: "propose_claim_fields", enabled: true }] }, 3, "recorded-consent", "Requested call", true));
  const operation = resolvePendingOperation(storage, "create", body);
  const controller = new AbortController();
  let observed;
  await mockBrowser(async (url, init) => {
    assert.match(url, /\/calls$/); assert.equal(init.body, operation.body); assert.equal(init.headers.get("Idempotency-Key"), operation.key);
    observed = init.signal;
    return new Promise((resolve, reject) => init.signal.addEventListener("abort", () => reject(init.signal.reason), { once: true }));
  }, async () => {
    const request = claimRequest(claimBase(claimId) + "/calls", { method: "POST", headers: { "Idempotency-Key": operation.key }, body: operation.body, signal: controller.signal });
    controller.abort();
    await assert.rejects(request, (error) => error.name === "AbortError");
  });
  assert.equal(observed.aborted, true);
  assert.deepEqual(resolvePendingOperation(storage, "create", "different body"), operation);
});

test("SSE handles split CRLF, validates scope and reports resync/access expiry", async () => {
  const event = { type: "ClaimChanged", event_contract_version: 1, claim_id: claimId, sequence: 3, claim_revision: 3, form_revision: 4, schema_version: 1 };
  const chunks = ["event: claim\r", `\ndata: ${JSON.stringify(event)}\r`, "\n\r", "\nevent: resync\ndata: {}\n\n"];
  let resets = 0; const sequences = [];
  await mockBrowser(async () => new Response(new ReadableStream({ start(controller) { chunks.forEach((chunk) => controller.enqueue(new TextEncoder().encode(chunk))); controller.close(); } })), async () => {
    await watchClaim("/synthetic-events", 2, new AbortController().signal, (sequence) => sequences.push(sequence), () => resets++, true, claimId);
  });
  assert.deepEqual(sequences, [3]); assert.equal(resets, 1);
  await mockBrowser(async () => new Response("event: access-expired\ndata: {}\n\n"), async () => {
    await assert.rejects(() => watchClaim("/synthetic-events", 2, new AbortController().signal, () => {}, () => {}, true, claimId), (error) => error instanceof ClaimError && error.status === 401);
  });
});

test("PDF download returns only authorized server bytes", async () => {
  const bytes = new TextEncoder().encode("%PDF-1.4\nsynthetic");
  await mockBrowser(async (url, options) => { assert.equal(options.headers.has("authorization"), false); assert.match(url, /\/exports\/synthetic\/download$/); return new Response(bytes, { headers: { "Content-Type": "application/pdf" } }); }, async () => {
    assert.deepEqual(new Uint8Array(await (await claimFile("/v1/customer/claim/exports/synthetic/download", true)).arrayBuffer()), bytes);
  });
});

test("evidence uses raw binary and preserves scanner/review states without claiming verification", async () => {
  const bytes = new TextEncoder().encode("synthetic document");
  await mockBrowser(async (url, options) => {
    assert.match(url, /\/evidence\?requirement_id=identity&filename=synthetic.pdf&expected_claim_revision=3$/);
    assert.equal(options.headers.get("content-type"), "application/pdf");
    assert.equal(options.headers.get("x-claim-context"), claimId);
    assert.deepEqual(options.body, bytes);
    return Response.json({ scan_status: "unavailable", review_status: "pending" });
  }, async () => {
    const evidence = await claimRequest(claimBase() + "/evidence?requirement_id=identity&filename=synthetic.pdf&expected_claim_revision=3", { method: "POST", headers: { "Content-Type": "application/pdf", "X-Claim-Context": claimId, "Idempotency-Key": "synthetic-upload" }, body: bytes }, true);
    assert.equal(evidence.scan_status, "unavailable"); assert.equal(evidence.review_status, "pending");
  });
});

test("final review remains blocked and revision conflicts never become a successful confirmation", async () => {
  await mockBrowser(async (url, options) => options.method === "POST"
    ? Response.json({ code: "claim_revision_conflict", message: "Review the new revision", details: { snapshot } }, { status: 409 })
    : Response.json({ ready: false, blockers: [{ code: "required_field_missing", requirement_id: "identity" }], confirmation: null, permissions: { can_confirm: false, can_export: false } }), async () => {
    const review = await claimRequest(claimBase() + "/final-review", undefined, true);
    assert.equal(review.ready, false); assert.equal(review.permissions.can_export, false);
    await assert.rejects(() => claimRequest(claimBase() + "/confirm", { method: "POST", headers: { "X-Claim-Context": claimId, "Idempotency-Key": "synthetic-confirm" }, body: JSON.stringify({ expected_claim_revision: 2, expected_form_revision: 3, snapshot_digest: "a".repeat(64), text_version: "final-intake-accuracy-v1" }) }, true), (error) => error.status === 409 && error.snapshot.claim.revision === 3);
  });
});

test("real staff 409 domain snapshot preserves live metadata and dirty suggestions during recovery", async () => {
  const field = { value: "Original", status: "awaiting_confirmation", revision: 2 };
  const live = { ...snapshot, form: { form_revision: 4, fields: { incidentLocation: field } }, watermark: 12, permissions: { can_edit: true, can_attest: false } };
  const original = structuredClone(live);
  const conflict = { claim: { ...live.claim, revision: 4 }, form: { form_revision: 5, fields: { incidentLocation: { ...field, value: "Server correction", revision: 3 } } } };
  const canonical = { ...conflict, watermark: 13, permissions: { can_edit: true, can_attest: false } };
  const draft = { ...newDraft(field, 4), dirty: true, draftValue: "My unsaved correction" };
  let drafts = { incidentLocation: draft };
  await mockBrowser(async (url, options) => options.method === "PATCH"
    ? Response.json({ code: "claim_revision_conflict", message: "State changed; review before retrying", request_id: "synthetic", details: { snapshot: conflict } }, { status: 409 })
    : Response.json(canonical), async () => {
    try { await claimRequest(claimBase(claimId) + "/form/fields/incidentLocation", { method: "PATCH", body: JSON.stringify({ expected_form_revision: 4, expected_field_revision: 2, action: "corrected", value: draft.draftValue }) }); assert.fail("Expected 409"); }
    catch (error) {
      assert.ok(error instanceof ClaimError); assert.equal(error.status, 409);
      assert.equal("watermark" in error.snapshot, false); assert.equal("permissions" in error.snapshot, false);
      drafts = reconcileConflictDrafts(live, error.snapshot, drafts);
      assert.deepEqual(live, original);
      assert.equal(drafts.incidentLocation.draftValue, draft.draftValue);
      assert.equal(drafts.incidentLocation.latestServerValue, "Server correction");
      assert.equal(drafts.incidentLocation.editBaseFieldRevision, 2);
      assert.equal(drafts.incidentLocation.conflict, true);
      const current = await claimRequest(claimBase(claimId) + "/live-snapshot");
      drafts.incidentLocation = reconcileDraft(drafts.incidentLocation, current.form.fields.incidentLocation, current.form.form_revision);
      assert.equal(current.watermark, 13); assert.equal(current.permissions.can_attest, false);
      assert.equal(drafts.incidentLocation.draftValue, draft.draftValue);
    }
  });
  assert.strictEqual(reconcileConflictDrafts(live, { ...conflict, claim: { ...conflict.claim, claim_id: "other" } }, drafts), drafts);
  assert.strictEqual(reconcileConflictDrafts(live, { ...conflict, form: { ...conflict.form, form_revision: 3 } }, drafts), drafts);
});

test("validation locs survive the application envelope and malformed entries remain recoverable", async () => {
  await mockBrowser(async () => Response.json({ code: "validation_error", message: "Request validation failed", details: { errors: [{ loc: ["body", "contact_phone"], msg: "Invalid value" }, { loc: ["query", "expected_claim_revision"], msg: "Invalid value" }, null] } }, { status: 422 }), async () => {
    await assert.rejects(() => claimRequest(claimBase()), (error) => error.message === "contact_phone: Invalid value; expected_claim_revision: Invalid value");
  });
});

test("a failed canonical refetch after a real domain-only conflict retains live metadata and local edits", async () => {
  const field = { value: "Saved", revision: 2, status: "awaiting_confirmation" };
  const live = { ...snapshot, form: { form_revision: 4, fields: { location: field } }, watermark: 18, permissions: { can_edit: true, can_attest: false } };
  const conflict = { claim: { ...live.claim, revision: 4 }, form: { form_revision: 5, fields: { location: { ...field, revision: 3, value: "New proposal" } } } };
  const drafts = { location: { ...newDraft(field, 4), dirty: true, draftValue: "My correction" } };
  const clean = newDraft(field, 4);
  assert.strictEqual(reconcileConflictDrafts(live, conflict, { location: clean }).location, clean, "Clean value/status stays at the same canonical snapshot until refetch");
  await mockBrowser(async (url, init) => init.method === "PATCH"
    ? Response.json({ code: "claim_revision_conflict", message: "State changed; review before retrying", details: { snapshot: conflict } }, { status: 409 })
    : Response.json({ code: "unavailable", message: "Snapshot unavailable" }, { status: 503 }), async () => {
    let merged;
    try { await claimRequest(claimBase(claimId) + "/form/fields/location", { method: "PATCH", body: "{}" }); assert.fail("Expected conflict"); }
    catch (error) { merged = reconcileConflictDrafts(live, error.snapshot, drafts); }
    await assert.rejects(() => claimRequest(claimBase(claimId) + "/live-snapshot"), (error) => error.status === 503);
    assert.equal(live.watermark, 18); assert.equal(live.permissions.can_attest, false);
    assert.equal(live.form.fields.location.value, "Saved");
    assert.equal(merged.location.draftValue, "My correction");
    assert.equal(merged.location.latestServerValue, "New proposal");
    assert.equal(merged.location.conflict, true);
  });
});

test("business transitions use actual staff contract and surface attempt/conflict rejections", async () => {
  const seen = [];
  await mockBrowser(async (url, options) => {
    assert.match(url, /\/claims\/[^/]+\/transitions$/);
    assert.equal(options.method, "POST"); assert.ok(options.headers.has("Idempotency-Key"));
    const body = JSON.parse(options.body); seen.push(body);
    return Response.json({ snapshot: { ...snapshot, claim: { ...snapshot.claim, status: body.target, revision: body.expected_claim_revision + 1 } } });
  }, async () => {
    for (const [target, revision] of [["ready_for_review", 3], ["completed", 4]]) {
      const result = await claimRequest(claimBase(claimId) + "/transitions", { method: "POST", headers: { "Idempotency-Key": `synthetic-${target}` }, body: JSON.stringify({ expected_claim_revision: revision, target }) });
      assert.equal(result.snapshot.claim.status, target);
    }
  });
  assert.deepEqual(seen, [{ expected_claim_revision: 3, target: "ready_for_review" }, { expected_claim_revision: 4, target: "completed" }]);
  for (const code of ["claim_attempt_active", "claim_revision_conflict", "claim_not_ready"]) await mockBrowser(async () => Response.json({ code, message: "Refresh or finish the active attempt" }, { status: 409 }), async () => {
    await assert.rejects(() => claimRequest(claimBase(claimId) + "/transitions", { method: "POST", body: JSON.stringify({ expected_claim_revision: 4, target: "completed" }) }), (error) => error.status === 409 && error.code === code);
  });
});
