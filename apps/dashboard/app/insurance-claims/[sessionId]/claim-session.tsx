"use client";

import Link from "next/link";
import { ArrowLeft, Check, Circle, Download, Printer, RotateCcw } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from "react";
import DashboardShell from "../../components/dashboard-shell";
import {
  applyNextDemoAgentUpdate,
  applyClaimFieldUpdate,
  confirmClaimFieldLocally,
  deriveClaimReviewReadiness,
  deriveRequirementStatus,
  editClaimField,
  initialClaimFields,
  parseClaimFieldUpdate,
  resolveClaimSuggestion,
  demoAgentUpdateCount,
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
import { generateClaimFormPdf, prepareClaimPdfData } from "../claim-pdf";

type Tab = "form" | "requirements" | "review";
type DemoConversationStatus = "idle" | "running" | "stopped" | "completed";
const demoConversationDelayMs = 1100;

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
export default function ClaimSession({ claim, voiceSessionId, subscribeToFieldUpdates, isDemo = false, initialTab = "form" }: {
  claim: DemoClaim;
  voiceSessionId?: string;
  subscribeToFieldUpdates?: (listener: (message: unknown) => void) => () => void;
  isDemo?: boolean;
  initialTab?: Tab;
}) {
  const [activeTab, setActiveTab] = useState<Tab>(initialTab);
  const [sessionState, setSessionState] = useState(() => ({ fields: initialClaimFields(claim.fields), demoUpdateStep: 0, demoFinalized: false }));
  const [demoConversation, setDemoConversation] = useState<{ status: DemoConversationStatus; message: string }>({ status: "idle", message: "" });
  const sessionStateRef = useRef(sessionState);
  const demoTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const pdfUrlTimers = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  const demoRun = useRef(0);
  const { fields, demoUpdateStep } = sessionState;
  const formTab = useRef<HTMLButtonElement>(null);
  const requirementsTab = useRef<HTMLButtonElement>(null);
  const reviewTab = useRef<HTMLButtonElement>(null);
  const readOnly = claim.status === "completed";
  const changed = fields.some((field) => field.dirty);
  const updateSessionState = useCallback((updater: (current: typeof sessionState) => typeof sessionState) => {
    const current = sessionStateRef.current;
    let next = updater(current);
    if (current.demoFinalized && next.fields !== current.fields) next = { ...next, demoFinalized: false };
    sessionStateRef.current = next;
    setSessionState(next);
  }, []);

  useEffect(() => () => {
    demoRun.current += 1;
    if (demoTimer.current) clearTimeout(demoTimer.current);
    demoTimer.current = null;
    for (const [url, timer] of pdfUrlTimers.current) {
      clearTimeout(timer);
      URL.revokeObjectURL(url);
    }
    pdfUrlTimers.current.clear();
  }, [claim.id]);

  useEffect(() => {
    if (!voiceSessionId || !subscribeToFieldUpdates) return;
    return subscribeToFieldUpdates((message) => {
      const update = parseClaimFieldUpdate(message);
      if (update) updateSessionState((current) => {
        const nextFields = applyClaimFieldUpdate(current.fields, update, voiceSessionId, claim.id);
        return nextFields === current.fields ? current : { ...current, fields: nextFields };
      });
    });
  }, [claim.id, subscribeToFieldUpdates, updateSessionState, voiceSessionId]);

  const checklist = requirements.map((requirement) => ({
    ...requirement,
    status: deriveRequirementStatus(requirement, fields, claim.documents),
  }));
  const completeCount = checklist.filter((item) => item.status === "completed").length;
  const remaining = checklist.filter((item) => item.status !== "completed");
  const reviewReadiness = deriveClaimReviewReadiness(requirements, fields, claim.documents);
  const requiredFieldIds = new Set(requirements.flatMap((requirement) => requirement.fields ?? []));

  function updateField(id: FieldKey, value: string) {
    updateSessionState((current) => ({ ...current, fields: editClaimField(current.fields, id, value) }));
  }

  function confirmField(id: FieldKey) {
    updateSessionState((current) => ({ ...current, fields: confirmClaimFieldLocally(current.fields, id) }));
  }

  function simulateAgentUpdate() {
    updateSessionState((current) => {
      const result = applyNextDemoAgentUpdate(current.fields, current.demoUpdateStep, claim.id);
      return result.handled
        ? { ...current, fields: result.fields, demoUpdateStep: current.demoUpdateStep + 1 }
        : current;
    });
  }

  function clearDemoTimer() {
    if (demoTimer.current) clearTimeout(demoTimer.current);
    demoTimer.current = null;
  }

  function runDemoStep(runId: number) {
    demoTimer.current = setTimeout(() => {
      demoTimer.current = null;
      if (runId !== demoRun.current) return;

      const current = sessionStateRef.current;
      const result = applyNextDemoAgentUpdate(current.fields, current.demoUpdateStep, claim.id);
      if (!result.handled || !result.update) {
        setDemoConversation({ status: "completed", message: "The scripted demo conversation is complete. Review the proposed answers and confirm them yourself." });
        return;
      }

      const field = claim.fields.find((item) => item.id === result.update?.field_id);
      const wasDirty = current.fields.find((item) => item.id === result.update?.field_id)?.dirty;
      const next = { ...current, fields: result.fields, demoUpdateStep: current.demoUpdateStep + 1 };
      sessionStateRef.current = next;
      setSessionState(next);
      setDemoConversation({
        status: "running",
        message: wasDirty
          ? `I have a suggested ${field?.label.toLowerCase() ?? "field"} value. Your edit is preserved; please review the suggestion in the form.`
          : `I noted ${field?.label.toLowerCase() ?? "a claim detail"} as “${result.update.value}”. Please review and confirm it in the form.`,
      });

      if (next.demoUpdateStep >= demoAgentUpdateCount) {
        demoTimer.current = setTimeout(() => {
          demoTimer.current = null;
          if (runId !== demoRun.current) return;
          setDemoConversation({ status: "completed", message: "That completes this scripted demo conversation. The proposed answers remain unconfirmed until you confirm them." });
        }, demoConversationDelayMs);
      } else {
        runDemoStep(runId);
      }
    }, demoConversationDelayMs);
  }

  function startDemoConversation() {
    if (!isDemo || readOnly || demoConversation.status === "running" || sessionStateRef.current.demoFinalized) return;
    clearDemoTimer();
    const runId = ++demoRun.current;
    if (sessionStateRef.current.demoUpdateStep >= demoAgentUpdateCount) {
      setDemoConversation({ status: "completed", message: "The scripted demo sequence is already complete. Review and confirm the proposed answers in the form." });
      return;
    }
    setDemoConversation({
      status: "running",
      message: "Hello! I’ll help you record the details of your insurance claim.",
    });
    runDemoStep(runId);
  }

  function stopDemoConversation() {
    demoRun.current += 1;
    clearDemoTimer();
    setDemoConversation({ status: "stopped", message: "Demo conversation stopped. You can resume the scripted sequence when ready." });
  }

  function resetDemo() {
    demoRun.current += 1;
    clearDemoTimer();
    const next = { fields: initialClaimFields(claim.fields), demoUpdateStep: 0, demoFinalized: false };
    sessionStateRef.current = next;
    setSessionState(next);
    setDemoConversation({ status: "idle", message: "" });
  }

  function finalizeDemoReview() {
    if (!isDemo || readOnly || !reviewReadiness.ready) return;
    demoRun.current += 1;
    clearDemoTimer();
    if (demoConversation.status === "running") {
      setDemoConversation({ status: "stopped", message: "The scripted conversation was stopped for your final review." });
    }
    updateSessionState((current) => ({ ...current, demoFinalized: true }));
  }

  function downloadClaimFormPdf() {
    const pdfData = prepareClaimPdfData({
      reference: claim.reference,
      category: claim.category,
      fields: fields.map((currentField) => ({
        ...currentField,
        label: claim.fields.find((field) => field.id === currentField.id)?.label ?? currentField.id,
      })),
      requiredFieldIds: [...requiredFieldIds],
      requirements: checklist,
      reviewReady: reviewReadiness.ready,
      demoFinalized: sessionState.demoFinalized,
    });
    const bytes = generateClaimFormPdf(pdfData);
    const buffer = new ArrayBuffer(bytes.byteLength);
    new Uint8Array(buffer).set(bytes);
    const url = URL.createObjectURL(new Blob([buffer], { type: "application/pdf" }));
    const anchor = document.createElement("a");
    const fileReference = claim.reference.toLowerCase().replace(/[^a-z0-9-]+/g, "-").replace(/^-|-$/g, "");
    anchor.href = url;
    anchor.download = `claim-form-${fileReference || "sample"}.pdf`;
    anchor.style.display = "none";
    document.body.append(anchor);
    anchor.click();
    anchor.remove();

    const timer = setTimeout(() => {
      URL.revokeObjectURL(url);
      pdfUrlTimers.current.delete(url);
    }, 60_000);
    pdfUrlTimers.current.set(url, timer);
  }

  function handleTabKeyDown(event: KeyboardEvent<HTMLButtonElement>) {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const tabs: Tab[] = ["form", "requirements", "review"];
    const currentIndex = tabs.indexOf(activeTab);
    const next: Tab = event.key === "Home" ? tabs[0] : event.key === "End" ? tabs[tabs.length - 1]
      : tabs[(currentIndex + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
    setActiveTab(next);
    ({ form: formTab, requirements: requirementsTab, review: reviewTab }[next]).current?.focus();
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
              <button ref={reviewTab} id="claim-review-tab" type="button" role="tab" aria-selected={activeTab === "review"}
                aria-controls="claim-review-panel" tabIndex={activeTab === "review" ? 0 : -1}
                onClick={() => setActiveTab("review")} onKeyDown={handleTabKeyDown}
                className={`min-h-11 border-b-2 px-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-neutral-950 ${activeTab === "review" ? "border-neutral-950 text-neutral-950" : "border-transparent text-neutral-500 hover:text-neutral-900"}`}>
                Review Claim
              </button>
            </div>

            <section id="claim-form-panel" role="tabpanel" aria-labelledby="claim-form-tab" tabIndex={0} hidden={activeTab !== "form"} className="pt-6">
              <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-base font-semibold">Claim information</h2>
                  <p className="mt-1 text-sm text-neutral-500">Edit sample details to see field and checklist status update.</p>
                </div>
                {!readOnly && !voiceSessionId && (changed || (isDemo && (demoUpdateStep > 0 || demoConversation.status !== "idle"))) && <button type="button" onClick={resetDemo}
                  className="inline-flex items-center gap-2 rounded-md border border-neutral-300 px-3 py-2 text-xs font-medium hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
                  <RotateCcw aria-hidden="true" className="h-3.5 w-3.5" /> Reset demo
                </button>}
                {isDemo && !readOnly && (
                  <div className="w-full space-y-2 sm:w-auto">
                    {demoConversation.status === "running" ? (
                      <button type="button" onClick={stopDemoConversation}
                        className="inline-flex min-h-9 w-full items-center justify-center rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-950 hover:bg-amber-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950 sm:w-auto">
                        Stop demo conversation
                      </button>
                    ) : demoUpdateStep < demoAgentUpdateCount ? (
                      <button type="button" onClick={startDemoConversation}
                        className="inline-flex min-h-9 w-full items-center justify-center rounded-md bg-neutral-950 px-3 py-2 text-xs font-medium text-white hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950 sm:w-auto">
                        {demoConversation.status === "stopped" ? "Resume Demo Conversation" : "Start Demo Conversation"}
                      </button>
                    ) : (
                      <p className="rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-xs leading-5 text-blue-950" role="status">
                        Demo update sequence complete. Review and confirm each proposed answer yourself.
                      </p>
                    )}
                    {demoConversation.status !== "running" && demoUpdateStep < demoAgentUpdateCount && (
                      <button type="button" onClick={simulateAgentUpdate}
                        className="inline-flex min-h-9 w-full items-center justify-center rounded-md border border-neutral-300 bg-white px-3 py-2 text-xs font-medium hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950 sm:w-auto">
                        Simulate Agent Update ({demoUpdateStep + 1} of {demoAgentUpdateCount})
                      </button>
                    )}
                    {demoConversation.message && (
                      <p className="rounded-md border border-neutral-200 bg-neutral-50 px-3 py-2 text-xs leading-5 text-neutral-700" role="status" aria-live="polite">
                        <span className="font-medium">Scripted demo agent:</span> {demoConversation.message}
                      </p>
                    )}
                    <p className="text-xs leading-5 text-neutral-500">Demo only. No real call, agent, API, or LiveKit session is active.</p>
                  </div>
                )}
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
                        <button type="button" onClick={() => updateSessionState((current) => ({ ...current, fields: resolveClaimSuggestion(current.fields, field.id, true) }))}
                          className="rounded-md border border-amber-500 px-2 py-1 font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">Use suggestion</button>
                        <button type="button" onClick={() => updateSessionState((current) => ({ ...current, fields: resolveClaimSuggestion(current.fields, field.id, false) }))}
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

            <section id="claim-review-panel" role="tabpanel" aria-labelledby="claim-review-tab" tabIndex={0} hidden={activeTab !== "review"} className="pt-6">
              <div className="claim-review-print mx-auto max-w-3xl">
                <div className="review-no-print mb-5 flex flex-wrap items-center justify-between gap-3">
                  <button type="button" onClick={() => setActiveTab("form")}
                    className="inline-flex min-h-10 items-center gap-2 rounded-md border border-neutral-300 px-3 text-sm font-medium hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
                    <ArrowLeft aria-hidden="true" className="h-4 w-4" /> Return to Claim Form
                  </button>
                  <button type="button" onClick={() => window.print()}
                    className="inline-flex min-h-10 items-center gap-2 rounded-md border border-neutral-300 px-3 text-sm font-medium hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950">
                    <Printer aria-hidden="true" className="h-4 w-4" /> Print / Save as PDF
                  </button>
                  <button type="button" onClick={downloadClaimFormPdf}
                    className="inline-flex min-h-10 w-full items-center justify-center gap-2 rounded-md bg-neutral-950 px-3 text-sm font-medium text-white hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950 sm:w-auto">
                    <Download aria-hidden="true" className="h-4 w-4" /> Download Claim Form (PDF)
                  </button>
                </div>

                <div className="border-b border-neutral-200 pb-5">
                  <p className="text-xs font-medium uppercase tracking-wide text-neutral-500">Demo claim review · {claim.reference}</p>
                  <h2 className="mt-2 text-xl font-semibold">Review claim information</h2>
                  <p className="mt-1 text-sm text-neutral-600">Check each value and its confirmation status before marking this demo reviewed.</p>
                  <p className="mt-2 text-xs text-neutral-500">Sample information only. This printout is not an official insurer document and does not submit a claim.</p>
                </div>

                <div className={`mt-5 rounded-lg border px-4 py-3 text-sm leading-6 ${reviewReadiness.ready ? "border-emerald-200 bg-emerald-50 text-emerald-950" : "border-amber-200 bg-amber-50 text-amber-950"}`} role="status" aria-live="polite">
                  {reviewReadiness.ready
                    ? "All required sample information and documents are confirmed."
                    : `${reviewReadiness.incomplete.length} requirement${reviewReadiness.incomplete.length === 1 ? " remains" : "s remain"} incomplete or unconfirmed.`}
                </div>

                <section aria-label="Claim field summary" className="mt-5 grid gap-3 sm:grid-cols-2">
                  {fields.map((currentField) => {
                    const field = claim.fields.find((item) => item.id === currentField.id)!;
                    const missing = requiredFieldIds.has(currentField.id) && !currentField.value.trim() && currentField.status !== "not_applicable";
                    const statusLabel = missing
                      ? `Missing required · ${fieldStatusLabels[currentField.status]}`
                      : fieldStatusLabels[currentField.status];
                    return (
                      <article key={currentField.id} className="claim-review-item min-w-0 rounded-lg border border-neutral-200 bg-white p-4">
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <h3 className="text-sm font-medium">{field.label}</h3>
                          <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${missing ? "border-red-200 bg-red-50 text-red-800" : fieldStatusStyles[currentField.status]}`}>
                            {statusLabel}
                          </span>
                        </div>
                        <p className="mt-2 break-words text-sm text-neutral-700">{currentField.value.trim() || (currentField.status === "not_applicable" ? "Not applicable" : "Not provided")}</p>
                        {currentField.suggestion && <p className="mt-2 break-words text-xs text-amber-900">Suggestion to review: {currentField.suggestion.value ?? "Not applicable"}</p>}
                      </article>
                    );
                  })}
                </section>

                <section aria-labelledby="review-requirements-heading" className="claim-review-item mt-5 rounded-lg border border-neutral-200 p-4 sm:p-5">
                  <h3 id="review-requirements-heading" className="text-sm font-semibold">Requirements and documents</h3>
                  <ul className="mt-3 divide-y divide-neutral-100">
                    {checklist.map((item) => (
                      <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-sm">
                        <span className="font-medium">{item.title}</span>
                        <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${item.status === "completed" ? fieldStatusStyles.confirmed : fieldStatusStyles[item.status]}`}>
                          {requirementLabels[item.status]}
                        </span>
                      </li>
                    ))}
                  </ul>
                </section>

                {isDemo && !readOnly && (
                  <div className="review-no-print mt-5 rounded-lg border border-neutral-200 bg-neutral-50 p-4 sm:p-5">
                    {sessionState.demoFinalized ? (
                      <p className="text-sm leading-6 text-emerald-900" role="status">
                        Demo review complete. This was not submitted to an insurer and no claim was saved.
                      </p>
                    ) : (
                      <>
                        {!reviewReadiness.ready && <p className="text-sm leading-6 text-neutral-700">Complete and confirm all required fields and documents before finishing this demo review.</p>}
                        <button type="button" onClick={finalizeDemoReview} disabled={!reviewReadiness.ready}
                          className="mt-3 inline-flex min-h-10 w-full items-center justify-center rounded-md bg-neutral-950 px-4 text-sm font-medium text-white hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-950 disabled:cursor-not-allowed disabled:bg-neutral-300 disabled:text-neutral-600 sm:w-auto">
                          Confirm Demo Review
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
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
      <style jsx global>{`
        @page { margin: 14mm; }
        @media print {
          body * { visibility: hidden !important; }
          .claim-review-print, .claim-review-print * { visibility: visible !important; }
          .claim-review-print {
            position: absolute !important;
            left: 0 !important;
            top: 0 !important;
            width: 100% !important;
            max-width: none !important;
            margin: 0 !important;
            padding: 0 !important;
            color: #111 !important;
            background: #fff !important;
          }
          .review-no-print { display: none !important; }
          .claim-review-item { break-inside: avoid; page-break-inside: avoid; }
        }
      `}</style>
    </DashboardShell>
  );
}
