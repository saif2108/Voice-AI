// Exercise real customer entry effects, including React Strict Mode's setup replay.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { runInNewContext } from "node:vm";
import test from "node:test";
import React from "react";
import ts from "typescript";

const require = createRequire(import.meta.url);
const source = ts.transpileModule(readFileSync(new URL("../claims/components/customer-conversation.tsx", import.meta.url), "utf8"), {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const flush = async () => { for (let i = 0; i < 40; i++) await Promise.resolve(); };
const Voice = () => null; // No microphone/transport is created by entry-page tests.
class ClaimError extends Error { constructor(status) { super("Access expired"); this.status = status; } }

function harness(request) {
  let cursor = 0;
  const hooks = [], effects = [], calls = [];
  const same = (a, b) => a && a.length === b.length && a.every((value, i) => value === b[i]);
  const mockReact = {
    ...React,
    useState(value) { const i = cursor++; hooks[i] ??= { value }; return [hooks[i].value, (next) => { hooks[i].value = typeof next === "function" ? next(hooks[i].value) : next; }]; },
    useRef(value) { const i = cursor++; hooks[i] ??= { current: value }; return hooks[i]; },
    useCallback(fn, deps) { const i = cursor++; if (!same(hooks[i]?.deps, deps)) hooks[i] = { value: fn, deps }; return hooks[i].value; },
    useEffect(fn, deps) { const i = cursor++; if (!same(hooks[i]?.deps, deps)) { hooks[i]?.cleanup?.(); hooks[i] = { fn, deps }; effects.push(() => { hooks[i].cleanup = fn(); }); } },
  };
  const loaded = { exports: {} };
  runInNewContext(source, { module: loaded, exports: loaded.exports, AbortController, crypto: { randomUUID: () => "one-request" },
    require(name) {
      if (name === "react") return mockReact;
      if (name === "../../components/voice-session") return { __esModule: true, default: Voice };
      if (name === "../../lib/claims") return { ClaimError, claimRequest: (...args) => { calls.push(args); return request(...args); } };
      return require(name);
    },
  });
  const render = () => { cursor = 0; const tree = loaded.exports.default({ claimId: "claim", onChanged() {}, onReview() {} }); while (effects.length) effects.shift()(); return tree; };
  const nodes = (node) => [node, ...React.Children.toArray(node?.props?.children).flatMap((child) => typeof child === "object" && child !== null ? nodes(child) : [])];
  render();
  return { calls, render, nodes, voice: () => nodes(render()).find((node) => node.type === Voice),
    text: () => nodes(render()).flatMap((node) => React.Children.toArray(node?.props?.children).filter((child) => typeof child === "string")).join(" "),
    replay() { const active = hooks.filter((hook) => hook.fn); active.forEach((hook) => hook.cleanup?.()); active.forEach((hook) => { hook.cleanup = hook.fn(); }); },
    unmount() { hooks.forEach((hook) => hook.cleanup?.()); },
  };
}

test("Strict Mode replay replaces an aborted entry request and restores the saved runtime", async () => {
  let firstResolve, statusCalls = 0;
  const h = harness(async (url) => {
    if (url.endsWith("/voice")) {
      if (++statusCalls === 1) return new Promise((resolve) => { firstResolve = resolve; });
      return { session_id: "saved-runtime", status: "paused", settled: true };
    }
    return { items: [{ role: "user", content: "Saved synthetic message" }] };
  });
  h.replay(); await flush();
  assert.equal(h.voice().props.sessionId, "saved-runtime");
  assert.match(h.text(), /Saved synthetic message/);
  firstResolve({ session_id: "stale-runtime", status: "completed", settled: true }); await flush();
  assert.equal(h.voice().props.sessionId, "saved-runtime");
  assert.equal(h.calls.some(([url]) => url.endsWith("voice-token")), false);
  h.unmount();
});

test("expired access clears saved conversation and unmounts capture controls", async () => {
  let expired = false;
  const h = harness(async (url) => {
    if (expired) throw new ClaimError(401);
    return url.endsWith("/voice") ? { session_id: "saved", status: "paused" }
      : { items: [{ role: "user", content: "Private synthetic history" }] };
  });
  await flush(); expired = true;
  h.voice().props.onConversationChanged(); await flush();
  assert.equal(h.voice(), undefined);
  assert.doesNotMatch(h.text(), /Private synthetic history/);
  assert.match(h.text(), /Access expired/);
  h.unmount();
});

test("restored terminal session does not offer microphone controls", async () => {
  const h = harness(async (url) => url.endsWith("/voice")
    ? { session_id: "ended", status: "completed", settled: true } : { items: [] });
  await flush();
  assert.equal(h.voice(), undefined);
  assert.match(h.text(), /Conversation ended/);
  assert.equal(h.calls.length, 2);
  h.unmount();
});


test("explicit next conversation retains its receipt on uncertainty and never starts voice", async () => {
  let failures = 1;
  let status = { status: "completed", session_id: "old-session", settled: true };
  const h = harness(async (url) => {
    if (url.endsWith("voice-new")) {
      if (failures-- > 0) throw new Error("offline uncertain result");
      status = { status: "created", session_id: "new-session", settled: true };
      return status;
    }
    return url.endsWith("messages") ? { items: [{ role: "user", content: "Synthetic saved history" }] } : status;
  });
  await flush();
  const button = () => h.nodes(h.render()).find(node => node.type === "button" && node.props.children === "Prepare another conversation");
  const start = button(); start.props.onClick(); start.props.onClick(); await flush();
  assert.equal(h.calls.filter(([url]) => url.endsWith("voice-new")).length, 1);
  button().props.onClick(); await flush();
  const requests = h.calls.filter(([url]) => url.endsWith("voice-new"));
  assert.equal(requests.length, 2);
  assert.equal(requests[0][1].body, requests[1][1].body);
  assert.deepEqual(JSON.parse(requests[0][1].body), { request_id: "one-request", previous_session_id: "old-session", authorize_new_conversation: true });
  assert.equal(requests[0][1].headers["X-Claim-Context"], "claim");
  assert.equal(h.calls.some(([url]) => url.endsWith("voice-token")), false);
  assert.match(h.text(), /Synthetic saved history/);
  h.unmount();
});
