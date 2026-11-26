// Exercise the real component's handlers with deterministic hooks/SDK/media.
// This is an offline lifecycle test, not a browser/WebRTC or acoustic test.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { runInNewContext } from "node:vm";
import { EventEmitter } from "node:events";
import test from "node:test";
import ts from "typescript";
import React from "react";

const require = createRequire(import.meta.url);
const source = ts.transpileModule(readFileSync(new URL("../components/voice-session.tsx", import.meta.url), "utf8"), {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const claimSource = ts.transpileModule(readFileSync(new URL("./claims.ts", import.meta.url), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const events = Object.fromEntries(["ParticipantConnected", "ParticipantDisconnected", "TrackSubscribed", "TrackUnsubscribed", "DataReceived", "ActiveSpeakersChanged", "Disconnected", "Reconnecting", "Reconnected", "AudioPlaybackStatusChanged", "MediaDevicesError", "LocalTrackPublished", "LocalTrackUnpublished"].map((key) => [key, key]));
const flush = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };

function harness({ denied = false, blocked = false, pendingMicrophone = false, delayedToken = false, tokenFailures = 0, captureSettings = {}, customer = false, settling = false, approvalClosed = false, canStart = true } = {}) {
  let cursor = 0;
  const hooks = [], effects = [], calls = [], rooms = [];
  let resolveToken;
  let resolveMicrophone;
  let settlementChecks = 0;
  let uuidCounter = 0;
  const same = (a, b) => a && b && a.length === b.length && a.every((value, index) => value === b[index]);
  const mockReact = {
    ...React,
    useState(value) {
      const index = cursor++;
      hooks[index] ??= { value };
      return [hooks[index].value, (next) => { hooks[index].value = typeof next === "function" ? next(hooks[index].value) : next; }];
    },
    useRef(value) { const index = cursor++; hooks[index] ??= { current: value }; return hooks[index]; },
    useCallback(fn, deps) {
      const index = cursor++;
      if (!same(hooks[index]?.deps, deps)) hooks[index] = { value: fn, deps };
      return hooks[index].value;
    },
    useEffect(fn, deps) {
      const index = cursor++;
      if (!same(hooks[index]?.deps, deps)) {
        hooks[index]?.cleanup?.();
        hooks[index] = { deps };
        effects.push(() => { hooks[index].cleanup = fn(); });
      }
    },
  };
  class Room extends EventEmitter {
    constructor() {
      super(); rooms.push(this);
      this.canPlaybackAudio = !blocked;
      this.remoteParticipants = new Map([["worker", { identity: "xymphony-worker-synthetic" }]]);
      this.microphone = false;
      this.localParticipant = { audioTrackPublications: new Map(), publishData: async (data, options) => { calls.push({ ack: JSON.parse(new TextDecoder().decode(data)), options }); }, setMicrophoneEnabled: async (enabled) => {
        if (enabled && denied) throw new DOMException("Denied", "NotAllowedError");
        if (enabled && pendingMicrophone) await new Promise((resolve) => { resolveMicrophone = resolve; });
        this.microphone = enabled;
      }, getTrackPublication: () => ({ track: { mediaStreamTrack: { getSettings: () => captureSettings } } }) };
    }
    async connect() { this.connected = true; }
    async disconnect() { this.connected = false; this.microphone = false; }
    async startAudio() { this.canPlaybackAudio = true; }
  }
  const loaded = { exports: {} };
  const claims = { exports: {} };
  runInNewContext(claimSource, {
    module: claims, exports: claims.exports, Error, Headers, Response, AbortSignal,
    fetch: request, document: { cookie: "xymphony_claim_csrf=synthetic" },
    require: name => name === "./api" ? { API_BASE_URL: "http://synthetic.invalid" } : {},
  });
  runInNewContext(source, {
    module: loaded, exports: loaded.exports,
    require: (name) => {
      if (name === "react") return mockReact;
      if (name === "livekit-client") return { Room, RoomEvent: events, Track: { Kind: { Audio: "audio" }, Source: { Microphone: "microphone" } } };
      if (name === "../lib/api") return { API_BASE_URL: "http://synthetic.invalid", getProjectId: () => "project", responseError: async () => new Error("rejected") };
      if (name === "../lib/voice-watchdog") return { armVoiceTurnWatchdog: () => null };
      if (name === "../lib/claims") return claims.exports;
      return require(name);
    },
    crypto: { randomUUID: () => "00000000-0000-4000-8000-" + String(++uuidCounter).padStart(12, "0") },
    TextDecoder, TextEncoder, DOMException, AbortSignal, Error, console,
    setTimeout, clearTimeout, setInterval, clearInterval,
    window: { isSecureContext: true }, navigator: { mediaDevices: {} },
    document: { body: { appendChild() {} } },
    fetch: request,
  });
  async function request(url, init) {
      calls.push({ url, init });
      if (url.endsWith("voice-token")) {
        if (approvalClosed) return Response.json({ code: "approval_closed", message: "This voice test is closed", reason: "expired", retryable: false }, { status: 409 });
        if (tokenFailures-- > 0) throw new DOMException("Timeout", "TimeoutError");
        const response = { ok: true, json: async () => ({ url: "wss://synthetic.invalid", token: "synthetic", room_name: "owned-room", identity: "browser-synthetic", ...(customer ? { session_id: "session" } : {}) }) };
        if (delayedToken) return new Promise((resolve) => { resolveToken = () => resolve(response); });
        return response;
      }
      if (url.endsWith("voice-end")) return { ok: true, json: async () => ({ state: settling ? "settling" : "review" }) };
      if (url.endsWith("/voice")) return { ok: true, json: async () => ({ status: pendingMicrophone ? "active" : "completed", settled: ++settlementChecks > 1 }) };
      return { ok: true, json: async () => ({ status: "active" }) };
  }
  const Component = loaded.exports.default;
  const props = { sessionId: customer ? "" : "session", ...(customer ? { customerClaimId: "claim" } : {}), canStart: () => canStart, onConversationChanged() {} };
  const render = () => {
    cursor = 0;
    const element = Component(props);
    while (effects.length) effects.shift()();
    return element;
  };
  const nodes = (element) => [element, ...React.Children.toArray(element?.props?.children).flatMap((child) => typeof child === "object" && child !== null ? nodes(child) : [])];
  const buttons = () => nodes(render()).filter((element) => element.type === "button");
  render();
  return {
    rooms, calls, render, nodes,
    phase: () => hooks[0].value,
    error: () => hooks[2].value,
    blocked: () => hooks[4].value,
    start: async () => { const button = buttons().find((element) => element.props.onClick); button.props.onClick(); await flush(); },
    buttons,
    unmount: async () => { for (const hook of hooks) hook?.cleanup?.(); await flush(); },
    finishToken: () => resolveToken(),
    finishMicrophone: () => resolveMicrophone(),
    notice: async (notice) => { rooms[0].emit(events.DataReceived, new TextEncoder().encode(JSON.stringify({ session_id: "session", ...notice })), { identity: "xymphony-worker-synthetic" }, null, "xymphony.runtime"); await flush(); },
  };
}

test("microphone denial releases the owned room and leaves a retryable UI", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ denied: true }); await h.start();
  assert.equal(h.phase(), "error"); assert.match(h.error(), /denied/);
  assert.equal(h.rooms[0].microphone, false);
  assert.equal(h.calls.filter((call) => call.url.endsWith("voice-stop")).length, 1);
  await h.unmount();
});

