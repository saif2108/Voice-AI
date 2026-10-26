import assert from "node:assert/strict";
import test from "node:test";
import { ConversationError, conversationError, conversationIsActive, createClaimConversation, parseConversationEvent } from "./claim-conversation.ts";

const claim = "11111111-1111-4111-8111-111111111111";
const session = "22222222-2222-4222-8222-222222222222";
const ready = { sessionId: session, connectionId: "connection-1", transportReady: true, workerReady: true, microphoneActive: true };
const deferred = () => { let resolve, reject; const promise = new Promise((a, b) => { resolve = a; reject = b; }); return { promise, resolve, reject }; };
function fixture(t, overrides = {}) {
  const calls = { open: 0, quiet: 0, playback: 0, interrupt: 0, pause: 0, resume: 0, end: 0, close: 0 };
  let emit;
  let sequence = 0;
  const connection = {
    ready: { ...ready },
    stopLocalMedia() { calls.quiet++; }, stopPlayback() { calls.playback++; }, close() { calls.close++; },
    async interrupt() { calls.interrupt++; return { cancelled: true, playbackStopped: true }; },
    async pause() { calls.pause++; return { processingPaused: true, microphoneStopped: true, playbackStopped: true }; },
    async resume() { calls.resume++; return { ...ready, connectionId: "connection-2" }; },
    async end() { calls.end++; return { ended: true }; }, ...overrides,
  };
  const adapter = { async open(id, _signal, listener) { calls.open++; assert.equal(id, claim); emit = listener; return connection; } };
  const controller = createClaimConversation(claim, adapter);
  t.after(() => controller.dispose());
  return { controller, calls, connection, adapter,
    event(body, scope = {}) { emit({ sessionId: session, connectionId: controller.getSnapshot().connectionId, sequence: ++sequence, ...body, ...scope }); },
  };
}

