"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { claimBase, claimRequest, ClaimError, type Snapshot } from "../../lib/claims";
import { clearPendingOperation, resolvePendingOperation } from "../../lib/claim-operation";

type Evidence = { id: string; requirement_id: string; filename: string; size: number; content_hash: string; revision: number; scan_status: string; review_status: string; rejection_code: string | null };
type Export = { id: string; status: string; claim_revision: number; form_revision: number; current: boolean; error_code: string | null };
type Review = {
  snapshot: { claim_revision: number; form_revision: number; schema_version: number; fields: { id: string; label: string; value: unknown; managed_by_operator: boolean }[]; requirements: { id: string; label: string; kind: string; status: string }[] };
  snapshot_digest: string; ready: boolean; blockers: { code: string; requirement_id: string }[];
  evidence: Evidence[]; exports: Export[]; confirmation: { current: boolean; confirmed_at: string } | null;
  permissions: { can_confirm: boolean; can_upload: boolean; can_review: boolean; can_export: boolean };
  decision_history?: { evidence_id: string; revision: number; decision: string; rejection_code: string | null; actor: string; at: string }[];
};

export default function FinalReview({ claimId, snapshot, dirty }: { claimId?: string; snapshot: Snapshot; dirty: boolean }) {
  const customer = !claimId;
  const base = claimBase(claimId);
  const [review, setReview] = useState<Review | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [attestedDigest, setAttestedDigest] = useState<string | null>(null);
  const requestSequence = useRef(0);
  const load = useCallback(async () => {
    const sequence = ++requestSequence.current;
    const data = await claimRequest<Review>(base + "/final-review", undefined, customer);
    if (requestSequence.current === sequence) setReview((old) => old && old.snapshot.claim_revision > data.snapshot.claim_revision ? old : data);
  }, [base, customer]);
  useEffect(() => {
    let stopped = false;
    const refresh = () => { void load().catch((caught: Error) => { if (!stopped) { setError(caught.message); if (caught instanceof ClaimError && caught.status === 401) setReview(null); } }); };
    refresh(); const timer = setInterval(refresh, 5000);
    return () => { stopped = true; clearInterval(timer); };
  }, [load, snapshot.claim.revision, snapshot.watermark]);

  async function action(path: string, data: object) {
    setBusy(true); setError(""); setNotice("");
    const storageKey = `claim-review:${snapshot.claim.claim_id}:${path}`;
    try {
      const pending = resolvePendingOperation(sessionStorage, storageKey, JSON.stringify(data));
      if (!pending) throw new Error("Unable to prepare request");
      await claimRequest(base + path, { method: "POST", headers: { "Idempotency-Key": pending.key, "X-Claim-Context": snapshot.claim.claim_id }, body: pending.body }, customer);
      clearPendingOperation(sessionStorage, storageKey);
      setAttestedDigest(null); await load(); setNotice("Saved. Current state was retrieved from the server.");
    } catch (caught) {
      if (caught instanceof ClaimError && caught.status >= 400 && caught.status < 500) clearPendingOperation(sessionStorage, storageKey);
      setError((caught as Error).message); await load().catch(() => {});
    } finally { setBusy(false); }
  }

  async function upload(requirement: string, file: File | undefined, replaces?: Evidence) {
    if (!file || !review) return;
    setBusy(true); setError(""); setNotice("Uploading and validating document…");
    const storageKey = `claim-upload:${snapshot.claim.claim_id}:${requirement}`;
    try {
      if (!file.size || file.size > 5 * 1024 * 1024) throw new Error("Choose a nonempty PDF, PNG or JPEG up to 5 MiB.");
      const bytes = await file.arrayBuffer();
      const hash = Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256", bytes))).map((n) => n.toString(16).padStart(2, "0")).join("");
      const body = { requirement_id: requirement, filename: file.name, expected_claim_revision: review.snapshot.claim_revision, replaces_id: replaces?.id, hash, media: file.type };
      const pending = resolvePendingOperation(sessionStorage, storageKey, JSON.stringify(body));
      if (!pending) throw new Error("Unable to prepare upload");
      const saved = JSON.parse(pending.body) as typeof body;
      if (saved.hash !== hash || saved.filename !== file.name || saved.media !== file.type) throw new Error("A previous upload has an uncertain result. Reselect that exact file to retry it before choosing a replacement.");
      const query = new URLSearchParams({ requirement_id: saved.requirement_id, filename: saved.filename, expected_claim_revision: String(saved.expected_claim_revision) });
      if (saved.replaces_id) query.set("replaces_id", saved.replaces_id);
      await claimRequest(base + "/evidence?" + query, { method: "POST", headers: { "Content-Type": file.type, "Idempotency-Key": pending.key, "X-Claim-Context": snapshot.claim.claim_id }, body: bytes }, customer);
      clearPendingOperation(sessionStorage, storageKey);
      setNotice("Uploaded. Scanning and operator review are separate steps."); await load();
    } catch (caught) {
      if (caught instanceof ClaimError && caught.status >= 400 && caught.status < 500) clearPendingOperation(sessionStorage, storageKey);
      setError((caught as Error).message); setNotice("");
    } finally { setBusy(false); }
  }

  async function download(path: string, filename: string) {
    setBusy(true); setError("");
    try {
      const headers = new Headers();
      if (!customer) headers.set("Authorization", `Bearer ${localStorage.getItem("xymphony_access_token") ?? ""}`);
      const response = await fetch(base + path, { headers, credentials: "same-origin", cache: "no-store" });
      if (!response.ok) { const data = await response.json(); throw new Error(data.message ?? "Download unavailable"); }
      const objectUrl = URL.createObjectURL(await response.blob());
      const link = document.createElement("a"); link.href = objectUrl; link.download = filename; link.click();
      URL.revokeObjectURL(objectUrl);
    } catch (caught) { setError((caught as Error).message); }
    finally { setBusy(false); }
  }

  if (!review) return <section aria-label="Final review"><p role="status">{error || "Loading final review…"}</p></section>;
  const revisions = { expected_claim_revision: review.snapshot.claim_revision, expected_form_revision: review.snapshot.form_revision };
  return <section className="space-y-5 rounded border p-5" aria-labelledby="final-review-heading">
    <h2 id="final-review-heading" className="text-xl font-semibold">Supporting documents and final review</h2>
    {!customer && review.permissions.can_upload && ["registered", "scheduled"].includes(snapshot.claim.status) && <button className="rounded border p-2" disabled={busy} onClick={() => void action("/reopen", { expected_claim_revision: review.snapshot.claim_revision })}>Begin / resume intake review</button>}
    {error && <p role="alert" className="text-red-700">{error}</p>}<p role="status">{notice}</p>
    <p>PDF, PNG or JPEG; 5 MiB per file, 20 versions and 40 MiB per claim. Uploading does not mean verified. All downloads require current authorization.</p>
    {review.snapshot.requirements.filter((r) => r.kind === "document").map((requirement) => {
      const active = review.evidence.find((e) => e.requirement_id === requirement.id && e.review_status !== "superseded");
      return <section key={requirement.id} className="space-y-3 rounded border p-3"><h3 className="font-medium">{requirement.label}: {requirement.status}</h3>
        {active && <><p>{active.filename} · Uploaded · Scan: {active.scan_status} · Review: {active.review_status}{active.rejection_code && ` · ${active.rejection_code}`}</p>
          {active.scan_status === "unavailable" && <p>Malware scanner is unavailable or not configured. This document cannot be accepted until scanning passes.</p>}
          <button className="underline disabled:opacity-40" disabled={busy || active.scan_status !== "clean"} onClick={() => void download(`/evidence/${active.id}/download`, active.filename)}>Download document</button>
          {review.permissions.can_review && <div className="flex flex-wrap gap-3"><button disabled={busy || active.scan_status !== "clean"} className="rounded border p-2 disabled:opacity-40" onClick={() => void action(`/evidence/${active.id}/review`, { expected_claim_revision: revisions.expected_claim_revision, expected_evidence_revision: active.revision, decision: "accepted" })}>Accept document</button>
            <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); const data = new FormData(e.currentTarget); void action(`/evidence/${active.id}/review`, { expected_claim_revision: revisions.expected_claim_revision, expected_evidence_revision: active.revision, decision: "rejected", rejection_code: data.get("reason") }); }}><label>Rejection reason<select name="reason" className="border p-2"><option value="unreadable">Unreadable</option><option value="wrong_document">Wrong document</option><option value="incomplete">Incomplete</option><option value="replacement_required">Replacement required</option></select></label><button disabled={busy} className="rounded border p-2">Reject / request replacement</button></form>
            {active.scan_status === "unavailable" && <button disabled={busy} className="underline" onClick={() => void action(`/evidence/${active.id}/rescan`, { expected_claim_revision: revisions.expected_claim_revision })}>Retry scan after configuration is restored</button>}</div>}
        </>}
        {requirement.status !== "not_applicable" && review.permissions.can_upload && <label className="block">{active ? "Replace document" : "Upload document"}<input className="block" type="file" accept="application/pdf,image/png,image/jpeg" disabled={busy} onChange={(e) => { void upload(requirement.id, e.target.files?.[0], active); e.target.value = ""; }} /></label>}
        <details><summary>Document history</summary>{review.evidence.filter((e) => e.requirement_id === requirement.id).map((e) => <p key={e.id}>{e.filename} · revision {e.revision} · {e.scan_status} · {e.review_status}</p>)}</details>
      </section>;
    })}
    {!customer && <details><summary>Verification decision history (latest 100 document operations)</summary>{review.decision_history?.map((item) => <p key={`${item.evidence_id}:${item.revision}:${item.at}`}>{item.evidence_id} · revision {item.revision} · {item.decision} {item.rejection_code} · {item.actor} · {item.at}</p>)}</details>}
    <h3 className="font-semibold">Review persisted information</h3><p>Claim revision {review.snapshot.claim_revision} · Form revision {review.snapshot.form_revision} · Schema {review.snapshot.schema_version}</p>
    <dl>{review.snapshot.fields.map((f) => <div key={f.id} className="border-b py-2"><dt className="font-medium">{f.label}</dt><dd className="whitespace-pre-wrap break-words">{f.managed_by_operator ? "Managed by your operator" : f.value === null ? "Not provided" : String(f.value)}</dd></div>)}</dl>
    {dirty && <p role="alert">You have unsaved field edits. Save or resolve them before confirming.</p>}
    {!review.ready && <div><p>Final confirmation is blocked:</p><ul>{review.blockers.map((b) => <li key={`${b.requirement_id}:${b.code}`}>{b.requirement_id}: {b.code}</li>)}</ul></div>}
    {review.confirmation && <p>{review.confirmation.current ? "Current revision confirmed" : "Earlier confirmation is superseded; review and confirm this revision again"} · {review.confirmation.confirmed_at}</p>}
    {customer && <><label className="block"><input type="checkbox" checked={attestedDigest === review.snapshot_digest} disabled={busy || dirty || !review.permissions.can_confirm} onChange={(e) => setAttestedDigest(e.target.checked ? review.snapshot_digest : null)} /> I have reviewed this saved revision and confirm the intake information is accurate. This does not submit a claim to an insurer.</label><button className="rounded border p-2 disabled:opacity-40" disabled={busy || dirty || attestedDigest !== review.snapshot_digest || !review.permissions.can_confirm} onClick={() => void action("/confirm", { ...revisions, snapshot_digest: review.snapshot_digest, text_version: "final-intake-accuracy-v1" })}>Confirm reviewed revision</button></>}
    <button className="rounded border p-2 disabled:opacity-40" disabled={busy || dirty || !review.permissions.can_export || !review.confirmation?.current || !review.ready} onClick={() => void action("/exports", revisions)}>Generate intake summary PDF</button>
    {review.exports.map((item) => <div key={item.id}><p>PDF · Claim {item.claim_revision} / Form {item.form_revision} · {item.status} · {item.current ? "Current" : "Superseded"}{item.error_code && ` · ${item.error_code}`}</p><button className="underline disabled:opacity-40" disabled={busy || item.status !== "ready"} onClick={() => void download(`/exports/${item.id}/download`, `claim-summary-r${item.claim_revision}.pdf`)}>Download {item.current ? "current" : "historical"} PDF</button>{item.status === "failed" && item.current && <button className="ml-3 underline" disabled={busy} onClick={() => void action("/exports", revisions)}>Retry PDF generation</button>}</div>)}
    <p>Customer confirmation, operator review and insurer submission are separate. This workflow does not submit to an insurer.</p>
  </section>;
}
