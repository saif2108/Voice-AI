"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ClaimError, claimBase, claimRequest, eventDecision, newDraft, reconcileDraft, watchClaim, type DomainSnapshot, type Draft, type Snapshot, type Value } from "../../lib/claims";
import FinalReview from "./final-review";
import CustomerConversation from "./customer-conversation";
import { claimConditionValue, nextBusinessTransition, statusLabel, type ClaimSection } from "../../lib/claim-workflow";
import { reconcileConflictDrafts } from "../../lib/claims-state";
import { currentClaimRequest } from "../../lib/claim-request-guard";
import { clearPendingOperation, createClaimOperationGate, memoryOperationStorage, resolvePendingOperation } from "../../lib/claim-operation";

export default function ClaimForm({ claimId, onSnapshot, initialSection = "form" }: { claimId?: string; onSnapshot?: (snapshot: Snapshot | null) => void; initialSection?: ClaimSection }) {
  const customer = !claimId;
  const router = useRouter();
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [live, setLive] = useState("Connecting live updates");
  const [tabSelection, setTabSelection] = useState({ source: initialSection, active: initialSection });
  const [retry, setRetry] = useState(0);
  const [operationGate] = useState(createClaimOperationGate);
  const [operationPending, setOperationPending] = useState(false);
  const [voiceActive, setVoiceActive] = useState(false);
  const voiceActivity = useRef(false);
  const handleVoiceActive = useCallback((active: boolean) => { voiceActivity.current = active; setVoiceActive(active); }, []);
  const isVoiceActive = useCallback(() => voiceActivity.current, []);
  const canStartVoice = useCallback(() => !operationGate.isPending(), [operationGate]);
  const formSection = useRef<HTMLElement | null>(null);
  const requirementsSection = useRef<HTMLElement | null>(null);
  const reviewSection = useRef<HTMLDivElement | null>(null);
  const previousSection = useRef(initialSection);
  const requestSequence = useRef(0);
  const mounted = useRef(true);
  const submitting = useRef(false);
  const mutation = useRef<AbortController | null>(null);
  const lifecycleReceipts = useRef(memoryOperationStorage());
  const current = useRef<Snapshot | null>(null);
  const sequence = useRef(0);
  const url = useCallback(() => claimBase(claimId), [claimId]);
  const accept = useCallback((next: Snapshot) => {
    const changedClaim = current.current?.claim.claim_id !== next.claim.claim_id;
    if (!changedClaim && current.current && (next.form.form_revision < current.current.form.form_revision || next.claim.revision < current.current.claim.revision || next.watermark < sequence.current)) return;
    current.current = next; sequence.current = next.watermark; setSnapshot(next); onSnapshot?.(next);
    setDrafts((old) => Object.fromEntries(Object.entries(next.form.fields).map(([id, field]) => [id, !changedClaim && old[id] ? reconcileDraft(old[id], field, next.form.form_revision) : newDraft(field, next.form.form_revision)])));
  }, [onSnapshot]);
  const load = useCallback(async (signal?: AbortSignal) => {
    const request = ++requestSequence.current;
    const next = await currentClaimRequest(claimRequest<Snapshot>(url() + (customer ? "" : "/live-snapshot"), { signal }, customer), () => mounted.current && !signal?.aborted && request === requestSequence.current);
    if (next && mounted.current && !signal?.aborted && request === requestSequence.current) { accept(next); setError(""); }
  }, [accept, customer, url]);
  const dirty = Object.values(drafts).some((draft) => draft.dirty);
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  if (tabSelection.source !== initialSection) setTabSelection({ source: initialSection, active: initialSection });
  const activeTab = tabSelection.source === initialSection ? tabSelection.active : initialSection;
  useEffect(() => {
    if (previousSection.current === activeTab) return;
    previousSection.current = activeTab;
    const section = activeTab === "form" ? formSection.current : activeTab === "review" ? reviewSection.current : requirementsSection.current;
    section?.focus();
  }, [activeTab]);

  useEffect(() => {
    const abort = new AbortController();
    mounted.current = true;
    async function run() {
      while (!abort.signal.aborted) {
        try {
          await load(abort.signal);
          if (abort.signal.aborted) return;
          setLive("Live updates connected");
          const connection = new AbortController();
          const stop = () => connection.abort();
          abort.signal.addEventListener("abort", stop, { once: true });
          try {
            await watchClaim(url() + "/events", sequence.current, connection.signal, (next) => {
              if (eventDecision(sequence.current, next) !== "ignore") connection.abort();
            }, () => connection.abort(), customer, current.current?.claim.claim_id);
          } catch (caught) {
            if (!connection.signal.aborted) throw caught;
          } finally { abort.signal.removeEventListener("abort", stop); }
        } catch (caught) {
          if (abort.signal.aborted) return;
          setLive("Disconnected — reconnecting");
          if (caught instanceof ClaimError && [401, 403, 404].includes(caught.status)) { current.current = null; sequence.current = 0; setSnapshot(null); onSnapshot?.(null); setDrafts({}); setError(caught.message); return; }
          setError(caught instanceof Error ? caught.message : "Unable to load claim");
        }
        await new Promise<void>((resolve) => {
          const finish = () => { clearTimeout(timer); abort.signal.removeEventListener("abort", finish); resolve(); };
          const timer = setTimeout(finish, 2000);
          abort.signal.addEventListener("abort", finish, { once: true });
        });
      }
    }
    void run();
    return () => { mounted.current = false; requestSequence.current += 1; abort.abort(); mutation.current?.abort(); };
  }, [customer, load, url, onSnapshot, retry]);

  async function recoverConflict(caught: unknown, signal?: AbortSignal): Promise<string> {
    const message = caught instanceof Error ? caught.message : "Request failed";
    if (!(caught instanceof ClaimError) || caught.status !== 409) return message;
    const live = current.current;
    const conflict = caught.snapshot;
    if (live && conflict) setDrafts((old) => reconcileConflictDrafts(live, conflict, old));
    // Domain receipts omit transport/permission metadata. Only a canonical GET
    // can replace the live snapshot; suggestions survive if that GET fails.
    try { await load(signal); return message; }
    catch { return `${message}. Refresh failed; your edits and last live metadata are retained. Retry loading before saving.`; }
  }

  async function mutate(id: string, action: "save" | "attest" | "confirm" | "not-applicable") {
    const state = current.current;
    const draft = drafts[id];
    if (!state || !draft || submitting.current || !operationGate.tryAcquire()) return;
    submitting.current = true;
    const abort = new AbortController(); mutation.current = abort;
    setOperationPending(true);
    setBusy(id); setError(""); setNotice("");
    const base = { expected_form_revision: draft.editBaseFormRevision, expected_field_revision: draft.editBaseFieldRevision };
    let path = `/form/fields/${id}`;
    let body: object = { ...base, action: "corrected", value: draft.draftValue };
    let method = "PATCH";
    if (action !== "save") {
      method = "POST"; body = base;
      path += action === "confirm" ? "/confirm" : "/not-applicable";
      if (action === "attest") { path = "/attestations"; body = { ...base, field_id: id, text_version: "customer-accuracy-v1" }; }
    }
    try {
      const response = await claimRequest<DomainSnapshot | { snapshot: DomainSnapshot }>(url() + path, { method, headers: { "Idempotency-Key": `${draft.requestKey}:${action}`, "X-Claim-Context": state.claim.claim_id }, body: JSON.stringify(body), signal: abort.signal }, customer);
      const next = "snapshot" in response ? response.snapshot : response;
      // Reload current state: an idempotent receipt can contain an older snapshot.
      if (!mounted.current || abort.signal.aborted) return;
      if (next.form.fields[id].revision >= (current.current?.form.fields[id].revision ?? 0)) setDrafts((old) => old[id].requestKey === draft.requestKey ? { ...old, [id]: newDraft(next.form.fields[id], next.form.form_revision) } : old);
      setNotice(action === "attest" ? "Customer attestation recorded. Operator review is still required where specified." : "Saved to the server.");
      try { await load(abort.signal); }
      catch { if (mounted.current) setError("Your change was saved, but the current claim could not be refreshed. Use Refresh saved claim before continuing."); }
    } catch (caught) {
      if (!mounted.current || abort.signal.aborted) return;
      const message = await recoverConflict(caught, abort.signal);
      if (mounted.current) setError(message);
    } finally { submitting.current = false; mutation.current = null; operationGate.release(); if (mounted.current) { setOperationPending(false); setBusy(""); } }
  }

  async function transitionBusiness() {
    const state = current.current;
    if (customer || !state?.permissions?.can_edit || dirty || !state.form.progress.ready_for_review || submitting.current || operationGate.isPending()) return;
    const target = nextBusinessTransition(state.claim.status);
    if (!target) return;
    const approved = target !== "completed" || window.confirm("Complete this business intake record? It becomes read-only and its revision changes. Existing customer confirmations/PDFs may become historical. This does not submit a claim to an insurer.");
    if (!operationGate.tryAcquire(approved)) return;
    submitting.current = true; setBusy("business"); setError(""); setNotice("");
    const abort = new AbortController(); mutation.current = abort;
    setOperationPending(true);
    const key = `${state.claim.claim_id}:${target}`;
    try {
      const pending = resolvePendingOperation(lifecycleReceipts.current, key, JSON.stringify({ expected_claim_revision: state.claim.revision, target }))!;
      const result = await claimRequest<{ snapshot: DomainSnapshot }>(url() + "/transitions", { method: "POST", headers: { "Idempotency-Key": pending.key }, body: pending.body, signal: abort.signal });
      clearPendingOperation(lifecycleReceipts.current, key);
      if (!mounted.current || abort.signal.aborted) return;
      await load(abort.signal);
      if (mounted.current) setNotice(`Server reports business status: ${statusLabel(result.snapshot.claim.status)}. Customer confirmation and insurer submission are separate.`);
    } catch (caught) {
      if (caught instanceof ClaimError && caught.status < 500) clearPendingOperation(lifecycleReceipts.current, key);
      if (mounted.current && !abort.signal.aborted) { const message = await recoverConflict(caught, abort.signal); if (mounted.current && !abort.signal.aborted) setError(message); }
    } finally { submitting.current = false; mutation.current = null; operationGate.release(); if (mounted.current) { setOperationPending(false); setBusy(""); } }
  }

  const Container = customer ? "main" : "section";
  if (!snapshot) return <Container className="mx-auto max-w-3xl space-y-4 p-4 sm:p-8"><h1 className="text-2xl font-semibold">Claim form</h1><p role={error ? "alert" : "status"}>{error || "Loading claim…"}</p>{error && <><button className="min-h-10 rounded border px-3" onClick={() => { setError(""); setRetry((value) => value + 1); }}>Retry loading</button>{customer && <a className="ml-4 underline" href="/claims/access">Request access</a>}</>}</Container>;
  const readOnly = snapshot.permissions ? !snapshot.permissions.can_edit : ["completed", "cancelled"].includes(snapshot.claim.status);
  return <Container className={`mx-auto w-full min-w-0 ${customer ? "max-w-7xl" : "max-w-4xl"} space-y-6 break-words p-4 sm:p-6`}>
    <header>{customer && <p className="mb-3 text-sm font-semibold tracking-tight">Xymphony · Secure claims intake</p>}<h1 className="break-words text-2xl font-semibold">{customer ? "Complete your claim" : `Claim ${snapshot.claim.claim_reference}`}</h1>{customer && <p className="mt-2 text-sm">Claim reference: {snapshot.claim.claim_reference}</p>}<p className="mt-2 text-sm text-neutral-600">{statusLabel(snapshot.claim.status)}{!customer && ` · Schema ${snapshot.form.schema_version}`}</p><p className="mt-1 text-xs text-neutral-500" role="status">{live}</p></header>
    {customer && <p className="text-sm text-neutral-600">Your virtual assistant and saved claim information belong together. Voice availability is shown below. You can also enter details yourself, save corrections, and review the information before explicitly confirming it. Your operator may still need to verify information or documents.</p>}
    {customer && <button className="rounded border px-3 py-2" onClick={async () => { if (dirty && !window.confirm("Leave this claim and discard unsaved edits?")) return; try { await claimRequest("/v1/customer/access/logout", { method: "POST" }, true); router.push("/claims/access"); } catch (e) { setError((e as Error).message); } }}>Log out of this claim</button>}
    <div className={customer ? "grid items-start gap-6 lg:grid-cols-[minmax(0,0.85fr)_minmax(0,1.15fr)]" : ""}>
    {customer && <CustomerConversation key={snapshot.claim.claim_id} claimId={snapshot.claim.claim_id} eligible={!readOnly} pending={operationPending} canBegin={canStartVoice} onChanged={() => { void load().catch((caught: Error) => { if (mounted.current) setError(caught.message); }); }} onReview={() => setTabSelection({ source: initialSection, active: "review" })} onActiveChanged={handleVoiceActive} />}
    <div className="min-w-0 space-y-6">
    {readOnly && <p>{snapshot.permissions?.read_only_reason || "This claim is read-only."}</p>}
    {error && <div><p role="alert" className="text-red-700">{error}</p><button disabled={!!busy} className="mt-2 min-h-10 rounded border px-3 disabled:opacity-40" onClick={() => void load().catch((caught: Error) => { if (mounted.current) setError(caught.message); })}>Refresh saved claim</button></div>}{notice && <p role="status">{notice}</p>}
    <section><h2 className="font-semibold">Claim progress</h2><progress aria-label="Saved claim requirements completed" max={100} value={snapshot.form.progress.percent} className="mt-2 w-full" /><p role="status" className="text-sm">{snapshot.form.progress.completed} / {snapshot.form.progress.total} requirements complete</p></section>
    {dirty && <p role="status" className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm">You have unsaved edits. Save each field before leaving; refreshing restores saved server values.</p>}
    <nav aria-label="Claim sections" className="flex flex-wrap gap-2 border-b pb-3">{([["form", "Claim Form"], ["requirements", "Requirements"], ["review", "Review Claim"]] as const).map(([id, label]) => <button key={id} type="button" aria-pressed={activeTab === id} onClick={() => setTabSelection({ source: initialSection, active: id })} className={`min-h-11 rounded-md px-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 ${activeTab === id ? "bg-neutral-950 text-white" : "border hover:bg-neutral-50"}`}>{label}</button>)}</nav>
    <section ref={formSection} tabIndex={-1} hidden={activeTab !== "form"} aria-label="Claim form fields" className="space-y-4 focus-visible:outline-2 focus-visible:outline-offset-4">
    {snapshot.form.definition.fields.map((spec) => {
      const field = snapshot.form.fields[spec.id], draft = drafts[spec.id];
      if (!draft) return null;
      const condition = claimConditionValue(spec.applicable_when, snapshot.form.fields);
      const applicable = condition === true;
      const conditionKnown = condition !== null;
      const alreadyAttested = snapshot.attestations?.some((a) => a.field_id === spec.id && a.field_revision === field.revision);
      const disabled = readOnly || (customer && !spec.customer_editable) || !applicable || !!busy || operationPending;
      const change = (value: Value) => setDrafts((old) => ({ ...old, [spec.id]: { ...old[spec.id], draftValue: value, dirty: true, requestKey: crypto.randomUUID() } }));
      return <section key={spec.id} className="min-w-0 space-y-3 rounded-xl border border-neutral-200 p-4"><label htmlFor={spec.id} className="block font-medium">{spec.label}{spec.required ? " *" : ""}</label><p className="text-sm text-neutral-600">{statusLabel(field.status)}{customer && !spec.customer_editable ? " — managed by your operator" : ""}{condition === null ? " — save valid related information to determine whether this field applies" : !applicable ? " — conditional field is not currently applicable" : ""}</p>
        {spec.type === "boolean" ? <select id={spec.id} disabled={disabled} value={draft.draftValue === null ? "" : String(draft.draftValue)} onChange={(e) => change(e.target.value === "" ? null : e.target.value === "true")} className="min-h-11 w-full min-w-0 rounded border p-2 text-base"><option value="">Unanswered</option><option value="true">Yes</option><option value="false">No</option></select> : spec.type === "enum" ? <select id={spec.id} disabled={disabled} value={String(draft.draftValue ?? "")} onChange={(e) => change(e.target.value || null)} className="min-h-11 w-full min-w-0 rounded border p-2 text-base"><option value="">Unanswered</option>{spec.allowed_values.map((v) => <option key={v}>{v}</option>)}</select> : spec.type === "string" && !spec.format && (spec.max_length ?? 0) > 200 ? <textarea id={spec.id} disabled={disabled} rows={3} maxLength={spec.max_length} className="w-full min-w-0 rounded border p-2 text-base" value={String(draft.draftValue ?? "")} onChange={(e) => change(e.target.value || null)} /> : <input id={spec.id} disabled={disabled} maxLength={spec.type === "string" ? spec.max_length : undefined} type={spec.type === "date" ? "date" : spec.format === "phone_e164" ? "tel" : "text"} inputMode={spec.format === "phone_e164" ? "tel" : spec.type === "integer" ? "numeric" : spec.type === "money" ? "decimal" : "text"} className="min-h-11 w-full min-w-0 rounded border p-2 text-base" value={String(draft.draftValue ?? "")} onChange={(e) => change(e.target.value === "" ? null : spec.type === "integer" && /^-?\d+$/.test(e.target.value) && Number.isSafeInteger(Number(e.target.value)) ? Number(e.target.value) : e.target.value)} />}
        {spec.format === "phone_e164" && <p className="text-sm text-neutral-600">Use the international format, including + and country code.</p>}
        {draft.conflict && <div role="alert" className="rounded bg-amber-50 p-3"><p>The server changed while you were editing. Current value: {String(draft.latestServerValue ?? "Unanswered")}. Your draft is preserved.</p><button disabled={!!busy || operationPending || draft.latestServerFieldRevision !== field.revision || draft.latestServerFormRevision !== snapshot.form.form_revision} className="mr-3 underline disabled:opacity-40" onClick={() => setDrafts((old) => ({ ...old, [spec.id]: newDraft(field, snapshot.form.form_revision) }))}>Use server value</button><button disabled={!!busy || operationPending || draft.latestServerFieldRevision !== field.revision || draft.latestServerFormRevision !== snapshot.form.form_revision} className="underline disabled:opacity-40" onClick={() => setDrafts((old) => ({ ...old, [spec.id]: { ...newDraft(field, snapshot.form.form_revision), draftValue: draft.draftValue, dirty: true } }))}>Review and keep draft (not saved)</button></div>}
        {!customer && !spec.confirmation_required && <p>This field does not require operator review.</p>}
        <div className="flex flex-wrap gap-3"><button disabled={disabled || !draft.dirty || draft.conflict} className="rounded border px-3 py-2 disabled:opacity-40" onClick={() => void mutate(spec.id, "save")}>{busy === spec.id ? "Saving…" : "Save field"}</button>
          <button disabled={disabled || snapshot.permissions?.can_attest === false || draft.dirty || field.value === null || field.status === "not_applicable" || (customer ? alreadyAttested : !spec.confirmation_required || !spec.confirmation_sources?.includes("operator_review") || field.status !== "awaiting_confirmation")} className="rounded border px-3 py-2 disabled:opacity-40" onClick={() => void mutate(spec.id, customer ? "attest" : "confirm")}>{customer ? "I attest this saved value is accurate" : "Record operator review"}</button>
          {spec.allow_not_applicable && !readOnly && <button disabled={!!busy || operationPending || applicable || !conditionKnown || draft.dirty || (customer && !spec.customer_editable)} className="rounded border px-3 py-2 disabled:opacity-40" onClick={() => void mutate(spec.id, "not-applicable")}>Mark not applicable</button>}</div>
        {snapshot.attestations?.some((a) => a.field_id === spec.id && a.field_revision === field.revision) && <p>Customer attestation recorded; this does not replace operator review.</p>}
      </section>;
    })}
    </section>
    <section ref={requirementsSection} tabIndex={-1} hidden={activeTab !== "requirements"} aria-label="Claim requirements" className="focus-visible:outline-2 focus-visible:outline-offset-4"><h2 className="mb-3 font-semibold">Information and documents</h2><p className="mb-3 text-sm">These statuses come from your saved claim. Uploading a document does not complete its scanning or operator review.</p><ul className="space-y-3">{snapshot.form.requirements.map((requirement) => <li key={requirement.id} className="rounded-xl border p-4"><p className="font-medium">{requirement.label}</p><p className="mt-1 text-sm text-neutral-600">{requirement.kind === "document" ? "Document" : "Claim information"} · {statusLabel(requirement.status)}</p></li>)}</ul><button type="button" className="mt-4 min-h-11 rounded border px-3 py-2" onClick={() => setTabSelection({ source: initialSection, active: "review" })}>Open documents and final review</button></section>
    {!!snapshot.calls?.length && <section><h2>{customer ? "Previous call requests" : "Call status"}</h2>{snapshot.calls.map((call, i) => <p key={i}>{call.state} · {call.scheduled_at}</p>)}</section>}
    <div ref={reviewSection} tabIndex={-1} hidden={activeTab !== "review"} role="region" aria-label="Saved claim review" className="focus-visible:outline-2 focus-visible:outline-offset-4"><FinalReview key={snapshot.claim.claim_id} claimId={claimId} snapshot={snapshot} dirty={dirty} operationGate={operationGate} operationPending={operationPending} onOperationPending={setOperationPending} interactionActive={customer && voiceActive} isInteractionActive={customer ? isVoiceActive : undefined} onReturnToForm={() => setTabSelection({ source: initialSection, active: "form" })} /></div>
    {!customer && snapshot.permissions?.can_edit && nextBusinessTransition(snapshot.claim.status) && <section className="space-y-3 rounded border p-4"><h2 className="font-semibold">Business lifecycle</h2><p className="text-sm">This changes the staff business record, not customer confirmation or insurer submission. The server checks required information, documents, revisions and active attempts. Revision changes can supersede confirmations and PDFs.</p><button className="min-h-10 rounded border px-3 disabled:opacity-40" disabled={!!busy || operationPending || dirty || !snapshot.form.progress.ready_for_review} onClick={() => void transitionBusiness()}>{busy === "business" ? "Updating business status…" : nextBusinessTransition(snapshot.claim.status) === "completed" ? "Complete business intake" : "Mark ready for business review"}</button></section>}
    </div></div>
  </Container>;
}