test("without a customer adapter Start Claim never acquires media or dispatches a request", async () => {
  const controller = createClaimConversation(claim);
  await controller.start(); await controller.pause(); await controller.resume(); await controller.interrupt(); await controller.end();
  assert.equal(controller.getSnapshot().phase, "ready");
  assert.equal(controller.getSnapshot().microphoneActive, false);
  controller.dispose();
});
test("repeated Start clicks open exactly one claim-bound connection and wait for readiness", async (t) => {
  const wait = deferred(); const f = fixture(t);
  f.adapter.open = async (id, signal, emit) => { f.calls.open++; assert.equal(id, claim); assert.equal(signal.aborted, false); f.listener = emit; return wait.promise; };
  const start = f.controller.start(); await f.controller.start();
  assert.equal(f.calls.open, 1); assert.equal(f.controller.getSnapshot().phase, "connecting");
  assert.equal(f.controller.getSnapshot().microphoneActive, false);
  wait.resolve(f.connection); await start;
  assert.equal(f.controller.getSnapshot().phase, "listening");
  assert.equal(f.controller.getSnapshot().microphoneActive, true);
});
test("transport connection alone never means worker readiness", async (t) => {
  const f = fixture(t, { ready: { ...ready, workerReady: false } });
  await f.controller.start();
  assert.equal(f.controller.getSnapshot().phase, "error");
  assert.equal(f.controller.getSnapshot().microphoneActive, false);
  assert.equal(f.controller.getSnapshot().sessionId, session);
  await f.controller.start(); assert.equal(f.calls.open, 1);
});
test("voice activity is published synchronously before a review action can observe stale readiness", async (t) => {
  const wait = deferred(); const f = fixture(t); f.adapter.open = async () => wait.promise;
  let active = false;
  f.controller.subscribe(() => { active = conversationIsActive(f.controller.getSnapshot()); });
  const starting = f.controller.start(); assert.equal(active, true);
  wait.resolve(f.connection); await starting;
  await f.controller.pause(); assert.equal(active, false);
});
test("the initial greeting is buffered until the authorized session is ready", async (t) => {
  const f = fixture(t);
  f.adapter.open = async (_id, _signal, emit) => {
    emit({ sessionId: session, connectionId: ready.connectionId, sequence: 1, kind: "transcript", responseId: "greeting", line: { id: "greeting", revision: 1, speaker: "assistant", text: "Synthetic greeting", final: true } });
    return f.connection;
  };
  await f.controller.start();
  assert.equal(f.controller.getSnapshot().transcript[0].text, "Synthetic greeting");
});
test("microphone denial can retry only when the adapter establishes no server operation occurred", async () => {
  let opens = 0;
  const controller = createClaimConversation(claim, { async open() { opens++; throw new ConversationError("permission_denied", true); } });
  await controller.start(); assert.match(controller.getSnapshot().error, /Microphone access was denied/);
  assert.equal(conversationIsActive(controller.getSnapshot()), false);
  await controller.start(); assert.equal(opens, 2); controller.dispose();
});
test("authorization, expired access and ambiguous start failures never silently create another session", async () => {
  for (const code of ["authorization", "expired", "owned_elsewhere", "network", "unavailable"]) {
    let opens = 0;
    const controller = createClaimConversation(claim, { async open() { opens++; throw new ConversationError(code); } });
    await controller.start(); await controller.start();
    assert.equal(opens, 1); assert.equal(controller.getSnapshot().microphoneActive, false);
    assert.equal(controller.getSnapshot().phase, "error"); controller.dispose();
  }
});
test("microphone and playback errors produce useful messages without leaking raw provider text", () => {
  for (const code of ["no_microphone", "unsupported", "device_removed", "playback", "timeout", "worker_unavailable"]) assert.ok(conversationError(new ConversationError(code)).length > 30);
  assert.doesNotMatch(conversationError(new Error("private provider response")), /private provider response/);
});
test("only actual playback events show speaking; generation and transcript are not playback proof", async (t) => {
  const f = fixture(t); await f.controller.start();
  f.event({ kind: "thinking", responseId: "response-1" });
  assert.equal(f.controller.getSnapshot().phase, "thinking");
  f.event({ kind: "transcript", responseId: "response-1", line: { id: "line-1", revision: 1, speaker: "assistant", text: "Hello", final: true } });
  assert.equal(f.controller.getSnapshot().playbackActive, false);
  f.event({ kind: "playback", responseId: "response-1", active: true });
  assert.equal(f.controller.getSnapshot().phase, "speaking");
  f.event({ kind: "playback", responseId: "response-1", active: false });
  assert.equal(f.controller.getSnapshot().phase, "listening");
});
test("late playback completion cannot clear a newer response's thinking or speaking state", async (t) => {
  const f = fixture(t); await f.controller.start();
  f.event({ kind: "playback", responseId: "response-1", active: true });
  f.event({ kind: "thinking", responseId: "response-2" });
  f.event({ kind: "playback", responseId: "response-1", active: false });
  assert.equal(f.controller.getSnapshot().phase, "thinking");
  assert.equal(f.controller.getSnapshot().responseId, "response-2");
  f.event({ kind: "playback", responseId: "response-2", active: true });
  f.event({ kind: "playback", responseId: "response-1", active: false });
  assert.equal(f.controller.getSnapshot().phase, "speaking");
  assert.equal(f.controller.getSnapshot().playbackActive, true);
  f.event({ kind: "playback", responseId: "response-2", active: false });
  assert.equal(f.controller.getSnapshot().phase, "listening");
});
test("streaming transcript replaces one segment and ignores older revisions, duplicates and malformed events", async (t) => {
  const f = fixture(t); await f.controller.start();
  const line = { id: "utterance-1", revision: 1, speaker: "customer", text: "I was", final: false };
  f.event({ kind: "transcript", line });
  line.text = "mutated";
  assert.equal(f.controller.getSnapshot().transcript[0].text, "I was");
  f.event({ kind: "transcript", line: { ...line, revision: 2, text: "I was driving", final: true } });
  f.event({ kind: "transcript", line: { ...line, text: "stale" } });
  f.event({ kind: "transcript", line: { ...line, revision: 3, text: "not final again" } });
  f.event({ kind: "transcript", line: { ...line, speaker: "intruder" } });
  assert.equal(f.controller.getSnapshot().transcript.length, 1);
  assert.equal(f.controller.getSnapshot().transcript[0].text, "I was driving");
});
test("events require valid identity, ordering, status data and scoped response identity", () => {
  const event = { sessionId: session, connectionId: "one", sequence: 1, kind: "playback", active: true, responseId: "response-1" };
  assert.ok(parseConversationEvent(event));
  for (const bad of [null, [], { ...event, sessionId: "other" }, { ...event, sequence: -1 }, { ...event, active: "yes" }, { ...event, responseId: "" }, { ...event, kind: "TTSChunk" }]) assert.equal(parseConversationEvent(bad), null);
});
test("interrupt immediately silences playback but preserves microphone and waits for cancellation acknowledgement", async (t) => {
  const wait = deferred(); const f = fixture(t, { async interrupt() { f.calls.interrupt++; return wait.promise; } });
  await f.controller.start(); f.event({ kind: "playback", responseId: "response-1", active: true });
  const interrupted = f.controller.interrupt(); await f.controller.interrupt();
  assert.equal(f.calls.interrupt, 1); assert.equal(f.calls.playback, 1);
  assert.equal(f.controller.getSnapshot().phase, "interrupting"); assert.equal(f.controller.getSnapshot().microphoneActive, true);
  f.event({ kind: "transcript", line: { id: "new-user", revision: 1, speaker: "customer", text: "Wait", final: true } });
  wait.resolve({ cancelled: true, playbackStopped: true }); await interrupted;
  f.event({ kind: "playback", responseId: "response-1", active: true });
  assert.equal(f.controller.getSnapshot().phase, "listening");
  assert.equal(f.controller.getSnapshot().transcript[0].text, "Wait");
  f.event({ kind: "playback", responseId: "response-2", active: true });
  assert.equal(f.controller.getSnapshot().phase, "speaking");
});
test("pause during speech immediately gates local media and becomes paused only after server acknowledgement", async (t) => {
  const wait = deferred(); const f = fixture(t, { async pause() { return wait.promise; } });
  await f.controller.start(); f.event({ kind: "playback", responseId: "response-1", active: true });
  const paused = f.controller.pause();
  assert.equal(f.calls.quiet, 1); assert.equal(f.controller.getSnapshot().microphoneActive, false);
  assert.equal(f.controller.getSnapshot().phase, "pausing");
  f.event({ kind: "playback", responseId: "response-1", active: true });
  wait.resolve({ processingPaused: true, microphoneStopped: true, playbackStopped: true }); await paused;
  assert.equal(f.controller.getSnapshot().phase, "paused");
  assert.equal(conversationIsActive(f.controller.getSnapshot()), false);
  f.event({ kind: "microphone", active: true }); assert.equal(f.controller.getSnapshot().microphoneActive, false);
});
test("failed pause/interrupt never falsely report success or leave local microphone active", async (t) => {
  const f = fixture(t, { async pause() { return { processingPaused: false, microphoneStopped: true, playbackStopped: true }; } });
  await f.controller.start(); await f.controller.pause();
  assert.equal(f.controller.getSnapshot().phase, "error");
  assert.equal(f.controller.getSnapshot().microphoneActive, false);
  assert.equal(conversationIsActive(f.controller.getSnapshot()), true);
  const g = fixture(t, { async interrupt() { throw new Error("unacknowledged"); } });
  await g.controller.start(); g.event({ kind: "thinking", responseId: "response-1" }); await g.controller.interrupt();
  assert.equal(g.controller.getSnapshot().phase, "error"); assert.equal(g.controller.getSnapshot().microphoneActive, false);
});
test("resume reuses the same session, waits for readiness and rejects events from the old connection", async (t) => {
  const wait = deferred(); const f = fixture(t, { async resume() { f.calls.resume++; return wait.promise; } });
  await f.controller.start(); await f.controller.pause();
  const resuming = f.controller.resume(); await f.controller.resume();
  assert.equal(f.calls.resume, 1); assert.equal(f.controller.getSnapshot().phase, "reconnecting");
  assert.equal(f.controller.getSnapshot().microphoneActive, false);
  wait.resolve({ ...ready, connectionId: "connection-2" }); await resuming;
  f.event({ kind: "playback", responseId: "old", active: true }, { connectionId: "connection-1" });
  f.event({ kind: "playback", responseId: "other-claim", active: true }, { sessionId: claim });
  assert.equal(f.controller.getSnapshot().phase, "listening"); assert.equal(f.calls.open, 1);
});
test("resume cannot replace the existing voice session with a new one", async (t) => {
  const f = fixture(t, { async resume() { return { ...ready, sessionId: claim }; } });
  await f.controller.start(); await f.controller.pause(); await f.controller.resume();
  assert.equal(f.controller.getSnapshot().phase, "error");
  assert.equal(f.controller.getSnapshot().sessionId, session);
});
test("a delayed resume cannot reactivate capture after the session has ended", async (t) => {
  const wait = deferred(); const f = fixture(t, { async resume() { return wait.promise; } });
  await f.controller.start(); await f.controller.pause();
  const resuming = f.controller.resume(); await f.controller.end(); await resuming;
  const before = f.calls.quiet;
  wait.resolve({ ...ready, connectionId: "late-connection" }); await Promise.resolve(); await Promise.resolve();
  assert.equal(f.controller.getSnapshot().phase, "ended"); assert.equal(f.controller.getSnapshot().microphoneActive, false);
  assert.equal(f.calls.quiet, before + 1);
});
test("network loss stops capture and waits for explicit recovery with no automatic new session", async (t) => {
  const f = fixture(t); await f.controller.start();
  f.event({ kind: "disconnected" });
  assert.equal(f.controller.getSnapshot().phase, "error"); assert.equal(f.controller.getSnapshot().microphoneActive, false);
  assert.equal(f.calls.resume, 0); await f.controller.resume();
  assert.equal(f.controller.getSnapshot().phase, "listening"); assert.equal(f.calls.open, 1);
});
test("playback or microphone failure turns off capture and offers same-session recovery", async (t) => {
  for (const event of [{ kind: "error", code: "playback" }, { kind: "microphone", active: false }]) {
    const f = fixture(t); await f.controller.start(); f.event(event);
    assert.equal(f.controller.getSnapshot().phase, "error"); assert.equal(f.controller.getSnapshot().microphoneActive, false);
    assert.equal(f.controller.getSnapshot().playbackActive, false); assert.equal(f.controller.getSnapshot().sessionId, session);
  }
});
test("end supersedes pending generation/pause and never submits or clears the claim", async (t) => {
  const wait = deferred(); const f = fixture(t, { async pause() { return wait.promise; } });
  await f.controller.start(); f.event({ kind: "thinking", responseId: "response-1" });
  const paused = f.controller.pause(); await f.controller.end();
  wait.resolve({ processingPaused: true, microphoneStopped: true, playbackStopped: true }); await paused;
  assert.equal(f.controller.getSnapshot().phase, "ended");
  assert.equal(f.controller.getSnapshot().microphoneActive, false); assert.equal(f.calls.end, 1);
  f.event({ kind: "playback", responseId: "late", active: true }); assert.equal(f.controller.getSnapshot().phase, "ended");
});
test("an unacknowledged end remains an error, never an ended or submitted claim", async (t) => {
  const f = fixture(t, { async end() { return { ended: false }; } });
  await f.controller.start(); await f.controller.end();
  assert.equal(f.controller.getSnapshot().phase, "error"); assert.equal(f.controller.getSnapshot().microphoneActive, false);
});
test("truthy malformed control acknowledgements cannot claim a server pause, cancellation or end", async (t) => {
  const f = fixture(t, { async pause() { return { processingPaused: "true", microphoneStopped: true, playbackStopped: true }; } });
  await f.controller.start(); await f.controller.pause(); assert.equal(f.controller.getSnapshot().phase, "error");
  const g = fixture(t, { async interrupt() { return { cancelled: 1, playbackStopped: true }; } });
  await g.controller.start(); g.event({ kind: "thinking", responseId: "one" }); await g.controller.interrupt(); assert.equal(g.controller.getSnapshot().phase, "error");
  const h = fixture(t, { async end() { return { ended: "true" }; } });
  await h.controller.start(); await h.controller.end(); assert.equal(h.controller.getSnapshot().phase, "error");
});
test("start timeout is bounded and a late connection is stopped and released", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const wait = deferred(); const f = fixture(t);
  f.adapter.open = async () => wait.promise;
  const start = f.controller.start(); t.mock.timers.tick(20_001); await start;
  assert.equal(f.controller.getSnapshot().phase, "error");
  wait.resolve(f.connection); await Promise.resolve(); await Promise.resolve();
  assert.equal(f.calls.close, 1); assert.equal(f.calls.open, 0);
  assert.equal(f.controller.getSnapshot().phase, "error");
});
test("cancelling a pending start cannot let late media activate", async (t) => {
  const wait = deferred(); const f = fixture(t); f.adapter.open = async () => wait.promise;
  const start = f.controller.start(); await f.controller.end(); await start;
  wait.resolve(f.connection); await Promise.resolve(); await Promise.resolve();
  assert.equal(f.calls.close, 1); assert.equal(f.controller.getSnapshot().microphoneActive, false);
  assert.equal(f.controller.getSnapshot().phase, "error");
});
test("unmount disposes media, pending work, transcript and all old event callbacks", async (t) => {
  const f = fixture(t); await f.controller.start();
  f.event({ kind: "transcript", line: { id: "customer-1", revision: 1, speaker: "customer", text: "synthetic detail", final: true } });
  f.controller.dispose(); f.event({ kind: "playback", responseId: "old", active: true });
  assert.equal(f.calls.close, 1); assert.equal(f.controller.getSnapshot().transcript.length, 0);
  assert.equal(f.controller.getSnapshot().microphoneActive, false);
});
test("local capture-stop failure is not falsely presented as a safe pause", async (t) => {
  const f = fixture(t, { stopLocalMedia() { throw new Error("device failure"); } });
  await f.controller.start(); await f.controller.pause();
  assert.equal(f.controller.getSnapshot().phase, "error");
  assert.equal(f.controller.getSnapshot().microphoneActive, true);
  assert.match(f.controller.getSnapshot().error, /Close this page/);
});
