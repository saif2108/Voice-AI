import assert from "node:assert/strict";
import test from "node:test";
import { newDraft, reconcileDraft, eventDecision, restoreDraft } from "./claims-state.ts";

const field = { value: "Original", revision: 3, status: "awaiting_confirmation" };

test("initializes authoritative revisions and preserves typed values", () => {
  for (const value of [null, false, true, 42, "125.50"]) {
    const state = newDraft({ ...field, value }, 8);
    assert.equal(state.draftValue, value);
    assert.equal(state.editBaseFieldRevision, 3);
    assert.equal(state.editBaseFormRevision, 8);
  }
});
test("dirty edits retain both base revisions after a server update", () => {
  const draft = { ...newDraft(field, 8), dirty: true, draftValue: "My draft" };
  const next = reconcileDraft(draft, { ...field, value: "Agent proposal", revision: 4 }, 9);
  assert.equal(next.draftValue, "My draft");
  assert.equal(next.editBaseFieldRevision, 3);
  assert.equal(next.editBaseFormRevision, 8);
  assert.equal(next.latestServerFieldRevision, 4);
  assert.equal(next.latestServerFormRevision, 9);
  assert.equal(next.conflict, true);
});
test("old idempotent results cannot overwrite newer observed state", () => {
  const draft = newDraft({ ...field, revision: 5, value: "New" }, 10);
  assert.equal(reconcileDraft(draft, field, 8), draft);
});
test("clean fields reconcile and dirty fields notice unrelated form changes", () => {
  assert.equal(reconcileDraft(newDraft(field, 8), { ...field, value: "New", revision: 4 }, 9).draftValue, "New");
  const draft = { ...newDraft(field, 8), dirty: true };
  assert.equal(reconcileDraft(draft, field, 9).conflict, true);
});
test("transport duplicates, old events and gaps remain separate from domain revisions", () => {
  assert.equal(eventDecision(20, 20), "ignore");
  assert.equal(eventDecision(20, 19), "ignore");
  assert.equal(eventDecision(20, 21), "reload");
  assert.equal(eventDecision(20, 23), "gap");
  assert.equal(eventDecision(20, NaN), "ignore");
});

test("restored dirty drafts preserve their original revision and flag concurrent changes", () => {
  const draft = { ...newDraft(field, 8), dirty: true, draftValue: "Unsaved correction" };
  const restored = restoreDraft(JSON.parse(JSON.stringify(draft)), { ...field, revision: 4 }, 9);
  assert.equal(restored.draftValue, "Unsaved correction");
  assert.equal(restored.editBaseFormRevision, 8);
  assert.equal(restored.requestKey, draft.requestKey);
  assert.equal(restored.conflict, true);
  assert.equal(restoreDraft({ dirty: true, draftValue: {} }, field, 8).dirty, false);
});
