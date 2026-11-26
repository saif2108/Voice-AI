import assert from "node:assert/strict";
import test from "node:test";
import { applyContextTokenLimits, callCanCancel, callCanReschedule, claimCallBody, claimCallVersionEligible, callStateDetail, maskedClaimRecipient, claimConditionValue, claimRecordHref, claimSection, claimsAgentBindings, documentRequirementApplies, effectiveClaimModel, grantAvailability, nextBusinessTransition, reviewFieldDisplay, reviewMatchesCurrentSnapshot, scheduledInstant, statusLabel } from "./claim-workflow.ts";
import { memoryOperationStorage, resolvePendingOperation } from "./claim-operation.ts";
import { claimEventSequence } from "./claims-state.ts";
import { downloadClaimBlob } from "./claim-download.ts";

test("call choices match server publication/tool rules without choosing a route", () => {
  const published = { id: "synthetic-version", status: "published", tools: [{ tool_name: "propose_claim_fields", enabled: true }] };
  assert.equal(claimCallVersionEligible(published), true);
  assert.equal(claimCallVersionEligible({ ...published, tools: [{ tool_name: "propose_claim_fields" }] }), true);
  for (const version of [{ ...published, status: "draft" }, { ...published, tools: [] }, { ...published, tools: [{ tool_name: "propose_claim_fields", enabled: false }] }]) {
    assert.equal(claimCallVersionEligible(version), false);
    assert.throws(() => claimCallBody(version, 4, "recorded-consent", "Customer requested a call", true), /published version/);
  }
  assert.throws(() => claimCallBody(undefined, 4, "recorded-consent", "Requested", true), /Choose/);
});

test("authorized immediate and scheduled calls preserve the actual CallCreate payload", () => {
  const version = { id: "synthetic-version", status: "published", tools: [{ tool_name: "propose_claim_fields", enabled: true }] };
  const expected = { agent_version_id: version.id, expected_claim_revision: 4, consent_reference: "recorded-consent", reason: "Customer requested a call", retry_enabled: false };
  assert.deepEqual(claimCallBody(version, 4, expected.consent_reference, expected.reason, true), expected);
  const schedule = scheduledInstant("2030-01-02T12:30", "Asia/Kolkata", 0);
  assert.deepEqual(claimCallBody(version, 4, expected.consent_reference, expected.reason, true, schedule), { ...expected, ...schedule });
  assert.throws(() => claimCallBody(version, 4, expected.consent_reference, expected.reason, false), /authorization/);
  for (const consent of ["", "unrecorded consent", "x".repeat(129)]) assert.throws(() => claimCallBody(version, 4, consent, expected.reason, true), /consent/);
  for (const reason of ["", "  ", "x".repeat(201)]) assert.throws(() => claimCallBody(version, 4, expected.consent_reference, reason, true), /reason/);
  assert.equal("agent_id" in expected, false);
});

test("call presentation separates acceptance, connection, outcome and claim completion", () => {
  assert.match(callStateDetail("queued"), /No phone connection/);
  assert.match(callStateDetail("scheduled"), /scheduled time/);
  assert.match(callStateDetail("connected"), /connected call/);
  assert.match(callStateDetail("completed"), /does not mean the claim is complete/);
  assert.match(callStateDetail("uncertain"), /investigate/);
  assert.equal(maskedClaimRecipient("+12025550123"), "•••• 0123");
  for (const phone of [undefined, "", "bad"]) assert.equal(maskedClaimRecipient(phone), null);
});

test("call actions follow actual undialed and terminal request states", () => {
  assert.equal(callCanReschedule({ state: "scheduled", attempt_count: 0, cancellation_requested: false }), true);
  for (const state of ["connected", "uncertain", "completed", "failed"]) assert.equal(callCanReschedule({ state, attempt_count: 1 }), false);
  assert.equal(callCanCancel({ state: "uncertain", cancellation_requested: false }), true);
  assert.equal(callCanCancel({ state: "completed", cancellation_requested: false }), false);
  assert.equal(callCanCancel({ state: "dialing", cancellation_requested: true }), false);
  assert.equal(statusLabel("awaiting_customer_confirmation"), "Awaiting customer confirmation");
});

