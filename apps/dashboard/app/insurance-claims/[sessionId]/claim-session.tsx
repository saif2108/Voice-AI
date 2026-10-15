"use client";

import Link from "next/link";
import { ArrowLeft, Check, Circle, RotateCcw } from "lucide-react";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import DashboardShell from "../../components/dashboard-shell";
import {
  applyClaimFieldUpdate,
  confirmClaimFieldLocally,
  deriveRequirementStatus,
  editClaimField,
  initialClaimFields,
  parseClaimFieldUpdate,
  resolveClaimSuggestion,
  type RequirementSpec,
  type RequirementStatus,
} from "../claim-state";
import {
  claimStatusLabels,
  fieldStatusLabels,
  type ClaimStatus,
  type DemoClaim,
  type FieldKey,
  type FieldStatus,
} from "../demo-data";

type Tab = "form" | "requirements";

const claimStatusStyles: Record<ClaimStatus, string> = {
  "in-progress": "border-blue-200 bg-blue-50 text-blue-800",
  "awaiting-review": "border-amber-200 bg-amber-50 text-amber-800",
  completed: "border-emerald-200 bg-emerald-50 text-emerald-800",
};

const fieldStatusStyles: Record<FieldStatus, string> = {
  pending: "border-neutral-200 bg-neutral-50 text-neutral-700",
  awaiting_confirmation: "border-amber-200 bg-amber-50 text-amber-800",
  confirmed: "border-emerald-200 bg-emerald-50 text-emerald-800",
  needs_correction: "border-red-200 bg-red-50 text-red-700",
  not_applicable: "border-neutral-200 bg-neutral-50 text-neutral-700",
};

const requirements: Array<RequirementSpec & { title: string; detail: string }> = [
  { id: "identity", title: "Policy and claimant", detail: "Policy number and claimant name", fields: ["policyNumber", "claimantName"] },
  { id: "contact", title: "Contact details", detail: "A reachable phone number", fields: ["contactNumber"] },
  { id: "incident", title: "Incident information", detail: "Date, type, description, and location", fields: ["incidentDate", "incidentType", "incidentDescription", "incidentLocation"] },
  { id: "damage", title: "Damage estimate", detail: "An estimated amount in USD", fields: ["estimatedDamageAmount"] },
  { id: "other-party", title: "Other party details", detail: "Driver or other involved party", fields: ["otherPartyDetails"] },
  { id: "photos", title: "Damage photos", detail: "Photos of the affected vehicle", documentId: "damagePhotos" },
  { id: "report", title: "Police report", detail: "A report or reference when available", documentId: "policeReport" },
];

const requirementLabels: Record<RequirementStatus, string> = {
  completed: "Completed",
  pending: "Pending",
  awaiting_confirmation: "Awaiting confirmation",
};

