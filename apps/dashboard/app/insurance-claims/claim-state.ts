// Provisional frontend boundary. Person 1 must confirm the shared event payload before wiring LiveKit.
export const fieldIds = [
  "policyNumber", "claimantName", "contactNumber", "incidentDate", "incidentType",
  "incidentDescription", "incidentLocation", "estimatedDamageAmount", "otherPartyDetails",
] as const;

export type FieldKey = (typeof fieldIds)[number];
export type FieldValue = string | null; // Dates are ISO strings; monetary amounts are decimal strings.
export type FieldStatus = "pending" | "awaiting_confirmation" | "confirmed" | "needs_correction" | "not_applicable";
export type FieldAction = "proposed" | "confirmed" | "corrected" | "marked_not_applicable";

export type ClaimFieldUpdate = {
  type: "ClaimFieldUpdated";
  claim_schema_version: 1;
  session_id: string;
  claim_id: string;
  turn_id: string;
  sequence: number;
  field_id: FieldKey;
  value: FieldValue;
  status: FieldStatus;
  action: FieldAction;
  field_revision: number;
};

// Scripted, fictional events used only by the local demo. This is not a
// runtime event source or a contract for persisted claim sessions.
const demoSessionId = "33333333-3333-4333-8333-333333333333";
const demoAgentUpdateFixtures = [
  {
    turn_id: "44444444-4444-4444-8444-444444444441",
    field_id: "contactNumber",
    value: "+1 202-555-0147",
  },
  {
    turn_id: "44444444-4444-4444-8444-444444444442",
    field_id: "incidentDate",
    value: "2026-10-14",
  },
  {
    turn_id: "44444444-4444-4444-8444-444444444443",
    field_id: "incidentLocation",
    value: "Fictional Oak Street & 2nd Avenue",
  },
] as const;

export const demoAgentUpdateCount = demoAgentUpdateFixtures.length;

export type ClaimFieldState = {
  id: FieldKey;
  value: string;
  status: FieldStatus;
  revision: number;
  dirty: boolean;
  suggestion: ClaimFieldUpdate | null;
};

export type RequirementSpec =
  | { id: string; fields: readonly FieldKey[]; documentId?: never }
  | { id: string; documentId: string; fields?: never };
export type RequirementStatus = "completed" | "pending" | "awaiting_confirmation";
export type ClaimReviewReadiness = {
  ready: boolean;
  incomplete: Array<{ id: string; status: RequirementStatus }>;
};

const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const statuses: readonly FieldStatus[] = ["pending", "awaiting_confirmation", "confirmed", "needs_correction", "not_applicable"];
const actions: readonly FieldAction[] = ["proposed", "confirmed", "corrected", "marked_not_applicable"];
const incidentTypes = ["Vehicle collision", "Vehicle theft", "Weather damage"];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function validValue(field: FieldKey, value: unknown, status: FieldStatus): value is FieldValue {
  if (value === null) return status === "pending" || status === "needs_correction" || status === "not_applicable";
  if (typeof value !== "string" || value.length > 4000 || !value.trim() || status === "not_applicable") return false;
  if (field === "estimatedDamageAmount") return /^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/.test(value);
  if (field === "incidentDate") {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    const date = new Date(`${value}T00:00:00Z`);
    return !Number.isNaN(date.getTime()) && date.toISOString().slice(0, 10) === value;
  }
  if (field === "incidentType") return incidentTypes.includes(value);
  return true;
}

export function parseClaimFieldUpdate(input: unknown): ClaimFieldUpdate | null {
  if (!isRecord(input) || input.type !== "ClaimFieldUpdated" || input.claim_schema_version !== 1) return null;
  if (typeof input.session_id !== "string" || !uuid.test(input.session_id)) return null;
  if (typeof input.claim_id !== "string" || !input.claim_id.trim() || input.claim_id.length > 128) return null;
  if (typeof input.turn_id !== "string" || !uuid.test(input.turn_id)) return null;
  if (typeof input.sequence !== "number" || !Number.isSafeInteger(input.sequence) || input.sequence < 1) return null;
  if (typeof input.field_id !== "string" || !fieldIds.includes(input.field_id as FieldKey)) return null;
  if (typeof input.status !== "string" || !statuses.includes(input.status as FieldStatus)) return null;
  if (typeof input.action !== "string" || !actions.includes(input.action as FieldAction)) return null;
  if (typeof input.field_revision !== "number" || !Number.isSafeInteger(input.field_revision) || input.field_revision < 1) return null;
  const status = input.status as FieldStatus;
  const action = input.action as FieldAction;
  if ((action === "proposed" && status !== "awaiting_confirmation")
    || (action === "confirmed" && status !== "confirmed")
    || (action === "corrected" && !["awaiting_confirmation", "needs_correction", "pending"].includes(status))
    || (action === "marked_not_applicable" && status !== "not_applicable")) return null;
  if (!validValue(input.field_id as FieldKey, input.value, status)) return null;
  if (action === "marked_not_applicable" && input.value !== null) return null;
  return input as ClaimFieldUpdate;
}

