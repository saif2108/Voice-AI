import type { FieldKey, FieldStatus } from "./claim-state";
export type { FieldKey, FieldStatus } from "./claim-state";
export type ClaimStatus = "in-progress" | "awaiting-review" | "completed";

export type DemoField = {
  id: FieldKey;
  label: string;
  value: string;
  status: FieldStatus;
  input: "text" | "tel" | "date" | "number" | "textarea" | "select";
  wide?: boolean;
  editable?: boolean;
};

export type DemoDocument = {
  id: string;
  label: string;
  detail: string;
  status: "confirmed" | "pending";
};

export type DemoClaim = {
  id: string;
  reference: string;
  claimant: string;
  category: string;
  updated: string;
  status: ClaimStatus;
  fields: DemoField[];
  documents: DemoDocument[];
};

const sampleFields: DemoField[] = [
  { id: "policyNumber", label: "Policy number", value: "AUTO-48271", status: "confirmed", input: "text", editable: false },
  { id: "claimantName", label: "Claimant name", value: "Avery Patel", status: "confirmed", input: "text" },
  { id: "contactNumber", label: "Contact number", value: "+1 415 555 0128", status: "awaiting_confirmation", input: "tel" },
  { id: "incidentDate", label: "Incident date", value: "2026-10-11", status: "confirmed", input: "date" },
  { id: "incidentType", label: "Incident type", value: "Vehicle collision", status: "confirmed", input: "select" },
  { id: "incidentDescription", label: "Incident description", value: "Another vehicle struck the rear bumper while I was stopped at a traffic light.", status: "awaiting_confirmation", input: "textarea", wide: true },
  { id: "incidentLocation", label: "Incident location", value: "Main Street near 4th Avenue", status: "needs_correction", input: "text", wide: true },
  { id: "estimatedDamageAmount", label: "Estimated damage amount (USD)", value: "2450", status: "pending", input: "number" },
  { id: "otherPartyDetails", label: "Other party details", value: "Driver: Jordan Lee. Vehicle registration still to be confirmed.", status: "pending", input: "textarea", wide: true },
];

function makeClaim(
  summary: Omit<DemoClaim, "fields" | "documents">,
  values: Partial<Record<FieldKey, string>> = {},
  statuses: Partial<Record<FieldKey, FieldStatus>> = {},
  policeReport: DemoDocument["status"] = "pending",
): DemoClaim {
  return {
    ...summary,
    fields: sampleFields.map((field) => ({
      ...field,
      value: values[field.id] ?? field.value,
      status: statuses[field.id] ?? field.status,
    })),
    documents: [
      { id: "damagePhotos", label: "Damage photos", detail: "Two sample photos noted", status: "confirmed" },
      { id: "policeReport", label: "Police report", detail: policeReport === "confirmed" ? "Sample report noted" : "Still required", status: policeReport },
    ],
  };
}

export const demoClaims: DemoClaim[] = [
  makeClaim({ id: "demo-claim-1042", reference: "CLM-1042", claimant: "Avery Patel", category: "Auto collision", updated: "Oct 14, 2026", status: "in-progress" }),
  makeClaim(
    { id: "demo-claim-1038", reference: "CLM-1038", claimant: "Morgan Rivera", category: "Auto collision", updated: "Oct 13, 2026", status: "awaiting-review" },
    { claimantName: "Morgan Rivera", policyNumber: "AUTO-41690", incidentDate: "2026-10-09", contactNumber: "+1 415 555 0164", incidentLocation: "Oak Avenue at 2nd Street" },
    { contactNumber: "awaiting_confirmation", incidentDescription: "confirmed", incidentLocation: "confirmed", estimatedDamageAmount: "confirmed", otherPartyDetails: "confirmed" },
    "confirmed",
  ),
  makeClaim(
    { id: "demo-claim-1021", reference: "CLM-1021", claimant: "Samira Chen", category: "Auto collision", updated: "Oct 10, 2026", status: "completed" },
    { claimantName: "Samira Chen", policyNumber: "AUTO-38420", incidentDate: "2026-10-03", contactNumber: "+1 415 555 0191", incidentLocation: "Market Street at 8th Street", estimatedDamageAmount: "1830" },
    { contactNumber: "confirmed", incidentDescription: "confirmed", incidentLocation: "confirmed", estimatedDamageAmount: "confirmed", otherPartyDetails: "confirmed" },
    "confirmed",
  ),
];

export const claimStatusLabels: Record<ClaimStatus, string> = {
  "in-progress": "In progress",
  "awaiting-review": "Awaiting review",
  completed: "Completed",
};

export const fieldStatusLabels: Record<FieldStatus, string> = {
  pending: "Pending",
  awaiting_confirmation: "Awaiting confirmation",
  confirmed: "Confirmed",
  needs_correction: "Needs correction",
  not_applicable: "Not applicable",
};
