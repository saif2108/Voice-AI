import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { webcrypto } from "node:crypto";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { createRequire } from "node:module";

const loaded = { exports: {} };
runInNewContext(ts.transpileModule(readFileSync(new URL("./staff-claim-conversation.ts", import.meta.url), "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, { module: loaded, exports: loaded.exports, crypto: webcrypto });
const { createClaimConversation, claimCapable, staffOwned, terminalRuntime, conversationItems } = loaded.exports;
const version = { id: "version", status: "published", version_n: 1, tools: [{ tool_name: "propose_claim_fields", enabled: true }] };
const runtime = (id = "runtime") => ({ id, created_by: "staff", subject_id: "dashboard-caller-subject", identity_authority: "authenticated_dashboard", status: "initializing", channel: "playground", agent_id: "agent", agent_version_id: "version" });
const attempt = (id = "runtime", status = "pending") => ({ claim_session_id: `attempt-${id}`, claim_id: "claim", runtime_session_id: id, status, revision: 1, attempt_number: 1 });

test("agent catalog follows real cursor pagination and rejects repeated cursors", async () => {
  const calls = [];
  const items = await conversationItems(async path => {
    calls.push(path);
    return calls.length === 1 ? { items: ["first"], next_cursor: "next-agent" } : { items: ["second"], next_cursor: null };
  }, "/agents");
  assert.equal(items.join(","), "first,second");
  assert.ok(calls[1].includes("cursor=next-agent"));
  await assert.rejects(conversationItems(async () => ({ items: [], next_cursor: "same" }), "/agents"), /Invalid conversation pagination/);
});

test("active staff voice advances registered claim before its attempt without duplicate transitions", async () => {
  const h = harness(); h.state.claimStatus = "registered"; const c = h.controller();
  const linked = await c.prepare("agent", version);
  await c.markActive(linked);
  assert.equal(h.state.claimStatus, "in_progress");
  const business = h.calls.findIndex(call => call.path === "/claim/transitions");
  const activation = h.calls.findIndex(call => call.path === "/claim/sessions/attempt-runtime/transitions");
  assert.ok(business >= 0 && activation > business);
  await c.markActive(linked);
  assert.equal(h.calls.filter(call => call.path === "/claim/transitions").length, 1);
});

test("lost business-transition result retains its receipt before attempt activation", async () => {
  const h = harness(); h.state.claimStatus = "registered"; const c = h.controller();
  const linked = await c.prepare("agent", version); h.state.failBusiness = true;
  await assert.rejects(c.markActive(linked), /Business response lost/);
  await c.markActive(linked);
  const business = h.calls.filter(call => call.path === "/claim/transitions");
  assert.equal(business.length, 2);
  assert.equal(business[0].body, business[1].body);
  assert.equal(business[0].headers["Idempotency-Key"], business[1].headers["Idempotency-Key"]);
  assert.equal(h.state.attempts[0].status, "in_progress");
});

function harness() {
  const values = new Map(), calls = [], runtimes = new Map();
  const state = { attempts: [], revision: 1, claimStatus: "in_progress", failBusiness: false, failCreate: false, failBind: false, failComplete: false, failTransition: false, conflictBind: false, hook: null };
  const storage = { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value), removeItem: (key) => values.delete(key) };
  const receipts = new Map();
  async function request(path, init = {}) {
    calls.push({ path, ...init });
    if (state.hook) await state.hook(path, init);
    if (path.includes("/agents/")) return version;
    if (path === "/claim/live-snapshot") return { claim: { revision: state.revision, status: state.claimStatus } };
    if (path.startsWith("/claim/sessions?")) return structuredClone(state.attempts);
    if (path === "/project/sessions") {
      const body = JSON.parse(init.body);
      if (!runtimes.size) runtimes.set("runtime", { ...runtime(), client_request_id: body.client_request_id });
      if (state.failCreate) { state.failCreate = false; throw new Error("Create response lost"); }
      return structuredClone(runtimes.get("runtime"));
    }
    if (path === "/claim/sessions" || path.endsWith("/transitions")) {
      const key = init.headers["Idempotency-Key"];
      if (receipts.has(key)) { assert.equal(receipts.get(key).body, init.body); return structuredClone(receipts.get(key).result); }
      const body = JSON.parse(init.body);
      if (state.conflictBind && path === "/claim/sessions") { state.conflictBind = false; state.revision++; throw Object.assign(new Error("Revision changed"), { status: 409 }); }
      assert.equal(body.expected_claim_revision, state.revision);
      if (path === "/claim/transitions") {
        state.claimStatus = body.target; state.revision++;
        const result = { claim_session: null };
        receipts.set(key, { body: init.body, result });
        if (state.failBusiness) { state.failBusiness = false; throw new Error("Business response lost"); }
        return result;
      }
      let linked;
      if (path === "/claim/sessions") {
        linked = attempt(body.runtime_session_id); state.attempts.push(linked);
      } else {
        linked = state.attempts.find((item) => path.includes(item.claim_session_id));
        assert.equal(body.expected_attempt_revision, linked.revision);
        linked.revision++; linked.status = body.target;
      }
      state.revision++;
      const result = { claim_session: structuredClone(linked) };
      receipts.set(key, { body: init.body, result });
      if (path === "/claim/sessions" && state.failBind) { state.failBind = false; throw new Error("Bind response lost"); }
      if (path.endsWith("/transitions") && state.failTransition) { state.failTransition = false; throw new Error("Transition response lost"); }
      return result;
    }
    if (path.startsWith("/claim/sessions/")) return structuredClone(state.attempts.find((item) => path.endsWith(item.claim_session_id)));
    if (path.endsWith("/complete")) {
      const id = path.split("/").at(-2); runtimes.get(id).status = "completed";
      if (state.failComplete) { state.failComplete = false; throw new Error("Complete response lost"); }
      return structuredClone(runtimes.get(id));
    }
    if (path.endsWith("/stop")) {
      const id = path.split("/").at(-2); runtimes.get(id).status = "paused";
      return structuredClone(runtimes.get(id));
    }
    if (path.startsWith("/project/sessions/")) return structuredClone(runtimes.get(path.split("/").at(-1)));
    throw new Error(`Unexpected endpoint ${path}`);
  }
  const controller = () => createClaimConversation({ request, projectBase: "/project", claimBase: "/claim", claimId: "claim", userId: "staff", storage, storageKey: "journal" });
  return { controller, state, calls, runtimes, values };
}

test("only published claim capability and explicit staff ownership qualify", () => {
  assert.equal(claimCapable(version), true);
  assert.equal(claimCapable({ ...version, status: "draft" }), false);
  assert.equal(claimCapable({ ...version, tools: [{ tool_name: "propose_claim_fields", enabled: false }] }), false);
  assert.equal(staffOwned({ ...runtime(), created_by: null }, "staff"), false);
  assert.equal(staffOwned({ ...runtime(), created_by: "other" }, "staff"), false);
  assert.equal(staffOwned(runtime(), "staff"), true);
  assert.equal(staffOwned({ ...runtime(), identity_authority: "anonymous" }, "staff"), false);
  assert.equal(staffOwned({ ...runtime(), identity_authority: "customer" }, "staff"), false);
  assert.equal(staffOwned({ ...runtime(), channel: "telephony" }, "staff"), false);
  assert.equal(terminalRuntime({ ...runtime(), status: "completed" }), true);
});

test("preparation binds to the exact claim before returning and never requests mic/provider admission", async () => {
  const h = harness();
  const binding = await h.controller().prepare("agent", version);
  assert.equal(binding.attempt.runtime_session_id, binding.runtime.id);
  assert.equal(binding.attempt.claim_id, "claim");
  const mutation = h.calls.find((call) => call.path === "/claim/sessions");
  assert.deepEqual(JSON.parse(mutation.body), { expected_claim_revision: 1, runtime_session_id: "runtime" });
  assert.ok(mutation.headers["Idempotency-Key"]);
  assert.equal(h.calls.some((call) => /voice-token|messages|resume/.test(call.path)), false);
});

test("lost runtime creation is replayed across refresh with the same client_request_id and body", async () => {
  const h = harness(); h.state.failCreate = true;
  await assert.rejects(h.controller().prepare("agent", version), /response lost/);
  await h.controller().prepare("different-agent", { ...version, id: "other-version" });
  const creates = h.calls.filter((call) => call.path === "/project/sessions");
  assert.equal(creates.length, 2); assert.equal(creates[0].body, creates[1].body);
  assert.equal(h.runtimes.size, 1); assert.equal(h.state.attempts.length, 1);
});

test("lost binding is replayed across refresh with the same key/body, without a second attempt", async () => {
  const h = harness(); h.state.failBind = true;
  await assert.rejects(h.controller().prepare("agent", version), /response lost/);
  const refreshed = h.controller();
  const restored = await refreshed.restore();
  assert.equal(restored.runtime.id, "runtime"); assert.equal(refreshed.hasPending(), true);
  h.state.revision += 7;
  await refreshed.prepare("agent", version);
  const binds = h.calls.filter((call) => call.path === "/claim/sessions");
  assert.equal(binds.length, 2); assert.equal(binds[0].body, binds[1].body);
  assert.equal(binds[0].headers["Idempotency-Key"], binds[1].headers["Idempotency-Key"]);
  assert.equal(h.state.attempts.length, 1); assert.equal(refreshed.hasPending(), false);
});

test("definite revision rejection refreshes only the bind receipt and keeps the created runtime", async () => {
  const h = harness(); h.state.conflictBind = true;
  await assert.rejects(h.controller().prepare("agent", version), /Revision changed/);
  await h.controller().prepare("agent", version);
  const binds = h.calls.filter((call) => call.path === "/claim/sessions");
  assert.notEqual(binds[0].headers["Idempotency-Key"], binds[1].headers["Idempotency-Key"]);
  assert.equal(JSON.parse(binds[1].body).expected_claim_revision, 2);
  assert.equal(h.calls.filter((call) => call.path === "/project/sessions").length, 1);
});

test("refresh restores only an existing staff runtime; customer/other staff attempts block new preparation", async () => {
  const h = harness();
  h.runtimes.set("customer", { ...runtime("customer"), created_by: null });
  h.state.attempts.push(attempt("customer"));
  assert.equal(await h.controller().restore(), null);
  await assert.rejects(h.controller().prepare("agent", version), /customer conversation/);
  assert.equal(h.calls.some((call) => call.method === "POST"), false);
  h.runtimes.set("customer", { ...runtime("customer"), created_by: "other" });
  assert.equal(await h.controller().restore(), null);
});

test("terminal runtime is never resumed and its pending attempt can be cancelled by End", async () => {
  const h = harness(); h.runtimes.set("runtime", { ...runtime(), status: "failed" }); h.state.attempts.push(attempt());
  const c = h.controller(), linked = await c.restore();
  await assert.rejects(c.prepare("agent", version), /End the previous claim attempt/);
  await c.end(linked);
  assert.equal(h.state.attempts[0].status, "cancelled");
  assert.equal(h.calls.some((call) => call.path.endsWith("/complete")), false);
});

test("End completes runtime before settling in-progress attempt using fresh revisions", async () => {
  const h = harness(), c = h.controller();
  let linked = await c.prepare("agent", version);
  linked = await c.markActive(linked);
  h.state.revision += 9; h.state.attempts[0].revision += 2;
  await c.end(linked);
  assert.equal(h.runtimes.get("runtime").status, "completed");
  assert.equal(h.state.attempts[0].status, "completed");
  const completionIndex = h.calls.findIndex((call) => call.path.endsWith("/complete"));
  const finalIndex = h.calls.findLastIndex((call) => call.path.endsWith("/transitions"));
  assert.ok(completionIndex < finalIndex);
  assert.deepEqual(JSON.parse(h.calls[finalIndex].body), { expected_claim_revision: 12, expected_attempt_revision: 4, target: "completed" });
  assert.equal(c.hasPending(), false);
});

test("uncertain End remains pending across refresh and reconciles without another runtime", async () => {
  const h = harness(), c = h.controller();
  const linked = await c.prepare("agent", version); h.state.failComplete = true;
  await assert.rejects(c.end(linked), /Complete response lost/);
  const refreshed = h.controller(); assert.equal(refreshed.isEnding(), true);
  await assert.rejects(refreshed.prepare("agent", version), /Finish ending/);
  await refreshed.end(await refreshed.restore());
  assert.equal(h.state.attempts[0].status, "cancelled"); assert.equal(refreshed.isEnding(), false);
  assert.equal(h.calls.filter((call) => call.path === "/project/sessions").length, 1);
});

test("End replays an uncertain bind, then completes and settles it rather than orphaning the attempt", async () => {
  const h = harness(), c = h.controller(); h.state.failBind = true;
  await assert.rejects(c.prepare("agent", version), /Bind response lost/);
  const refreshed = h.controller(); await refreshed.end(null);
  assert.equal(h.state.attempts.length, 1); assert.equal(h.state.attempts[0].status, "cancelled");
  assert.equal(h.runtimes.get("runtime").status, "completed");
});

test("lost activation receipt is replayed before End obtains new settlement revisions", async () => {
  const h = harness(), c = h.controller();
  const linked = await c.prepare("agent", version); h.state.failTransition = true;
  await assert.rejects(c.markActive(linked), /Transition response lost/);
  await h.controller().end(linked);
  assert.equal(h.state.attempts[0].status, "completed");
  const transitions = h.calls.filter((call) => call.path.endsWith("/transitions"));
  assert.equal(transitions[0].body, transitions[1].body);
  assert.equal(transitions[0].headers["Idempotency-Key"], transitions[1].headers["Idempotency-Key"]);
  assert.notEqual(transitions[1].headers["Idempotency-Key"], transitions[2].headers["Idempotency-Key"]);
});

test("double preparation is excluded while the first request is pending", async () => {
  const h = harness(), c = h.controller(); let release;
  h.state.hook = (path) => path === "/project/sessions" ? new Promise((resolve) => { release = resolve; }) : undefined;
  const first = c.prepare("agent", version);
  for (let i = 0; i < 20 && !release; i++) await Promise.resolve();
  await assert.rejects(c.prepare("agent", version), /already pending/);
  release(); await first;
  assert.equal(h.state.attempts.length, 1);
});

test("Pause stops the runtime but retains its active claim binding and transcript identity", async () => {
  const h = harness(), c = h.controller();
  const linked = await c.prepare("agent", version);
  await c.pause(linked);
  assert.equal(h.runtimes.get("runtime").status, "paused");
  assert.equal(h.state.attempts[0].status, "pending");
  const restored = await h.controller().restore();
  assert.equal(restored.runtime.id, "runtime");
  assert.equal(h.calls.some((call) => call.path.endsWith("/complete")), false);
});

test("End replays a lost terminal transition receipt without changing its target, key or body", async () => {
  const h = harness(), c = h.controller(); const linked = await c.prepare("agent", version);
  h.state.failTransition = true;
  await assert.rejects(c.end(linked), /Transition response lost/);
  const refreshed = h.controller(); assert.equal(refreshed.isEnding(), true);
  await refreshed.end(await refreshed.restore());
  const transitions = h.calls.filter((call) => call.path.endsWith("/transitions"));
  assert.equal(transitions.length, 2);
  assert.equal(transitions[0].body, transitions[1].body);
  assert.equal(transitions[0].headers["Idempotency-Key"], transitions[1].headers["Idempotency-Key"]);
  assert.equal(h.state.attempts[0].status, "cancelled"); assert.equal(refreshed.hasPending(), false);
});

test("mixed ownership and multiple active staff attempts cannot be silently selected", async () => {
  const h = harness(); h.runtimes.set("runtime", runtime()); h.runtimes.set("other", { ...runtime("other"), created_by: null });
  h.state.attempts.push(attempt(), attempt("other"));
  await assert.rejects(h.controller().prepare("agent", version), /customer conversation/);
  h.runtimes.set("other", runtime("other"));
  await assert.rejects(h.controller().prepare("agent", version), /Multiple staff attempts/);
  assert.equal(h.calls.some((call) => call.method === "POST"), false);
});

test("restoring a newer active binding replaces a clean historical journal before End", async () => {
  const h = harness();
  h.values.set("journal", JSON.stringify({ runtimeId: "old" }));
  h.runtimes.set("old", { ...runtime("old"), status: "completed" });
  h.runtimes.set("new", runtime("new"));
  h.state.attempts.push(attempt("old", "completed"), attempt("new"));
  const c = h.controller(), restored = await c.restore();
  assert.equal(restored.runtime.id, "new");
  await c.end(restored);
  assert.equal(h.runtimes.get("new").status, "completed");
  assert.equal(h.state.attempts[1].status, "cancelled");
});

// Exercise the real entry component's async guards, with media deliberately stubbed.
const require = createRequire(import.meta.url);
const componentSource = ts.transpileModule(readFileSync(new URL("../claim-management/[claimId]/claim-conversation.tsx", import.meta.url), "utf8"), {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const Voice = () => null;
const flush = async () => { for (let i = 0; i < 60; i++) await Promise.resolve(); };
function componentHarness(factory) {
  let cursor = 0, props = { claimId: "claim", snapshot: { claim: { claim_id: "claim", claim_reference: "Synthetic claim" }, permissions: { can_edit: true } } };
  const hooks = [], effects = [];
  const same = (a, b) => a && a.length === b.length && a.every((value, i) => value === b[i]);
  const mockReact = { ...React,
    useState(initial) { const i = cursor++; hooks[i] ??= { value: typeof initial === "function" ? initial() : initial }; return [hooks[i].value, (next) => { hooks[i].value = typeof next === "function" ? next(hooks[i].value) : next; }]; },
    useRef(current) { const i = cursor++; hooks[i] ??= { current }; return hooks[i]; },
    useCallback(fn, deps) { const i = cursor++; if (!same(hooks[i]?.deps, deps)) hooks[i] = { value: fn, deps }; return hooks[i].value; },
    useEffect(fn, deps) { const i = cursor++; if (!same(hooks[i]?.deps, deps)) { hooks[i]?.cleanup?.(); hooks[i] = { fn, deps }; effects.push(() => { hooks[i].cleanup = fn(); }); } },
  };
  const componentModule = { exports: {} };
  runInNewContext(componentSource, { module: componentModule, exports: componentModule.exports, Promise, setInterval: () => 1, clearInterval() {},
    localStorage: { getItem: () => "staff" }, sessionStorage: {},
    require(name) {
      if (name === "react") return mockReact;
      if (name === "react-dom") return { flushSync: (fn) => fn() };
      if (name === "../../components/voice-session") return { __esModule: true, default: Voice };
      if (name === "../../lib/api") return { API_BASE_URL: "", projectApiPath: (path) => "/project" + path };
      if (name === "../../lib/claims") return { claimBase: () => "/claim", claimRequest: async () => ({}) };
      if (name === "../../lib/staff-claim-conversation") return { ...loaded.exports, createClaimConversation: factory,
        conversationItems: async (_, path) => path.endsWith("/agents") ? [{ id: "agent", name: "Synthetic claims agent" }] : [version] };
      return require(name);
    },
  });
  const render = () => { cursor = 0; const result = componentModule.exports.default(props); while (effects.length) effects.shift()(); return result; };
  const nodes = (node) => [node, ...React.Children.toArray(node?.props?.children).flatMap((child) => typeof child === "object" && child !== null ? nodes(child) : [])];
  render();
  return { render, nodes,
    voice: () => nodes(render()).find((node) => node.type === Voice),
    button: (label) => nodes(render()).find((node) => node.type === "button" && node.props.children === label),
    changeClaim(id) { props = { ...props, claimId: id, snapshot: { ...props.snapshot, claim: { claim_id: id } } }; return render(); },
    replay() { const active = hooks.filter((hook) => hook.fn); active.forEach((hook) => hook.cleanup?.()); active.forEach((hook) => { hook.cleanup = hook.fn(); }); },
    unmount() { hooks.forEach((hook) => hook.cleanup?.()); },
  };
}
const fakeController = (overrides = {}) => ({ restore: async () => null, canResume: async () => {}, isEnding: () => false, hasPending: () => false,
  prepare: async () => ({ runtime: runtime(), attempt: attempt() }), messages: async () => [], ...overrides });

test("Start Conversation has no microphone controls until claim preparation resolves; double clicks are excluded", async () => {
  let finish, preparations = 0;
  const h = componentHarness(() => fakeController({ prepare: () => { preparations++; return new Promise((resolve) => { finish = resolve; }); } }));
  await flush(); assert.equal(h.voice(), undefined);
  const start = h.button("Start Conversation"); assert.ok(start); assert.equal(start.props.disabled, false);
  start.props.onClick(); start.props.onClick(); await flush();
  assert.equal(preparations, 1); assert.equal(h.voice(), undefined);
  finish({ runtime: runtime(), attempt: attempt() }); await flush();
  assert.equal(h.voice().props.sessionId, "runtime");
  assert.equal(h.voice().props.customerClaimId, undefined);
  h.unmount();
});

test("uncertain preparation never mounts VoiceSession and stale completion cannot attach to another claim", async () => {
  let finish;
  const h = componentHarness(() => fakeController({ prepare: () => new Promise((resolve) => { finish = resolve; }) }));
  await flush(); h.button("Start Conversation").props.onClick(); await flush();
  h.changeClaim("other-claim"); await flush();
  finish({ runtime: runtime(), attempt: attempt() }); await flush();
  assert.equal(h.voice(), undefined); h.unmount();
});

test("Strict Mode restoration invalidates stale reads and restores the linked staff session without preparing another", async () => {
  let restores = 0, prepares = 0;
  const h = componentHarness(() => fakeController({ restore: async () => { restores++; return { runtime: runtime(), attempt: attempt() }; }, prepare: async () => { prepares++; } }));
  h.replay(); await flush();
  assert.equal(h.voice().props.sessionId, "runtime"); assert.equal(prepares, 0); assert.equal(restores, 1);
  h.changeClaim("other-claim");
  assert.equal(h.voice(), undefined); h.unmount();
});

test("End removes actual VoiceSession controls before completion and retains retry controls on uncertainty", async () => {
  let endCalls = 0, fail = true;
  const h = componentHarness(() => fakeController({
    restore: async () => ({ runtime: runtime(), attempt: attempt() }),
    end: async () => { endCalls++; assert.equal(h.voice(), undefined); if (fail) throw new Error("Complete result unknown"); },
  }));
  await flush(); assert.ok(h.voice());
  h.button("End conversation").props.onClick(); await flush();
  assert.equal(h.voice(), undefined); assert.ok(h.button("Retry End conversation"));
  fail = false; h.button("Retry End conversation").props.onClick(); await flush();
  assert.equal(endCalls, 2); assert.equal(h.voice(), undefined); h.unmount();
});