// The future LiveKit adapter supplies raw messages through this boundary.
// Demo routes do not subscribe and continue to use local-only state.
export default function ClaimSession({ claim, voiceSessionId, subscribeToFieldUpdates }: {
  claim: DemoClaim;
  voiceSessionId?: string;
  subscribeToFieldUpdates?: (listener: (message: unknown) => void) => () => void;
}) {
  const [activeTab, setActiveTab] = useState<Tab>("form");
  const [fields, setFields] = useState(() => initialClaimFields(claim.fields));
  const formTab = useRef<HTMLButtonElement>(null);
  const requirementsTab = useRef<HTMLButtonElement>(null);
  const readOnly = claim.status === "completed";
  const changed = fields.some((field) => field.dirty);
  useEffect(() => {
    if (!voiceSessionId || !subscribeToFieldUpdates) return;
    return subscribeToFieldUpdates((message) => {
      const update = parseClaimFieldUpdate(message);
      if (update) setFields((current) => applyClaimFieldUpdate(current, update, voiceSessionId, claim.id));
    });
  }, [claim.id, subscribeToFieldUpdates, voiceSessionId]);

  const checklist = requirements.map((requirement) => ({
    ...requirement,
    status: deriveRequirementStatus(requirement, fields, claim.documents),
  }));
  const completeCount = checklist.filter((item) => item.status === "completed").length;
  const remaining = checklist.filter((item) => item.status !== "completed");

  function updateField(id: FieldKey, value: string) {
    setFields((current) => editClaimField(current, id, value));
  }

  function confirmField(id: FieldKey) {
    setFields((current) => confirmClaimFieldLocally(current, id));
  }

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const next: Tab = event.key === "Home" ? "form" : event.key === "End" ? "requirements"
      : activeTab === "form" ? "requirements" : "form";
    setActiveTab(next);
    (next === "form" ? formTab : requirementsTab).current?.focus();
  }

  return (
    <DashboardShell breadcrumb="Insurance Claims" showCreateAgent={false}>
      <div className="mx-auto w-full max-w-[1100px] px-4 py-6 sm:px-6 sm:py-9 lg:px-8">
        <Link href="/insurance-claims" className="inline-flex items-center gap-2 text-sm text-neutral-600 hover:text-neutral-950 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
          <ArrowLeft aria-hidden="true" className="h-4 w-4" /> Insurance Claims
        </Link>

        <div className="mt-5 flex flex-col gap-3 border-b border-neutral-200 pb-6 sm:flex-row sm:items-end sm:justify-between">
          <div className="min-w-0">
            <p className="text-xs font-medium uppercase tracking-wide text-neutral-500">Demo claim · {claim.reference}</p>
            <h1 className="mt-2 text-[25px] font-semibold tracking-[-0.04em] sm:text-[28px]">{claim.claimant}&apos;s claim</h1>
            <p className="mt-1 text-sm text-neutral-600">{claim.category} · Sample updated {claim.updated}</p>
          </div>
          <span className={`inline-flex w-fit rounded-full border px-3 py-1.5 text-xs font-medium ${claimStatusStyles[claim.status]}`}>
            {claimStatusLabels[claim.status]}
          </span>
        </div>

        <div className="mt-5 rounded-lg border border-neutral-200 bg-neutral-50 px-4 py-3 text-sm leading-6 text-neutral-700" role="note">
          {readOnly
            ? "Completed sample claim. This page is a read-only demo; no real claim or documents are stored here."
            : changed
              ? "Unsaved demo changes. Field edits and confirmations stay in this page only and reset when you leave or refresh."
              : "Demo session. Fields and requirements are sample data; changes on this page are not saved or sent to anyone."}
        </div>

        <div className="mt-7 grid gap-6 lg:grid-cols-[minmax(0,1fr)_240px] lg:items-start">
          <div className="min-w-0">
            <div role="tablist" aria-label="Claim session sections" className="flex gap-1 border-b border-neutral-200">
              <button ref={formTab} id="claim-form-tab" type="button" role="tab" aria-selected={activeTab === "form"}
                aria-controls="claim-form-panel" tabIndex={activeTab === "form" ? 0 : -1}
                onClick={() => setActiveTab("form")} onKeyDown={handleTabKeyDown}
                className={`min-h-11 border-b-2 px-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-neutral-950 ${activeTab === "form" ? "border-neutral-950 text-neutral-950" : "border-transparent text-neutral-500 hover:text-neutral-900"}`}>
                Claim Form
              </button>
              <button ref={requirementsTab} id="requirements-tab" type="button" role="tab" aria-selected={activeTab === "requirements"}
                aria-controls="requirements-panel" tabIndex={activeTab === "requirements" ? 0 : -1}
                onClick={() => setActiveTab("requirements")} onKeyDown={handleTabKeyDown}
                className={`min-h-11 border-b-2 px-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-neutral-950 ${activeTab === "requirements" ? "border-neutral-950 text-neutral-950" : "border-transparent text-neutral-500 hover:text-neutral-900"}`}>
                Requirements <span className="ml-1 text-xs text-neutral-500">{completeCount}/{checklist.length}</span>
              </button>
            </div>

            <section id="claim-form-panel" role="tabpanel" aria-labelledby="claim-form-tab" tabIndex={0} hidden={activeTab !== "form"} className="pt-6">
              <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-base font-semibold">Claim information</h2>
                  <p className="mt-1 text-sm text-neutral-500">Edit sample details to see field and checklist status update.</p>
                </div>
                {!readOnly && !voiceSessionId && changed && <button type="button" onClick={() => setFields(initialClaimFields(claim.fields))}
                  className="inline-flex items-center gap-2 rounded-md border border-neutral-300 px-3 py-2 text-xs font-medium hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
                  <RotateCcw aria-hidden="true" className="h-3.5 w-3.5" /> Reset demo
                </button>}
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                {fields.map((currentField) => {
                  const field = { ...claim.fields.find((item) => item.id === currentField.id)!, ...currentField };
                  const locked = readOnly || field.editable === false;
                  const inputClass = `mt-2 min-h-10 w-full min-w-0 rounded-md border border-neutral-300 px-3 py-2 text-sm text-neutral-950 focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-neutral-950 ${locked ? "bg-neutral-50" : "bg-white"}`;
                  return <div key={field.id} className={`min-w-0 rounded-lg border border-neutral-200 bg-white p-4 ${field.wide ? "sm:col-span-2" : ""}`}>
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <label htmlFor={`claim-${field.id}`} className="text-sm font-medium">{field.label}</label>
                      <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${fieldStatusStyles[field.status]}`}>{fieldStatusLabels[field.status]}</span>
                    </div>
                    {field.input === "textarea" ?
                      <textarea id={`claim-${field.id}`} value={field.value} onChange={(event) => updateField(field.id, event.target.value)}
                        readOnly={locked} rows={3} className={inputClass} />
                      : field.input === "select" ?
                        <select id={`claim-${field.id}`} value={field.value} onChange={(event) => updateField(field.id, event.target.value)}
                          disabled={locked} className={inputClass}>
                          <option value="Vehicle collision">Vehicle collision</option>
                          <option value="Vehicle theft">Vehicle theft</option>
                          <option value="Weather damage">Weather damage</option>
                        </select>
                        : <input id={`claim-${field.id}`} type={field.input} value={field.value} onChange={(event) => updateField(field.id, event.target.value)}
                          readOnly={locked} min={field.input === "number" ? "0" : undefined} step={field.input === "number" ? "0.01" : undefined}
                          className={inputClass} />}
                    {field.editable === false && <p className="mt-2 text-xs text-neutral-500">Reference only in this demo.</p>}
                    {field.suggestion && <div className="mt-3 rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-950" role="status">
                      <p className="font-medium">Agent update available. Your unsaved edit has been kept.</p>
                      <p className="mt-1 break-words">Suggested value: {field.suggestion.value ?? "Not applicable"} · {fieldStatusLabels[field.suggestion.status]}</p>
                      <div className="mt-2 flex flex-wrap gap-2">
                        <button type="button" onClick={() => setFields((current) => resolveClaimSuggestion(current, field.id, true))}
                          className="rounded-md border border-amber-500 px-2 py-1 font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">Use suggestion</button>
                        <button type="button" onClick={() => setFields((current) => resolveClaimSuggestion(current, field.id, false))}
                          className="rounded-md border border-amber-500 px-2 py-1 font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">Keep my edit</button>
                      </div>
                    </div>}
                    {!readOnly && field.editable !== false && field.status === "awaiting_confirmation" && field.value.trim() &&
                      <button type="button" onClick={() => confirmField(field.id)}
                        className="mt-3 inline-flex min-h-9 items-center gap-1.5 rounded-md border border-neutral-300 px-3 text-xs font-medium hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
                        <Check aria-hidden="true" className="h-3.5 w-3.5" /> Confirm in demo
                      </button>}
                  </div>;
                })}
              </div>

              <section aria-labelledby="documents-heading" className="mt-5 rounded-lg border border-neutral-200 bg-white p-4 sm:p-5">
                <h3 id="documents-heading" className="text-sm font-semibold">Supporting documents</h3>
                <p className="mt-1 text-xs text-neutral-500">Sample document checklist. Upload is not available in this demo.</p>
                <ul className="mt-4 divide-y divide-neutral-100">
                  {claim.documents.map((document) => <li key={document.id} className="flex flex-wrap items-center justify-between gap-2 py-3 text-sm">
                    <span><span className="font-medium">{document.label}</span><span className="ml-2 text-neutral-500">{document.detail}</span></span>
                    <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${fieldStatusStyles[document.status]}`}>{fieldStatusLabels[document.status]}</span>
                  </li>)}
                </ul>
              </section>
            </section>

            <section id="requirements-panel" role="tabpanel" aria-labelledby="requirements-tab" tabIndex={0} hidden={activeTab !== "requirements"} className="pt-6">
              <h2 className="text-base font-semibold">Requirements checklist</h2>
              <p className="mt-1 text-sm text-neutral-500">Based on the sample claim fields and documents shown here.</p>
              <div className="mt-5 rounded-lg border border-neutral-200 bg-white p-4 sm:p-5">
                <label htmlFor="claim-progress" className="text-sm font-medium">{completeCount} of {checklist.length} requirements completed</label>
                <progress id="claim-progress" value={completeCount} max={checklist.length} className="mt-3 block h-2 w-full accent-neutral-950" />
                <p className="mt-2 text-xs text-neutral-500" aria-live="polite">{remaining.length === 0 ? "All sample requirements are complete." : `${remaining.length} ${remaining.length === 1 ? "item remains" : "items remain"} incomplete.`}</p>
              </div>
              <ul className="mt-4 space-y-3">
                {checklist.map((item) => <li key={item.id} className="flex min-w-0 items-start gap-3 rounded-lg border border-neutral-200 bg-white p-4">
                  <span className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${item.status === "completed" ? "bg-emerald-100 text-emerald-800" : "bg-neutral-100 text-neutral-500"}`}>
                    {item.status === "completed" ? <Check aria-hidden="true" className="h-3.5 w-3.5" /> : <Circle aria-hidden="true" className="h-3.5 w-3.5" />}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <h3 className="text-sm font-medium">{item.title}</h3>
                      <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${item.status === "completed" ? fieldStatusStyles.confirmed : fieldStatusStyles[item.status]}`}>
                        {requirementLabels[item.status]}
                      </span>
                    </div>
                    <p className="mt-1 text-xs text-neutral-500">{item.detail}</p>
                  </div>
                </li>)}
              </ul>
            </section>
          </div>

          <aside aria-label="Claim progress summary" className="rounded-lg border border-neutral-200 bg-neutral-50 p-4 lg:sticky lg:top-5">
            <h2 className="text-sm font-semibold">Still needed</h2>
            {remaining.length === 0 ? <p className="mt-2 text-xs leading-5 text-neutral-600">All sample requirements are complete.</p> :
              <ul className="mt-3 space-y-2 text-xs leading-5 text-neutral-600">
                {remaining.map((item) => <li key={item.id} className="flex items-start gap-2"><Circle aria-hidden="true" className="mt-1 h-3 w-3 shrink-0" />{item.title} · {requirementLabels[item.status]}</li>)}
              </ul>}
            <p className="mt-4 border-t border-neutral-200 pt-3 text-xs leading-5 text-neutral-500">This preview does not submit or save a claim.</p>
          </aside>
        </div>
      </div>
    </DashboardShell>
  );
}