for (const reason of ["MediaDevicesError", "LocalTrackUnpublished"]) test(`${reason} stops capture and exposes recovery`, async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start(); assert.equal(h.phase(), "listening");
  h.rooms[0].emit(events[reason], { source: "microphone" }); await flush();
  assert.equal(h.phase(), "error"); assert.equal(h.rooms[0].microphone, false);
  await h.unmount();
});

test("worker replacement during grace reuses the same owner and microphone", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start();
  h.rooms[0].emit(events.ParticipantDisconnected, { identity: "xymphony-worker-old" });
  assert.equal(h.phase(), "connecting");
  h.rooms[0].emit(events.ParticipantConnected, { identity: "xymphony-worker-new" });
  t.mock.timers.tick(11_000); await flush();
  assert.equal(h.phase(), "listening"); assert.equal(h.rooms.length, 1);
  assert.equal(h.rooms[0].microphone, true); await h.unmount();
});

test("unrecovered network loss has a bounded deadline and releases capture", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start();
  await h.notice({ type: "TTSChunk", turn_id: "reply", sequence: "1" });
  assert.equal(h.phase(), "processing"); // A TTS notice is not browser playback evidence.
  h.rooms[0].emit(events.Reconnecting); t.mock.timers.tick(30_001); await flush();
  assert.equal(h.phase(), "error"); assert.equal(h.rooms[0].microphone, false);
  await h.unmount();
});

