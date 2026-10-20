"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { ClaimError, claimBase, claimRequest, eventDecision, newDraft, reconcileDraft, watchClaim, type Draft, type Snapshot, type Value } from "../../lib/claims";
import FinalReview from "./final-review";
import { restoreDraft } from "../../lib/claims-state";

export default function ClaimForm({ claimId }: { claimId?: string }) {
  const customer = !claimId;
  const router = useRouter();
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [live, setLive] = useState("Connecting live updates");
  const current = useRef<Snapshot | null>(null);
  const sequence = useRef(0);
  const url = useCallback(() => claimBase(claimId), [claimId]);
  const accept = useCallback((next: Snapshot) => {
    const changedClaim = current.current?.claim.claim_id !== next.claim.claim_id;
    if (!changedClaim && current.current && (next.form.form_revision < current.current.form.form_revision || next.claim.revision < current.current.claim.revision || next.watermark < sequence.current)) return;
    current.current = next; sequence.current = next.watermark; setSnapshot(next);
    let saved: Record<string, unknown> = {};
    if (changedClaim) { try { saved = JSON.parse(sessionStorage.getItem(`claim-drafts:${next.claim.claim_id}`) ?? "{}"); } catch { /* Ignore malformed tab-local drafts. */ } }
    setDrafts((old) => Object.fromEntries(Object.entries(next.form.fields).map(([id, field]) => [id, !changedClaim && old[id] ? reconcileDraft(old[id], field, next.form.form_revision) : restoreDraft(saved?.[id], field, next.form.form_revision)])));
  }, []);
  useEffect(() => {
    if (!snapshot) return;
    const dirty = Object.fromEntries(Object.entries(drafts).filter(([, draft]) => draft.dirty));
    const key = `claim-drafts:${snapshot.claim.claim_id}`;
    try { if (Object.keys(dirty).length) sessionStorage.setItem(key, JSON.stringify(dirty)); else sessionStorage.removeItem(key); } catch { /* Storage limits do not discard the in-memory edit. */ }
  }, [drafts, snapshot]);
  const load = useCallback(async () => {
    const next = await claimRequest<Snapshot>(url() + (customer ? "" : "/live-snapshot"), undefined, customer);
    accept(next);
  }, [accept, customer, url]);

  useEffect(() => {
    const abort = new AbortController();
    async function run() {
      while (!abort.signal.aborted) {
        try {
          await load();
          if (abort.signal.aborted) return;
          setLive("Live updates connected");
          const connection = new AbortController();
          const stop = () => connection.abort();
          abort.signal.addEventListener("abort", stop, { once: true });
          try {
            await watchClaim(url() + "/events", sequence.current, connection.signal, (next) => {
              if (eventDecision(sequence.current, next) !== "ignore") connection.abort();
            }, () => connection.abort(), customer);
          } catch (caught) {
            if (!connection.signal.aborted) throw caught;
          } finally { abort.signal.removeEventListener("abort", stop); }
        } catch (caught) {
          if (abort.signal.aborted) return;
          setLive("Disconnected — reconnecting");
          if (caught instanceof ClaimError && caught.status === 401) { current.current = null; sequence.current = 0; setSnapshot(null); setDrafts({}); setError(caught.message); return; }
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
    return () => abort.abort();
  }, [customer, load, url]);

  async function mutate(id: string, action: "save" | "attest" | "confirm" | "not-applicable") {
    const state = current.current;
    if (!state) return;
    const draft = drafts[id];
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
      const response = await claimRequest<Snapshot | { snapshot: Snapshot }>(url() + path, { method, headers: { "Idempotency-Key": `${draft.requestKey}:${action}`, "X-Claim-Context": state.claim.claim_id }, body: JSON.stringify(body) }, customer);
      const next = "snapshot" in response ? response.snapshot : response;
      // Reload current state: an idempotent receipt can contain an older snapshot.
      if (next.form.form_revision >= state.form.form_revision) setDrafts((old) => ({ ...old, [id]: newDraft(next.form.fields[id], next.form.form_revision) }));
      await load();
      setNotice(action === "attest" ? "Customer attestation recorded. Operator review is still required where specified." : "Saved to the server.");
    } catch (caught) {
      if (caught instanceof ClaimError && caught.snapshot) accept(caught.snapshot);
      setError(caught instanceof Error ? caught.message : "Save failed");
    } finally { setBusy(""); }
  }

  if (!snapshot) return <main className="mx-auto max-w-3xl p-8"><h1>Claim form</h1><p role="status">{error || "Loading claim…"}</p>{error && <a href="/claims/access">Request access</a>}</main>;
  const readOnly = snapshot.permissions ? !snapshot.permissions.can_edit : ["completed", "cancelled"].includes(snapshot.claim.status);
  return <main className="mx-auto max-w-4xl space-y-6 p-6">
    <header><h1 className="text-2xl font-semibold">Claim {snapshot.claim.claim_reference}</h1><p>{snapshot.claim.status} · Schema {snapshot.form.schema_version}</p><p role="status">{live}</p></header>
    {customer && <button className="rounded border px-3 py-2" onClick={async () => { try { await claimRequest("/v1/customer/access/logout", { method: "POST" }, true); sessionStorage.removeItem(`claim-drafts:${snapshot.claim.claim_id}`); router.push("/claims/access"); } catch (e) { setError((e as Error).message); } }}>Log out of this claim</button>}
    {readOnly && <p>{snapshot.permissions?.read_only_reason || "This claim is read-only."}</p>}
    {error && <p role="alert" className="text-red-700">{error}</p>}{notice && <p role="status">{notice}</p>}
    <section><h2 className="font-semibold">Authoritative progress</h2><progress max={100} value={snapshot.form.progress.percent} className="w-full" /><p>{snapshot.form.progress.completed} / {snapshot.form.progress.total} requirements complete</p><ul>{snapshot.form.requirements.map((r) => <li key={r.id}>{r.label}: {r.status}</li>)}</ul></section>
    {snapshot.form.definition.fields.map((spec) => {
      const field = snapshot.form.fields[spec.id], draft = drafts[spec.id];
      if (!draft) return null;
      const applicable = !spec.applicable_when || snapshot.form.fields[spec.applicable_when.field_id]?.value === spec.applicable_when.equals;
      const controller = spec.applicable_when ? snapshot.form.fields[spec.applicable_when.field_id] : null;
      const conditionKnown = !!controller && controller.value !== null && !["pending", "needs_correction", "not_applicable"].includes(controller.status);
      const alreadyAttested = snapshot.attestations?.some((a) => a.field_id === spec.id && a.field_revision === field.revision);
      const disabled = readOnly || (customer && !spec.customer_editable) || !applicable || busy === spec.id;
      const change = (value: Value) => setDrafts((old) => ({ ...old, [spec.id]: { ...old[spec.id], draftValue: value, dirty: true, requestKey: crypto.randomUUID() } }));
      return <section key={spec.id} className="space-y-3 rounded border p-4"><label htmlFor={spec.id} className="block font-medium">{spec.label}{spec.required ? " *" : ""}</label><p className="text-sm">{field.status}{customer && !spec.customer_editable ? " — managed by your operator" : ""}{!applicable ? " — conditional field is not currently applicable" : ""}</p>
        {spec.type === "boolean" ? <select id={spec.id} disabled={disabled} value={draft.draftValue === null ? "" : String(draft.draftValue)} onChange={(e) => change(e.target.value === "" ? null : e.target.value === "true")} className="w-full border p-2"><option value="">Unanswered</option><option value="true">Yes</option><option value="false">No</option></select> : spec.type === "enum" ? <select id={spec.id} disabled={disabled} value={String(draft.draftValue ?? "")} onChange={(e) => change(e.target.value || null)} className="w-full border p-2"><option value="">Unanswered</option>{spec.allowed_values.map((v) => <option key={v}>{v}</option>)}</select> : <input id={spec.id} disabled={disabled} type={spec.type === "date" ? "date" : "text"} inputMode={["integer", "money"].includes(spec.type) ? "decimal" : "text"} className="w-full rounded border p-2" value={String(draft.draftValue ?? "")} onChange={(e) => change(e.target.value === "" ? null : spec.type === "integer" && /^-?\d+$/.test(e.target.value) && Number.isSafeInteger(Number(e.target.value)) ? Number(e.target.value) : e.target.value)} />}
        {draft.conflict && <div role="alert" className="rounded bg-amber-50 p-3"><p>The server changed while you were editing. Current value: {String(draft.latestServerValue ?? "Unanswered")}. Your draft is preserved.</p><button className="mr-3 underline" onClick={() => setDrafts((old) => ({ ...old, [spec.id]: newDraft(field, snapshot.form.form_revision) }))}>Use server value</button><button className="underline" onClick={() => setDrafts((old) => ({ ...old, [spec.id]: { ...newDraft(field, snapshot.form.form_revision), draftValue: draft.draftValue, dirty: true } }))}>Review and keep draft (not saved)</button></div>}
        {!customer && !spec.confirmation_required && <p>This field does not require operator review.</p>}
        <div className="flex flex-wrap gap-3"><button disabled={disabled || !draft.dirty || draft.conflict} className="rounded border px-3 py-2 disabled:opacity-40" onClick={() => void mutate(spec.id, "save")}>{busy === spec.id ? "Saving…" : "Save field"}</button>
          <button disabled={disabled || snapshot.permissions?.can_attest === false || draft.dirty || field.value === null || field.status === "not_applicable" || (customer ? alreadyAttested : !spec.confirmation_required || field.status !== "awaiting_confirmation")} className="rounded border px-3 py-2 disabled:opacity-40" onClick={() => void mutate(spec.id, customer ? "attest" : "confirm")}>{customer ? "I attest this saved value is accurate" : "Record operator review"}</button>
          {spec.allow_not_applicable && !readOnly && <button disabled={busy === spec.id || applicable || !conditionKnown || draft.dirty || (customer && !spec.customer_editable)} className="rounded border px-3 py-2 disabled:opacity-40" onClick={() => void mutate(spec.id, "not-applicable")}>Mark not applicable</button>}</div>
        {snapshot.attestations?.some((a) => a.field_id === spec.id && a.field_revision === field.revision) && <p>Customer attestation recorded; this does not replace operator review.</p>}
      </section>;
    })}
    {!!snapshot.calls?.length && <section><h2>Call status</h2>{snapshot.calls.map((call, i) => <p key={i}>{call.state} · {call.scheduled_at}</p>)}</section>}
    <FinalReview key={snapshot.claim.claim_id} claimId={claimId} snapshot={snapshot} dirty={Object.values(drafts).some((draft) => draft.dirty)} />
  </main>;
}