test("schedules send an aware instant and real IANA timezone, rejecting past input", () => {
  const result = scheduledInstant("2030-01-02T12:30", "Asia/Kolkata", 0);
  assert.equal(result.scheduled_at, new Date("2030-01-02T12:30").toISOString());
  assert.equal(result.timezone, "Asia/Kolkata");
  assert.throws(() => scheduledInstant("", "Asia/Kolkata", 0));
  assert.throws(() => scheduledInstant("2000-01-01T00:00", "Asia/Kolkata"));
  assert.throws(() => scheduledInstant("2030-01-01T00:00", "invalid-zone", 0));
});

test("agent configuration preserves policy, parameters and unrelated tools while updating effective primary", () => {
  const version = { llm: { provider_key: "openai", model: "old", params: { temperature: 0.4 } }, intelligence: { extraction: { enabled: true }, models: { primary: { provider_key: "openai", model: "override", params: { max_tokens: 200 } }, fallback: { model: "keep" } } }, tools: [{ tool_name: "calculator", enabled: true, timeout_ms: 400 }] };
  assert.equal(effectiveClaimModel(version).model, "override");
  const patch = claimsAgentBindings(version, "groq", "openai/gpt-oss-20b", true);
  assert.equal(patch.llm.provider_key, "groq");
  assert.equal(patch.intelligence.models.primary.provider_key, "groq");
  assert.deepEqual(patch.llm.params, { temperature: 0.4 });
  assert.deepEqual(patch.intelligence.models.primary.params, { max_tokens: 200 });
  assert.deepEqual(patch.intelligence.models.fallback, { model: "keep" });
  assert.deepEqual(patch.intelligence.extraction, { enabled: true });
  assert.deepEqual(patch.tools, [...version.tools, { tool_name: "propose_claim_fields", enabled: true }]);
  assert.equal(version.tools.length, 1);
  assert.equal(claimsAgentBindings(patch, "groq", "openai/gpt-oss-20b", false).tools[1].enabled, false);
  assert.equal("intelligence" in claimsAgentBindings({}, "groq", "openai/gpt-oss-20b", true), false);
  assert.deepEqual(claimsAgentBindings({ intelligence: { extraction: { enabled: true } } }, "groq", "openai/gpt-oss-20b", true).intelligence, { extraction: { enabled: true } });
});

test("context token limits update the base and primary bindings while preserving other params", () => {
  const binding = { provider_key: "groq", model: "openai/gpt-oss-20b", params: { temperature: 0.2 } };
  const models = { primary: { ...binding, params: { reasoning_effort: "low" } }, fallback: { model: "kept" } };
  const result = applyContextTokenLimits(binding, models, 24576, 4096);
  assert.deepEqual(result.binding.params, { temperature: 0.2, max_input_tokens: 24576, max_output_tokens: 4096 });
  assert.deepEqual(result.models.primary.params, { reasoning_effort: "low", max_input_tokens: 24576, max_output_tokens: 4096 });
  assert.deepEqual(result.models.fallback, { model: "kept" });
  assert.throws(() => applyContextTokenLimits(binding, models, 64001, 4096), /128 to 64000/);
  assert.throws(() => applyContextTokenLimits(binding, models, 24576, 8193), /1 to 8192/);
});

test("SSE rejects malformed versions, claim identities and revisions before invalidating", () => {
  const id = "11111111-1111-4111-8111-111111111111";
  const event = { type: "ClaimChanged", event_contract_version: 1, claim_id: id, sequence: 7, claim_revision: 3, form_revision: 4, schema_version: 1 };
  assert.equal(claimEventSequence(event, id), 7);
  for (const change of [{ sequence: 1.2 }, { sequence: 0 }, { claim_revision: -1 }, { claim_id: "other" }, { event_contract_version: 2 }, { type: "ClaimFieldUpdated" }]) assert.equal(claimEventSequence({ ...event, ...change }, id), null);
  assert.equal(claimEventSequence(event, "22222222-2222-4222-8222-222222222222"), null);
});

