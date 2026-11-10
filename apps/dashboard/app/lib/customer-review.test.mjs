// Actual review component handlers; ASGI/SQL submission is covered separately.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { runInNewContext } from "node:vm";
import test from "node:test";
import React from "react";
import ts from "typescript";
import * as operations from "./claim-operation.ts";
import * as workflow from "./claim-workflow.ts";

const require = createRequire(import.meta.url);
const source = ts.transpileModule(readFileSync(new URL("../claims/components/final-review.tsx", import.meta.url), "utf8"), {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const flush = async () => { for (let index = 0; index < 60; index++) await Promise.resolve(); };

function harness({ confirmed = true, failure = false, deferred = false, dirty = false } = {}) {
  let cursor = 0, release;
  const hooks = [], effects = [], requests = [];
  const snapshot = { claim: { claim_id: "synthetic", revision: 1, status: "in_progress" }, form: { form_revision: 1, definition: { fields: [] }, fields: {}, requirements: [] }, watermark: 1 };
  const server = { snapshot: { claim_revision: 1, form_revision: 1, fields: [], requirements: [] }, snapshot_digest: "a".repeat(64), ready: true, blockers: [], evidence: [], exports: [], confirmation: confirmed ? { current: true } : null, submission: null, permissions: { can_confirm: true, can_upload: false, can_review: false, can_export: false } };
  class ClaimError extends Error { constructor(status) { super("Synthetic request failure"); this.status = status; } }
  const same = (a, b) => a && a.length === b.length && a.every((value, index) => value === b[index]);
  const mockReact = {
    ...React,
    useState(initial) { const index = cursor++; hooks[index] ??= { value: initial }; return [hooks[index].value, (next) => { hooks[index].value = typeof next === "function" ? next(hooks[index].value) : next; }]; },
    useRef(value) { const index = cursor++; hooks[index] ??= { current: value }; return hooks[index]; },
    useCallback(fn, deps) { const index = cursor++; if (!same(hooks[index]?.deps, deps)) hooks[index] = { value: fn, deps }; return hooks[index].value; },
    useEffect(fn, deps) { const index = cursor++; if (!same(hooks[index]?.deps, deps)) { hooks[index]?.cleanup?.(); hooks[index] = { deps }; effects.push(() => { hooks[index].cleanup = fn(); }); } },
  };
  async function claimRequest(url, init) {
    if (init?.method === "POST") {
      requests.push({ url, ...init });
      if (failure) { failure = false; throw new ClaimError(503); }
      if (deferred) { deferred = false; await new Promise((resolve) => { release = resolve; }); }
      if (url.endsWith("/submit")) server.submission = { state: "submitted", snapshot_digest: server.snapshot_digest, submitted_at: "2026-10-26T00:00:00Z" };
      if (url.endsWith("/confirm")) server.confirmation = { current: true };
      return {};
    }
    return structuredClone(server);
  }
  const loaded = { exports: {} };
  runInNewContext(source, { module: loaded, exports: loaded.exports, console, setInterval, clearInterval, AbortController,
    require(name) {
      if (name === "react") return mockReact;
      if (name === "../../lib/claims") return { claimBase: () => "/v1/customer/claim", claimRequest, ClaimError };
      if (name === "../../lib/claim-operation") return operations;
      if (name === "../../lib/claim-workflow") return workflow;
      if (name === "../../lib/claim-download") return {};
      if (name === "../../lib/claim-request-guard") return { currentClaimRequest: async (pending, isCurrent) => { const result = await pending; return isCurrent() ? result : undefined; } };
      return require(name);
    },
  });
  const props = { snapshot, dirty, operationGate: operations.createClaimOperationGate(), operationPending: false, onOperationPending() {} };
  const render = () => { cursor = 0; const result = loaded.exports.default(props); while (effects.length) effects.shift()(); return result; };
  const nodes = (node) => [node, ...React.Children.toArray(node?.props?.children).flatMap((child) => typeof child === "object" && child !== null ? nodes(child) : [])];
  const text = () => nodes(render()).flatMap((node) => typeof node === "string" ? node : React.Children.toArray(node?.props?.children).filter((child) => typeof child === "string")).join(" ");
  const submit = () => nodes(render()).find((node) => node.type === "button" && React.Children.toArray(node.props.children).some((child) => typeof child === "string" && /Submit intake|Submitting intake/.test(child)));
  render();
  return { requests, props, text, submit, render, release: () => release(), unmount: () => hooks.forEach((hook) => hook?.cleanup?.()) };
}

test("review requires confirmation and clean drafts before explicit submit", async (t) => {
  t.mock.timers.enable({ apis: ["setInterval"] });
  const h = harness({ confirmed: false }); await flush();
  assert.equal(h.submit().props.disabled, true); assert.equal(h.requests.length, 0); h.unmount();
  const dirty = harness({ dirty: true }); await flush();
  assert.equal(dirty.submit().props.disabled, true); dirty.unmount();
});

test("submission is displayed only after the backend commits and review is reloaded", async (t) => {
  t.mock.timers.enable({ apis: ["setInterval"] });
  const h = harness({ deferred: true }); await flush();
  assert.equal(h.submit().props.disabled, false);
  h.submit().props.onClick(); await flush();
  assert.match(h.text(), /Submitting intake/);
  assert.doesNotMatch(h.text(), /Intake submitted for claims review at/);
  assert.equal(JSON.parse(h.requests[0].body).authorize_submission, true);
  h.release(); await flush();
  assert.match(h.text(), /Intake submitted for claims review at/);
  h.unmount();
});

test("uncertain submission preserves review data and reuses the original receipt", async (t) => {
  t.mock.timers.enable({ apis: ["setInterval"] });
  const h = harness({ failure: true }); await flush();
  h.submit().props.onClick(); await flush();
  assert.doesNotMatch(h.text(), /Intake submitted for claims review at/);
  assert.equal(h.submit().props.disabled, false);
  h.submit().props.onClick(); await flush();
  assert.equal(h.requests[0].headers["Idempotency-Key"], h.requests[1].headers["Idempotency-Key"]);
  assert.equal(h.requests[0].body, h.requests[1].body);
  assert.match(h.text(), /Intake submitted for claims review at/);
  h.unmount();
});
