import assert from "node:assert/strict";
import test from "node:test";
import { createClaimRequestGuard, currentClaimRequest } from "./claim-request-guard.ts";
import { callContentKey } from "./call-history.ts";

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

test("an obsolete snapshot failure cannot replace a newer successful refresh or clear its access", async () => {
  const guard = createClaimRequestGuard(), old = deferred(), next = deferred();
  const first = currentClaimRequest(old.promise, guard.start());
  const second = currentClaimRequest(next.promise, guard.start());
  const canonical = { watermark: 8, permissions: { can_edit: true } };
  next.resolve(canonical); assert.deepEqual(await second, canonical);
  old.reject(Object.assign(new Error("Old access expired"), { status: 401 }));
  assert.equal(await first, undefined);
});

test("current snapshot errors propagate, while cancelled or unmounted snapshot errors are discarded", async () => {
  const guard = createClaimRequestGuard();
  const current = new Error("Current access denied");
  await assert.rejects(currentClaimRequest(Promise.reject(current), guard.start()), (caught) => caught === current);
  for (const success of [true, false]) {
    const response = deferred();
    const task = currentClaimRequest(response.promise, guard.start());
    guard.invalidate();
    if (success) response.resolve("Old claim"); else response.reject(new Error("Old error"));
    assert.equal(await task, undefined);
  }
});

test("handoff A cannot replace selected B when context responses arrive out of order", async () => {
  const requests = createClaimRequestGuard();
  const a = deferred(), b = deferred();
  let context, error;
  async function load(response) {
    const isCurrent = requests.start();
    try { const data = await response; if (isCurrent()) context = data; }
    catch (caught) { if (isCurrent()) error = caught.message; }
  }
  const first = load(a.promise), second = load(b.promise);
  b.resolve({ claim: "B" }); await second;
  a.resolve({ claim: "A" }); await first;
  assert.deepEqual(context, { claim: "B" }); assert.equal(error, undefined);
  const stale = deferred(), latest = deferred();
  const third = load(stale.promise), fourth = load(latest.promise);
  latest.resolve({ claim: "C" }); await fourth;
  stale.reject(new Error("Old request failed")); await third;
  assert.deepEqual(context, { claim: "C" }); assert.equal(error, undefined);
});

test("selection reset or unmount invalidates pending context success and errors", async () => {
  for (const rejected of [false, true]) {
    const requests = createClaimRequestGuard(), reply = deferred();
    const isCurrent = requests.start(); let updates = 0;
    const task = reply.promise.then(() => { if (isCurrent()) updates++; }, () => { if (isCurrent()) updates++; });
    requests.invalidate();
    if (rejected) reply.reject(new Error("Obsolete")); else reply.resolve("Old context");
    await task; assert.equal(updates, 0);
  }
});

test("old transcript/analysis and detail responses cannot repopulate a newer media scope", async () => {
  const requests = createClaimRequestGuard(), details = createClaimRequestGuard();
  const oldTranscript = deferred(), oldAnalysis = deferred(), oldDetail = deferred(), newTranscript = deferred();
  let content, detail;
  const oldCurrent = requests.start(), oldDetailCurrent = details.start();
  const old = (async () => { const transcript = await oldTranscript.promise; if (!oldCurrent()) return; const analysis = await oldAnalysis.promise; if (oldCurrent()) content = { transcript, analysis }; })();
  const detailTask = oldDetail.promise.then((value) => { if (oldDetailCurrent()) detail = value; });
  oldTranscript.resolve("revision 1"); await Promise.resolve();
  // A changed callContentKey remounts the scoped component; cleanup invalidates
  // both guards, including a transcript already waiting on its analysis request.
  requests.invalidate(); details.invalidate();
  const newCurrent = requests.start();
  const next = newTranscript.promise.then((value) => { if (newCurrent()) content = value; });
  newTranscript.resolve("revision 2"); await next;
  oldAnalysis.resolve("analysis for revision 1"); oldDetail.resolve("old detail");
  await Promise.all([old, detailTask]);
  assert.equal(content, "revision 2"); assert.equal(detail, undefined);
});

test("private content identity covers claim, attempt, permission and both transcript revisions", () => {
  const leg = { claim_id: "claim", attempt_id: "attempt", media: { revision: 2, transcript_revision: 3, audio_revision: 4 } };
  const original = callContentKey(leg, true);
  assert.notEqual(callContentKey({ ...leg, claim_id: "other" }, true), original);
  assert.notEqual(callContentKey({ ...leg, attempt_id: "other" }, true), original);
  assert.notEqual(callContentKey(leg, false), original);
  for (const field of ["revision", "transcript_revision", "audio_revision"]) assert.notEqual(callContentKey({ ...leg, media: { ...leg.media, [field]: 9 } }, true), original);
  for (const field of ["consent", "recording_state", "transcript_state"]) assert.notEqual(callContentKey({ ...leg, media: { ...leg.media, [field]: "expired" } }, true), original);
});
