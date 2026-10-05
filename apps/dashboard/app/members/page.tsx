"use client";

import { FormEvent, useCallback, useEffect, useState } from "react";
import DashboardShell from "../components/dashboard-shell";
import { API_BASE_URL, getProjectId, responseError } from "../lib/api";

type Role = "admin" | "developer" | "viewer";
type Member = { user_id: string; email: string; role: string };
type PendingAction = { userId: string; kind: "role" | "remove" } | { kind: "add" } | null;
const roles: Role[] = ["admin", "developer", "viewer"];

export default function MembersPage() {
  const [members, setMembers] = useState<Member[]>([]);
  const [currentUserId] = useState(() => typeof window === "undefined" ? "" : localStorage.getItem("xymphony_user_id") ?? "");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState<PendingAction>(null);
  const [email, setEmail] = useState("");
  const [newRole, setNewRole] = useState<Role>("developer");
  const [roleDrafts, setRoleDrafts] = useState<Record<string, Role | "">>({});

  const loadMembers = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/memberships`);
      if (!response.ok) throw await responseError(response);
      setMembers(await response.json() as Member[]);
    } catch (error) {
      setLoadError(error instanceof Error ? error.message : "Unable to load project members. Please try again.");
    } finally {
      setLoading(false);
    }
  }, []);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- Load project membership when the page opens.
  useEffect(() => { void loadMembers(); }, [loadMembers]);

  const currentMember = members.find((member) => member.user_id === currentUserId);
  const canManage = loading || !currentUserId
    ? true
    : currentMember
      ? currentMember.role === "owner" || currentMember.role === "admin"
      : false;

  async function addMember(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setActionError(""); setNotice(""); setPending({ kind: "add" });
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/memberships`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email, role: newRole }),
      });
      if (!response.ok) throw await responseError(response);
      const added = await response.json() as Member;
      setMembers((current) => [...current.filter((member) => member.user_id !== added.user_id), added].sort((a, b) => a.email.localeCompare(b.email)));
      setEmail(""); setNewRole("developer");
      setNotice(`${added.email} was added to the project.`);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Unable to add this member. Please try again.");
    } finally { setPending(null); }
  }

  async function updateRole(member: Member) {
    const role = roleDrafts[member.user_id];
    if (!role || role === member.role) return;
    setActionError(""); setNotice(""); setPending({ userId: member.user_id, kind: "role" });
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/memberships/${member.user_id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ role }),
      });
      if (!response.ok) throw await responseError(response);
      const updated = await response.json() as Member;
      setMembers((current) => current.map((item) => item.user_id === updated.user_id ? updated : item));
      setRoleDrafts((current) => ({ ...current, [member.user_id]: "" }));
      setNotice(`${updated.email}'s role is now ${updated.role}.`);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Unable to update this member's role. Please try again.");
    } finally { setPending(null); }
  }

  async function removeMember(member: Member) {
    if (!window.confirm(`Remove ${member.email} from this project? They will lose access.`)) return;
    setActionError(""); setNotice(""); setPending({ userId: member.user_id, kind: "remove" });
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/memberships/${member.user_id}`, { method: "DELETE" });
      if (!response.ok) throw await responseError(response);
      setMembers((current) => current.filter((item) => item.user_id !== member.user_id));
      setNotice(`${member.email} was removed from the project.`);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Unable to remove this member. Please try again.");
    } finally { setPending(null); }
  }

  return <DashboardShell breadcrumb="Members" showCreateAgent={false}>
    <section className="mx-auto max-w-5xl space-y-6 p-8">
      <div><h1 className="text-2xl font-semibold tracking-tight">Members</h1><p className="mt-1 text-sm text-neutral-500">Manage access to this project.</p></div>
      {actionError && <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">{actionError}</p>}
      {notice && <p role="status" className="rounded-md border border-neutral-200 bg-neutral-50 p-3 text-sm text-neutral-700">{notice}</p>}
      {!currentUserId && !loading && <p className="text-xs text-neutral-500">Your role could not be identified in this browser. Available actions are subject to server authorization.</p>}
      {!loading && currentMember && !canManage && <p className="rounded-md bg-neutral-50 p-3 text-sm text-neutral-600">Only project owners and admins can manage members.</p>}

      <div className="overflow-hidden rounded-lg border border-neutral-200">
        <div className="border-b border-neutral-200 px-5 py-4"><h2 className="text-sm font-medium">Project members</h2></div>
        {loading ? <p role="status" className="px-5 py-8 text-sm text-neutral-500">Loading members…</p>
          : loadError ? <div className="px-5 py-8"><p role="alert" className="text-sm text-red-700">{loadError}</p><button type="button" onClick={() => void loadMembers()} className="mt-3 rounded-md border px-3 py-1.5 text-sm hover:bg-neutral-50">Try again</button></div>
            : members.length === 0 ? <p className="px-5 py-8 text-sm text-neutral-500">No members are listed for this project yet.</p>
              : <ul className="divide-y divide-neutral-100">{members.map((member) => {
                const draft = roleDrafts[member.user_id] ?? "";
                const busy = pending !== null;
                return <li key={member.user_id} className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
                  <div className="min-w-0"><p className="truncate text-sm font-medium">{member.email}{member.user_id === currentUserId ? <span className="ml-2 text-xs font-normal text-neutral-500">You</span> : null}</p><p className="mt-1 text-xs text-neutral-500">Current role: <span className="font-medium capitalize text-neutral-700">{member.role}</span></p></div>
                  {canManage && <div className="flex flex-wrap items-center gap-2">
                    <select aria-label={`New role for ${member.email}`} value={draft} disabled={busy} onChange={(event) => setRoleDrafts((current) => ({ ...current, [member.user_id]: event.target.value as Role | "" }))} className="h-9 rounded-md border border-neutral-300 bg-white px-2 text-sm disabled:opacity-60">
                      <option value="">Change role…</option>{roles.map((role) => <option key={role} value={role}>{role}</option>)}
                    </select>
                    <button type="button" disabled={!draft || draft === member.role || busy} onClick={() => void updateRole(member)} className="h-9 rounded-md border border-neutral-300 px-3 text-sm hover:bg-neutral-50 disabled:cursor-not-allowed disabled:opacity-50">{pending?.kind === "role" && pending.userId === member.user_id ? "Saving…" : "Update role"}</button>
                    <button type="button" disabled={busy} onClick={() => void removeMember(member)} className="h-9 rounded-md border border-red-200 px-3 text-sm text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50">{pending?.kind === "remove" && pending.userId === member.user_id ? "Removing…" : "Remove"}</button>
                  </div>}
                </li>;
              })}</ul>}
      </div>

      {canManage && <form onSubmit={addMember} className="space-y-4 rounded-lg border border-neutral-200 p-5">
        <div><h2 className="text-sm font-medium">Add a member</h2><p className="mt-1 text-xs text-neutral-500">Only registered users can be added; this does not send an invitation.</p></div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="min-w-56 flex-1 text-xs font-medium text-neutral-600">Registered user email<input type="email" required value={email} onChange={(event) => setEmail(event.target.value)} className="mt-1 block h-9 w-full rounded-md border border-neutral-300 px-3 text-sm font-normal text-neutral-900" /></label>
          <label className="text-xs font-medium text-neutral-600">Role<select value={newRole} onChange={(event) => setNewRole(event.target.value as Role)} className="mt-1 block h-9 rounded-md border border-neutral-300 bg-white px-3 text-sm font-normal text-neutral-900">{roles.map((role) => <option key={role} value={role}>{role}</option>)}</select></label>
          <button type="submit" disabled={!email.trim() || pending !== null} className="h-9 rounded-md bg-neutral-950 px-4 text-sm font-medium text-white hover:bg-neutral-800 disabled:cursor-not-allowed disabled:opacity-50">{pending?.kind === "add" ? "Adding…" : "Add member"}</button>
        </div>
      </form>}
    </section>
  </DashboardShell>;
}
