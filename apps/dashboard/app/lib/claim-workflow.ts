/** DTOs mirror claims/contracts.py and telephony/contracts.py. */
import type { Field, RequirementSpec } from "./claims";

/** Mirror condition_value for presentation; the API still authorizes each upload. */
export function documentRequirementApplies(form: { definition: { requirements?: RequirementSpec[] }; fields: Record<string, Field> }, id: string): boolean | null {
  const spec = form.definition.requirements?.find((item) => item.id === id && item.document_id);
  if (!spec) return null;
  if (!spec.applicable_when) return true;
  const field = form.fields[spec.applicable_when.field_id];
  if (!field || field.value === null || ["pending", "needs_correction", "not_applicable"].includes(field.status)) return null;
  return field.value === spec.applicable_when.equals;
}

export type ClaimStatus = "registered" | "scheduled" | "in_progress" | "awaiting_customer_confirmation" | "awaiting_documents" | "ready_for_review" | "completed" | "cancelled";
export type ClaimRecord = { claim_id: string; claim_reference: string; requester_name: string; claim_type: string; assistance_mode: "immediate" | "scheduled"; scheduled_at: string | null; timezone: string | null; status: ClaimStatus; revision: number; created_at: string; updated_at: string };
export type CallState = "queued" | "scheduled" | "preparing" | "ready" | "initiating" | "dialing" | "connected" | "ending" | "completed" | "busy" | "no_answer" | "failed" | "cancelled" | "uncertain";
export type CallRequest = { call_request_id: string; claim_id: string; claim_reference: string; agent_version_id: string; state: CallState; revision: number; scheduled_at: string; timezone: string; attempt_count: number; cancellation_requested: boolean; failure_code: string | null };

export function statusLabel(status: string): string {
  return status.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

export type ClaimSection = "form" | "requirements" | "review";
export function claimSection(value: unknown): ClaimSection {
  return value === "review" || value === "requirements" ? value : "form";
}
export function claimRecordHref(id: string, status: string): string {
  return `/claim-management/${id}${["completed", "cancelled"].includes(status) ? "?view=review" : ""}`;
}

export function reviewFieldDisplay(field: { value: unknown; status: string; managed_by_operator: boolean }) {
  return { value: field.managed_by_operator ? "Managed by your operator" : field.value === null ? "Not provided" : String(field.value), status: statusLabel(field.status) };
}

export function reviewMatchesCurrentSnapshot(review: { claim_revision: number; form_revision: number }, claim: { revision: number }, form: { form_revision: number }): boolean {
  return review.claim_revision === claim.revision && review.form_revision === form.form_revision;
}

/** Expired does not imply revoked; exchanged grants may have an existing session. */
export function grantAvailability(grant: { revoked: boolean; exchanged: boolean; expires_at: string }, now = Date.now()): string {
  if (grant.revoked) return "Revoked";
  const expiry = Date.parse(grant.expires_at);
  if (!Number.isFinite(expiry)) return "Expiration unavailable";
  if (expiry <= now) return "Expired";
  return grant.exchanged ? "Exchanged" : "Available";
}

/** Mirrors the existing business lifecycle; server readiness/attempt checks prevail. */
export function nextBusinessTransition(status: string): "ready_for_review" | "completed" | null {
  if (["in_progress", "awaiting_customer_confirmation", "awaiting_documents"].includes(status)) return "ready_for_review";
  return status === "ready_for_review" ? "completed" : null;
}

export function callCanReschedule(call: CallRequest): boolean {
  return ["queued", "scheduled"].includes(call.state) && call.attempt_count === 0 && !call.cancellation_requested;
}

export function callCanCancel(call: CallRequest): boolean {
  return !["completed", "busy", "no_answer", "failed", "cancelled"].includes(call.state) && !call.cancellation_requested;
}

export function scheduledInstant(localDateTime: string, timezone: string, now = Date.now()) {
  const date = new Date(localDateTime);
  if (!localDateTime || !Number.isFinite(date.getTime()) || date.getTime() <= now) throw new Error("Choose a future local date and time.");
  new Intl.DateTimeFormat("en", { timeZone: timezone });
  return { scheduled_at: date.toISOString(), timezone };
}

export type ModelBinding = { provider_key?: string; model?: string; params?: Record<string, unknown> };
export type ClaimAgentConfig = { require_knowledge?: boolean; llm?: ModelBinding; intelligence?: Record<string, unknown> & { models?: Record<string, unknown> & { primary?: ModelBinding } }; tools?: Array<{ tool_name: string; enabled: boolean; [key: string]: unknown }> };

export function effectiveClaimModel(version: ClaimAgentConfig): ModelBinding | undefined {
  return version.intelligence?.models?.primary ?? version.llm;
}

export function claimsAgentBindings(version: ClaimAgentConfig, provider: string, model: string, enabled: boolean) {
  const llm = { ...version.llm, provider_key: provider, model, params: version.llm?.params ?? {} };
  const tools = (version.tools ?? []).map((tool) => tool.tool_name === "propose_claim_fields" ? { ...tool, enabled } : tool);
  if (enabled && !tools.some((tool) => tool.tool_name === "propose_claim_fields")) tools.push({ tool_name: "propose_claim_fields", enabled: true });
  const policy = version.intelligence;
  return {
    llm, tools, require_knowledge: version.require_knowledge ?? false,
    ...(policy ? { intelligence: policy.models?.primary ? { ...policy, models: { ...policy.models, primary: { ...policy.models.primary, provider_key: provider, model } } } : policy } : {}),
  };
}
