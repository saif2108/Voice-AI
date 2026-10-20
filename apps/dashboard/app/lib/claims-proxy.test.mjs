import assert from "node:assert/strict";
import test from "node:test";
import { GET, POST } from "../v1/customer/[...path]/route.ts";

test("customer proxy strips staff credentials and retains claim/CSRF context", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async (url, init) => {
    assert.equal(url.pathname, "/v1/customer/claim/attestations");
    assert.equal(init.headers.get("authorization"), null);
    assert.equal(init.headers.get("x-claim-context"), "fixture-claim");
    assert.equal(init.headers.get("x-csrf-token"), "fixture-csrf");
    return Response.json({ saved: true });
  };
  try {
    const response = await POST(new Request("http://localhost:3002/v1/customer/claim/attestations", { method: "POST", headers: { Authorization: "Bearer fixture-staff", "X-Claim-Context": "fixture-claim", "X-CSRF-Token": "fixture-csrf" }, body: "{}" }), { params: Promise.resolve({ path: ["claim", "attestations"] }) });
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("referrer-policy"), "no-referrer");
    assert.deepEqual(await response.json(), { saved: true });
  } finally { globalThis.fetch = original; }
});

test("an upstream SSE restart emits resync and closes cleanly", async () => {
  const original = globalThis.fetch;
  globalThis.fetch = async () => new Response(new ReadableStream({ pull(controller) { controller.error(new Error("synthetic upstream disconnect")); } }), { headers: { "Content-Type": "text/event-stream" } });
  try {
    const response = await GET(new Request("http://localhost:3002/v1/customer/claim/events"), { params: Promise.resolve({ path: ["claim", "events"] }) });
    assert.equal(await response.text(), "event: resync\ndata: {}\n\n");
  } finally { globalThis.fetch = original; }
});

test("upstream failure is sanitized and invalid paths never reach fetch", async () => {
  const original = globalThis.fetch;
  let calls = 0;
  globalThis.fetch = async () => { calls++; throw new Error("internal upstream details"); };
  try {
    const request = new Request("http://localhost:3002/v1/customer/claim");
    const denied = await GET(request, { params: Promise.resolve({ path: ["..", "auth"] }) });
    assert.equal(denied.status, 404); assert.equal(calls, 0);
    const unavailable = await GET(request, { params: Promise.resolve({ path: ["claim"] }) });
    assert.equal(unavailable.status, 503);
    assert.equal((await unavailable.text()).includes("internal upstream details"), false);
  } finally { globalThis.fetch = original; }
});

test("binary evidence survives the customer proxy unchanged", async () => {
  const original = globalThis.fetch;
  const bytes = new Uint8Array([0, 255, 128, 65, 0, 13, 10]);
  globalThis.fetch = async (url, init) => {
    assert.equal(url.pathname, "/v1/customer/claim/evidence");
    assert.equal(url.searchParams.get("requirement_id"), "photos");
    assert.deepEqual(new Uint8Array(init.body), bytes);
    assert.equal(init.headers.get("content-type"), "image/png");
    assert.equal(init.headers.get("authorization"), null);
    return Response.json({ upload_status: "uploaded" });
  };
  try {
    const response = await POST(new Request("http://localhost:3002/v1/customer/claim/evidence?requirement_id=photos", { method: "POST", headers: { "Content-Type": "image/png", Authorization: "Bearer synthetic" }, body: bytes }), { params: Promise.resolve({ path: ["claim", "evidence"] }) });
    assert.equal(response.status, 200);
  } finally { globalThis.fetch = original; }
});

test("oversized chunked uploads never reach upstream", async () => {
  const original = globalThis.fetch; let calls = 0;
  globalThis.fetch = async () => { calls++; return Response.json({}); };
  try {
    const request = new Request("http://localhost:3002/v1/customer/claim/evidence", { method: "POST", body: new Uint8Array(5 * 1024 * 1024 + 1) });
    const response = await POST(request, { params: Promise.resolve({ path: ["claim", "evidence"] }) });
    assert.equal(response.status, 413); assert.equal(calls, 0);
  } finally { globalThis.fetch = original; }
});
