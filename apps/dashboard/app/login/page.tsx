"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export default function LoginPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [registering, setRegistering] = useState(false);
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    const form = new FormData(event.currentTarget);
    setError("");
    try {
      const response = await fetch(`${API_BASE_URL}/v1/auth/${registering ? "register" : "login"}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(registering ? { email: form.get("email"), password: form.get("password"), organization_name: form.get("organization_name"), project_name: form.get("project_name") } : { email: form.get("email"), password: form.get("password") }) });
      const raw: unknown = await response.json().catch(() => null);
      const body = raw && typeof raw === "object" ? raw as Record<string, unknown> : {};
      if (!response.ok) { setError(typeof body.message === "string" ? body.message : `Unable to ${registering ? "create the account" : "sign in"} (${response.status}).`); return; }
      if (typeof body.access_token !== "string" || typeof body.project_id !== "string" || typeof body.user_id !== "string") { setError("The API returned an incomplete authentication response. Please try again."); return; }
      localStorage.setItem("xymphony_access_token", body.access_token);
      localStorage.setItem("xymphony_project_id", body.project_id);
      localStorage.setItem("xymphony_user_id", body.user_id);
      router.replace("/");
    } catch {
      setError(`Unable to reach the Xymphony API at ${API_BASE_URL}. Check that the API is running and the dashboard API URL is configured.`);
    } finally { setBusy(false); }
  }
  return <main className="flex min-h-screen items-center justify-center bg-neutral-50"><form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-xl border bg-white p-8"><h1 className="text-xl font-semibold">{registering ? "Create your workspace" : "Sign in to Xymphony"}</h1><label className="block text-sm">Email<input name="email" type="email" required disabled={busy} className="mt-1 w-full rounded border p-2" /></label><label className="block text-sm">Password<input name="password" type="password" minLength={registering ? 12 : undefined} required disabled={busy} className="mt-1 w-full rounded border p-2" /></label>{registering && <><label className="block text-sm">Organization<input name="organization_name" required disabled={busy} className="mt-1 w-full rounded border p-2" /></label><label className="block text-sm">Project<input name="project_name" required disabled={busy} className="mt-1 w-full rounded border p-2" /></label></>}{error && <p role="alert" className="text-sm text-red-600">{error}</p>}<button disabled={busy} className="w-full rounded bg-neutral-950 p-2 text-white disabled:opacity-50">{busy ? "Please wait…" : registering ? "Create account" : "Sign in"}</button><button type="button" disabled={busy} className="w-full text-sm underline disabled:opacity-50" onClick={() => { setRegistering(!registering); setError(""); }}>{registering ? "Already have an account? Sign in" : "Create an account"}</button></form></main>;
}
