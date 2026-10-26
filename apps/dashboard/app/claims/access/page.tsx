"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { claimRequest } from "../../lib/claims";
import { createClaimOperationGate } from "../../lib/claim-operation";
import { customerLinkFailure, customerLinkToken, exchangeCustomerLink } from "../../lib/claim-links";

export default function ClaimAccess() {
  const router = useRouter();
  const [token, setToken] = useState("");
  const [linkReady, setLinkReady] = useState(false);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState<"" | "exchange" | "recovery">("");
  const [gate] = useState(createClaimOperationGate);
  const request = useRef<AbortController | null>(null);
  useEffect(() => {
    function capture() {
      if (!window.location.hash) { setLinkReady(true); return; }
      request.current?.abort(); request.current = null; gate.release(); setBusy("");
      const credential = customerLinkToken(window.location.hash);
      window.history.replaceState(null, "", "/claims/access");
      setToken(credential ?? "");
      setMessage(credential ? "" : "This access link is invalid. Ask your claims operator for a new link.");
      setLinkReady(true);
    }
    capture();
    window.addEventListener("hashchange", capture);
    return () => { window.removeEventListener("hashchange", capture); request.current?.abort(); request.current = null; gate.release(); };
  }, [gate]);

  async function openClaim() {
    if (!token || !gate.tryAcquire()) return;
    const abort = new AbortController(); request.current = abort;
    setBusy("exchange"); setMessage("");
    try {
      await exchangeCustomerLink(token, abort.signal);
      if (request.current !== abort || abort.signal.aborted) return;
      setToken(""); router.replace("/claims/current");
    } catch (caught) {
      if (request.current !== abort || abort.signal.aborted) return;
      const failure = customerLinkFailure(caught);
      if (!failure.retryable) setToken("");
      setMessage(failure.message);
    } finally {
      if (request.current === abort) { request.current = null; gate.release(); setBusy(""); }
    }
  }

  async function recovery() {
    if (!gate.tryAcquire()) return;
    const abort = new AbortController(); request.current = abort;
    setBusy("recovery"); setMessage("");
    try {
      const result = await claimRequest<{ message: string }>("/v1/customer/access/recovery", { method: "POST", signal: abort.signal }, true);
      if (request.current === abort && !abort.signal.aborted) setMessage(result.message);
    } catch {
      if (request.current === abort && !abort.signal.aborted) setMessage("Contact your claims operator to request a new access link.");
    } finally {
      if (request.current === abort) { request.current = null; gate.release(); setBusy(""); }
    }
  }

  return <main className="mx-auto w-full max-w-lg space-y-5 break-words px-4 py-8 sm:p-8" aria-busy={!linkReady || !!busy}>
    <p className="text-sm font-semibold">Xymphony · Secure claims intake</p>
    <h1 className="text-2xl font-semibold">Complete your claim</h1>
    <p>This link opens one claim. You do not need a staff account. Keep the link private; it does not independently verify your identity.</p>
    {!linkReady ? <p role="status">Checking your secure link…</p> : token ? <button type="button" disabled={!!busy} className="min-h-11 w-full rounded bg-neutral-900 px-4 py-3 text-white focus-visible:outline-2 focus-visible:outline-offset-2 disabled:opacity-50" onClick={() => void openClaim()}>{busy === "exchange" ? "Opening your claim…" : message ? "Try opening my claim again" : "Open my claim"}</button> : <p>Open the secure link sent by your claims operator, or resume a session you already opened in this browser.</p>}
    {message && <p role="status" className="rounded border p-3 text-sm">{message}</p>}
    {linkReady && !token && <>
      <a className={`inline-flex min-h-11 items-center underline ${busy ? "pointer-events-none opacity-50" : ""}`} aria-disabled={!!busy} tabIndex={busy ? -1 : undefined} href="/claims/current">Resume my saved claim</a>
      <p className="text-sm text-neutral-600">If the message was already opened in another browser, ask for a replacement link. Resuming uses this browser’s existing claim session.</p>
    </>}
    {linkReady && <button type="button" disabled={!!busy} className="min-h-11 rounded border px-3 py-2 disabled:opacity-50" onClick={() => void recovery()}>{busy === "recovery" ? "Getting instructions…" : "How to request a new link"}</button>}
    <details className="text-sm text-neutral-600"><summary className="min-h-11 cursor-pointer py-2 font-medium">Privacy and microphone access</summary><p>Claim details appear only after the claims service authorizes your link or existing session. Keep the link private. Voice availability and microphone controls are shown on the authorized intake page; opening this link does not turn on your microphone. Your saved information and supporting documents are available to authorized claims staff.</p></details>
  </main>;
}
