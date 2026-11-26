import assert from "node:assert/strict";
import test from "node:test";
import { registerHooks } from "node:module";

registerHooks({ resolve(specifier, context, next) { try { return next(specifier, context); } catch (caught) { if (caught.code === "ERR_MODULE_NOT_FOUND" && specifier.startsWith(".") && !/\.[a-z]+$/i.test(specifier)) return next(`${specifier}.ts`, context); throw caught; } } });
const { customerLinkToken, customerLinkFailure, exchangeCustomerLink, requestCustomerLink, pendingCustomerLink, notificationPresentation, localCustomerLinkCapability, requestLocalCustomerLink, copyLocalCustomerLink, localCustomerLinkFailure, canIssueLocalCustomerLink } = await import("./claim-links.ts");
const { memoryOperationStorage } = await import("./claim-operation.ts");
const { ClaimError } = await import("./claims.ts");

const claimId = "11111111-1111-4111-8111-111111111111";
const grantId = "22222222-2222-4222-8222-222222222222";
const token = "synthetic-token-" + "x".repeat(28);
const command = { kind: "create", channel: "whatsapp", reason: "Requested incident details", consent: "synthetic-consent" };
const grant = { grant_id: grantId, generation: 1, expires_at: "2030-01-01T00:00:00Z", revoked: false, exchanged: false };
const receipt = { ...grant, notification: { notification_id: "synthetic-notification", grant_id: grantId, channel: "whatsapp", state: "queued", error_code: null, created_at: "2026-10-22T00:00:00Z" } };

test("delivery has no implicit channel and revocation remains channel independent", async () => {
  let requests = 0;
  const storage = memoryOperationStorage(), keys = [];
  await browser(async (url, init) => {
    requests++;
    keys.push(init.headers.get("Idempotency-Key"));
    assert.match(url, /\/revoke$/);
    assert.deepEqual(JSON.parse(init.body), { reason: "Operator revoked access" });
    if (requests === 1) throw new TypeError("Response lost");
    return Response.json({ ...grant, revoked: true });
  }, async () => {
    for (const channel of ["", "email"]) await assert.rejects(() => requestCustomerLink(claimId, { ...command, channel }, memoryOperationStorage()), /Choose a delivery channel/);
    assert.equal(requests, 0);
    const revoke = { kind: "revoke", grantId, channel: "", reason: "Operator revoked access", consent: "" };
    await assert.rejects(() => requestCustomerLink(claimId, revoke, storage), /Response lost/);
    assert.equal(pendingCustomerLink(claimId, storage).channel, "");
    await requestCustomerLink(claimId, revoke, storage);
    assert.equal(requests, 2); assert.equal(keys[0], keys[1]);
  });
});

async function browser(fetch, run) {
  const original = { fetch: globalThis.fetch, document: globalThis.document, localStorage: globalThis.localStorage, window: globalThis.window };
  globalThis.fetch = fetch;
  globalThis.document = { cookie: "xymphony_claim_csrf=synthetic-csrf" };
  globalThis.localStorage = { getItem: (key) => ({ xymphony_project_id: "synthetic-project", xymphony_user_id: "synthetic-actor", xymphony_access_token: "synthetic-staff" })[key] ?? null };
  globalThis.window = { localStorage: globalThis.localStorage };
  try { await run(); } finally { Object.assign(globalThis, original); }
}

test("customer fragment accepts the generated token alphabet and rejects malformed or ambiguous links", () => {
  assert.equal(customerLinkToken(`#token=${token}`), token);
  for (const fragment of ["", "#token=short", `#token=${token}&token=${token}`, "#token=" + "x".repeat(129), "#token=" + "x".repeat(40) + "%20", "#claim=other"]) assert.equal(customerLinkToken(fragment), null);
});

test("link exchange uses the actual one-claim cookie contract, not staff credentials or URL claim IDs", async () => {
  const abort = new AbortController();
  let forwardedSignal;
  await browser(async (url, init) => {
    assert.equal(url, "/v1/customer/access/exchange"); assert.equal(init.method, "POST");
    assert.deepEqual(JSON.parse(init.body), { token });
    assert.equal(init.headers.has("authorization"), false); assert.equal(init.credentials, "same-origin");
    forwardedSignal = init.signal;
    assert.ok(forwardedSignal instanceof AbortSignal);
    return Response.json({ authenticated: true });
  }, async () => { await exchangeCustomerLink(token, abort.signal); });
  abort.abort();
  assert.equal(forwardedSignal.aborted, true);
});

