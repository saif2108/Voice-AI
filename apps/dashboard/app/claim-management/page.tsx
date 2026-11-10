"use client";

import { useCallback, useEffect, useState, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { API_BASE_URL, projectApiPath } from "../lib/api";
import { claimRequest } from "../lib/claims";
import { applyClaimFilters, claimListPage, claimListPath, CLAIM_PAGE_SIZE, CLAIM_STATUSES, type ClaimListQuery } from "../lib/claim-list";
import DashboardShell from "../components/dashboard-shell";
import { memoryOperationStorage, resolvePendingOperation, clearPendingOperation } from "../lib/claim-operation";
import { ClaimError } from "../lib/claims";
import { claimRecordHref, scheduledInstant, statusLabel, type ClaimRecord } from "../lib/claim-workflow";

export default function ClaimManagement() {
  const router = useRouter();
  const registration = useRef(memoryOperationStorage());
  const [claims, setClaims] = useState<ClaimRecord[]>([]), [error, setError] = useState("");
  const [loading, setLoading] = useState(true), [registrationError, setRegistrationError] = useState("");
  const [canRegister, setCanRegister] = useState(false);
  const submitting = useRef(false);
  const sequence = useRef(0);
  const mounted = useRef(true);
  const activeRequest = useRef<AbortController | null>(null);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; sequence.current += 1; activeRequest.current?.abort(); }; }, []);
  const [mode, setMode] = useState("immediate"), [busy, setBusy] = useState(false);
  const [query, setQuery] = useState<ClaimListQuery>(() => applyClaimFilters("", ""));
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<ClaimListQuery["status"]>("");
  const { offset } = query;
  function changeQuery(next: ClaimListQuery) {
    activeRequest.current?.abort();
    sequence.current += 1;
    setLoading(true);
    setError("");
    setQuery(next);
  }
  const load = useCallback(async (signal?: AbortSignal) => {
    await Promise.resolve();
    if (signal?.aborted || !mounted.current) return;
    activeRequest.current?.abort();
    const abort = new AbortController();
    activeRequest.current = abort;
    const requestSignal = signal ? AbortSignal.any([signal, abort.signal]) : abort.signal;
    const request = ++sequence.current;
    setLoading(true); setError("");
    try {
      const [items, members] = await Promise.all([
        claimRequest<ClaimRecord[]>(`${API_BASE_URL}${projectApiPath(claimListPath(query))}`, { signal: requestSignal }),
        claimRequest<Array<{ user_id: string; role: string }>>(`${API_BASE_URL}${projectApiPath("/memberships")}`, { signal: requestSignal }),
      ]);
      if (requestSignal.aborted || !mounted.current || request !== sequence.current) return;
      setClaims(items);
      const role = members.find((member) => member.user_id === localStorage.getItem("xymphony_user_id"))?.role;
      setCanRegister(["owner", "admin", "developer"].includes(role ?? ""));
    } catch (caught) { if (!requestSignal.aborted && mounted.current && request === sequence.current) setError(caught instanceof Error ? caught.message : "Unable to load claims"); }
    finally { if (!requestSignal.aborted && mounted.current && request === sequence.current) setLoading(false); }
  }, [query]);
  useEffect(() => {
    const abort = new AbortController();
    void Promise.resolve().then(() => load(abort.signal));
    return () => abort.abort();
  }, [load]);
  return <DashboardShell breadcrumb="Claims" showCreateAgent={false}><div className="mx-auto max-w-5xl space-y-6 px-4 py-6 sm:px-6 sm:py-9"><div className="flex flex-wrap items-center justify-between gap-3"><h1 className="text-2xl font-semibold">Claims</h1>{canRegister && <a href="#register-claim" className="inline-flex min-h-11 items-center rounded-md bg-neutral-950 px-4 text-sm font-medium text-white">Register a claim</a>}</div><p className="text-sm text-neutral-600">Staff workspace · Project claims. Customers use their secure link to access only their own linked claim.</p>
    <p className="text-sm">Register assistance intake with a name and phone number. A registration preference does not place or schedule a call.</p>
    <Link className="inline-block text-sm underline" href="/agents">Configure and publish a claims agent</Link>
    {canRegister && <form id="register-claim" className="space-y-4 rounded-xl border border-neutral-200 p-4 sm:p-6" onSubmit={async (event) => { event.preventDefault(); if (submitting.current) return; submitting.current = true; setBusy(true); setRegistrationError(""); const form = new FormData(event.currentTarget); try {
      const body: Record<string, unknown> = { requester_name: form.get("name"), contact_phone: form.get("phone"), assistance_mode: mode };
      if (mode === "scheduled") Object.assign(body, scheduledInstant(String(form.get("schedule")), Intl.DateTimeFormat().resolvedOptions().timeZone));
      const pending = resolvePendingOperation(registration.current, "register", JSON.stringify(body))!;
      const result = await claimRequest<{ snapshot: { claim: ClaimRecord } }>(`${API_BASE_URL}${projectApiPath("/claims")}`, { method: "POST", headers: { "Idempotency-Key": pending.key }, body: pending.body });
      clearPendingOperation(registration.current, "register");
      if (!mounted.current) return;
      router.push(`/claim-management/${result.snapshot.claim.claim_id}`);
    } catch (e) { if (e instanceof ClaimError && e.status < 500) clearPendingOperation(registration.current, "register"); if (mounted.current) setRegistrationError(e instanceof Error ? e.message : "Registration failed"); } finally { submitting.current = false; if (mounted.current) setBusy(false); } }}>
      <h2 className="font-semibold">Register a claim</h2><fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2 disabled:opacity-60"><label className="block text-sm">Customer name<input name="name" autoComplete="name" required maxLength={200} className="mt-1 min-h-11 w-full rounded-md border p-2" /></label><label className="block text-sm">Contact phone (E.164)<input name="phone" type="tel" autoComplete="tel" placeholder="+12025550123" required pattern="\+[1-9][0-9]{7,14}" className="mt-1 min-h-11 w-full rounded-md border p-2" /></label><label className="block text-sm">Assistance preference<select value={mode} onChange={(e) => setMode(e.target.value)} className="mt-1 min-h-11 w-full rounded-md border p-2"><option value="immediate">Immediate</option><option value="scheduled">Scheduled</option></select></label>{mode === "scheduled" && <label className="block text-sm">Preferred local date/time<input type="datetime-local" name="schedule" required className="mt-1 min-h-11 w-full rounded-md border p-2" /><span className="text-xs text-neutral-500">Your browser timezone is used.</span></label>}</fieldset>
      {registrationError && <p role="alert" className="text-sm text-red-700">{registrationError} Retry resolves the original request after a network or server failure; entered details remain here.</p>}<button disabled={busy} className="min-h-11 w-full rounded-md bg-neutral-950 px-4 text-sm font-medium text-white disabled:opacity-50 sm:w-auto">{busy ? "Registering…" : "Register claim"}</button></form>}
    <section aria-labelledby="claims-heading"><div className="flex items-center justify-between gap-3"><h2 id="claims-heading" className="font-semibold">Project claim records</h2><button type="button" className="min-h-10 rounded-md border px-3 text-sm disabled:opacity-50" disabled={loading} onClick={() => void load()}>Refresh</button></div>
      <form role="search" aria-label="Search project claims" className="mt-4 flex flex-wrap items-end gap-3" onSubmit={(event) => { event.preventDefault(); changeQuery(applyClaimFilters(search, status)); }}>
        <label className="min-w-0 flex-1 text-sm">Reference or customer name<input type="search" value={search} onChange={(event) => setSearch(event.target.value)} maxLength={200} placeholder="Search reference or name" className="mt-1 min-h-11 w-full rounded-md border p-2" /></label>
        <label className="text-sm">Status<select value={status} onChange={(event) => setStatus(event.target.value as ClaimListQuery["status"])} className="mt-1 min-h-11 w-full rounded-md border bg-white p-2"><option value="">All statuses</option>{CLAIM_STATUSES.map((value) => <option key={value} value={value}>{statusLabel(value)}</option>)}</select></label>
        <button type="submit" className="min-h-11 rounded-md bg-neutral-950 px-4 text-sm font-medium text-white">Apply filters</button>
        {(search || status || query.q || query.status) && <button type="button" className="min-h-11 rounded-md border px-3 text-sm" onClick={() => { setSearch(""); setStatus(""); changeQuery(applyClaimFilters("", "")); }}>Clear filters</button>}
      </form>
      {loading && <p role="status" className="py-6 text-sm">Loading claims…</p>}{error && <p role="alert" className="my-4 rounded-md border border-red-200 p-3 text-sm text-red-700">{error} Use Refresh to retry.</p>}
      {!loading && !error && claims.length === 0 && <p className="mt-4 rounded-xl border border-dashed p-6 text-sm text-neutral-600">{offset ? "No claims on this page. Use Previous to return to earlier results." : query.q || query.status ? "No claims match these filters. Try another reference or name, or clear the filters." : "No claims have been registered in this project."}</p>}
      <ul aria-busy={loading} className="mt-4 grid gap-3 sm:grid-cols-2">{!loading && !error && claims.map((claim) => <li className="min-w-0 rounded-xl border border-neutral-200 p-4" key={claim.claim_id}><p className="font-medium">{claim.claim_reference}</p><p className="mt-1 break-words text-sm text-neutral-600">{claim.requester_name} · {statusLabel(claim.claim_type)}</p><p className="mt-3 text-sm font-medium">{statusLabel(claim.status)}</p><p className="mt-1 text-xs text-neutral-500">Updated {new Date(claim.updated_at).toLocaleString()}</p><Link className="mt-4 inline-flex min-h-10 items-center text-sm font-medium underline" href={claimRecordHref(claim.claim_id, claim.status)}>{["completed", "cancelled"].includes(claim.status) ? "Review claim" : "Resume intake"}</Link></li>)}</ul>
      <nav aria-label="Claims pagination" className="mt-4 flex flex-wrap items-center gap-4"><button disabled={loading || offset === 0} className="min-h-10 rounded-md border px-3 text-sm disabled:opacity-40" onClick={() => changeQuery(claimListPage(query, "previous"))}>Previous</button><button disabled={loading || !!error || claims.length < CLAIM_PAGE_SIZE} className="min-h-10 rounded-md border px-3 text-sm disabled:opacity-40" onClick={() => changeQuery(claimListPage(query, "next"))}>Next</button><p role="status" className="text-sm text-neutral-500">{!loading && !error ? `Page ${offset / CLAIM_PAGE_SIZE + 1} · ${claims.length} ${claims.length === 1 ? "claim" : "claims"} shown` : ""}</p></nav></section></div></DashboardShell>;
}
