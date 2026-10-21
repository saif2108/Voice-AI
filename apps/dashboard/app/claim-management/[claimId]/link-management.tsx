"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { claimBase, claimRequest, ClaimError, type Snapshot } from "../../lib/claims";
import { clearPendingOperation, memoryOperationStorage, resolvePendingOperation } from "../../lib/claim-operation";
import { grantAvailability } from "../../lib/claim-workflow";

type Grant = { grant_id: string; generation: number; expires_at: string; revoked: boolean; exchanged: boolean };
type Delivery = { notification_id: string; channel: string; state: string; error_code: string | null };
export default function LinkManagement({ claimId, canManage = false }: { claimId: string; canManage?: boolean }) {
  const receipts = useRef(memoryOperationStorage());
  const submitting = useRef(false);
  const sequence = useRef(0);
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; sequence.current += 1; }; }, []);
  const [grants, setGrants] = useState<Grant[]>([]), [deliveries, setDeliveries] = useState<Delivery[]>([]), [calls, setCalls] = useState<{ call_request_id: string; state: string }[]>([]);
  const [channel, setChannel] = useState("sms"), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [expiryCheck, setExpiryCheck] = useState(() => Date.now());
  useEffect(() => {
    const now = Date.now();
    const nextExpiry = Math.min(...grants.filter((grant) => !grant.revoked).map((grant) => Date.parse(grant.expires_at)).filter((expiry) => expiry > now));
    if (!Number.isFinite(nextExpiry)) return;
    const timer = setTimeout(() => setExpiryCheck(Date.now()), Math.min(2_147_483_647, nextExpiry - now + 1));
    return () => clearTimeout(timer);
  }, [grants, expiryCheck]);
  const load = useCallback(async (signal?: AbortSignal) => { const request = ++sequence.current; const base = claimBase(claimId); const [g, d, c] = await Promise.all([claimRequest<Grant[]>(base + "/access-links", { signal }), claimRequest<Delivery[]>(base + "/notifications", { signal }), claimRequest<{ call_request_id: string; state: string }[]>(base + "/calls", { signal })]); if (!signal?.aborted && request === sequence.current) { setGrants(g); setDeliveries(d); setCalls(c); setLoaded(true); setError(""); } }, [claimId]);
  useEffect(() => { const abort = new AbortController(); const refresh = () => { void load(abort.signal).catch((e: Error) => { if (!abort.signal.aborted) setError(e.message); }); }; refresh(); const timer = setInterval(refresh, 10000); return () => { abort.abort(); sequence.current += 1; clearInterval(timer); }; }, [load]);
  async function action(kind: "create" | "resend" | "revoke", grant?: Grant, reason = "Customer requested access", consent = "") {
    if (!canManage || submitting.current) return;
    submitting.current = true;
    setBusy(true); setError(""); setNotice("");
    try {
      const suffix = kind === "create" ? "/access-links" : `/access-links/${grant!.grant_id}/${kind}`;
      const storageKey = `xymphony-claim-operation:${claimId}:${suffix}`;
      let pending = resolvePendingOperation(receipts.current, storageKey, "");
      const isRetry = pending !== null;
      if (!pending) {
        const snapshot = await claimRequest<Snapshot>(claimBase(claimId) + "/live-snapshot");
        const body = kind === "revoke" ? { reason } : { channel, expected_claim_revision: snapshot.claim.revision, reason, consent_reference: consent };
        pending = resolvePendingOperation(receipts.current, storageKey, JSON.stringify(body));
        if (!pending) throw new Error("Unable to prepare the link operation");
      }
      if (!mounted.current) return;
      if (isRetry) setNotice("Retrying the same pending operation with its original request and idempotency key.");
      await claimRequest(claimBase(claimId) + suffix, { method: "POST", headers: { "Idempotency-Key": pending.key }, body: pending.body });
      clearPendingOperation(receipts.current, storageKey);
      if (!mounted.current) return;
      await load();
      if (mounted.current) setNotice("Operation completed. A queued or accepted notification is not proof of delivery.");
    } catch (e) {
      // A definite client error means the server rejected this operation. A
      // network/5xx failure is ambiguous, so preserve its original body and key.
      if (e instanceof ClaimError && e.status >= 400 && e.status < 500) {
        const suffix = kind === "create" ? "/access-links" : `/access-links/${grant!.grant_id}/${kind}`;
        clearPendingOperation(receipts.current, `xymphony-claim-operation:${claimId}:${suffix}`);
      }
      if (mounted.current) setError((e as Error).message);
    } finally { submitting.current = false; if (mounted.current) setBusy(false); }
  }
  return <section className="mx-auto max-w-4xl space-y-5 p-6"><h2 className="text-xl font-semibold">Secure access delivery</h2><p>Delivery uses the registered recipient, independent of edited form contact details. Configuration and destination policy must be enabled. Queued or accepted does not mean delivered.</p><p role="alert">{error}</p><p role="status">{notice}</p>
    {!loaded && !error && <p role="status">Loading access and delivery history…</p>}
    <button type="button" disabled={busy} className="rounded border px-3 py-2 disabled:opacity-40" onClick={() => { void load().catch((caught: Error) => { if (mounted.current) setError(caught.message); }); }}>Refresh access history</button>
    {canManage && <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); const data = new FormData(e.currentTarget); void action("create", undefined, String(data.get("reason")), String(data.get("consent"))); }}><label className="block text-sm">Channel<select className="mt-1 block min-h-10 w-full rounded border p-2" value={channel} onChange={(e) => setChannel(e.target.value)}><option value="sms">SMS (requires configured permission)</option><option value="whatsapp">WhatsApp (requires approved template)</option></select></label><label className="block text-sm">Delivery reason<input name="reason" required maxLength={200} className="mt-1 block min-h-10 w-full rounded border p-2" /></label><label className="block text-sm">Consent reference<input name="consent" required pattern="[A-Za-z0-9_.:-]+" maxLength={128} className="mt-1 block min-h-10 w-full rounded border p-2" /></label><button disabled={busy} className="rounded border px-3 py-2 disabled:opacity-40">Queue secure access link</button></form>}
    <h3>Access grants</h3>{loaded && !error && grants.length === 0 && <p>No access grants yet.</p>}{grants.map((grant) => <div className="space-y-3 break-words border p-3" key={grant.grant_id}><p>Generation {grant.generation} · Expires {grant.expires_at} · {grantAvailability(grant)}</p><button disabled={!canManage || busy || grant.revoked} className="underline disabled:opacity-40" onClick={() => { if (window.confirm("Revoke this customer's secure access grant?")) void action("revoke", grant, "Operator revoked access"); }}>Revoke</button>{canManage && <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); const data = new FormData(e.currentTarget); void action("resend", grant, "Customer requested replacement link", String(data.get("consent"))); }}><label className="block">Consent reference for resend<input name="consent" required disabled={busy} pattern="[A-Za-z0-9_.:-]+" maxLength={128} className="mt-1 block w-full border p-2" /></label><button disabled={busy} className="underline disabled:opacity-40">Rotate and resend</button></form>}</div>)}
    <h3>Notification history (latest 100)</h3>{deliveries.map((delivery) => <p key={delivery.notification_id}>{delivery.channel}: {delivery.state}{delivery.error_code ? ` (${delivery.error_code})` : ""}</p>)}<h3>Call history</h3>{calls.map((call) => <p key={call.call_request_id}>{call.state}</p>)}</section>;
}
