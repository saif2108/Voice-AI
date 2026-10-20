import test from "node:test";
import assert from "node:assert/strict";
import { formatDuration, recordingPlayable, mediaActionReason, mediaOperationStorageKey } from "./call-history.ts";

test("missing duration is unavailable, never zero", () => {
  assert.match(formatDuration(null), /Unavailable/);
  assert.equal(formatDuration(0), "0.0 seconds");
});
test("playback requires available artifact, consent and unexpired retention", () => {
  const media = { recording_state: "available", consent: "granted", expires_at: "2099-01-01T00:00:00Z" };
  assert.equal(recordingPlayable(media), true);
  for (const state of ["queued", "recording", "processing", "failed", "deleted", "expired", "unavailable"]) assert.equal(recordingPlayable({ ...media, recording_state: state }), false);
  assert.equal(recordingPlayable({ ...media, consent: "withdrawn" }), false);
  assert.equal(recordingPlayable({ ...media, expires_at: "2020-01-01T00:00:00Z" }), false);
});
test("operator actions use bounded audit reasons without sensitive notes", () => {
  assert.equal(mediaActionReason("granted"), "recording_notice_v1");
  assert.equal(mediaActionReason("dismiss"), "false_positive");
  assert.equal(mediaActionReason("delete"), "customer_request");
});
test("an ambiguous grant cannot replay when the user withdraws consent", () => {
  assert.notEqual(mediaOperationStorageKey("attempt", "granted"), mediaOperationStorageKey("attempt", "withdrawn"));
  assert.notEqual(mediaOperationStorageKey("attempt", "acknowledge", "analysis1"), mediaOperationStorageKey("attempt", "acknowledge", "analysis2"));
  assert.equal(mediaOperationStorageKey("attempt", "withdrawn"), mediaOperationStorageKey("attempt", "withdrawn"));
});