test("SDK reconnect succeeds without acquiring a second owner", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start();
  h.rooms[0].emit(events.Reconnecting); h.rooms[0].emit(events.Reconnected);
  t.mock.timers.tick(30_001); await flush();
  assert.equal(h.phase(), "listening");
  assert.equal(h.calls.filter((call) => call.url.endsWith("voice-token")).length, 1);
  await h.unmount();
});

test("autoplay user gesture recovers playback without recreating a room", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ blocked: true }); await h.start();
  const element = { setAttribute() {}, remove() {}, pause() {}, play: async () => { if (!h.rooms[0].canPlaybackAudio) throw new Error("blocked"); } };
  h.rooms[0].emit(events.TrackSubscribed, { kind: "audio", attach: () => element }, {}, { identity: "xymphony-worker-synthetic" }); await flush();
  assert.equal(h.blocked(), true);
  h.buttons().find((button) => button.props.children === "Enable audio playback").props.onClick(); await flush();
  assert.equal(h.blocked(), false); assert.equal(h.rooms.length, 1);
  h.rooms[0].emit(events.ActiveSpeakersChanged, [{ identity: "xymphony-worker-synthetic" }]); await flush();
  assert.equal(h.phase(), "speaking");
  await h.unmount();
});

test("old turn notices cannot change a newer turn phase", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start();
  await h.notice({ type: "UserSpeechStarted", turn_id: "new", sequence: "10" });
  await h.notice({ type: "TTSChunk", turn_id: "old", sequence: "9" });
  assert.equal(h.phase(), "transcribing"); await h.unmount();
});

test("late token after unmount releases its room without connecting or capturing", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ delayedToken: true }); await h.start();
  await h.unmount(); h.finishToken(); await flush();
  assert.equal(h.rooms.length, 0);
  assert.equal(h.calls.filter((call) => call.url.endsWith("voice-stop")).length, 1);
});

test("an already queued subscription callback cannot attach audio after unmount", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start();
  const subscribed = h.rooms[0].listeners(events.TrackSubscribed)[0];
  await h.unmount();
  let attached = false;
  subscribed({ kind: "audio", attach: () => { attached = true; } }, {}, { identity: "xymphony-worker-synthetic" });
  assert.equal(attached, false);
});

test("track termination is handled even if publication still exists", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start();
  let ended;
  h.rooms[0].emit(events.LocalTrackPublished, { source: "microphone", track: { mediaStreamTrack: { addEventListener: (name, handler) => { if (name === "ended") ended = handler; } } } });
  ended(); await flush();
  assert.equal(h.phase(), "error"); assert.equal(h.rooms[0].microphone, false);
  await h.unmount();
});

test("uncertain token request retries reuse the connection operation ID", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ tokenFailures: 1 }); await h.start();
  assert.equal(h.phase(), "error");
  await h.start(); assert.equal(h.phase(), "listening");
  const ids = h.calls.filter((call) => call.url.endsWith("voice-token")).map((call) => JSON.parse(call.init.body).connection_id);
  assert.equal(ids.length, 2); assert.equal(ids[0], ids[1]);
  await h.unmount();
});