test("invalid links never reach exchange; failed or unverified exchanges never claim success", async () => {
  let calls = 0;
  await browser(async () => { calls++; return Response.json({ authenticated: false }); }, async () => {
    await assert.rejects(() => exchangeCustomerLink("bad"), (e) => e.status === 422);
    assert.equal(calls, 0);
    await assert.rejects(() => exchangeCustomerLink(token), (e) => e.status === 502);
  });
  await browser(async () => Response.json({ code: "customer_access_invalid", message: "Access is unavailable or has expired" }, { status: 401 }), async () => {
    await assert.rejects(() => exchangeCustomerLink(token), (e) => !customerLinkFailure(e).retryable);
  });
});

test("temporary exchange failures allow retry; invalid, expired, revoked and used links share safe recovery", () => {
  for (const status of [401, 422]) {
    const result = customerLinkFailure(new ClaimError(status, "customer_access_invalid", "unavailable"));
    assert.equal(result.retryable, false); assert.match(result.message, /new link/);
  }
  for (const failure of [new TypeError("Network error"), new ClaimError(503, "customer_access_unavailable", "unavailable"), new ClaimError(429, "customer_rate_limited", "wait"), new ClaimError(403, "customer_origin_invalid", "denied")]) assert.equal(customerLinkFailure(failure).retryable, true);
});

