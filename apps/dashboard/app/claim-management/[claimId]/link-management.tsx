"use client";

import { useCallback, useEffect, useState } from "react";
import { claimBase, claimRequest, ClaimError, type Snapshot } from "../../lib/claims";
import { clearPendingOperation, resolvePendingOperation } from "../../lib/claim-operation";

type Grant = { grant_id: string; generation: number; expires_at: string; revoked: boolean; exchanged: boolean };
type Delivery = { notification_id: string; channel: string; state: string; error_code: string | null };
export default function LinkManagement({ claimId }: { claimId: string }) {
  const [grants, setGrants] = useState<Grant[]>([]), [deliveries, setDeliveries] = useState<Delivery[]>([]), [calls, setCalls] = useState<{ call_request_id: string; state: string }[]>([]);
  const [channel, setChannel] = useState("sms"), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => { const base = claimBase(claimId); const [g, d, c] = await Promise.all([claimRequest<Grant[]>(base + "/access-links"), claimRequest<Delivery[]>(base + "/notifications"), claimRequest<{ call_request_id: string; state: string }[]>(base + "/calls")]); setGrants(g); setDeliveries(d); setCalls(c); }, [claimId]);
  useEffect(() => { const refresh = () => { void load().catch((e: Error) => setError(e.message)); }; refresh(); const timer = setInterval(refresh, 10000); return () => clearInterval(timer); }, [load]);
  async function action(kind: "create" | "resend" | "revoke", grant?: Grant, reason = "Customer requested access", consent = "") {
    setBusy(true); setError(""); setNotice("");
    try {
      const suffix = kind === "create" ? "/access-links" : `/access-links/${grant!.grant_id}/${kind}`;
      const storageKey = `xymphony-claim-operation:${claimId}:${suffix}`;
      let pending = resolvePendingOperation(sessionStorage, storageKey, "");
      const isRetry = pending !== null;
      if (!pending) {
        const snapshot = await claimRequest<Snapshot>(claimBase(claimId) + "/live-snapshot");
        const body = kind === "revoke" ? { reason } : { channel, expected_claim_revision: snapshot.claim.revision, reason, consent_reference: consent };
        pending = resolvePendingOperation(sessionStorage, storageKey, JSON.stringify(body));
        if (!pending) throw new Error("Unable to prepare the link operation");
      }
      if (isRetry) setNotice("Retrying the same pending operation with its original request and idempotency key.");
      await claimRequest(claimBase(claimId) + suffix, { method: "POST", headers: { "Idempotency-Key": pending.key }, body: pending.body });
      clearPendingOperation(sessionStorage, storageKey);
      await load();
      setNotice("Operation completed. A queued or accepted notification is not proof of delivery.");
    } catch (e) {
      // A definite client error means the server rejected this operation. A
      // network/5xx failure is ambiguous, so preserve its original body and key.
      if (e instanceof ClaimError && e.status >= 400 && e.status < 500) {
        const suffix = kind === "create" ? "/access-links" : `/access-links/${grant!.grant_id}/${kind}`;
        clearPendingOperation(sessionStorage, `xymphony-claim-operation:${claimId}:${suffix}`);
      }
      setError((e as Error).message);
    } finally { setBusy(false); }
  }
  return <section className="mx-auto max-w-4xl space-y-5 p-6"><h2 className="text-xl font-semibold">Secure access delivery</h2><p>Delivery uses the registered recipient, independent of edited form contact details. Configuration and destination policy must be enabled. Queued or accepted does not mean delivered.</p><p role="alert">{error}</p><p role="status">{notice}</p>
    <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); const data = new FormData(e.currentTarget); void action("create", undefined, String(data.get("reason")), String(data.get("consent"))); }}><label>Channel<select className="ml-3 border p-2" value={channel} onChange={(e) => setChannel(e.target.value)}><option value="sms">SMS (requires configured permission)</option><option value="whatsapp">WhatsApp (requires approved template)</option></select></label><label className="block">Delivery reason<input name="reason" required maxLength={200} className="ml-3 border p-2" /></label><label className="block">Consent reference<input name="consent" required pattern="[A-Za-z0-9_.:-]+" maxLength={128} className="ml-3 border p-2" /></label><button disabled={busy} className="rounded border px-3 py-2">Queue secure access link</button></form>
    <h3>Access grants</h3>{grants.map((grant) => <div className="space-x-3 border p-3" key={grant.grant_id}><p>Generation {grant.generation} · Expires {grant.expires_at} · {grant.revoked ? "Revoked" : grant.exchanged ? "Exchanged" : "Available"}</p><button disabled={busy || grant.revoked} className="underline" onClick={() => void action("revoke", grant, "Operator revoked access")}>Revoke</button><form className="mt-3" onSubmit={(e) => { e.preventDefault(); const data = new FormData(e.currentTarget); void action("resend", grant, "Customer requested replacement link", String(data.get("consent"))); }}><label>Consent reference for resend<input name="consent" required pattern="[A-Za-z0-9_.:-]+" className="mx-3 border p-2" /></label><button disabled={busy} className="underline">Rotate and resend</button></form></div>)}
    <h3>Notification history (latest 100)</h3>{deliveries.map((delivery) => <p key={delivery.notification_id}>{delivery.channel}: {delivery.state}{delivery.error_code ? ` (${delivery.error_code})` : ""}</p>)}<h3>Call history</h3>{calls.map((call) => <p key={call.call_request_id}>{call.state}</p>)}</section>;
}
