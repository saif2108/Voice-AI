"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { claimBase, claimRequest } from "../../lib/claims";
import { currentClaimRequest } from "../../lib/claim-request-guard";
import { grantAvailability, maskedClaimRecipient } from "../../lib/claim-workflow";
import { customerLinkStorage, pendingCustomerLink, notificationPresentation, requestCustomerLink, localCustomerLinkCapability, requestLocalCustomerLink, copyLocalCustomerLink, localCustomerLinkFailure, type PendingCustomerLink, type AccessGrant as Grant, type LinkNotification as Delivery, type LinkChannel } from "../../lib/claim-links";

export default function LinkManagement({ claimId, canManage = false, canIssueLocalLink = false, recipient }: { claimId: string; canManage?: boolean; canIssueLocalLink?: boolean; recipient?: string }) {
  const submitting = useRef(false);
  const sequence = useRef(0);
  const mounted = useRef(true);
  const mutation = useRef<AbortController | null>(null);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; sequence.current += 1; mutation.current?.abort(); }; }, []);
  const [grants, setGrants] = useState<Grant[]>([]), [deliveries, setDeliveries] = useState<Delivery[]>([]);
  const [channel, setChannel] = useState<LinkChannel | "">(""), [error, setError] = useState(""), [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [localLinkEnabled, setLocalLinkEnabled] = useState(false);
  const [localLink, setLocalLink] = useState("");
  const [localBusy, setLocalBusy] = useState(false);
  const [localNotice, setLocalNotice] = useState("");
  const [localError, setLocalError] = useState("");
  const localLinkRef = useRef("");
  const [loaded, setLoaded] = useState(false);
  const [pending, setPending] = useState<PendingCustomerLink | null>(null);
  const [recoveryError, setRecoveryError] = useState("");
  const refreshRecovery = useCallback(() => {
    if (!mounted.current) return;
    try { setPending(pendingCustomerLink(claimId, customerLinkStorage())); setRecoveryError(""); }
    catch (caught) { setRecoveryError((caught as Error).message); }
  }, [claimId]);
  const [expiryCheck, setExpiryCheck] = useState(() => Date.now());
  useEffect(() => {
    if (!canIssueLocalLink) return;
    const abort = new AbortController();
    void localCustomerLinkCapability(claimId, abort.signal)
      .then((enabled) => { if (!abort.signal.aborted) setLocalLinkEnabled(enabled); })
      .catch(() => { if (!abort.signal.aborted) setLocalLinkEnabled(false); });
    return () => { abort.abort(); localLinkRef.current = ""; };
  }, [canIssueLocalLink, claimId]);
  useEffect(() => {
    const now = Date.now();
    const nextExpiry = Math.min(...grants.filter((grant) => !grant.revoked).map((grant) => Date.parse(grant.expires_at)).filter((expiry) => expiry > now));
    if (!Number.isFinite(nextExpiry)) return;
    const timer = setTimeout(() => setExpiryCheck(Date.now()), Math.min(2_147_483_647, nextExpiry - now + 1));
    return () => clearTimeout(timer);
  }, [grants, expiryCheck]);
  const load = useCallback(async (signal?: AbortSignal) => {
    refreshRecovery();
    const request = ++sequence.current, base = claimBase(claimId);
    const result = await currentClaimRequest(Promise.all([
      claimRequest<Grant[]>(base + "/access-links", { signal }),
      claimRequest<Delivery[]>(base + "/notifications", { signal }),
    ]), () => mounted.current && !signal?.aborted && request === sequence.current);
    if (result && mounted.current && !signal?.aborted && request === sequence.current) {
      const [g, d] = result;
      setGrants(g); setDeliveries(d); setLoaded(true); setError("");
    }
  }, [claimId, refreshRecovery]);
  useEffect(() => { const abort = new AbortController(); const refresh = () => { void load(abort.signal).catch((e: Error) => { if (!abort.signal.aborted) setError(e.message); }); }; refresh(); const timer = setInterval(refresh, 10000); return () => { abort.abort(); sequence.current += 1; clearInterval(timer); }; }, [load]);
  async function action(kind: "create" | "resend" | "revoke", grant?: Grant, reason = "Customer requested access", consent = "", retry?: PendingCustomerLink) {
    if (!canManage || submitting.current) return;
    submitting.current = true;
    const abort = new AbortController(); mutation.current = abort;
    setBusy(true); setError(""); setNotice("");
    const grantId = retry?.grantId ?? grant?.grant_id;
    try {
      const result = await requestCustomerLink(claimId, { kind, grantId, channel: retry?.channel ?? channel, reason, consent }, customerLinkStorage(), abort.signal);
      if (!mounted.current) return;
      // Retain the successful command receipt even if refreshing history fails.
      sequence.current += 1;
      setGrants((old) => [result, ...old.filter((item) => item.grant_id !== result.grant_id).map((item) => kind === "resend" && item.grant_id === grantId ? { ...item, revoked: true } : item)]);
      if (result.notification) { const notification = result.notification; setDeliveries((old) => [notification, ...old.filter((item) => item.notification_id !== notification.notification_id)]); }
      const delivery = notificationPresentation(result.notification?.state ?? "");
      setNotice(kind === "revoke" ? "The access grant was revoked. Previously sent messages cannot be recalled." : `Access request recorded. ${delivery.label}: ${delivery.detail}`);
      try { await load(abort.signal); }
      catch { if (mounted.current) setError("The request was recorded, but history could not be refreshed. Use Refresh access history before making another request."); }
    } catch (e) {
      if (mounted.current && !abort.signal.aborted) setError(`${(e as Error).message} If the result is uncertain, retrying this operation reuses its original request; do not create another request from a different tab.`);
    } finally { submitting.current = false; mutation.current = null; if (mounted.current) { setBusy(false); refreshRecovery(); } }
  }
  async function createLocalLink() {
    if (!canIssueLocalLink || !localLinkEnabled || localBusy || busy || pending || recoveryError) return;
    setLocalBusy(true); setLocalError(""); setLocalNotice(""); localLinkRef.current = ""; setLocalLink("");
    const abort = new AbortController(); mutation.current = abort;
    try {
      const url = await requestLocalCustomerLink(claimId, abort.signal);
      if (!mounted.current || abort.signal.aborted) return;
      localLinkRef.current = url; setLocalLink(url); setLocalNotice("Link created once. Copy it into a separate private browser window; it will not be saved by this dashboard.");
      void load().catch(() => {});
    } catch (caught) {
      if (mounted.current && !abort.signal.aborted) setLocalError(localCustomerLinkFailure(caught));
    } finally {
      if (mutation.current === abort) mutation.current = null;
      if (mounted.current) setLocalBusy(false);
    }
  }
  async function copyLocalLink() {
    const url = localLinkRef.current;
    if (!url) return;
    try {
      await copyLocalCustomerLink(url, navigator.clipboard);
      localLinkRef.current = ""; setLocalLink(""); setLocalError(""); setLocalNotice("Copied. The link was cleared from this page; paste it into the private customer test browser now.");
    } catch {
      setLocalError("Clipboard access was unavailable. Select and copy the one-time link manually, then leave this page to clear it.");
    }
  }
  return <section className="mx-auto w-full min-w-0 max-w-4xl space-y-5 break-words p-4 sm:p-6"><h2 className="text-xl font-semibold">Request customer information</h2><p className="text-sm">Send a secure link to the claim’s registered recipient so they can save information, upload documents and review their intake on a phone. Edited form contact details do not change the delivery recipient.</p><p className="text-sm text-neutral-600">The configured service delivers the private link directly; it is not returned here for copying. WhatsApp requires an approved template. A queued or accepted request is not proof of delivery.</p>{error && <p role="alert" className="text-sm text-red-700">{error}</p>}{notice && <p role="status" className="rounded border p-3 text-sm">{notice}</p>}
    {canIssueLocalLink && localLinkEnabled && <section className="space-y-3 rounded border border-amber-400 bg-amber-50 p-3" aria-label="Local customer test link"><h3 className="font-semibold">LOCAL TEST LINK</h3><p className="text-sm">Creates a claim-specific test grant without sending SMS or WhatsApp. Only use this on the local development server. Any existing unexpired grant must be revoked first.</p>{localError && <p role="alert" className="text-sm text-red-700">{localError}</p>}{localNotice && <p role="status" className="text-sm">{localNotice}</p>}{localLink ? <><label className="block text-sm">One-time private link<input aria-label="One-time local customer test link" readOnly value={localLink} className="mt-1 block min-h-11 w-full rounded border bg-white p-2" onFocus={(event) => event.currentTarget.select()} /></label><button type="button" className="min-h-11 rounded bg-neutral-950 px-4 py-2 text-white" onClick={() => void copyLocalLink()}>Copy one-time link</button></> : <button type="button" disabled={localBusy || busy || !!pending || !!recoveryError} className="min-h-11 rounded border border-amber-700 px-3 py-2 disabled:opacity-50" onClick={() => void createLocalLink()}>{localBusy ? "Creating local test link…" : "Create local customer test link"}</button>}</section>}
    {!loaded && !error && <p role="status">Loading access and delivery history…</p>}
    {maskedClaimRecipient(recipient) && <p className="text-sm">Registered recipient: {maskedClaimRecipient(recipient)}</p>}
    {recoveryError && <p role="alert" className="rounded border border-red-200 p-3 text-sm text-red-700">{recoveryError} New requests are blocked. Refresh access history after resolving this issue.</p>}
    {pending && <section className="space-y-3 rounded border border-amber-300 p-3 text-sm" aria-label="Pending access request recovery"><h3 className="font-semibold">An access request has an unresolved result</h3><p>Original operation: {pending.kind}{pending.kind !== "revoke" && ` via ${pending.channel === "whatsapp" ? "WhatsApp" : "SMS"}`}. It may already be recorded. Refreshing history does not prove whether that specific request succeeded. Re-enter its original inputs to retry the same request safely.</p><p>Recovery is available in this tab after navigation or refresh. Keep this tab open and do not issue a replacement from another tab. If the original inputs are unavailable, ask your operator to investigate before requesting another link.</p>{canManage && <form key={pending.key} onSubmit={(e) => { e.preventDefault(); const data = new FormData(e.currentTarget); void action(pending.kind, undefined, String(data.get("reason")), String(data.get("consent") ?? ""), pending); }}><fieldset disabled={busy || !!recoveryError} className="space-y-3 disabled:opacity-60"><label className="block">Original reason<input name="reason" defaultValue={pending.kind === "revoke" ? "Operator revoked access" : pending.kind === "resend" ? "Customer requested replacement link" : ""} required maxLength={200} className="mt-1 block min-h-11 w-full rounded border p-2" /></label>{pending.kind !== "revoke" && <label className="block">Original consent reference<input name="consent" required pattern="[A-Za-z0-9_.:-]+" maxLength={128} className="mt-1 block min-h-11 w-full rounded border p-2" /></label>}<button className="min-h-11 rounded border px-3 py-2">{busy ? "Checking original request…" : "Retry original request"}</button></fieldset></form>}</section>}
    <button type="button" disabled={busy} className="min-h-11 rounded border px-3 py-2 disabled:opacity-40" onClick={() => { void load().catch((caught: Error) => { if (mounted.current) setError(caught.message); }); }}>Refresh access history</button>
    <p className="text-sm text-neutral-600">History refreshes automatically. Delivery requires your explicit request, a consent reference and an authorized channel. The service does not expose automatic channel selection or an automatic claim-requirement delivery trigger.</p>
    {canManage ? <form onSubmit={(e) => { e.preventDefault(); const data = new FormData(e.currentTarget); void action("create", undefined, String(data.get("reason")), String(data.get("consent"))); }}><fieldset disabled={busy || !!pending || !!recoveryError || !loaded} className="space-y-3 disabled:opacity-60"><legend className="font-medium">Prepare a secure access request</legend><label className="block text-sm">Authorized delivery channel<select required className="mt-1 block min-h-11 w-full rounded border p-2" value={channel} onChange={(e) => setChannel(e.target.value === "whatsapp" ? "whatsapp" : e.target.value === "sms" ? "sms" : "")}><option value="">Choose an authorized channel</option><option value="sms">SMS (requires configured permission)</option><option value="whatsapp">WhatsApp (requires approved template)</option></select></label><label className="block text-sm">Delivery reason<input name="reason" required maxLength={200} className="mt-1 block min-h-11 w-full rounded border p-2" /></label><label className="block text-sm">Consent reference<input name="consent" required pattern="[A-Za-z0-9_.:-]+" maxLength={128} className="mt-1 block min-h-11 w-full rounded border p-2" /></label><p className="text-sm">Neither option implies it is enabled. The backend checks destination policy, channel and budget. Submitting queues a real message when the sender is enabled.</p><button disabled={!channel} className="min-h-11 rounded bg-neutral-950 px-4 py-2 text-white disabled:opacity-40">{busy ? "Recording request…" : channel ? `Queue ${channel === "whatsapp" ? "WhatsApp" : "SMS"} secure link` : "Choose a channel to request access"}</button></fieldset></form> : <p className="text-sm">Your role cannot request or rotate customer links. Access history remains available.</p>}
    <h3 className="font-semibold">Access grants</h3>{loaded && !error && grants.length === 0 && <p>No access grants yet.</p>}{grants.map((grant) => <div className="space-y-3 rounded border p-3" key={grant.grant_id}><p>Generation {grant.generation} · <strong>{grantAvailability(grant)}</strong></p><p className="text-sm">Expires {new Date(grant.expires_at).toLocaleString()}</p><button disabled={!canManage || busy || !!pending || !!recoveryError || grant.revoked} className="min-h-11 text-red-700 underline disabled:opacity-40" onClick={() => { if (window.confirm("Revoke this customer's secure access grant and its sessions?")) void action("revoke", grant, "Operator revoked access"); }}>Revoke access</button>{canManage && <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (!channel) return; const data = new FormData(e.currentTarget); if (window.confirm(`Replace this link and invalidate its existing sessions? A new ${channel === "whatsapp" ? "WhatsApp" : "SMS"} delivery will be queued.`)) void action("resend", grant, "Customer requested replacement link", String(data.get("consent"))); }}><label className="block text-sm">Consent reference for replacement<input name="consent" required disabled={busy || !!pending || !!recoveryError || !channel} pattern="[A-Za-z0-9_.:-]+" maxLength={128} className="mt-1 block min-h-11 w-full rounded border p-2" /></label><button disabled={busy || !!pending || !!recoveryError || !channel} className="min-h-11 underline disabled:opacity-40">{channel ? `Rotate and resend via ${channel === "whatsapp" ? "WhatsApp" : "SMS"}` : "Choose a channel above to resend"}</button></form>}</div>)}
    <h3 className="font-semibold">Notification history (latest 100)</h3>{loaded && !error && deliveries.length === 0 && <p>No delivery requests recorded.</p>}{deliveries.map((delivery) => { const status = notificationPresentation(delivery.state); const grant = grants.find((item) => item.grant_id === delivery.grant_id); return <div className="space-y-1 rounded border p-3 text-sm" key={delivery.notification_id}><p className="font-medium">{delivery.channel === "whatsapp" ? "WhatsApp" : delivery.channel.toUpperCase()} · {status.label}{grant && ` · Link generation ${grant.generation}`}</p><p>{status.detail}</p><p>Requested {new Date(delivery.created_at).toLocaleString()}</p>{delivery.error_code && <p className="text-red-700">Error: {delivery.error_code}</p>}</div>; })}</section>;
}