test("ambiguous registration/call retries retain original input in component memory", () => {
  const storage = memoryOperationStorage();
  const original = resolvePendingOperation(storage, "create-call", JSON.stringify({ expected_claim_revision: 3, retry_enabled: false }));
  assert.deepEqual(resolvePendingOperation(storage, "create-call", JSON.stringify({ expected_claim_revision: 9 })), original);
  assert.equal(memoryOperationStorage().getItem("create-call"), null);
});

test("downloads attach the link and release resources only after handoff or cleanup", () => {
  const originals = { document: globalThis.document, create: URL.createObjectURL, revoke: URL.revokeObjectURL, setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout };
  let attached = false, clicked = false, removed = false, revoked = 0, releaseTimer;
  const link = { style: {}, click() { assert.equal(attached, true); clicked = true; }, remove() { removed = true; } };
  globalThis.document = { createElement: () => link, body: { append() { attached = true; } } };
  URL.createObjectURL = () => "blob:synthetic-pdf";
  URL.revokeObjectURL = () => { revoked++; };
  globalThis.setTimeout = (callback) => { releaseTimer = callback; return 1; };
  globalThis.clearTimeout = () => {};
  try {
    const cleanup = downloadClaimBlob(new Blob(["%PDF-1.4"]), "summary.pdf");
    assert.equal(link.download, "summary.pdf"); assert.equal(clicked, true); assert.equal(removed, true); assert.equal(revoked, 0);
    releaseTimer(); cleanup(); assert.equal(revoked, 1);
  } finally { globalThis.document = originals.document; URL.createObjectURL = originals.create; URL.revokeObjectURL = originals.revoke; globalThis.setTimeout = originals.setTimeout; globalThis.clearTimeout = originals.clearTimeout; }
});

test("new published-agent draft preserves require_knowledge together with policy and tool configuration", () => {
  const published = { require_knowledge: true, llm: { provider_key: "groq", model: "openai/gpt-oss-20b", params: { temperature: 0.2 } }, tools: [{ tool_name: "calculator", enabled: true }], intelligence: { models: { primary: { provider_key: "groq", model: "openai/gpt-oss-20b", params: { max_tokens: 300 } } } } };
  const payload = claimsAgentBindings(published, "groq", "openai/gpt-oss-20b", true);
  assert.equal(payload.require_knowledge, true);
  assert.equal(claimsAgentBindings({ ...published, require_knowledge: false }, "groq", "openai/gpt-oss-20b", true).require_knowledge, false);
  assert.deepEqual(payload.llm.params, published.llm.params);
  assert.deepEqual(payload.intelligence, published.intelligence);
  assert.deepEqual(payload.tools[0], published.tools[0]);
});

test("record Review links select review and normal/invalid views select form without changing claim identity", () => {
  for (const status of ["completed", "cancelled"]) {
    const url = new URL(claimRecordHref("synthetic-claim", status), "http://test.invalid");
    assert.equal(url.pathname, "/claim-management/synthetic-claim");
    assert.equal(claimSection(url.searchParams.get("view")), "review");
  }
  assert.equal(claimRecordHref("synthetic-claim", "in_progress"), "/claim-management/synthetic-claim");
  for (const view of [null, undefined, "unknown", ["review", "form"]]) assert.equal(claimSection(view), "form");
  assert.equal(claimSection("requirements"), "requirements");
});

test("review and print data retain every confirmation status and distinguish missing/redacted values", () => {
  for (const status of ["pending", "awaiting_confirmation", "confirmed", "needs_correction", "not_applicable"]) {
    const display = reviewFieldDisplay({ value: "Customer correction", status, managed_by_operator: false });
    assert.equal(display.status, statusLabel(status)); assert.equal(display.value, "Customer correction");
  }
  assert.equal(reviewFieldDisplay({ value: null, status: "pending", managed_by_operator: false }).value, "Not provided");
  assert.equal(reviewFieldDisplay({ value: "private", status: "confirmed", managed_by_operator: true }).value, "Managed by your operator");
  const liveClaim = { revision: 8 }, liveForm = { form_revision: 12 };
  assert.equal(reviewMatchesCurrentSnapshot({ claim_revision: 8, form_revision: 12 }, liveClaim, liveForm), true);
  assert.equal(reviewMatchesCurrentSnapshot({ claim_revision: 7, form_revision: 12 }, liveClaim, liveForm), false);
  assert.equal(reviewMatchesCurrentSnapshot({ claim_revision: 8, form_revision: 11 }, liveClaim, liveForm), false);
});

