import type { Value, Field } from "./claims-state";
export { newDraft, reconcileDraft, eventDecision } from "./claims-state";
export type { Value, Field, Draft } from "./claims-state";
import { API_BASE_URL, projectApiPath } from "./api";
import { claimEventSequence } from "./claims-state";

export type Spec = { id: string; label: string; type: string; customer_editable: boolean; required: boolean; confirmation_required: boolean; confirmation_sources?: string[]; format?: string | null; max_length?: number; allowed_values: string[]; allow_not_applicable: boolean; applicable_when: { field_id: string; equals: Value } | null };
export type RequirementSpec = { id: string; document_id?: string | null; applicable_when: { field_id: string; equals: Value } | null };
export type DomainSnapshot = {
  claim: { claim_id: string; claim_reference: string; status: string; revision: number; contact_phone?: string };
  form: { form_revision: number; schema_version: number; fields: Record<string, Field>; definition: { fields: Spec[]; requirements?: RequirementSpec[] }; requirements: { id: string; label: string; kind: string; status: string }[]; progress: { completed: number; total: number; percent: number; ready_for_review: boolean; blockers: string[] } };
};
export type Snapshot = DomainSnapshot & {
  watermark: number;
  permissions?: { can_edit: boolean; can_attest: boolean; read_only_reason: string | null };
  attestations?: { field_id: string; field_revision: number }[];
  calls?: { state: string; scheduled_at: string }[];
};
export class ClaimError extends Error {
  status: number;
  code: string;
  snapshot?: DomainSnapshot;
  reason?: string;
  retryable?: boolean;
  constructor(status: number, code: string, message: string, snapshot?: DomainSnapshot, metadata?: { reason?: string; retryable?: boolean }) { super(message); this.status = status; this.code = code; this.snapshot = snapshot; this.reason = metadata?.reason; this.retryable = metadata?.retryable; }
}

export function csrf(): string {
  return document.cookie.split("; ").find((entry) => entry.startsWith("xymphony_claim_csrf="))?.split("=")[1] ?? "";
}

export async function claimResponse(url: string, init?: RequestInit, customer = false): Promise<Response> {
  const headers = new Headers(init?.headers);
  if (init?.body && !headers.has("Content-Type") && typeof init.body === "string") headers.set("Content-Type", "application/json");
  if (customer && init?.method && init.method !== "GET") headers.set("X-CSRF-Token", csrf());
  if (!customer) {
    const token = localStorage.getItem("xymphony_access_token");
    if (token) headers.set("Authorization", `Bearer ${token}`);
  }
  // Bound ordinary requests so a stalled connection releases workspace guards.
  // A timeout is ambiguous: callers retain the original mutation receipt.
  // SSE has its own long-lived connection/cancellation lifecycle below.
  const deadline = AbortSignal.timeout(30_000);
  const signal = init?.signal ? AbortSignal.any([init.signal, deadline]) : deadline;
  let response: Response;
  try {
    response = await fetch(url, { ...init, signal, headers, credentials: "same-origin", cache: "no-store" });
  } catch (caught) {
    if (deadline.aborted && !init?.signal?.aborted) throw new Error("The claims request timed out. Its result may be unknown; retry the same operation or refresh saved state.");
    throw caught;
  }
  if (!response.ok) {
    const raw = await response.json().catch(() => ({}));
    const body = raw && typeof raw === "object" ? raw : {};
    const errors: unknown = body.details?.errors ?? body.detail;
    const validation = Array.isArray(errors) ? errors.flatMap((item: unknown) => {
      if (!item || typeof item !== "object") return [];
      const entry = item as { loc?: unknown; msg?: unknown };
      const field = Array.isArray(entry.loc) ? entry.loc.filter((part) => part !== "body" && part !== "query" && (typeof part === "string" || typeof part === "number")).join(".") : "";
      return [`${field || "Request"}: ${typeof entry.msg === "string" ? entry.msg : "Invalid value"}`];
    }).join("; ") : "";
    throw new ClaimError(response.status, body.code ?? "request_failed", validation || body.message || `Request failed (${response.status}).`, body.details?.snapshot, { reason: typeof body.reason === "string" ? body.reason : undefined, retryable: typeof body.retryable === "boolean" ? body.retryable : undefined });
  }
  return response;
}

export async function claimRequest<T>(url: string, init?: RequestInit, customer = false): Promise<T> {
  const response = await claimResponse(url, init, customer);
  return response.status === 204 ? undefined as T : await response.json() as T;
}

export async function claimFile(url: string, customer = false, signal?: AbortSignal): Promise<Blob> {
  return (await claimResponse(url, { signal }, customer)).blob();
}

export function claimBase(claimId?: string): string {
  return claimId ? `${API_BASE_URL}${projectApiPath(`/claims/${claimId}`)}` : "/v1/customer/claim";
}

export async function watchClaim(url: string, cursor: number, signal: AbortSignal, onEvent: (sequence: number) => void, onReset: () => void, customer: boolean, expectedClaimId?: string): Promise<void> {
  const headers = new Headers({ "Last-Event-ID": String(cursor) });
  if (!customer) headers.set("Authorization", `Bearer ${localStorage.getItem("xymphony_access_token") ?? ""}`);
  const response = await fetch(url, { headers, signal, credentials: "same-origin", cache: "no-store" });
  if (!response.ok) throw new ClaimError(response.status, "claim_stream_failed", "Live updates are disconnected");
  const reader = response.body?.getReader();
  if (!reader) throw new Error("Streaming is unavailable");
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (!signal.aborted) {
      const item = await reader.read();
      if (item.done) return;
      buffer = (buffer + decoder.decode(item.value, { stream: true })).replace(/\r\n/g, "\n");
      let boundary: number;
      while ((boundary = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, boundary); buffer = buffer.slice(boundary + 2);
        const lines = frame.split("\n");
        const type = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
        if (type === "access-expired") throw new ClaimError(401, "customer_access_invalid", "Access expired. Request a new link.");
        if (type === "resync") { onReset(); return; }
        const data = lines.filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trimStart()).join("\n");
        if (data && type === "claim") {
          const sequence = claimEventSequence(JSON.parse(data), expectedClaimId);
          if (sequence !== null) onEvent(sequence);
        }
      }
    }
  } finally { await reader.cancel().catch(() => {}); }
}
