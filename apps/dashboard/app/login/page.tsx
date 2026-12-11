"use client";

import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export default function LoginPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [registering, setRegistering] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const response = await fetch(`${API_BASE_URL}/v1/auth/${registering ? "register" : "login"}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(registering ? { email: form.get("email"), password: form.get("password"), organization_name: form.get("organization_name"), project_name: form.get("project_name") } : { email: form.get("email"), password: form.get("password") }) });
    const body = await response.json();
    if (!response.ok) { setError(body.message ?? "Unable to sign in"); return; }
    localStorage.setItem("xymphony_access_token", body.access_token);
    localStorage.setItem("xymphony_project_id", body.project_id);
    localStorage.setItem("xymphony_user_id", body.user_id);
    router.replace("/");
  }
  return <main className="flex min-h-screen items-center justify-center bg-neutral-50"><form onSubmit={submit} className="w-full max-w-sm space-y-4 rounded-xl border bg-white p-8"><h1 className="text-xl font-semibold">{registering ? "Create your workspace" : "Sign in to Voice AI"}</h1><label className="block text-sm">Email<input name="email" type="email" required className="mt-1 w-full rounded border p-2" /></label><label className="block text-sm">Password<input name="password" type="password" minLength={registering ? 12 : undefined} required className="mt-1 w-full rounded border p-2" /></label>{registering && <><label className="block text-sm">Organization<input name="organization_name" required className="mt-1 w-full rounded border p-2" /></label><label className="block text-sm">Project<input name="project_name" required className="mt-1 w-full rounded border p-2" /></label></>}{error && <p role="alert" className="text-sm text-red-600">{error}</p>}<button className="w-full rounded bg-neutral-950 p-2 text-white">{registering ? "Create account" : "Sign in"}</button><button type="button" className="w-full text-sm underline" onClick={() => { setRegistering(!registering); setError(""); }}>{registering ? "Already have an account? Sign in" : "Create an account"}</button></form></main>;
}
