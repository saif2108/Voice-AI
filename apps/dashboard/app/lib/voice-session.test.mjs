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
const events = Object.fromEntries(["ParticipantConnected", "ParticipantDisconnected", "TrackSubscribed", "TrackUnsubscribed", "DataReceived", "ActiveSpeakersChanged", "Disconnected", "Reconnecting", "Reconnected", "AudioPlaybackStatusChanged", "MediaDevicesError", "LocalTrackPublished", "LocalTrackUnpublished"].map((key) => [key, key]));
const flush = async () => { for (let i = 0; i < 30; i++) await Promise.resolve(); };

function harness({ denied = false, blocked = false, delayedToken = false, tokenFailures = 0, captureSettings = {}, customer = false, settling = false } = {}) {
  let cursor = 0;
  const hooks = [], effects = [], calls = [], rooms = [];
  let resolveToken;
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
      this.localParticipant = { audioTrackPublications: new Map(), setMicrophoneEnabled: async (enabled) => {
        if (enabled && denied) throw new DOMException("Denied", "NotAllowedError");
        this.microphone = enabled;
      }, getTrackPublication: () => ({ track: { mediaStreamTrack: { getSettings: () => captureSettings } } }) };
    }
    async connect() { this.connected = true; }
    async disconnect() { this.connected = false; this.microphone = false; }
    async startAudio() { this.canPlaybackAudio = true; }
  }
  const loaded = { exports: {} };
  runInNewContext(source, {
    module: loaded, exports: loaded.exports,
    require: (name) => {
      if (name === "react") return mockReact;
      if (name === "livekit-client") return { Room, RoomEvent: events, Track: { Kind: { Audio: "audio" }, Source: { Microphone: "microphone" } } };
      if (name === "../lib/api") return { API_BASE_URL: "http://synthetic.invalid", getProjectId: () => "project", responseError: async () => new Error("rejected") };
      if (name === "../lib/voice-watchdog") return { armVoiceTurnWatchdog: () => null };
      if (name === "../lib/claims") return { claimResponse: request };
      return require(name);
    },
    crypto: { randomUUID: () => "00000000-0000-4000-8000-" + String(++uuidCounter).padStart(12, "0") },
    TextDecoder, DOMException, AbortSignal, console,
    setTimeout, clearTimeout, setInterval, clearInterval,
    window: { isSecureContext: true }, navigator: { mediaDevices: {} },
    document: { body: { appendChild() {} } },
    fetch: request,
  });
  async function request(url, init) {
      calls.push({ url, init });
      if (url.endsWith("voice-token")) {
        if (tokenFailures-- > 0) throw new DOMException("Timeout", "TimeoutError");
        const response = { ok: true, json: async () => ({ url: "wss://synthetic.invalid", token: "synthetic", room_name: "owned-room", identity: "browser-synthetic", ...(customer ? { session_id: "session" } : {}) }) };
        if (delayedToken) return new Promise((resolve) => { resolveToken = () => resolve(response); });
        return response;
      }
      if (url.endsWith("voice-end")) return { ok: true, json: async () => ({ state: settling ? "settling" : "review" }) };
      if (url.endsWith("/voice")) return { ok: true, json: async () => ({ status: "completed", settled: ++settlementChecks > 1 }) };
      return { ok: true, json: async () => ({ status: "active" }) };
  }
  const Component = loaded.exports.default;
  const props = { sessionId: customer ? "" : "session", ...(customer ? { customerClaimId: "claim" } : {}), onConversationChanged() {} };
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
  assert.equal(h.phase(), "speaking");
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
  assert.equal(h.blocked(), false); assert.equal(h.rooms.length, 1); await h.unmount();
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
  assert.equal(token.init.headers["X-Claim-Context"], "claim");
  assert.equal(h.calls.some((call) => call.url.includes("projects")), false);
  await h.unmount();
});

test("customer microphone denial releases its connection without staff APIs", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "setInterval"] });
  const h = harness({ customer: true, denied: true }); await h.start();
  assert.equal(h.phase(), "error"); assert.equal(h.rooms[0].microphone, false);
  assert.equal(h.calls.filter((call) => call.url === "/v1/customer/claim/voice-stop").length, 1);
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
