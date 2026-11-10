"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { claimBase, claimRequest, claimFile, ClaimError, type Snapshot } from "../../lib/claims";
import { clearPendingOperation, memoryOperationStorage, resolvePendingOperation, type ClaimOperationGate } from "../../lib/claim-operation";
import { downloadClaimBlob } from "../../lib/claim-download";
import { currentClaimRequest } from "../../lib/claim-request-guard";
import { documentRequirementApplies, reviewFieldDisplay, reviewMatchesCurrentSnapshot } from "../../lib/claim-workflow";

type Evidence = { id: string; requirement_id: string; filename: string; size: number; content_hash: string; revision: number; scan_status: string; review_status: string; rejection_code: string | null };
type Export = { id: string; status: string; claim_revision: number; form_revision: number; current: boolean; error_code: string | null };
type Review = {
  snapshot: { claim_revision: number; form_revision: number; schema_version: number; fields: { id: string; label: string; value: unknown; status: string; managed_by_operator: boolean }[]; requirements: { id: string; label: string; kind: string; status: string }[] };
  snapshot_digest: string; ready: boolean; blockers: { code: string; requirement_id: string }[];
  evidence: Evidence[]; exports: Export[]; confirmation: { current: boolean; confirmed_at: string } | null;
  permissions: { can_confirm: boolean; can_upload: boolean; can_review: boolean; can_export: boolean };
  decision_history?: { evidence_id: string; revision: number; decision: string; rejection_code: string | null; actor: string; at: string }[];
  submission?: { state: "submitted"; submitted_at: string; snapshot_digest: string; destination?: string } | null;
};

