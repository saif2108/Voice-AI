import type { Value, Field } from "./claims-state";
export { newDraft, reconcileDraft, eventDecision } from "./claims-state";
export type { Value, Field, Draft } from "./claims-state";
import { API_BASE_URL, projectApiPath } from "./api";

export type Spec = { id: string; label: string; type: string; customer_editable: boolean; required: boolean; confirmation_required: boolean; allowed_values: string[]; allow_not_applicable: boolean; applicable_when: { field_id: string; equals: Value } | null };
export type Snapshot = {
  claim: { claim_id: string; claim_reference: string; status: string; revision: number };
  form: { form_revision: number; schema_version: number; fields: Record<string, Field>; definition: { fields: Spec[] }; requirements: { id: string; label: string; kind: string; status: string }[]; progress: { completed: number; total: number; percent: number; ready_for_review: boolean; blockers: string[] } };
  watermark: number;
  permissions?: { can_edit: boolean; can_attest: boolean; read_only_reason: string | null };
  attestations?: { field_id: string; field_revision: number }[];
  calls?: { state: string; scheduled_at: string }[];
};
export class ClaimError extends Error {
  constructor(public status: number, public code: string, message: string, public snapshot?: Snapshot) { super(message); }
}

export function csrf(): string {
  return document.cookie.split("; ").find((entry) => entry.startsWith("xymphony_claim_csrf="))?.split("=")[1] ?? "";
}

export async function claimRequest<T>(url: string, init?: RequestInit, customer = false): Promise<T> {
  const headers = new Headers(init?.headers);
  if (init?.body && !headers.has("Content-Type") && typeof init.body === "string") headers.set("Content-Type", "application/json");
  if (customer && init?.method && init.method !== "GET") headers.set("X-CSRF-Token", csrf());
  if (!customer) {
    const token = localStorage.getItem("xymphony_access_token");
    if (token) headers.set("Authorization", `Bearer ${token}`);
  }
  const response = await fetch(url, { ...init, headers, credentials: "same-origin", cache: "no-store" });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new ClaimError(response.status, body.code ?? "request_failed", body.message ?? "Request failed", body.details?.snapshot);
  }
  return response.status === 204 ? undefined as T : await response.json() as T;
}

export function claimBase(claimId?: string): string {
  return claimId ? `${API_BASE_URL}${projectApiPath(`/claims/${claimId}`)}` : "/v1/customer/claim";
}

export async function watchClaim(url: string, cursor: number, signal: AbortSignal, onEvent: (sequence: number) => void, onReset: () => void, customer: boolean): Promise<void> {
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
      buffer += decoder.decode(item.value, { stream: true }).replace(/\r\n/g, "\n");
      let boundary: number;
      while ((boundary = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, boundary); buffer = buffer.slice(boundary + 2);
        if (frame.includes("event: access-expired")) throw new ClaimError(401, "customer_access_invalid", "Access expired. Request a new link.");
        if (frame.includes("event: resync")) { onReset(); return; }
        const data = frame.split("\n").find((line) => line.startsWith("data: "));
        if (data && frame.includes("event: claim")) {
          const event = JSON.parse(data.slice(6));
          if (event.type === "ClaimChanged" && event.event_contract_version === 1) onEvent(event.sequence);
        }
      }
    }
  } finally { await reader.cancel().catch(() => {}); }
}