test("staff request uses LinkRequest and the real metadata-only 201 response", async () => {
  const seen = [];
  await browser(async (url, init) => {
    seen.push(url);
    assert.match(url, /\/projects\/synthetic-project\/claims\/11111111-1111-4111-8111-111111111111\//);
    if (url.endsWith("/live-snapshot")) return Response.json({ claim: { revision: 7 } });
    assert.equal(init.method, "POST"); assert.ok(init.headers.get("Idempotency-Key"));
    assert.deepEqual(JSON.parse(init.body), { channel: "whatsapp", expected_claim_revision: 7, reason: command.reason, consent_reference: command.consent });
    return Response.json(receipt, { status: 201 });
  }, async () => {
    const result = await requestCustomerLink(claimId, command, memoryOperationStorage());
    assert.deepEqual(result, receipt); assert.equal(result.notification.state, "queued"); assert.equal("token" in result, false); assert.equal("url" in result, false);
  });
  assert.equal(seen.length, 2);
});

test("ambiguous message request retry reuses exact body/key without creating a new revision-bound request", async () => {
  const storage = memoryOperationStorage(); const posts = []; let reads = 0;
  await browser(async (url, init) => {
    if (url.endsWith("/live-snapshot")) { reads++; return Response.json({ claim: { revision: 7 } }); }
    posts.push({ body: init.body, key: init.headers.get("Idempotency-Key") });
    if (posts.length === 1) throw new TypeError("Interrupted response");
    return Response.json(receipt, { status: 201 });
  }, async () => {
    await assert.rejects(() => requestCustomerLink(claimId, command, storage));
    await assert.rejects(() => requestCustomerLink(claimId, { ...command, channel: "sms", reason: "Changed input" }, storage), /original pending/);
    assert.deepEqual(await requestCustomerLink(claimId, command, storage), receipt);
  });
  assert.equal(reads, 1); assert.deepEqual(posts[0], posts[1]);
});

test("a server revision rejection is surfaced and a new retry gets the current claim revision", async () => {
  const storage = memoryOperationStorage(); let revision = 7; const keys = [];
  await browser(async (url, init) => {
    if (url.endsWith("/live-snapshot")) return Response.json({ claim: { revision } });
    keys.push(init.headers.get("Idempotency-Key"));
    if (keys.length === 1) return Response.json({ code: "claim_revision_conflict", message: "Claim changed", details: { snapshot: { claim: { revision: 8 }, form: {} } } }, { status: 409 });
    assert.equal(JSON.parse(init.body).expected_claim_revision, 8);
    return Response.json(receipt, { status: 201 });
  }, async () => {
    await assert.rejects(() => requestCustomerLink(claimId, command, storage), (e) => e.status === 409);
    revision = 8; await requestCustomerLink(claimId, command, storage);
  });
  assert.notEqual(keys[0], keys[1]);
});

test("rotation and revocation use existing scoped routes; revocation does not invent a revision field", async () => {
  await browser(async (url, init) => {
    if (url.endsWith("/live-snapshot")) return Response.json({ claim: { revision: 7 } });
    if (url.endsWith("/resend")) { assert.match(url, new RegExp(`/access-links/${grantId}/resend$`)); assert.equal(JSON.parse(init.body).expected_claim_revision, 7); return Response.json(receipt, { status: 201 }); }
    assert.match(url, new RegExp(`/access-links/${grantId}/revoke$`)); assert.deepEqual(JSON.parse(init.body), { reason: command.reason });
    return Response.json({ ...grant, revoked: true });
  }, async () => {
    await requestCustomerLink(claimId, { ...command, kind: "resend", grantId }, memoryOperationStorage());
    assert.equal((await requestCustomerLink(claimId, { ...command, kind: "revoke", grantId }, memoryOperationStorage())).revoked, true);
  });
});

test("cancelled scope cannot queue delivery and missing consent fails before contacting the backend", async () => {
  let calls = 0;
  await browser(async () => { calls++; return Response.json({ claim: { revision: 7 } }); }, async () => {
    await assert.rejects(() => requestCustomerLink(claimId, { ...command, consent: "" }, memoryOperationStorage()));
    assert.equal(calls, 0);
    const abort = new AbortController(); abort.abort();
    await assert.rejects(() => requestCustomerLink(claimId, command, memoryOperationStorage(), abort.signal), (e) => e.name === "AbortError");
    assert.equal(calls, 0);
  });
});

test("delivery presentation keeps provider acceptance, delivery, reading and claim submission distinct", () => {
  assert.match(notificationPresentation("queued").detail, /no delivery/);
  assert.match(notificationPresentation("accepted").detail, /not yet confirmed/);
  assert.match(notificationPresentation("sent").detail, /not yet confirmed/);
  assert.equal(notificationPresentation("delivered").label, "Delivered");
  assert.match(notificationPresentation("read").detail, /does not mean the claim was submitted/);
  assert.match(notificationPresentation("uncertain").detail, /may have been sent/);
  assert.equal(notificationPresentation("invented").label, "Status unavailable");
});

test("navigation/refresh recovery reuses the original revision, body and key without persisting customer inputs", async () => {
  const tab = new Map();
  const storage = () => ({ getItem: (key) => tab.get(key) ?? null, setItem: (key, value) => tab.set(key, value), removeItem: (key) => tab.delete(key) });
  const posts = []; let reads = 0;
  await browser(async (url, init) => {
    if (url.endsWith("/live-snapshot")) { reads++; return Response.json({ claim: { revision: reads === 1 ? 7 : 99 } }); }
    posts.push({ body: init.body, key: init.headers.get("Idempotency-Key") });
    if (posts.length === 1) throw new TypeError("Response lost after server commit");
    return Response.json(receipt, { status: 201 });
  }, async () => {
    await assert.rejects(() => requestCustomerLink(claimId, command, storage()));
    const persisted = [...tab.values()].join("");
    assert.equal(persisted.includes(command.reason), false);
    assert.equal(persisted.includes(command.consent), false);
    assert.equal(persisted.includes("synthetic-staff"), false);
    assert.equal(pendingCustomerLink(claimId, storage()).revision, 7);
    await assert.rejects(() => requestCustomerLink(claimId, { ...command, reason: "Different reason" }, storage()), /original reason/);
    await assert.rejects(() => requestCustomerLink(claimId, { ...command, kind: "revoke", grantId }, storage()), /original pending/);
    assert.deepEqual(await requestCustomerLink(claimId, command, storage()), receipt);
    assert.equal(pendingCustomerLink(claimId, storage()), null);
  });
  assert.equal(reads, 1); assert.deepEqual(posts[0], posts[1]);
});

test("ambiguous rotation and revocation survive remounts with their exact original keys", async () => {
  for (const kind of ["resend", "revoke"]) {
    const storage = memoryOperationStorage(); const seen = [];
    await browser(async (url, init) => {
      if (url.endsWith("/live-snapshot")) return Response.json({ claim: { revision: 7 } });
      seen.push({ url, key: init.headers.get("Idempotency-Key"), body: init.body });
      if (seen.length === 1) throw new DOMException("Navigation cancelled the response", "AbortError");
      return Response.json(kind === "revoke" ? { ...grant, revoked: true } : receipt);
    }, async () => {
      const request = { ...command, kind, grantId };
      await assert.rejects(() => requestCustomerLink(claimId, request, storage));
      assert.equal(pendingCustomerLink(claimId, storage).kind, kind);
      await requestCustomerLink(claimId, request, storage);
    });
    assert.deepEqual(seen[0], seen[1]);
  }
});

test("storage failure or corrupt recovery data prevents dispatch instead of generating another key", async () => {
  let posts = 0;
  await browser(async (_url, init) => { if (init.method === "POST") posts++; return Response.json({ claim: { revision: 7 } }); }, async () => {
    const denied = { getItem: () => null, setItem: () => { throw new Error("Storage denied"); }, removeItem: () => {} };
    await assert.rejects(() => requestCustomerLink(claimId, command, denied), /No access request was sent/);
    const corrupt = { getItem: () => "broken", setItem: () => assert.fail("Do not replace a corrupt receipt"), removeItem: () => assert.fail("Do not delete a corrupt receipt") };
    await assert.rejects(() => requestCustomerLink(claimId, command, corrupt), /cannot be recovered/);
  });
  assert.equal(posts, 0);
});

test("authorization and idempotency failures retain recovery; another account/project cannot replay it", async () => {
  const storage = memoryOperationStorage(); const posts = [];
  await browser(async (url, init) => {
    if (url.endsWith("/live-snapshot")) return Response.json({ claim: { revision: 7 } });
    posts.push(init.headers.get("Idempotency-Key"));
    return Response.json({ code: posts.length === 1 ? "request_forbidden" : "claim_idempotency_conflict", message: "Rejected" }, { status: posts.length === 1 ? 403 : 409 });
  }, async () => {
    await assert.rejects(() => requestCustomerLink(claimId, command, storage));
    const original = pendingCustomerLink(claimId, storage);
    const identity = globalThis.localStorage;
    for (const changed of ["xymphony_user_id", "xymphony_project_id"]) {
      globalThis.localStorage = { getItem: (key) => key === changed ? "other" : identity.getItem(key) };
      globalThis.window.localStorage = globalThis.localStorage;
      assert.equal(pendingCustomerLink(claimId, storage), null);
    }
    globalThis.localStorage = identity; globalThis.window.localStorage = identity;
    await assert.rejects(() => requestCustomerLink(claimId, command, storage));
    assert.equal(pendingCustomerLink(claimId, storage).key, original.key);
  });
  assert.equal(posts[0], posts[1]);
});

test("a request deadline preserves the link receipt for retry after navigation", async () => {
  const storage = memoryOperationStorage(); const original = AbortSignal.timeout;
  const deadline = new AbortController(); let posts = 0;
  AbortSignal.timeout = () => deadline.signal;
  try {
    await browser(async (url, init) => {
      if (url.endsWith("/live-snapshot")) return Response.json({ claim: { revision: 7 } });
      posts++; deadline.abort(new DOMException("Timed out", "TimeoutError")); throw init.signal.reason;
    }, async () => {
      await assert.rejects(() => requestCustomerLink(claimId, command, storage), /result may be unknown/);
      assert.ok(pendingCustomerLink(claimId, storage));
    });
  } finally { AbortSignal.timeout = original; }
  assert.equal(posts, 1);
});

test("local link capability and issuance use only the dedicated staff routes", async () => {
  const url = `http://localhost:3000/claims/access#token=${token}`;
  const writes = [];
  await browser(async (requestUrl, init) => {
    if (requestUrl.endsWith("local-access-link-capability")) {
      assert.equal(init.method ?? "GET", "GET");
      return Response.json({ enabled: true }, { headers: { "Cache-Control": "no-store" } });
    }
    assert.match(requestUrl, /\/local-access-link$/);
    assert.equal(init.method, "POST");
    assert.match(init.headers.get("Idempotency-Key"), /^[0-9a-f-]{36}$/i);
    assert.equal(init.body, undefined);
    writes.push("post");
    return Response.json({ url }, { status: 201, headers: { "Cache-Control": "no-store", "Referrer-Policy": "no-referrer" } });
  }, async () => {
    assert.equal(await localCustomerLinkCapability(claimId), true);
    assert.equal(await requestLocalCustomerLink(claimId), url);
  });
  assert.deepEqual(writes, ["post"]);
});

test("local link is never written to browser storage, copies once, and validates returned origins", async () => {
  const url = `http://127.0.0.1:3000/claims/access#token=${token}`;
  const copied = [];
  await browser(async (_requestUrl, init) => {
    assert.equal(init.method, "POST");
    return Response.json({ url }, { status: 201 });
  }, async () => {
    const link = await requestLocalCustomerLink(claimId);
    await copyLocalCustomerLink(link, { writeText: async (value) => copied.push(value) });
    assert.deepEqual(copied, [url]);
    await assert.rejects(() => copyLocalCustomerLink("", { writeText: async () => assert.fail("empty link must not copy") }));
  });
  await browser(async () => Response.json({ url: `https://attacker.example/claims/access#token=${token}` }, { status: 201 }), async () => {
    await assert.rejects(() => requestLocalCustomerLink(claimId), /could not be verified/);
  });
});

test("local link failures use fixed safe explanations and do not surface response payloads", () => {
  assert.match(localCustomerLinkFailure(new ClaimError(409, "local_customer_active_grant_exists", "raw")), /Revoke/);
  assert.match(localCustomerLinkFailure(new ClaimError(409, "local_customer_issuance_uncertain", "token-bearing raw detail")), /Refresh access history/);
  assert.doesNotMatch(localCustomerLinkFailure(new ClaimError(500, "internal", "secret-token")), /secret-token/);
});

test("only owner and admin roles may render the local link control", () => {
  assert.equal(canIssueLocalCustomerLink("owner"), true);
  assert.equal(canIssueLocalCustomerLink("admin"), true);
  for (const role of ["developer", "viewer", "unknown", undefined]) assert.equal(canIssueLocalCustomerLink(role), false);
});
