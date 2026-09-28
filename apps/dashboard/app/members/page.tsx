"use client";

import { FormEvent, useEffect, useState } from "react";
import DashboardShell from "../components/dashboard-shell";

type Member = { user_id: string; email: string; role: string };
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export default function MembersPage() {
  const [members, setMembers] = useState<Member[]>([]);
  const [error, setError] = useState("");
  const project = typeof window === "undefined" ? "" : localStorage.getItem("xymphony_project_id") ?? "";
  async function load() {
    const response = await fetch(`${API_BASE_URL}/v1/projects/${project}/memberships`);
    if (!response.ok) { setError("Unable to load project members"); return; }
    setMembers(await response.json());
  }
  useEffect(() => { void load(); }, []);
  async function invite(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const element = event.currentTarget;
    const form = new FormData(element);
    const response = await fetch(`${API_BASE_URL}/v1/projects/${project}/memberships`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: form.get("email"), role: form.get("role") }) });
    if (!response.ok) { const body = await response.json(); setError(body.message ?? "Unable to add member"); return; }
    setError(""); element.reset(); await load();
  }
  return <DashboardShell breadcrumb="Members" showCreateAgent={false}><div className="mx-auto max-w-4xl space-y-8 p-8"><section><h1 className="text-xl font-semibold">Project members</h1><p className="mt-1 text-sm text-neutral-500">Access follows the member’s organization role for this project.</p></section>{error && <p role="alert" className="text-sm text-red-600">{error}</p>}<div className="divide-y rounded-lg border">{members.map((member) => <div key={member.user_id} className="flex justify-between p-4 text-sm"><span>{member.email}</span><span className="capitalize text-neutral-500">{member.role}</span></div>)}</div><form onSubmit={invite} className="flex flex-wrap items-end gap-3 rounded-lg border p-4"><label className="flex-1 text-sm">Registered user email<input name="email" type="email" required className="mt-1 w-full rounded border p-2" /></label><label className="text-sm">Role<select name="role" className="mt-1 rounded border p-2"><option value="developer">Developer</option><option value="viewer">Viewer</option><option value="admin">Admin</option></select></label><button className="rounded bg-neutral-950 px-4 py-2 text-sm text-white">Add member</button></form></div></DashboardShell>;
}
