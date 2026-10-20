"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { claimRequest } from "../../lib/claims";

export default function ClaimAccess() {
  const router = useRouter();
  const [token, setToken] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    function capture() {
      if (!window.location.hash) return;
      const credential = new URLSearchParams(window.location.hash.slice(1)).get("token") ?? "";
      window.history.replaceState(null, "", "/claims/access");
      setToken(credential);
    }
    capture();
    window.addEventListener("hashchange", capture);
    return () => window.removeEventListener("hashchange", capture);
  }, []);
  return <main className="mx-auto max-w-lg space-y-5 p-8"><h1 className="text-2xl font-semibold">Secure claims access</h1><p>This link grants access to one claim. It does not independently verify your identity.</p>
    {token ? <button disabled={busy} className="rounded bg-neutral-900 px-4 py-2 text-white" onClick={async () => { setBusy(true); setMessage(""); try { await claimRequest("/v1/customer/access/exchange", { method: "POST", body: JSON.stringify({ token }) }, true); setToken(""); router.push("/claims/current"); } catch { setToken(""); setMessage("Access is unavailable or has expired. Ask your claims operator for a new link."); } finally { setBusy(false); } }}>{busy ? "Opening…" : "Open my claim"}</button> : <p>{message || "Open the secure link sent by your claims operator, or resume an existing session below."}</p>}
    <a className="block underline" href="/claims/current">Resume my claim</a><button className="underline" onClick={async () => { try { const result = await claimRequest<{ message: string }>("/v1/customer/access/recovery", { method: "POST" }, true); setMessage(result.message); } catch { setMessage("Contact your claims operator to request access."); } }}>Request access recovery instructions</button><p role="status">{message}</p></main>;
}