export default function FinalReview({ claimId, snapshot, dirty, operationGate, operationPending, onOperationPending, interactionActive = false, isInteractionActive, onReturnToForm }: { claimId?: string; snapshot: Snapshot; dirty: boolean; operationGate: ClaimOperationGate; operationPending: boolean; onOperationPending: (pending: boolean) => void; interactionActive?: boolean; isInteractionActive?: () => boolean; onReturnToForm?: () => void }) {
  const customer = !claimId;
  const base = claimBase(claimId);
  const [review, setReview] = useState<Review | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [attestedDigest, setAttestedDigest] = useState<string | null>(null);
  const requestSequence = useRef(0);
  const receipts = useRef(memoryOperationStorage());
  const submitting = useRef(false);
  const mutation = useRef<AbortController | null>(null);
  const mounted = useRef(true);
  const downloads = useRef<Array<() => void>>([]);
  useEffect(() => { mounted.current = true; const resources = downloads.current; return () => { mounted.current = false; requestSequence.current += 1; mutation.current?.abort(); resources.forEach((release) => release()); }; }, []);
  const load = useCallback(async (signal?: AbortSignal) => {
    const sequence = ++requestSequence.current;
    const data = await currentClaimRequest(claimRequest<Review>(base + "/final-review", { signal }, customer), () => mounted.current && !signal?.aborted && requestSequence.current === sequence);
    if (data && mounted.current && !signal?.aborted && requestSequence.current === sequence) setReview((old) => old && old.snapshot.claim_revision > data.snapshot.claim_revision ? old : data);
  }, [base, customer]);
  useEffect(() => {
    const abort = new AbortController();
    const refresh = () => { void load(abort.signal).catch((caught: Error) => { if (!abort.signal.aborted) { setError(caught.message); if (caught instanceof ClaimError && [401, 403].includes(caught.status)) setReview(null); } }); };
    refresh(); const timer = setInterval(refresh, 5000);
    return () => { abort.abort(); requestSequence.current += 1; clearInterval(timer); };
  }, [load, snapshot.claim.revision, snapshot.watermark]);

  async function action(path: string, data: object) {
    if ((interactionActive || isInteractionActive?.()) && ["/confirm", "/exports", "/submit"].includes(path)) return;
    if (!review || !reviewMatchesCurrentSnapshot(review.snapshot, snapshot.claim, snapshot.form) || submitting.current || !operationGate.tryAcquire()) return;
    submitting.current = true;
    const abort = new AbortController(); mutation.current = abort;
    onOperationPending?.(true);
    setBusy(true); setBusyAction(path); setError(""); setNotice("");
    const storageKey = `claim-review:${snapshot.claim.claim_id}:${path}`;
    try {
      const pending = resolvePendingOperation(receipts.current, storageKey, JSON.stringify(data));
      if (!pending) throw new Error("Unable to prepare request");
      await claimRequest(base + path, { method: "POST", headers: { "Idempotency-Key": pending.key, "X-Claim-Context": snapshot.claim.claim_id }, body: pending.body, signal: abort.signal }, customer);
      clearPendingOperation(receipts.current, storageKey);
      if (!mounted.current || abort.signal.aborted) return;
      setAttestedDigest(null);
      setNotice(path === "/confirm" ? "Your confirmation was recorded by the claims service. This does not submit a claim to an insurer." : "Your request was recorded by the claims service.");
      try { await load(abort.signal); }
      catch { if (mounted.current) setError("Your request was recorded, but the saved review could not be refreshed. Retry loading the review before making another request."); }
    } catch (caught) {
      if (!mounted.current || abort.signal.aborted) return;
      if (caught instanceof ClaimError && caught.status >= 400 && caught.status < 500) clearPendingOperation(receipts.current, storageKey);
      setError((caught as Error).message);
      try { await load(abort.signal); } catch { if (mounted.current) setError(`${(caught as Error).message}. The saved review could not be refreshed; retry loading it before continuing.`); }
    } finally { submitting.current = false; mutation.current = null; operationGate.release(); onOperationPending(false); if (mounted.current) { setBusy(false); setBusyAction(null); } }
  }

  async function upload(requirement: string, file: File | undefined, replaces?: Evidence) {
    if (!file || !review || documentRequirementApplies(snapshot.form, requirement) !== true || submitting.current || review.snapshot.claim_revision !== snapshot.claim.revision || review.snapshot.form_revision !== snapshot.form.form_revision || (operationGate && !operationGate.tryAcquire())) return;
    submitting.current = true;
    const abort = new AbortController(); mutation.current = abort;
    onOperationPending?.(true);
    setBusy(true); setError(""); setNotice("Uploading and validating document…");
    const storageKey = `claim-upload:${snapshot.claim.claim_id}:${requirement}`;
    try {
      if (!file.size || file.size > 5 * 1024 * 1024) throw new Error("Choose a nonempty PDF, PNG or JPEG up to 5 MiB.");
      if (!["application/pdf", "image/png", "image/jpeg"].includes(file.type)) throw new Error("Choose a PDF, PNG or JPEG file with a supported media type.");
      const bytes = await file.arrayBuffer();
      const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))).map((n) => n.toString(16).padStart(2, "0")).join("");
      abort.signal.throwIfAborted();
      const body = { requirement_id: requirement, filename: file.name, expected_claim_revision: review.snapshot.claim_revision, replaces_id: replaces?.id, hash, media: file.type };
      const pending = resolvePendingOperation(receipts.current, storageKey, JSON.stringify(body));
      if (!pending) throw new Error("Unable to prepare upload");
      const saved = JSON.parse(pending.body) as typeof body;
      if (saved.hash !== hash || saved.filename !== file.name || saved.media !== file.type) throw new Error("A previous upload has an uncertain result. Reselect that exact file to retry it before choosing a replacement.");
      const query = new URLSearchParams({ requirement_id: saved.requirement_id, filename: saved.filename, expected_claim_revision: String(saved.expected_claim_revision) });
      if (saved.replaces_id) query.set("replaces_id", saved.replaces_id);
      await claimRequest(base + "/evidence?" + query, { method: "POST", headers: { "Content-Type": file.type, "Idempotency-Key": pending.key, "X-Claim-Context": snapshot.claim.claim_id }, body: bytes, signal: abort.signal }, customer);
      clearPendingOperation(receipts.current, storageKey);
      if (!mounted.current || abort.signal.aborted) return;
      setNotice("Uploaded. Scanning and operator review are separate steps.");
      try { await load(abort.signal); }
      catch { if (mounted.current) setError("Your document was uploaded, but its saved status could not be refreshed. Retry loading the review before uploading it again."); }
    } catch (caught) {
      if (!mounted.current || abort.signal.aborted) return;
      if (caught instanceof ClaimError && caught.status >= 400 && caught.status < 500) clearPendingOperation(receipts.current, storageKey);
      setError((caught as Error).message); setNotice("");
    } finally { submitting.current = false; mutation.current = null; operationGate.release(); onOperationPending(false); if (mounted.current) setBusy(false); }
  }

  async function download(path: string, filename: string) {
    if (submitting.current || (operationGate && !operationGate.tryAcquire())) return;
    submitting.current = true;
    const abort = new AbortController(); mutation.current = abort;
    onOperationPending?.(true);
    setBusy(true); setError("");
    try {
      const blob = await claimFile(base + path, customer, abort.signal);
      if (mounted.current && !abort.signal.aborted) downloads.current.push(downloadClaimBlob(blob, filename));
    } catch (caught) { if (mounted.current && !abort.signal.aborted) setError((caught as Error).message); }
    finally { submitting.current = false; mutation.current = null; operationGate.release(); onOperationPending(false); if (mounted.current) setBusy(false); }
  }

  if (!review) return <section aria-label="Final review"><p role={error ? "alert" : "status"}>{error || "Loading final review…"}</p>{error && <button className="mt-3 rounded border px-3 py-2" onClick={() => { setError(""); void load().catch((caught: Error) => setError(caught.message)); }}>Retry final review</button>}</section>;
  const matchesCurrentSnapshot = reviewMatchesCurrentSnapshot(review.snapshot, snapshot.claim, snapshot.form);
  const actionUnavailable = busy || operationPending || !matchesCurrentSnapshot;
  const revisions = { expected_claim_revision: review.snapshot.claim_revision, expected_form_revision: review.snapshot.form_revision };
  return <section className="min-w-0 space-y-5 break-words rounded border p-3 sm:p-5" aria-labelledby="final-review-heading">
    <h2 id="final-review-heading" className="text-xl font-semibold">Supporting documents and final review</h2>
    {onReturnToForm && <button type="button" onClick={onReturnToForm} className="min-h-11 rounded border px-3 py-2">Return to Claim Form to correct information</button>}
    {interactionActive && <p role="status" className="rounded border border-amber-200 p-3 text-sm">Pause or end the voice interaction before confirming this saved revision or requesting a PDF. You can still review and correct information.</p>}
    {!matchesCurrentSnapshot && <p role="status" className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm">This saved review is for an earlier claim/form revision. The current review is refreshing; historical confirmation and PDF status are shown below.</p>}
    {!customer && review.permissions.can_upload && ["registered", "scheduled"].includes(snapshot.claim.status) && <button className="rounded border p-2 disabled:opacity-40" disabled={actionUnavailable} onClick={() => void action("/reopen", { expected_claim_revision: review.snapshot.claim_revision })}>Begin / resume intake review</button>}
    {error && <div><p role="alert" className="text-red-700">{error}</p><button type="button" disabled={busy || operationPending} className="mt-2 min-h-11 rounded border px-3 py-2 disabled:opacity-40" onClick={() => { setError(""); void load().catch((caught: Error) => { if (mounted.current) setError(caught.message); }); }}>Refresh saved review</button></div>}<p role="status">{notice}</p>
    <p>PDF, PNG or JPEG; 5 MiB per file, 20 versions and 40 MiB per claim. Uploading does not mean verified. All downloads require current authorization.</p>
    {review.snapshot.requirements.filter((r) => r.kind === "document").map((requirement) => {
      const active = review.evidence.find((e) => e.requirement_id === requirement.id && e.review_status !== "superseded");
      const applicable = documentRequirementApplies(snapshot.form, requirement.id);
      return <section key={requirement.id} className="space-y-3 rounded border p-3"><h3 className="font-medium">{requirement.label}: {requirement.status}</h3>
        {active && <><p>{active.filename} · Uploaded · Scan: {active.scan_status} · Review: {active.review_status}{active.rejection_code && ` · ${active.rejection_code}`}</p>
          {active.scan_status === "unavailable" && <p>Malware scanner is unavailable or not configured. This document cannot be accepted until scanning passes.</p>}
          <button className="underline disabled:opacity-40" disabled={busy || operationPending || active.scan_status !== "clean"} onClick={() => void download(`/evidence/${active.id}/download`, active.filename)}>Download document</button>
          {review.permissions.can_review && <div className="flex flex-wrap gap-3"><button disabled={actionUnavailable || active.scan_status !== "clean"} className="rounded border p-2 disabled:opacity-40" onClick={() => void action(`/evidence/${active.id}/review`, { expected_claim_revision: revisions.expected_claim_revision, expected_evidence_revision: active.revision, decision: "accepted" })}>Accept document</button>
            <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); const data = new FormData(e.currentTarget); void action(`/evidence/${active.id}/review`, { expected_claim_revision: revisions.expected_claim_revision, expected_evidence_revision: active.revision, decision: "rejected", rejection_code: data.get("reason") }); }}><label>Rejection reason<select name="reason" disabled={actionUnavailable} className="border p-2"><option value="unreadable">Unreadable</option><option value="wrong_document">Wrong document</option><option value="incomplete">Incomplete</option><option value="replacement_required">Replacement required</option></select></label><button disabled={actionUnavailable} className="rounded border p-2 disabled:opacity-40">Reject / request replacement</button></form>
            {active.scan_status === "unavailable" && <button disabled={actionUnavailable} className="underline disabled:opacity-40" onClick={() => void action(`/evidence/${active.id}/rescan`, { expected_claim_revision: revisions.expected_claim_revision })}>Retry scan after configuration is restored</button>}</div>}
        </>}
        {requirement.status !== "not_applicable" && review.permissions.can_upload && <><label className="block text-sm">{active ? "Replace document" : "Upload document"}<input className="mt-2 block min-h-11 w-full min-w-0 max-w-full rounded border p-2 file:mr-2 file:rounded file:border-0 file:px-2 file:py-1" type="file" accept="application/pdf,image/png,image/jpeg" disabled={busy || operationPending || !matchesCurrentSnapshot || applicable !== true} onChange={(e) => { void upload(requirement.id, e.target.files?.[0], active); e.target.value = ""; }} /></label>{applicable !== true && <p role="status">{applicable === null ? "Save the related claim information before uploading; this document's applicability is not yet established." : "This document does not apply to the saved claim information."}</p>}</>}
        <details><summary>Document history</summary>{review.evidence.filter((e) => e.requirement_id === requirement.id).map((e) => <p key={e.id}>{e.filename} · revision {e.revision} · {e.scan_status} · {e.review_status}</p>)}</details>
      </section>;
    })}
    {!customer && <details><summary>Verification decision history (latest 100 document operations)</summary>{review.decision_history?.map((item) => <p key={`${item.evidence_id}:${item.revision}:${item.at}`}>{item.evidence_id} · revision {item.revision} · {item.decision} {item.rejection_code} · {item.actor} · {item.at}</p>)}</details>}
    <button type="button" className="rounded border px-3 py-2" onClick={() => window.print()}>Print saved review</button>
    <div className="claim-summary-print"><h3 className="font-semibold">Claim {snapshot.claim.claim_reference} · Saved intake review</h3><p>Claim revision {review.snapshot.claim_revision} · Form revision {review.snapshot.form_revision} · Schema {review.snapshot.schema_version}</p><p>{matchesCurrentSnapshot && review.ready && review.confirmation?.current ? "Current reviewed intake" : matchesCurrentSnapshot ? "Draft — incomplete or not confirmed" : "Historical review — a newer claim/form revision exists"}. This is not an insurer submission receipt.</p>
    <dl>{review.snapshot.fields.map((f) => { const display = reviewFieldDisplay(f); return <div key={f.id} className="break-inside-avoid border-b py-2"><dt className="font-medium">{f.label}</dt><dd className="whitespace-pre-wrap break-words">{display.value}<span className="mt-1 block text-sm">Field status: {display.status}</span></dd></div>; })}</dl><ul className="mt-4">{review.snapshot.requirements.map((requirement) => <li key={requirement.id}>{requirement.label}: {requirement.status.replaceAll("_", " ")}</li>)}</ul></div>
    {dirty && <p role="alert">You have unsaved field edits. Save or resolve them before confirming.</p>}
    {!review.ready && <div><p>Final confirmation is blocked:</p><ul>{review.blockers.map((b) => <li key={`${b.requirement_id}:${b.code}`}>{b.requirement_id}: {b.code}</li>)}</ul></div>}
    {review.confirmation && <p>{review.confirmation.current && matchesCurrentSnapshot ? "Current revision confirmed" : "Earlier confirmation is superseded or historical; review the current revision again"} · {review.confirmation.confirmed_at}</p>}
    {customer && <section aria-label="Submit intake for review" className="space-y-3 rounded border p-4">
      <h3 className="font-semibold">Submit your intake for claims review</h3>
      <p>Submission sends the saved intake to your claims team. It does not file a claim with an insurer.</p>
      {review.submission ? <p role="status">Intake submitted for claims review at {new Date(review.submission.submitted_at).toLocaleString()}. {review.submission.snapshot_digest !== review.snapshot_digest && "The submitted snapshot is preserved; the current record has since changed."}</p> :
        <button type="button" className="min-h-11 rounded bg-neutral-900 px-4 text-white disabled:opacity-40" disabled={busy || operationPending || interactionActive || dirty || !matchesCurrentSnapshot || !review.ready || !review.confirmation?.current} onClick={() => void action("/submit", { ...revisions, snapshot_digest: review.snapshot_digest, text_version: "final-intake-accuracy-v1", authorize_submission: true })}>{busyAction === "/submit" ? "Submitting intake…" : "Submit intake for claims review"}</button>}
    </section>}
    {customer && <><label className="block"><input type="checkbox" checked={attestedDigest === review.snapshot_digest} disabled={busy || operationPending || interactionActive || dirty || !matchesCurrentSnapshot || !review.permissions.can_confirm} onChange={(e) => setAttestedDigest(e.target.checked ? review.snapshot_digest : null)} /> I have reviewed this saved revision and confirm the intake information is accurate. This does not submit a claim to an insurer.</label><button className="rounded border p-2 disabled:opacity-40" disabled={busy || operationPending || interactionActive || dirty || !matchesCurrentSnapshot || attestedDigest !== review.snapshot_digest || !review.permissions.can_confirm} onClick={() => void action("/confirm", { ...revisions, snapshot_digest: review.snapshot_digest, text_version: "final-intake-accuracy-v1" })}>Confirm reviewed revision</button></>}
    <button className="rounded border p-2 disabled:opacity-40" disabled={busy || operationPending || interactionActive || dirty || !matchesCurrentSnapshot || !review.permissions.can_export || !review.confirmation?.current || !review.ready} onClick={() => void action("/exports", revisions)}>Generate intake summary PDF</button>
    {review.exports.map((item) => { const current = matchesCurrentSnapshot && item.current; return <div key={item.id}><p>PDF · Claim {item.claim_revision} / Form {item.form_revision} · {item.status} · {current ? "Current" : "Superseded or historical"}{item.error_code && ` · ${item.error_code}`}</p><button className="underline disabled:opacity-40" disabled={busy || operationPending || item.status !== "ready"} onClick={() => void download(`/exports/${item.id}/download`, `claim-summary-r${item.claim_revision}.pdf`)}>Download {current ? "current" : "historical"} PDF</button>{item.status === "failed" && current && <button className="ml-3 underline" disabled={busy || operationPending} onClick={() => void action("/exports", revisions)}>Retry PDF generation</button>}</div>; })}
    <p>Customer confirmation, operator review and insurer submission are separate. This workflow does not submit to an insurer.</p>
    <style jsx global>{`@media print { @page { margin: 12mm; } body:has(.claim-summary-print) *:not(:has(.claim-summary-print)):not(.claim-summary-print):not(.claim-summary-print *) { display: none !important; } body:has(.claim-summary-print), body *:has(.claim-summary-print) { display: block !important; height: auto !important; min-height: 0 !important; margin: 0 !important; padding: 0 !important; border: 0 !important; } .claim-summary-print { display: block !important; width: auto; background: white; color: black; } }`}</style>
  </section>;
}
