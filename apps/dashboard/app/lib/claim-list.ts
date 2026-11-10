import type { ClaimStatus } from "./claim-workflow";

export const CLAIM_PAGE_SIZE = 20;
export const CLAIM_STATUSES = [
  "registered", "scheduled", "in_progress", "awaiting_customer_confirmation",
  "awaiting_documents", "ready_for_review", "completed", "cancelled",
] as const satisfies readonly ClaimStatus[];

export type ClaimListQuery = { q: string; status: ClaimStatus | ""; offset: number };

export function applyClaimFilters(q: string, status: ClaimListQuery["status"]): ClaimListQuery {
  return { q: q.slice(0, 200), status, offset: 0 };
}

export function claimListPage(query: ClaimListQuery, direction: "previous" | "next"): ClaimListQuery {
  return { ...query, offset: Math.max(0, query.offset + (direction === "next" ? CLAIM_PAGE_SIZE : -CLAIM_PAGE_SIZE)) };
}

export function claimListPath(query: ClaimListQuery): string {
  const params = new URLSearchParams({ limit: String(CLAIM_PAGE_SIZE), offset: String(query.offset) });
  if (query.q) params.set("q", query.q);
  if (query.status) params.set("status", query.status);
  return `/claims?${params}`;
}
