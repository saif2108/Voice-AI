// Render the actual parent's element tree without mounting media or making requests.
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
const source = ts.transpileModule(readFileSync(new URL("../claims/components/claim-form.tsx", import.meta.url), "utf8"), {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText;
const Conversation = () => null, Review = () => null;

function render(claimId, section) {
  let state = 0;
  const snapshot = { claim: { claim_id: claimId, claim_reference: claimId, status: "registered" }, form: { schema_version: 1, fields: {}, definition: { fields: [] }, requirements: [], progress: { percent: 0, completed: 0, total: 7 } } };
  const loaded = { exports: {} };
  runInNewContext(source, { module: loaded, exports: loaded.exports,
    require(name) {
      if (name === "react") return { ...React, useState(initial) { return [state++ === 0 ? snapshot : typeof initial === "function" ? initial() : initial, () => {}]; }, useRef: (current) => ({ current }), useCallback: (fn) => fn, useEffect() {} };
      if (name === "next/navigation") return { useRouter: () => ({}) };
      if (name === "./customer-conversation") return { __esModule: true, default: Conversation };
      if (name === "./final-review") return { __esModule: true, default: Review };
      if (name === "../../lib/claim-operation") return operations;
      if (name === "../../lib/claim-workflow") return workflow;
      if (name === "../../lib/claims" || name === "../../lib/claims-state") return {};
      return require(name);
    },
  });
  return React.Children.toArray(loaded.exports.default({ initialSection: section }).props.children);
}

test("customer conversation and review are distinct siblings, preserving media identity on tab changes", () => {
  const form = render("synthetic-claim", "form"), review = render("synthetic-claim", "review");
  const conversationKey = form.find((node) => node.type === Conversation).key;
  assert.equal(review.find((node) => node.type === Conversation).key, conversationKey);
  const keys = review.filter((node) => React.isValidElement(node) && node.key !== null).map((node) => node.key);
  assert.equal(new Set(keys).size, keys.length);
  assert.notEqual(review.find((node) => node.type === Review).key, conversationKey);
  const changed = render("another-synthetic-claim", "review");
  assert.notEqual(changed.find((node) => node.type === Conversation).key, conversationKey);
});