test("new worker sequence restarts while stale assignment notices stay rejected", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start();
  await h.notice({ type: "UserSpeechStarted", turn_id: "old", sequence: "100", assignment_generation: "1" });
  h.rooms[0].emit(events.ParticipantDisconnected, { identity: "xymphony-worker-synthetic" });
  h.rooms[0].emit(events.ParticipantConnected, { identity: "xymphony-worker-synthetic" });
  await h.notice({ type: "UserSpeechStarted", turn_id: "new", sequence: "1", assignment_generation: "2" });
  assert.equal(h.phase(), "transcribing");
  await h.notice({ type: "TTSChunk", turn_id: "old", sequence: "101", assignment_generation: "1" });
  assert.equal(h.phase(), "transcribing"); await h.unmount();
});

test("effective microphone processing is reported without device identifiers", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ captureSettings: { echoCancellation: false, noiseSuppression: true, autoGainControl: false, deviceId: "private-device", groupId: "private-group" } });
  await h.start();
  const text = h.nodes(h.render()).filter((node) => node.type === "p").map((node) => React.Children.toArray(node.props.children).join("")).join(" ");
  assert.match(text, /Echo cancellation: off; noise suppression: on; automatic gain: off/);
  assert.equal(h.phase(), "listening");
  assert.doesNotMatch(JSON.stringify(h.render()), /private-device|private-group/);
  await h.unmount();
});

test("unreported microphone constraints never become confirmed echo cancellation", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start();
  const text = h.nodes(h.render()).filter((node) => node.type === "p").map((node) => React.Children.toArray(node.props.children).join("")).join(" ");
  assert.match(text, /Echo cancellation: not reported/);
  assert.equal(h.phase(), "listening"); await h.unmount();
});

test("customer entry does not capture or request a token until Start Claim", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true });
  assert.equal(h.rooms.length, 0); assert.equal(h.calls.length, 0);
  await h.start();
  assert.equal(h.phase(), "listening");
  const token = h.calls.find((call) => call.url.endsWith("voice-token"));
  assert.equal(token.url, "/v1/customer/claim/voice-token");
  assert.equal(token.init.headers.get("X-Claim-Context"), "claim");
  assert.equal(h.calls.some((call) => call.url.includes("projects")), false);
  await h.unmount();
});

test("customer start is blocked while the claim form reports an unsafe pending operation", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true, canStart: false });
  const start = h.buttons().find((button) => React.Children.toArray(button.props.children).includes("Start Claim"));
  assert.equal(start.props.disabled, true);
  await h.start();
  assert.equal(h.rooms.length, 0);
  assert.equal(h.calls.length, 0);
  await h.unmount();
});

test("customer microphone denial releases its connection without staff APIs", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true, denied: true }); await h.start();
  assert.equal(h.phase(), "error"); assert.equal(h.rooms[0].microphone, false);
  assert.equal(h.calls.filter((call) => call.url === "/v1/customer/claim/voice-stop").length, 1);
  await h.unmount();
});

test("unanswered customer microphone permission times out and late approval cannot restart capture", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true, pendingMicrophone: true });
  await h.start();
  assert.equal(h.phase(), "connecting");
  t.mock.timers.tick(30_001); await flush();
  assert.equal(h.phase(), "error");
  assert.match(h.error(), /Microphone permission did not complete/);
  assert.equal(h.rooms[0].connected, false);
  assert.equal(h.calls.filter((call) => call.url === "/v1/customer/claim/voice-token").length, 1);
  assert.equal(h.calls.filter((call) => call.url === "/v1/customer/claim/voice-stop").length, 1);
  h.finishMicrophone(); await flush();
  assert.equal(h.rooms[0].microphone, false);
  assert.equal(h.phase(), "error");
  await h.unmount();
});

test("double Start before a token returns creates only one attempt", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true, delayedToken: true });
  const start = h.buttons()[0].props.onClick;
  start(); start(); await flush();
  assert.equal(h.calls.filter((call) => call.url.endsWith("voice-token")).length, 1);
  h.finishToken(); await flush(); assert.equal(h.rooms.length, 1);
  await h.unmount();
});

