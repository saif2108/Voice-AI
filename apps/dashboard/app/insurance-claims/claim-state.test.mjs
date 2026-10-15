import assert from "node:assert/strict";
import test from "node:test";
import {
  applyClaimFieldUpdate,
  deriveRequirementStatus,
  editClaimField,
  initialClaimFields,
  parseClaimFieldUpdate,
  resolveClaimSuggestion,
} from "./claim-state.ts";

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
