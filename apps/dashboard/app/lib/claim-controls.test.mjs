import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire, registerHooks } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

// Load Next's CommonJS link module before enabling the TSX loader hook.
createRequire(import.meta.url)("next/link");

registerHooks({
  resolve(specifier, context, next) {
    if (specifier === "next/link") return next("next/link.js", context);
    try { return next(specifier, context); } catch (caught) {
      if (caught.code === "ERR_MODULE_NOT_FOUND" && specifier.startsWith(".") && !/\.[a-z]+$/i.test(specifier)) return next(`${specifier}.ts`, context);
      throw caught;
    }
  },
  load(url, context, next) {
    if (url.endsWith(".tsx")) return { format: "module", shortCircuit: true, source: ts.transpileModule(readFileSync(new URL(url), "utf8"), { compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.ESNext } }).outputText };
    return next(url, context);
  },
});
const { default: CallRequests } = await import("../claim-management/[claimId]/call-requests.tsx");
const { default: LinkManagement } = await import("../claim-management/[claimId]/link-management.tsx");

test("rendering call and delivery controls never dispatches operations and retains explicit approval", () => {
  const original = globalThis.fetch;
  let requests = 0;
  globalThis.fetch = () => { requests++; throw new Error("Rendering must not dispatch"); };
  try {
    for (let render = 0; render < 2; render++) {
      const call = renderToStaticMarkup(React.createElement(CallRequests, { claimId: "synthetic", snapshot: { claim: { contact_phone: "+12025550123" }, permissions: { can_edit: true } } }));
      assert.match(call, /Automatic agent routing is not available/);
      assert.match(call, /Choose an agent/); assert.match(call, /Choose a published version/);
      assert.match(call, /name="authorized"/); assert.match(call, /name="consent"/); assert.match(call, /name="reason"/);
      assert.match(call, /fieldset disabled/);
      const link = renderToStaticMarkup(React.createElement(LinkManagement, { claimId: "synthetic", canManage: true, recipient: "+12025550123" }));
      assert.match(link, /value="" selected=""/);
      assert.match(link, /Choose an authorized channel/);
      assert.match(link, /fieldset disabled/);
      assert.match(link, /name="consent"/); assert.match(link, /name="reason"/);
      assert.doesNotMatch(link, /\+12025550123|Call history/);
    }
    assert.equal(requests, 0);
    const viewer = renderToStaticMarkup(React.createElement(LinkManagement, { claimId: "synthetic" }));
    assert.doesNotMatch(viewer, /<form/);
  } finally { globalThis.fetch = original; }
});