test("customer End releases capture and enters review without submission", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  const end = h.buttons().find((button) => React.Children.toArray(button.props.children).includes("End conversation and review"));
  end.props.onClick(); await flush();
  assert.equal(h.rooms[0].microphone, false); assert.equal(h.rooms[0].connected, false);
  const request = h.calls.find((call) => call.url.endsWith("voice-end"));
  assert.equal(JSON.parse(request.init.body).room_name, "owned-room");
  assert.equal(h.calls.some((call) => call.url.endsWith("submit")), false);
  await h.unmount();
});

test("STT session-start rate and concurrent capacity are distinct recovery messages", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness(); await h.start();
  await h.notice({ type: "Error", code: "rate_limit", failure_category: "session_start_rate", sequence: "1" });
  assert.match(h.error(), /start limit/);
  await h.notice({ type: "Error", code: "rate_limit", failure_category: "concurrent_capacity", sequence: "2" });
  assert.match(h.error(), /concurrent capacity/);
  await h.unmount();
});

test("retryable LLM rate limit keeps the customer microphone and room for a later turn", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  await h.notice({ type: "UserSpeechStarted", turn_id: "first", sequence: "1" });
  await h.notice({ type: "Error", turn_id: "first", code: "rate_limit", stage: "llm", failure_category: "rate_limit", retryable: true, retry_after_seconds: 23, sequence: "2" });
  assert.match(h.error(), /23 seconds/);
  assert.match(h.error(), /connected/);
  assert.equal(h.rooms[0].connected, true); assert.equal(h.rooms[0].microphone, true);
  await h.notice({ type: "UserSpeechStarted", turn_id: "next", sequence: "3" });
  await h.notice({ type: "WorkerAudioQueueDrained", turn_id: "next", sequence: "4" });
  assert.equal(h.phase(), "listening");
  assert.equal(h.calls.filter(c => c.url.endsWith("voice-token")).length, 1);
  assert.equal(h.calls.filter(c => c.url.endsWith("voice-stop")).length, 0);
  await h.unmount();
});

test("retryable STT finalization timeout retains customer access and accepts the next turn", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  await h.notice({ type: "UserSpeechStarted", turn_id: "timed-out", sequence: "1" });
  await h.notice({ type: "UserSpeechEnded", turn_id: "timed-out", sequence: "2" });
  // Actual runtime _fail_provider_turn Error shape; category lives in the log,
  // not the wire event. No transcript or audio is invented for the failed turn.
  await h.notice({ type: "Error", turn_id: "timed-out", code: "stt_timeout", stage: "stt", retryable: true, sequence: "3" });
  assert.equal(h.rooms[0].connected, true);
  assert.equal(h.rooms[0].microphone, true);
  await h.notice({ type: "UserSpeechStarted", turn_id: "next", sequence: "4" });
  await h.notice({ type: "WorkerAudioQueueDrained", turn_id: "next", sequence: "5" });
  assert.equal(h.phase(), "listening");
  assert.equal(h.calls.filter(c => c.url.endsWith("voice-token")).length, 1);
  assert.equal(h.calls.filter(c => c.url.endsWith("voice-stop")).length, 0);
  await h.unmount();
});

test("a closed acceptance window disables voice retry without ending claim review", async () => {
  const h = harness({ customer: true, approvalClosed: true });
  await h.start();
  assert.match(h.error(), /authorized voice window has ended/i);
  assert.equal(h.buttons()[0].props.disabled, true);
  assert.equal(h.buttons()[1].props.disabled, false);
  assert.equal(h.rooms.length, 0);
  await h.unmount();
});

test("worker drain preserves the STT admission error after reconnect grace", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  await h.notice({ type: "Error", code: "rate_limit", failure_category: "session_start_rate", sequence: "1" });
  await h.notice({ type: "UserSpeechStarted", turn_id: "late", sequence: "2" });
  h.rooms[0].emit(events.ParticipantDisconnected, { identity: "xymphony-worker-old" });
  t.mock.timers.tick(10_001); await flush();
  assert.equal(h.phase(), "error");
  assert.match(h.error(), /start limit/);
  assert.equal(h.rooms[0].microphone, false);
  assert.equal(h.rooms.length, 1);
  await h.unmount();
});

