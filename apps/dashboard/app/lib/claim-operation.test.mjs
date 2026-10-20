import assert from "node:assert/strict";
import test from "node:test";
import { clearPendingOperation, resolvePendingOperation } from "./claim-operation.ts";

function storage() {
  const values = new Map();
  return {
    values,
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
    removeItem: (key) => values.delete(key),
  };
}

test("ambiguous retry preserves exact body and key after claim revision changes", () => {
  const state = storage();
  const first = resolvePendingOperation(state, "pending", JSON.stringify({ expected_claim_revision: 4 }));
  const retry = resolvePendingOperation(state, "pending", JSON.stringify({ expected_claim_revision: 5 }));
  assert.deepEqual(retry, first);
});

test("successful resolution clears receipt so an explicit new action gets a new key", () => {
  const state = storage();
  const first = resolvePendingOperation(state, "pending", "{\"action\":1}");
  clearPendingOperation(state, "pending");
  const second = resolvePendingOperation(state, "pending", "{\"action\":1}");
  assert.notEqual(second.key, first.key);
});

test("malformed receipt is discarded without retaining a credential", () => {
  const state = storage();
  state.setItem("pending", "not-json");
  const next = resolvePendingOperation(state, "pending", "{\"safe\":true}");
  assert.equal(next.body, "{\"safe\":true}");
  assert.notEqual(next.key, undefined);
});
