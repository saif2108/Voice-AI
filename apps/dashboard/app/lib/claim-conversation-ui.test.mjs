import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

registerHooks({
  resolve(specifier, context, next) {
    if (specifier === "next/navigation") return { url: "test:claim-navigation", shortCircuit: true };
    try { return next(specifier, context); } catch (caught) {
      if (caught.code === "ERR_MODULE_NOT_FOUND" && specifier.startsWith(".") && !/\.[a-z]+$/i.test(specifier)) {
        for (const extension of [".ts", ".tsx"]) {
          if (existsSync(new URL(specifier + extension, context.parentURL))) return next(specifier + extension, context);
        }
      }
      throw caught;
    }
  },
  load(url, context, next) {
    if (url === "test:claim-navigation") return { format: "module", shortCircuit: true, source: "export const useRouter = () => ({ push() {}, replace() {} });" };
    if (url.endsWith(".tsx")) return { format: "module", shortCircuit: true, source: ts.transpileModule(readFileSync(new URL(url), "utf8"), { compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.ESNext } }).outputText };
    return next(url, context);
  },
});
const { default: CustomerConversation } = await import("../claims/components/customer-conversation.tsx");
const { default: ClaimForm } = await import("../claims/components/claim-form.tsx");
const { default: ClaimAccess } = await import("../claims/access/page.tsx");
const claim = "11111111-1111-4111-8111-111111111111";

test("production customer panel has a disabled Start Claim and honest controls with no microphone or request side effects", () => {
  const previous = globalThis.fetch;
  let requests = 0;
  globalThis.fetch = () => { requests++; throw new Error("Rendering cannot start voice"); };
  try {
    const html = renderToStaticMarkup(React.createElement(CustomerConversation, { claimId: claim, eligible: true, onReview() {}, onActiveChanged() {} }));
    assert.match(html, /disabled=""[^>]*>Start Claim<\/button>/);
    assert.match(html, /Browser voice assistance is not available for secure claim links yet/);
    assert.match(html, /Microphone off/); assert.match(html, /Audio not playing/);
    assert.match(html, /No transcript is available/);
    assert.match(html, /disabled=""[^>]*>Interrupt response/);
    assert.match(html, /disabled=""[^>]*>Pause/); assert.match(html, /disabled=""[^>]*>End session/);
    assert.match(html, /Review saved claim/); assert.match(html, /privacy and controls/);
    assert.doesNotMatch(html, /LiveKit|WebRTC|STT|TTS|synthetic detail|listening —/i);
    assert.equal(requests, 0);
  } finally { globalThis.fetch = previous; }
});
test("authorizing access precedes claim details and conversation controls", () => {
  const html = renderToStaticMarkup(React.createElement(ClaimForm));
  assert.match(html, /Loading claim/);
  assert.doesNotMatch(html, /Start Claim|Claim reference:|Virtual claims assistant|customer-1/);
});
test("link entry shows privacy information without staff UI, claim data or automatic microphone use", () => {
  const html = renderToStaticMarkup(React.createElement(ClaimAccess));
  assert.match(html, /Complete your claim/); assert.match(html, /opening this link does not turn on your microphone/);
  assert.doesNotMatch(html, /My Workspace|Create agent|Claim reference:|Start Claim/);
});
test("link entry cannot navigate to an unauthenticated claim before reading its fragment", () => {
  const html = renderToStaticMarkup(React.createElement(ClaimAccess));
  assert.match(html, /aria-busy="true"/);
  assert.match(html, /Checking your secure link/);
  assert.doesNotMatch(html, /href="\/claims\/current"|Resume my saved claim|How to request a new link/);
});
test("a read-only claim cannot start voice even if an adapter is supplied", () => {
  let opened = 0;
  const html = renderToStaticMarkup(React.createElement(CustomerConversation, { claimId: claim, eligible: false, onReview() {}, onActiveChanged() {}, adapter: { async open() { opened++; throw new Error("not eligible"); } } }));
  assert.match(html, /currently read-only/); assert.match(html, /disabled=""[^>]*>Start Claim<\/button>/);
  assert.equal(opened, 0);
});