test("End keeps capture off and waits for actual worker settlement before review", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true, settling: true }); await h.start();
  const end = h.buttons().find((button) => React.Children.toArray(button.props.children).includes("End conversation and review"));
  end.props.onClick(); await flush();
  assert.equal(h.rooms[0].microphone, false);
  assert.equal(h.phase(), "disconnecting");
  t.mock.timers.tick(3000); await flush();
  assert.equal(h.phase(), "idle");
  assert.equal(h.calls.filter((call) => call.url.endsWith("/voice")).length, 2);
  assert.equal(h.calls.some((call) => call.url.endsWith("submit")), false);
  await h.unmount();
});

test("customer final-transcript handoff shows processing and sanitized provider failure", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  await h.notice({ type: "UserSpeechStarted", turn_id: "speech", sequence: "1" });
  await h.notice({ type: "TranscriptFrame", turn_id: "speech", text: "Synthetic input", sequence: "2" });
  assert.equal(h.phase(), "transcribing");
  await h.notice({ type: "UserSpeechEnded", turn_id: "speech", sequence: "3" });
  assert.equal(h.phase(), "processing");
  await h.notice({ type: "Error", turn_id: "speech", code: "llm_network", stage: "llm", sequence: "4" });
  assert.match(h.error(), /provider connection failed/i);
  assert.equal(h.phase(), "listening");
  assert.equal(h.rooms.length, 1);
  assert.equal(h.calls.filter((call) => call.url.endsWith("voice-token")).length, 1);
  assert.equal(h.calls.some((call) => call.url.endsWith("submit")), false);
  await h.unmount();
});

test("a terminal streamed tool failure stops capture and leaves the saved claim available", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  await h.notice({ type: "UserSpeechStarted", turn_id: "speech", sequence: "1" });
  await h.notice({ type: "TranscriptFrame", turn_id: "speech", text: "Synthetic input", sequence: "2" });
  await h.notice({ type: "UserSpeechEnded", turn_id: "speech", sequence: "3" });
  await h.notice({ type: "Error", turn_id: "speech", code: "provider_error", failure_category: "tool_use_failed", stage: "llm", retryable: false, sequence: "4" });
  assert.equal(h.phase(), "error");
  assert.match(h.error(), /language model could not complete its tool request/i);
  assert.match(h.error(), /no claim update was applied/i);
  assert.equal(h.rooms[0].microphone, false);
  assert.equal(h.rooms[0].connected, false);
  assert.equal(h.calls.filter(call => call.url.endsWith("voice-stop")).length, 1);
  assert.equal(h.buttons()[0].props.disabled, true);
  assert.equal(h.calls.some(call => call.url.endsWith("submit")), false);
  await h.unmount();
});

test("prefixed LLM tool-use failures are not mislabeled as claim validation", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  await h.notice({ type: "UserSpeechStarted", turn_id: "speech", sequence: "1" });
  await h.notice({ type: "Error", turn_id: "speech", code: "llm_tool_use_failed", retryable: false, sequence: "2" });
  assert.match(h.error(), /language model could not complete its tool request/i);
  assert.doesNotMatch(h.error(), /claim update.*invalid/i);
  await h.unmount();
});

for (const [category, expected] of [["empty_response", /complete answer/i], ["incomplete_stream", /complete answer/i], ["output_limit", /output budget/i]]) test(`terminal ${category} retains transcript and rejects late audio without retry`, async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  await h.notice({ type: "UserSpeechStarted", turn_id: "speech", sequence: "1" });
  await h.notice({ type: "TranscriptFrame", turn_id: "speech", text: "Synthetic input", sequence: "2" });
  await h.notice({ type: "UserSpeechEnded", turn_id: "speech", sequence: "3" });
  const late = h.rooms[0].listeners(events.DataReceived)[0];
  await h.notice({ type: "Error", turn_id: "speech", code: "provider", failure_category: category, stage: "llm", retryable: false, sequence: "4" });
  assert.equal(h.phase(), "error"); assert.match(h.error(), expected);
  assert.equal(h.rooms[0].microphone, false); assert.equal(h.rooms[0].connected, false);
  assert.ok(h.nodes(h.render()).some(node => node.type === "p" && React.Children.toArray(node.props.children).join("").includes("Synthetic input")));
  late(new TextEncoder().encode(JSON.stringify({ session_id: "session", turn_id: "speech", type: "AudioPlayoutComplete", sequence: "5" })), { identity: "xymphony-worker-synthetic" }, null, "xymphony.runtime");
  t.mock.timers.tick(40_000); await flush();
  assert.equal(h.phase(), "error"); assert.equal(h.buttons()[0].props.disabled, true);
  assert.equal(h.calls.filter(call => call.url.endsWith("voice-token")).length, 1);
  assert.equal(h.calls.filter(call => call.url.endsWith("voice-stop")).length, 1);
  await h.unmount();
});

