import test from "node:test";
import assert from "node:assert/strict";
import { handoffStageLabel, handoffOperationKey } from "./handoff-state.ts";

test("human control requires both joined and yielded evidence", () => {
  for (const [joined, yielded] of [[null, null], ["now", null], [null, "now"]]) {
    assert.match(handoffStageLabel({ state: "active", human_joined_at: joined, ai_yielded_at: yielded }), /incomplete/);
  }
  assert.equal(handoffStageLabel({ state: "active", human_joined_at: "now", ai_yielded_at: "now" }), "Human control confirmed");
});
test("pending and accepted do not promise a connected human", () => {
  assert.match(handoffStageLabel({ state: "pending", human_joined_at: null, ai_yielded_at: null }), /Waiting/);
  assert.match(handoffStageLabel({ state: "accepted", human_joined_at: null, ai_yielded_at: null }), /has not started/);
});
test("release never implies automatic return to AI", () => {
  assert.match(handoffStageLabel({ state: "released", human_joined_at: "now", ai_yielded_at: "now" }), /AI remains stopped/);
});
test("receipt keys cannot replay another action, attempt or project", () => {
  const keys = [handoffOperationKey("p", "a", "start"), handoffOperationKey("p", "a", "release"), handoffOperationKey("p2", "a", "start"), handoffOperationKey("p", "b", "start")];
  assert.equal(new Set(keys).size, 4);
});