test("expiration labels never imply revocation or availability after the backend deadline", () => {
  const now = Date.parse("2030-01-01T00:00:00Z");
  const grant = { revoked: false, exchanged: false, expires_at: "2030-01-01T00:00:00Z" };
  assert.equal(grantAvailability(grant, now - 1), "Available");
  assert.equal(grantAvailability(grant, now), "Expired");
  assert.equal(grantAvailability({ ...grant, exchanged: true }, now), "Expired");
  assert.equal(grantAvailability({ ...grant, exchanged: true }, now - 1), "Exchanged");
  assert.equal(grantAvailability({ ...grant, revoked: true }, now), "Revoked");
  assert.equal(grantAvailability({ ...grant, expires_at: "unknown" }, now), "Expiration unavailable");
  assert.equal(grant.revoked, false);
});

test("business completion requires the separate ready_for_review lifecycle stage", () => {
  for (const status of ["in_progress", "awaiting_customer_confirmation", "awaiting_documents"]) assert.equal(nextBusinessTransition(status), "ready_for_review");
  assert.equal(nextBusinessTransition("ready_for_review"), "completed");
  for (const status of ["registered", "scheduled", "completed", "cancelled", "customer_confirmed"]) assert.equal(nextBusinessTransition(status), null);
});

test("conditional fields wait for a valid saved controller and distinguish false from unknown", () => {
  const condition = { field_id: "otherParty", equals: true };
  assert.equal(claimConditionValue(null, {}), true);
  assert.equal(claimConditionValue(condition, {}), null);
  for (const status of ["pending", "needs_correction", "not_applicable"]) {
    assert.equal(claimConditionValue(condition, { otherParty: { value: true, status, revision: 2 } }), null);
  }
  assert.equal(claimConditionValue(condition, { otherParty: { value: null, status: "awaiting_confirmation", revision: 2 } }), null);
  assert.equal(claimConditionValue(condition, { otherParty: { value: true, status: "awaiting_confirmation", revision: 2 } }), true);
  assert.equal(claimConditionValue(condition, { otherParty: { value: false, status: "confirmed", revision: 2 } }), false);
  assert.equal(claimConditionValue(condition, { otherParty: { value: 1, status: "confirmed", revision: 2 } }), false);
});

test("conditional evidence waits for saved applicable information, matching the backend condition", () => {
  const form = { definition: { requirements: [{ id: "photos", document_id: "damagePhotos", applicable_when: null }, { id: "police_report", document_id: "policeReport", applicable_when: { field_id: "incidentType", equals: "Vehicle theft" } }] }, fields: { incidentType: { value: null, status: "pending", revision: 1 } } };
  assert.equal(documentRequirementApplies(form, "photos"), true);
  assert.equal(documentRequirementApplies(form, "police_report"), null);
  assert.equal(documentRequirementApplies(form, "unknown"), null);
  for (const status of ["pending", "needs_correction", "not_applicable"]) {
    form.fields.incidentType = { value: "Vehicle theft", status, revision: 2 };
    assert.equal(documentRequirementApplies(form, "police_report"), null);
  }
  form.fields.incidentType = { value: "Vehicle theft", status: "awaiting_confirmation", revision: 3 };
  assert.equal(documentRequirementApplies(form, "police_report"), true);
  form.fields.incidentType.value = "Vehicle collision";
  assert.equal(documentRequirementApplies(form, "police_report"), false);
  assert.equal(documentRequirementApplies({ ...form, definition: {} }, "photos"), null);
});