test("paused runtime releases the microphone and preserves the transcript without retry", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  await h.notice({ type: "UserSpeechStarted", turn_id: "speech", sequence: "1" });
  await h.notice({ type: "TranscriptFrame", turn_id: "speech", text: "Synthetic input", sequence: "2" });
  await h.notice({ type: "Error", turn_id: "speech", code: "voice_session_stopped", failure_category: "paused", retryable: false, sequence: "3" });
  await flush();
  assert.equal(h.phase(), "idle");
  assert.match(h.error(), /paused/i);
  assert.equal(h.rooms[0].microphone, false);
  assert.ok(h.nodes(h.render()).some(node => node.type === "p" && React.Children.toArray(node.props.children).join("").includes("Synthetic input")));
  assert.equal(h.calls.filter(call => call.url.endsWith("voice-token")).length, 1);
  await h.unmount();
});

test("speaking requires subscribed playable worker audio, not TTS metadata", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true }); await h.start();
  await h.notice({ type: "TTSChunk", turn_id: "reply", sequence: "1" });
  h.rooms[0].emit(events.ActiveSpeakersChanged, [{ identity: "xymphony-worker-synthetic" }]);
  await flush(); assert.equal(h.phase(), "processing");
  const element = { setAttribute() {}, remove() {}, pause() {}, play: async () => {} };
  h.rooms[0].emit(events.TrackSubscribed, { kind: "audio", attach: () => element }, {}, { identity: "xymphony-worker-synthetic" });
  await flush();
  h.rooms[0].emit(events.ActiveSpeakersChanged, [{ identity: "xymphony-worker-synthetic" }]);
  await flush(); assert.equal(h.phase(), "speaking");
  await h.notice({ type: "TTSChunk", turn_id: "reply", sequence: "2" });
  assert.equal(h.phase(), "speaking");
  await h.unmount();
});

for (const playable of [true, false]) test(`browser ACK reports only current playable media (${playable})`, async (t) => {
  t.mock.timers.enable({apis:["setTimeout","setInterval"]});
  const h=harness(); await h.start();
  const element={paused:!playable,muted:false,volume:1,readyState:4,setAttribute(){},pause(){},remove(){},async play(){}};
  h.rooms[0].emit(events.TrackSubscribed,{kind:"audio",attach:()=>element},{},{identity:"xymphony-worker-synthetic"});await flush();
  await h.notice({type:"UserSpeechStarted",turn_id:"turn",assignment_generation:"1",sequence:"1"});
  const packet={type:"BrowserPlaybackAcknowledgementRequested",turn_id:"turn",output_generation:"turn",assignment_generation:"1",connection_id:"owned-room",participant_identity:"browser-synthetic",ack_id:"offline-one-use",observation:"audio_element_playing"};
  await h.notice({...packet,connection_id:"stale-room"});assert.equal(h.calls.filter(c=>c.ack).length,0);
  await h.notice(packet);assert.equal(h.calls.filter(c=>c.ack).length,playable?1:0);
  if(playable){const ack=h.calls.find(c=>c.ack);assert.equal(ack.ack.type,"BrowserPlaybackAcknowledged");assert.equal(ack.options.topic,"xymphony.playback");assert.equal(ack.ack.ack_id,packet.ack_id);}
  await h.unmount();
});
