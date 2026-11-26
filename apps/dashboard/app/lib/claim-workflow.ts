/** DTOs mirror claims/contracts.py and telephony/contracts.py. */
import type { Field, RequirementSpec } from "./claims";

/** Mirror form_engine.condition_value, including unknown controller state. */
export function claimConditionValue(condition: RequirementSpec["applicable_when"], fields: Record<string, Field>): boolean | null {
  if (!condition) return true;
  const field = fields[condition.field_id];
  if (!field || field.value === null || ["pending", "needs_correction", "not_applicable"].includes(field.status)) return null;
  return field.value === condition.equals;
}

/** Presentation guard; the API still authorizes each upload. */
export function documentRequirementApplies(form: { definition: { requirements?: RequirementSpec[] }; fields: Record<string, Field> }, id: string): boolean | null {
  const spec = form.definition.requirements?.find((item) => item.id === id && item.document_id);
  if (!spec) return null;
  return claimConditionValue(spec.applicable_when, form.fields);
}

export type ClaimStatus = "registered" | "scheduled" | "in_progress" | "awaiting_customer_confirmation" | "awaiting_documents" | "ready_for_review" | "completed" | "cancelled";
export type ClaimRecord = { claim_id: string; claim_reference: string; requester_name: string; claim_type: string; assistance_mode: "immediate" | "scheduled"; scheduled_at: string | null; timezone: string | null; status: ClaimStatus; revision: number; created_at: string; updated_at: string };
export type CallState = "queued" | "scheduled" | "preparing" | "ready" | "initiating" | "dialing" | "connected" | "ending" | "completed" | "busy" | "no_answer" | "failed" | "cancelled" | "uncertain";
export type CallRequest = { call_request_id: string; claim_id: string; claim_reference: string; agent_version_id: string; state: CallState; revision: number; scheduled_at: string; timezone: string; attempt_count: number; cancellation_requested: boolean; failure_code: string | null };

export function statusLabel(status: string): string {
  return status.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

/** The staff ClaimView contains the registered number; customer snapshots do not. */
export function maskedClaimRecipient(phone?: string): string | null {
  return phone && /^\+[1-9][0-9]{7,14}$/.test(phone) ? `•••• ${phone.slice(-4)}` : null;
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

/** Keep runtime binding and any intelligence primary override in sync. */
export function applyContextTokenLimits(
  binding: ModelBinding,
  models: Record<string, unknown>,
  maxInputTokens: number,
  maxOutputTokens: number,
) {
  if (!Number.isInteger(maxInputTokens) || maxInputTokens < 128 || maxInputTokens > 64000) {
    throw new Error("Maximum input estimate must be an integer from 128 to 64000.");
  }
  if (!Number.isInteger(maxOutputTokens) || maxOutputTokens < 1 || maxOutputTokens > 8192) {
    throw new Error("Maximum output tokens must be an integer from 1 to 8192.");
  }
  const withLimits = (model: ModelBinding): ModelBinding => ({
    ...model,
    params: { ...(model.params ?? {}), max_input_tokens: maxInputTokens, max_output_tokens: maxOutputTokens },
  });
  const primary = models.primary;
  const nextModels = primary && typeof primary === "object" && !Array.isArray(primary)
    ? { ...models, primary: withLimits(primary as ModelBinding) }
    : models;
  return { binding: withLimits(binding), models: nextModels };
}

/** Mirrors CallService.create; this filters choices, never assigns an agent. */
export function claimCallVersionEligible(version: ClaimAgentConfig & { status: string }): boolean {
  return version.status === "published" && !!version.tools?.some((tool) => tool.tool_name === "propose_claim_fields" && tool.enabled !== false);
}

export function claimCallBody(version: (ClaimAgentConfig & { id: string; status: string }) | undefined, revision: number, consent: string, reason: string, authorized: boolean, schedule?: { scheduled_at: string; timezone: string }) {
  if (!authorized) throw new Error("Confirm your authorization and recorded contact consent before requesting a call.");
  if (!version || !claimCallVersionEligible(version)) throw new Error("Choose a published version with the claims tool enabled.");
  if (!/^[A-Za-z0-9_.:-]{1,128}$/.test(consent)) throw new Error("Enter a valid contact-consent reference.");
  if (!reason.trim() || reason.length > 200) throw new Error("Enter a reason of 1 to 200 characters.");
  return { agent_version_id: version.id, expected_claim_revision: revision, consent_reference: consent, reason, retry_enabled: false, ...schedule };
}

export function callStateDetail(state: CallState): string {
  switch (state) {
    case "queued": return "Request accepted; waiting for worker preparation. No phone connection is confirmed.";
    case "scheduled": return "Request accepted for the scheduled time; no phone connection is confirmed.";
    case "preparing": return "The worker is preparing the selected published agent version.";
    case "ready": return "Preparation is complete; the phone has not connected yet.";
    case "initiating": return "Call initiation is being requested; connection is not yet confirmed.";
    case "dialing": return "Dialing the registered recipient; waiting for connection.";
    case "connected": return "The service reports a connected call.";
    case "ending": return "The call is ending; waiting for final server reconciliation.";
    case "completed": return "The call ended. This does not mean the claim is complete or submitted.";
    case "busy": return "The recipient was busy. Inspect request history before requesting another call.";
    case "no_answer": return "The recipient did not answer. Inspect request history before requesting another call.";
    case "failed": return "The request failed. Inspect the reported error before requesting another call.";
    case "cancelled": return "The call request was cancelled.";
    case "uncertain": return "The outcome is uncertain. Have an authorized operator investigate before making another request.";
  }
}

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
