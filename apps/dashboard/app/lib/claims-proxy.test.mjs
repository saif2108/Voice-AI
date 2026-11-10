import assert from "node:assert/strict";
import test from "node:test";
import { GET, POST } from "../v1/customer/[...path]/route.ts";

test("container customer transport uses the private API while preserving browser authorization", async () => {
  const original = globalThis.fetch;
  const previous = process.env.CUSTOMER_API_INTERNAL_BASE_URL;
  process.env.CUSTOMER_API_INTERNAL_BASE_URL = "http://api:8000";
  globalThis.fetch = async (url, init) => {
    assert.equal(url.origin, "http://api:8000");
    assert.equal(url.pathname, "/v1/customer/claim");
    assert.equal(init.headers.get("cookie"), "xymphony_claim_session=synthetic-only");
    assert.equal(init.headers.get("origin"), "http://localhost:3000");
    assert.equal(init.headers.get("authorization"), null);
    return Response.json({ claim_id: "synthetic-claim" });
  };
  try {
    const response = await GET(new Request("http://localhost:3000/v1/customer/claim", { headers: { cookie: "xymphony_claim_session=synthetic-only", origin: "http://localhost:3000", authorization: "Bearer synthetic-staff" } }), { params: Promise.resolve({ path: ["claim"] }) });
    assert.equal(response.status, 200);
    assert.deepEqual(await response.json(), { claim_id: "synthetic-claim" });
  } finally {
    globalThis.fetch = original;
    if (previous === undefined) delete process.env.CUSTOMER_API_INTERNAL_BASE_URL;
    else process.env.CUSTOMER_API_INTERNAL_BASE_URL = previous;
  }
});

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


for (const cookiePresent of [true, false]) test(`proxy auth diagnostics correlate safely (cookie ${cookiePresent})`, async () => {
  const originalFetch = globalThis.fetch, originalWarn = console.warn;
  const logs = []; let forwardedId;
  const secret = "synthetic-value-never-log";
  console.warn = value => logs.push(JSON.parse(value));
  globalThis.fetch = async (_url, init) => {
    forwardedId = init.headers.get("x-request-id");
    assert.match(forwardedId, /^[0-9a-f-]{36}$/);
    assert.notEqual(forwardedId, secret);
    assert.equal(init.headers.has("cookie"), cookiePresent);
    return Response.json({ code: "customer_access_invalid", request_id: forwardedId }, { status: 401 });
  };
  try {
    const headers = { "x-request-id": secret, "x-csrf-token": secret, origin: "http://localhost:3002" };
    if (cookiePresent) headers.cookie = `xymphony_claim_session=${secret}`;
    const response = await POST(new Request(`http://localhost:3002/v1/customer/claim/voice-token?token=${secret}`, { method: "POST", headers, body: "{}" }), { params: Promise.resolve({ path: ["claim", "voice-token"] }) });
    assert.equal(response.status, 401);
    assert.equal(response.headers.get("x-request-id"), forwardedId);
    assert.equal((await response.json()).request_id, forwardedId);
    assert.equal(logs.length, 1);
    assert.equal(logs[0].request_id, forwardedId);
    assert.equal(logs[0].route_template, "/v1/customer/claim/voice-token");
    assert.equal(logs[0].customer_cookie_present, cookiePresent);
    assert.equal(logs[0].forwarded_customer_cookie_present, cookiePresent);
    assert.equal(JSON.stringify(logs).includes(secret), false);
  } finally { globalThis.fetch = originalFetch; console.warn = originalWarn; }
});

test("proxy redacts dynamic route segments and sanitizes transport errors", async () => {
  const originalFetch = globalThis.fetch, originalWarn = console.warn;
  const logs = [], secret = "synthetic-private-id";
  console.warn = value => logs.push(JSON.parse(value));
  globalThis.fetch = async () => { throw new Error(secret); };
  try {
    const response = await GET(new Request(`http://localhost:3002/v1/customer/claim/evidence/${secret}/download`), { params: Promise.resolve({ path: ["claim", "evidence", secret, "download"] }) });
    assert.equal(response.status, 503);
    assert.equal(logs[0].route_template, "/v1/customer/claim/evidence/:id/download");
    assert.equal(JSON.stringify(logs).includes(secret), false);
    assert.equal((await response.json()).request_id, response.headers.get("x-request-id"));
  } finally { globalThis.fetch = originalFetch; console.warn = originalWarn; }
});
