import assert from "node:assert/strict";
import test from "node:test";
import {
  applyNextDemoAgentUpdate,
  applyClaimFieldUpdate,
  demoAgentUpdateCount,
  deriveClaimReviewReadiness,
  deriveRequirementStatus,
  editClaimField,
  initialClaimFields,
  parseClaimFieldUpdate,
  resolveClaimSuggestion,
} from "./claim-state.ts";
import { generateClaimFormPdf, prepareClaimPdfData } from "./claim-pdf.ts";

const sessionId = "11111111-1111-4111-8111-111111111111";
const turnId = "22222222-2222-4222-8222-222222222222";
const claimId = "claim-123";
const base = {
  type: "ClaimFieldUpdated",
  claim_schema_version: 1,
  session_id: sessionId,
  claim_id: claimId,
  turn_id: turnId,
  sequence: 5,
  field_id: "incidentLocation",
  value: "Oak Street",
  status: "awaiting_confirmation",
  action: "proposed",
  field_revision: 1,
};

function update(overrides = {}) {
  const parsed = parseClaimFieldUpdate({ ...base, ...overrides });
  assert.ok(parsed);
  return parsed;
}

const initial = () => initialClaimFields([{ id: "incidentLocation", value: "Main Street", status: "confirmed" }]);

test("accepts typed proposals and rejects malformed identities, fields, values, and revisions", () => {
  assert.deepEqual(update(), base);
  for (const invalid of [
    { claim_schema_version: 2 }, { session_id: "" }, { claim_id: "" }, { turn_id: null },
    { field_id: "unknown" }, { status: "approved" }, { action: "deleted" },
    { field_revision: 0 }, { field_revision: 1.5 }, { sequence: -1 },
    { value: { arbitrary: true } }, { value: "  " },
    { action: "confirmed", status: "awaiting_confirmation" },
    { field_id: "incidentDate", value: "2026-02-30" },
    { field_id: "estimatedDamageAmount", value: "12.999" },
  ]) {
    assert.equal(parseClaimFieldUpdate({ ...base, ...invalid }), null, JSON.stringify(invalid));
  }
  assert.ok(parseClaimFieldUpdate({ ...base, action: "marked_not_applicable", status: "not_applicable", value: null }));
});

test("ignores duplicate and stale revisions and updates only the matching claim session", () => {
  const first = applyClaimFieldUpdate(initial(), update({ field_revision: 2 }), sessionId, claimId);
  assert.equal(first[0].value, "Oak Street");
  assert.equal(first[0].revision, 2);
  assert.equal(applyClaimFieldUpdate(first, update({ field_revision: 2, value: "Duplicate" }), sessionId, claimId), first);
  assert.equal(applyClaimFieldUpdate(first, update({ field_revision: 1, value: "Stale" }), sessionId, claimId), first);
  assert.equal(applyClaimFieldUpdate(first, update({ field_revision: 3 }), sessionId, "other-claim"), first);
  assert.equal(applyClaimFieldUpdate(first, update({ field_revision: 3 }), "other-session", claimId), first);
});

test("retains a dirty local edit and exposes the newest agent suggestion", () => {
  const edited = editClaimField(initial(), "incidentLocation", "My correction");
  const conflicted = applyClaimFieldUpdate(edited, update(), sessionId, claimId);
  assert.equal(conflicted[0].value, "My correction");
  assert.equal(conflicted[0].dirty, true);
  assert.equal(conflicted[0].suggestion?.value, "Oak Street");
  const newer = applyClaimFieldUpdate(conflicted, update({ field_revision: 2, value: "Pine Street" }), sessionId, claimId);
  assert.equal(newer[0].suggestion?.value, "Pine Street");
  const kept = resolveClaimSuggestion(newer, "incidentLocation", false);
  assert.equal(kept[0].value, "My correction");
  assert.equal(kept[0].revision, 2);
  assert.equal(kept[0].suggestion, null);
  const accepted = resolveClaimSuggestion(newer, "incidentLocation", true);
  assert.equal(accepted[0].value, "Pine Street");
  assert.equal(accepted[0].dirty, false);
});

test("applies a confirmed update with its value and status", () => {
  const proposed = applyClaimFieldUpdate(initial(), update(), sessionId, claimId);
  const confirmed = applyClaimFieldUpdate(proposed, update({ field_revision: 2, sequence: 6, action: "confirmed", status: "confirmed" }), sessionId, claimId);
  assert.equal(confirmed[0].status, "confirmed");
  assert.equal(confirmed[0].value, "Oak Street");
  assert.equal(confirmed[0].revision, 2);
});

test("demo agent fixtures apply in order, one field per step, then complete", () => {
  const claimId = "demo-claim-1042";
  let fields = initialClaimFields([
    { id: "contactNumber", value: "", status: "pending" },
    { id: "incidentDate", value: "", status: "pending" },
    { id: "incidentLocation", value: "", status: "pending" },
  ]);

  assert.equal(demoAgentUpdateCount, 3);
  const expected = [
    ["contactNumber", "+1 202-555-0147"],
    ["incidentDate", "2026-10-14"],
    ["incidentLocation", "Fictional Oak Street & 2nd Avenue"],
  ];
  expected.forEach(([fieldId, value], step) => {
    const result = applyNextDemoAgentUpdate(fields, step, claimId);
    assert.equal(result.handled, true);
    assert.equal(result.update.field_id, fieldId);
    assert.equal(result.update.status, "awaiting_confirmation");
    assert.equal(result.update.action, "proposed");
    fields = result.fields;
    assert.equal(fields.find((field) => field.id === fieldId)?.value, value);
    assert.equal(fields.find((field) => field.id === fieldId)?.status, "awaiting_confirmation");
    assert.equal(fields.filter((field) => field.revision > 0).length, step + 1);
  });

  const complete = applyNextDemoAgentUpdate(fields, expected.length, claimId);
  assert.equal(complete.handled, false);
  assert.equal(complete.update, null);
  assert.equal(complete.fields, fields);
});

