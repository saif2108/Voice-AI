import assert from "node:assert/strict";
import test from "node:test";
import { applyClaimFilters, claimListPage, claimListPath, CLAIM_STATUSES } from "./claim-list.ts";

test("applying or clearing filters resets pagination", () => {
  const later = claimListPage(applyClaimFilters("old", "registered"), "next");
  assert.equal(later.offset, 20);
  assert.deepEqual(applyClaimFilters("new", "completed"), { q: "new", status: "completed", offset: 0 });
  assert.deepEqual(applyClaimFilters("", ""), { q: "", status: "", offset: 0 });
});

test("pagination preserves applied filters and clamps Previous at the first page", () => {
  const first = applyClaimFilters("Jane", "awaiting_documents");
  const second = claimListPage(first, "next");
  assert.deepEqual(second, { ...first, offset: 20 });
  assert.deepEqual(claimListPage(second, "previous"), first);
  assert.deepEqual(claimListPage(first, "previous"), first);
  assert.equal(first.offset, 0);
});

test("search encodes literal punctuation, whitespace and Unicode without injecting query parameters", () => {
  const q = "  CLM/%_ + &status=cancelled?# नमस्ते  ";
  const query = claimListPage(applyClaimFilters(q, "registered"), "next");
  const url = new URL(claimListPath(query), "https://example.test");
  assert.equal(url.pathname, "/claims");
  assert.equal(url.searchParams.get("q"), q);
  assert.deepEqual([...url.searchParams], [["limit", "20"], ["offset", "20"], ["q", q], ["status", "registered"]]);
  assert.equal(url.hash, "");
});

test("empty filters are omitted, query is bounded, and every existing status is supported", () => {
  assert.equal(claimListPath(applyClaimFilters("", "")), "/claims?limit=20&offset=0");
  assert.equal(applyClaimFilters("a".repeat(201), "").q.length, 200);
  for (const status of CLAIM_STATUSES) {
    assert.equal(new URL(claimListPath(applyClaimFilters("", status)), "https://example.test").searchParams.get("status"), status);
  }
  assert.equal(CLAIM_STATUSES.length, 8);
});