export function initialClaimFields(fields: readonly { id: FieldKey; value: string; status: FieldStatus }[]): ClaimFieldState[] {
  return fields.map((field) => ({ id: field.id, value: field.value, status: field.status, revision: 0, dirty: false, suggestion: null }));
}

export function editClaimField(fields: ClaimFieldState[], id: FieldKey, value: string): ClaimFieldState[] {
  return fields.map((field) => field.id === id
    ? { ...field, value, status: value.trim() ? "awaiting_confirmation" : "pending", dirty: true }
    : field);
}

export function confirmClaimFieldLocally(fields: ClaimFieldState[], id: FieldKey): ClaimFieldState[] {
  return fields.map((field) => field.id === id && field.value.trim() && field.status === "awaiting_confirmation"
    ? { ...field, status: "confirmed", dirty: true }
    : field);
}

export function applyClaimFieldUpdate(
  fields: ClaimFieldState[], update: ClaimFieldUpdate, sessionId: string, claimId: string,
): ClaimFieldState[] {
  if (update.session_id !== sessionId || update.claim_id !== claimId) return fields;
  if (!fields.some((field) => field.id === update.field_id && update.field_revision > field.revision)) return fields;
  return fields.map((field) => {
    if (field.id !== update.field_id || update.field_revision <= field.revision) return field;
    if (field.dirty) {
      return { ...field, revision: update.field_revision, suggestion: update };
    }
    return { ...field, value: update.value ?? "", status: update.status, revision: update.field_revision, suggestion: null };
  });
}

export function applyNextDemoAgentUpdate(
  fields: ClaimFieldState[],
  step: number,
  claimId: string,
): { fields: ClaimFieldState[]; handled: boolean; update: ClaimFieldUpdate | null } {
  const fixture = demoAgentUpdateFixtures[step];
  if (!fixture) return { fields, handled: false, update: null };

  const update = parseClaimFieldUpdate({
    type: "ClaimFieldUpdated",
    claim_schema_version: 1,
    session_id: demoSessionId,
    claim_id: claimId,
    turn_id: fixture.turn_id,
    sequence: step + 1,
    field_id: fixture.field_id,
    value: fixture.value,
    status: "awaiting_confirmation",
    action: "proposed",
    field_revision: 1,
  });
  if (!update) return { fields, handled: false, update: null };

  const nextFields = applyClaimFieldUpdate(fields, update, demoSessionId, claimId);
  return { fields: nextFields, handled: nextFields !== fields, update };
}

export function resolveClaimSuggestion(fields: ClaimFieldState[], id: FieldKey, accept: boolean): ClaimFieldState[] {
  return fields.map((field) => {
    if (field.id !== id || !field.suggestion) return field;
    return accept
      ? { ...field, value: field.suggestion.value ?? "", status: field.suggestion.status, dirty: false, suggestion: null }
      : { ...field, suggestion: null };
  });
}

export function deriveRequirementStatus(
  requirement: RequirementSpec,
  fields: readonly ClaimFieldState[],
  documents: readonly { id: string; status: "confirmed" | "pending" }[],
): RequirementStatus {
  if (requirement.documentId) {
    return documents.find((document) => document.id === requirement.documentId)?.status === "confirmed" ? "completed" : "pending";
  }
  const requiredFields = requirement.fields ?? [];
  if (requiredFields.length === 0) return "pending";
  const requiredStates = requiredFields.map((id) => fields.find((field) => field.id === id));
  if (requiredStates.every((field) => field && (field.status === "not_applicable" || (field.status === "confirmed" && field.value.trim())))) return "completed";
  if (requiredStates.some((field) => !field || field.status === "pending" || field.status === "needs_correction"
    || (field.status === "confirmed" && !field.value.trim()))) return "pending";
  return "awaiting_confirmation";
}

export function deriveClaimReviewReadiness(
  requirements: readonly RequirementSpec[],
  fields: readonly ClaimFieldState[],
  documents: readonly { id: string; status: "confirmed" | "pending" }[],
): ClaimReviewReadiness {
  const statuses = requirements.map((requirement) => ({
    id: requirement.id,
    status: deriveRequirementStatus(requirement, fields, documents),
  }));
  const incomplete = statuses.filter((requirement) => requirement.status !== "completed");
  return { ready: incomplete.length === 0, incomplete };
}