test("demo agent update preserves a dirty customer value and offers a suggestion", () => {
  const fields = editClaimField(initialClaimFields([
    { id: "contactNumber", value: "My private correction", status: "confirmed" },
  ]), "contactNumber", "My private correction");
  const result = applyNextDemoAgentUpdate(fields, 0, "demo-claim-1042");

  assert.equal(result.handled, true);
  assert.equal(result.fields[0].value, "My private correction");
  assert.equal(result.fields[0].suggestion?.value, "+1 202-555-0147");
  assert.equal(result.fields[0].revision, 1);
});

test("derives field and document requirement progress from current state", () => {
  const fields = initialClaimFields([
    { id: "incidentLocation", value: "Main Street", status: "confirmed" },
    { id: "contactNumber", value: "555-0100", status: "awaiting_confirmation" },
  ]);
  const docs = [{ id: "policeReport", status: "pending" }];
  const fieldRequirement = { id: "contact", fields: ["contactNumber"] };
  assert.equal(deriveRequirementStatus(fieldRequirement, fields, docs), "awaiting_confirmation");
  assert.equal(deriveRequirementStatus({ id: "incident", fields: ["incidentLocation"] }, fields, docs), "completed");
  assert.equal(deriveRequirementStatus({ id: "report", documentId: "policeReport" }, fields, docs), "pending");
  const corrected = fields.map((field) => field.id === "contactNumber" ? { ...field, status: "needs_correction" } : field);
  assert.equal(deriveRequirementStatus(fieldRequirement, corrected, docs), "pending");
  const confirmed = fields.map((field) => field.id === "contactNumber" ? { ...field, status: "confirmed" } : field);
  assert.equal(deriveRequirementStatus(fieldRequirement, confirmed, docs), "completed");
});

test("claim review is ready only when required fields and documents are complete", () => {
  const requirements = [
    { id: "contact", fields: ["contactNumber"] },
    { id: "incident", fields: ["incidentLocation"] },
    { id: "photos", documentId: "damagePhotos" },
  ];
  const docs = [{ id: "damagePhotos", status: "confirmed" }];
  const fields = initialClaimFields([
    { id: "contactNumber", value: "555-0100", status: "awaiting_confirmation" },
    { id: "incidentLocation", value: "", status: "confirmed" },
  ]);

  const incomplete = deriveClaimReviewReadiness(requirements, fields, docs);
  assert.equal(incomplete.ready, false);
  assert.deepEqual(incomplete.incomplete, [
    { id: "contact", status: "awaiting_confirmation" },
    { id: "incident", status: "pending" },
  ]);

  const ready = deriveClaimReviewReadiness(requirements, [
    { ...fields[0], status: "confirmed" },
    { ...fields[1], value: "Oak Avenue", status: "confirmed" },
  ], docs);
  assert.equal(ready.ready, true);
  assert.deepEqual(ready.incomplete, []);
});

test("prepares a draft PDF with current corrections, missing fields, statuses, and suggestions", () => {
  const fields = initialClaimFields([
    { id: "contactNumber", value: "+1 202-555-0100", status: "confirmed" },
    { id: "incidentLocation", value: "", status: "awaiting_confirmation" },
  ]).map((field) => field.id === "contactNumber"
    ? editClaimField([field], "contactNumber", "+1 202-555-0199")[0]
    : { ...field, suggestion: update({ field_id: "incidentLocation", value: "Fictional Pine Avenue" }) });
  const data = prepareClaimPdfData({
    reference: "DEMO-1042",
    category: "Vehicle collision",
    fields: fields.map((field) => ({ ...field, label: field.id === "contactNumber" ? "Contact number" : "Incident location" })),
    requiredFieldIds: ["contactNumber", "incidentLocation"],
    requirements: [{ title: "Contact details", status: "completed" }, { title: "Incident information", status: "awaiting_confirmation" }],
    reviewReady: false,
    demoFinalized: false,
  });

  assert.equal(data.documentLabel, "DRAFT - INCOMPLETE SAMPLE");
  assert.deepEqual(data.fields, [
    { label: "Contact number", value: "+1 202-555-0199", status: "Awaiting confirmation", suggestion: null },
    { label: "Incident location", value: "Not provided", status: "Missing required - Awaiting confirmation", suggestion: "Fictional Pine Avenue" },
  ]);
  assert.equal(data.requirements[1].status, "awaiting_confirmation");
});

test("generates a multi-page downloadable PDF with a valid PDF envelope and sample notice", () => {
  const data = prepareClaimPdfData({
    reference: "DEMO-1042",
    category: "Vehicle collision",
    fields: [{ ...initialClaimFields([{ id: "incidentDescription", value: "x".repeat(4000), status: "confirmed" }])[0], label: "Incident description" }],
    requiredFieldIds: ["incidentDescription"],
    requirements: [{ title: "Incident information", status: "completed" }],
    reviewReady: true,
    demoFinalized: true,
  });
  const pdf = new TextDecoder().decode(generateClaimFormPdf(data));

  assert.ok(pdf.startsWith("%PDF-1.4"));
  assert.match(pdf, /\/Type \/Page\b/);
  assert.match(pdf, /\/Count 2\b/);
  assert.match(pdf, /DEMO REVIEWED - NOT SUBMITTED/);
  assert.match(pdf, /not an official insurer form or submission receipt/);
  assert.match(pdf, /startxref\n\d+\n%%EOF$/);
});
