"use client";

import { useEffect, useState, useRef } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { API_BASE_URL, projectApiPath } from "../lib/api";
import { claimRequest } from "../lib/claims";

type Claim = { claim_id: string; claim_reference: string; status: string };
export default function ClaimManagement() {
  const router = useRouter();
  const registration = useRef({ body: "", key: "" });
  const [claims, setClaims] = useState<Claim[]>([]), [error, setError] = useState("");
  const [mode, setMode] = useState("immediate"), [busy, setBusy] = useState(false);
  const [offset, setOffset] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    try {
      const endpoint = `${API_BASE_URL}${projectApiPath(`/claims?limit=20&offset=${offset}`)}`;
      void claimRequest<Claim[]>(endpoint, { signal: abort.signal }).then(setClaims).catch((error: Error) => { if (!abort.signal.aborted) setError(error.message); });
    } catch (error) { queueMicrotask(() => setError((error as Error).message)); }
    return () => abort.abort();
  }, [offset]);
  return <main className="mx-auto max-w-3xl space-y-6 p-8"><Link href="/">Dashboard</Link><h1 className="text-2xl font-semibold">Claim management</h1><p>Register assistance intake. Registration records a preference; it does not place a call.</p><p role="alert">{error}</p>
    <form className="space-y-3 rounded border p-4" onSubmit={async (event) => { event.preventDefault(); setBusy(true); setError(""); const form = new FormData(event.currentTarget); try {
      const body: Record<string, unknown> = { requester_name: form.get("name"), contact_phone: form.get("phone"), assistance_mode: mode };
      if (mode === "scheduled") { body.scheduled_at = new Date(String(form.get("schedule"))).toISOString(); body.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone; }
      const serialized = JSON.stringify(body);
      if (registration.current.body !== serialized) registration.current = { body: serialized, key: crypto.randomUUID() };
      const result = await claimRequest<{ snapshot: { claim: Claim } }>(`${API_BASE_URL}${projectApiPath("/claims")}`, { method: "POST", headers: { "Idempotency-Key": registration.current.key }, body: serialized });
      router.push(`/claim-management/${result.snapshot.claim.claim_id}`);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); } }}>
      <label className="block">Customer name<input name="name" required maxLength={200} className="ml-3 border p-2" /></label><label className="block">Contact phone (E.164)<input name="phone" type="tel" required pattern="\+[1-9][0-9]{7,14}" className="ml-3 border p-2" /></label><label className="block">Assistance<select value={mode} onChange={(e) => setMode(e.target.value)} className="ml-3 border p-2"><option value="immediate">Immediate preference</option><option value="scheduled">Scheduled preference</option></select></label>{mode === "scheduled" && <label className="block">Preferred local date/time<input type="datetime-local" name="schedule" required className="ml-3 border p-2" /></label>}<button disabled={busy} className="rounded border px-4 py-2">{busy ? "Registering…" : "Register claim"}</button></form>
    <h2 className="font-semibold">Persisted claims</h2><ul>{claims.map((claim) => <li className="border-b py-3" key={claim.claim_id}><Link className="underline" href={`/claim-management/${claim.claim_id}`}>{claim.claim_reference}</Link> · {claim.status}</li>)}</ul><button disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - 20))}>Previous</button><button className="ml-5" disabled={claims.length < 20} onClick={() => setOffset(offset + 20)}>Next</button></main>;
}
