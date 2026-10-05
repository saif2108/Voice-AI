"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { LoaderCircle, Pencil, Plus, Search, Sparkles, Trash2 } from "lucide-react";
import DashboardShell from "../components/dashboard-shell";
import { API_BASE_URL, getProjectId, responseError } from "../lib/api";

type Agent = {
  id: string;
  name: string;
  description: string;
  status: string;
  tags: string[];
  created_at: string;
  updated_at: string;
};

type AgentPage = { items: Agent[]; next_cursor: string | null };
type PageRequest = { cursor: string | null; index: number; history: (string | null)[] };
type PendingAction = { kind: "edit" | "delete"; agentId: string } | null;

function formatDate(value?: string) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric" }).format(date);
}

function errorMessage(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback;
}

export default function AgentsPage() {
  const [agents, setAgents] = useState<Agent[]>([]);
  const loadedRef = useRef(false);
  const [search, setSearch] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [initialLoading, setInitialLoading] = useState(true);
  const [pageLoading, setPageLoading] = useState(false);
  const [activePageIndex, setActivePageIndex] = useState<number | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [pageCursors, setPageCursors] = useState<(string | null)[]>([null]);
  const [pageIndex, setPageIndex] = useState(0);
  const [pageError, setPageError] = useState("");
  const [retryRequest, setRetryRequest] = useState<PageRequest | null>(null);
  const [listError, setListError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [pending, setPending] = useState<PendingAction>(null);
  const [editingAgent, setEditingAgent] = useState<Agent | null>(null);
  const [editName, setEditName] = useState("");
  const [editDescription, setEditDescription] = useState("");
  const [editTags, setEditTags] = useState("");

  const requestPage = useCallback(async (request: PageRequest) => {
    const isInitialLoad = !loadedRef.current && request.index === 0;
    if (isInitialLoad) setInitialLoading(true);
    setPageLoading(true);
    setActivePageIndex(request.index);
    setPageError("");
    setRetryRequest(null);
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const query = new URLSearchParams({ limit: "20" });
      if (request.cursor) query.set("cursor", request.cursor);
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/agents?${query}`);
      if (!response.ok) throw await responseError(response);
      const data = await response.json() as AgentPage;
      if (!Array.isArray(data.items)) throw new Error("The agents response was invalid. Please retry.");
      setAgents(data.items);
      setNextCursor(data.next_cursor ?? null);
      setPageCursors(request.history);
      setPageIndex(request.index);
      setLoaded(true);
      loadedRef.current = true;
      setListError("");
    } catch (error) {
      const message = errorMessage(error, "Unable to load agents. Please try again.");
      if (!loadedRef.current && request.index === 0) setListError(message);
      else setPageError(message);
      setRetryRequest(request);
    } finally {
      setPageLoading(false);
      setActivePageIndex(null);
      if (isInitialLoad) setInitialLoading(false);
    }
  }, []);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- Load the first API page on mount.
  useEffect(() => { void requestPage({ cursor: null, index: 0, history: [null] }); }, [requestPage]);

  useEffect(() => {
    if (!editingAgent) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape" && pending === null) setEditingAgent(null);
    };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [editingAgent, pending]);

  const filteredAgents = useMemo(() => {
    const query = search.trim().toLowerCase();
    if (!query) return agents;
    return agents.filter((agent) => agent.name.toLowerCase().includes(query)
      || agent.description.toLowerCase().includes(query)
      || agent.tags.some((tag) => tag.toLowerCase().includes(query)));
  }, [agents, search]);

  function openEditor(agent: Agent) {
    setEditingAgent(agent);
    setEditName(agent.name);
    setEditDescription(agent.description ?? "");
    setEditTags((agent.tags ?? []).join(", "));
    setActionError("");
    setNotice("");
  }

  async function saveAgent(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editingAgent || pending) return;
    const name = editName.trim();
    if (!name) return;
    const agentId = editingAgent.id;
    setPending({ kind: "edit", agentId });
    setActionError("");
    setNotice("");
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/agents/${agentId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          description: editDescription.trim(),
          tags: editTags.split(",").map((tag) => tag.trim()).filter(Boolean),
        }),
      });
      if (!response.ok) throw await responseError(response);
      const updated = await response.json() as Agent;
      setAgents((current) => current.map((agent) => agent.id === updated.id ? updated : agent));
      setEditingAgent(null);
      setNotice(`“${updated.name}” was updated.`);
    } catch (error) {
      setActionError(errorMessage(error, "Unable to update this agent. Please try again."));
    } finally {
      setPending(null);
    }
  }

  async function deleteAgent(agent: Agent) {
    if (pending || !window.confirm(`Delete “${agent.name}”? This action cannot be undone.`)) return;
    setPending({ kind: "delete", agentId: agent.id });
    setActionError("");
    setNotice("");
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/agents/${agent.id}`, { method: "DELETE" });
      if (!response.ok) throw await responseError(response);
      const remaining = agents.filter((item) => item.id !== agent.id);
      setAgents(remaining);
      setNotice(`“${agent.name}” was deleted.`);
      if (remaining.length === 0 && pageIndex > 0) {
        const previousIndex = pageIndex - 1;
        const history = pageCursors.slice(0, -1);
        await requestPage({ cursor: history[previousIndex], index: previousIndex, history });
      } else if (remaining.length === 0) {
        setNextCursor(null);
      } else {
        await requestPage({ cursor: pageCursors[pageIndex], index: pageIndex, history: pageCursors });
      }
    } catch (error) {
      setActionError(errorMessage(error, "Unable to delete this agent. Please try again."));
    } finally {
      setPending(null);
    }
  }

  function goNext() {
    if (!nextCursor || pageLoading || pending) return;
    const cursor = nextCursor;
    void requestPage({ cursor, index: pageIndex + 1, history: [...pageCursors, cursor] });
  }

  function goPrevious() {
    if (pageIndex === 0 || pageLoading || pending) return;
    const history = pageCursors.slice(0, -1);
    const index = pageIndex - 1;
    void requestPage({ cursor: history[index], index, history });
  }

  return (
    <DashboardShell breadcrumb="Agents">
      <div className="mx-auto max-w-[1080px] px-5 py-8 sm:px-8 sm:py-12">
        <div className="flex flex-wrap items-end justify-between gap-4 border-b border-neutral-200 pb-7">
          <div>
            <p className="text-[11px] font-medium uppercase tracking-[0.1em] text-neutral-400">Workspace</p>
            <h1 className="mt-2 text-[28px] font-semibold tracking-[-0.035em]">Agents</h1>
            <p className="mt-2 text-[13px] text-neutral-500">Create and configure your realtime AI agents.</p>
          </div>
          <Link href="/agents/new" className="flex h-9 items-center gap-1.5 rounded-md border border-neutral-200 px-3 text-[11px] font-medium text-neutral-700 transition-colors hover:bg-neutral-50">
            <Plus className="h-3.5 w-3.5" /> Create agent
          </Link>
        </div>

        <div className="mt-6 flex h-9 items-center gap-2 border-b border-neutral-200 pb-2">
          <Search className="h-3.5 w-3.5 shrink-0 text-neutral-400" />
          <input aria-label="Search agents on this page" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search agents on this page..." className="w-full bg-transparent text-[12px] outline-none placeholder:text-neutral-400" />
        </div>

        {(actionError || notice) && <div className="mt-4 space-y-2">
          {actionError && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2.5 text-sm text-red-800">{actionError}</p>}
          {notice && <p role="status" className="rounded-md border border-neutral-200 bg-neutral-50 px-3 py-2.5 text-sm text-neutral-700">{notice}</p>}
        </div>}

        <section className="mt-4" aria-label="Agent list">
          {initialLoading && <div role="status" className="border-b border-neutral-200 py-10 text-center text-[12px] text-neutral-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" />Loading agents…</div>}
          {!initialLoading && listError && agents.length === 0 && <div className="border-b border-neutral-200 py-10 text-center">
            <p className="text-[12px] font-medium text-neutral-700">Could not load agents</p><p role="alert" className="mt-1 text-[11px] text-red-700">{listError}</p>
            <button type="button" disabled={pageLoading} onClick={() => void requestPage(retryRequest ?? { cursor: null, index: 0, history: [null] })} className="mt-4 rounded-md border border-neutral-300 px-3 py-2 text-xs hover:bg-neutral-50 disabled:opacity-50">{pageLoading ? "Loading…" : "Try again"}</button>
          </div>}
          {pageError && <div className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-md border border-red-200 bg-red-50 px-3 py-2.5">
            <p role="alert" className="text-sm text-red-800">{pageError}</p>
            {retryRequest && <button type="button" disabled={pageLoading} onClick={() => void requestPage(retryRequest)} className="rounded-md border border-red-300 px-3 py-1.5 text-xs text-red-900 hover:bg-red-100 disabled:opacity-50">Retry page</button>}
          </div>}
          {!initialLoading && !listError && agents.length === 0 && !pageLoading && <div className="border-b border-neutral-200 py-14 text-center">
            <div className="mx-auto flex h-9 w-9 items-center justify-center rounded-md border border-neutral-200"><Sparkles className="h-4 w-4 text-neutral-500" strokeWidth={1.7} /></div>
            <p className="mt-4 text-[12px] font-medium">No agents yet</p><p className="mt-1 text-[11px] text-neutral-500">Create your first agent to get started.</p>
            <Link href="/agents/new" className="mt-5 inline-flex h-8 items-center gap-1.5 rounded-md bg-neutral-950 px-3 text-[11px] font-medium text-white"><Plus className="h-3.5 w-3.5" />Create agent</Link>
          </div>}
          {!initialLoading && !listError && agents.length > 0 && filteredAgents.length === 0 && <div className="border-b border-neutral-200 py-10 text-center text-[12px] text-neutral-500">No agents on this page match your search.</div>}

          {!initialLoading && filteredAgents.map((agent) => <article key={agent.id} className="flex flex-wrap items-center justify-between gap-4 border-b border-neutral-200 py-4 transition-colors hover:bg-neutral-50 sm:py-5">
            <Link href={`/agents/${agent.id}/overview`} className="group flex min-w-0 flex-1 items-center justify-between gap-4 rounded-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-800">
              <div className="flex min-w-0 items-center gap-4">
                <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md border border-neutral-200"><Sparkles className="h-4 w-4 text-neutral-600" strokeWidth={1.7} /></div>
                <div className="min-w-0">
                  <div className="flex flex-wrap items-center gap-2"><p className="truncate text-[12px] font-medium">{agent.name}</p><span className="rounded-full border border-neutral-200 px-2 py-0.5 text-[9px] capitalize text-neutral-500">{agent.status}</span></div>
                  <p className="mt-1 truncate text-[11px] text-neutral-500">{agent.description || "No description"}</p>
                  {agent.tags.length > 0 && <p className="mt-1 truncate text-[10px] text-neutral-400">{agent.tags.join(" · ")}</p>}
                </div>
              </div>
              <div className="ml-2 flex shrink-0 items-center gap-6"><span className="hidden text-[10px] text-neutral-400 sm:block">Updated {formatDate(agent.updated_at)}</span><span aria-hidden="true" className="text-[12px] text-neutral-300 transition-colors group-hover:text-neutral-700">→</span></div>
            </Link>
            <div className="ml-13 flex shrink-0 items-center gap-2 sm:ml-0">
              <button type="button" aria-label={`Edit ${agent.name}`} title="Edit agent details" disabled={pending !== null} onClick={() => openEditor(agent)} className="inline-flex h-8 items-center gap-1.5 rounded-md border border-neutral-200 px-2.5 text-[11px] text-neutral-700 hover:bg-white disabled:cursor-not-allowed disabled:opacity-50"><Pencil className="h-3.5 w-3.5" /><span>Edit</span></button>
              <button type="button" aria-label={`Delete ${agent.name}`} title="Delete agent" disabled={pending !== null} onClick={() => void deleteAgent(agent)} className="inline-flex h-8 items-center gap-1.5 rounded-md border border-red-200 px-2.5 text-[11px] text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50">{pending?.kind === "delete" && pending.agentId === agent.id ? <LoaderCircle className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}<span>{pending?.kind === "delete" && pending.agentId === agent.id ? "Deleting…" : "Delete"}</span></button>
            </div>
          </article>)}
        </section>

        {loaded && <div className="flex flex-wrap items-center justify-between gap-3 py-4">
          <p className="text-xs text-neutral-500">Page {pageIndex + 1} · Search applies to this page only</p>
          <div className="flex items-center gap-2">
            <button type="button" disabled={pageIndex === 0 || pageLoading || pending !== null} onClick={goPrevious} className="rounded-md border border-neutral-200 px-3 py-2 text-xs text-neutral-700 hover:bg-neutral-50 disabled:cursor-not-allowed disabled:opacity-45">{pageLoading && activePageIndex === pageIndex - 1 ? "Loading…" : "Previous"}</button>
            <button type="button" disabled={!nextCursor || pageLoading || pending !== null} onClick={goNext} className="rounded-md border border-neutral-200 px-3 py-2 text-xs text-neutral-700 hover:bg-neutral-50 disabled:cursor-not-allowed disabled:opacity-45">{pageLoading && activePageIndex === pageIndex + 1 ? "Loading…" : "Next"}</button>
          </div>
        </div>}
      </div>

      {editingAgent && <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-black/40 p-4" onMouseDown={(event) => { if (event.target === event.currentTarget && pending === null) setEditingAgent(null); }}>
        <section role="dialog" aria-modal="true" aria-labelledby="edit-agent-title" className="w-full max-w-lg rounded-xl border border-neutral-200 bg-white p-6 shadow-xl sm:p-7">
          <div className="mb-5"><h2 id="edit-agent-title" className="text-lg font-semibold">Edit agent</h2><p className="mt-1 text-sm text-neutral-500">Update “{editingAgent.name}”. Version and runtime configuration are not changed here.</p></div>
          <form onSubmit={saveAgent} className="space-y-4">
            <label className="block text-sm font-medium">Name<input autoFocus required maxLength={200} value={editName} onChange={(event) => setEditName(event.target.value)} disabled={pending !== null} className="mt-1.5 block h-10 w-full rounded-md border border-neutral-300 px-3 text-sm font-normal outline-none focus:border-neutral-500 focus:ring-2 focus:ring-neutral-100 disabled:bg-neutral-50" /></label>
            <label className="block text-sm font-medium">Description<textarea maxLength={4000} rows={4} value={editDescription} onChange={(event) => setEditDescription(event.target.value)} disabled={pending !== null} className="mt-1.5 block w-full resize-y rounded-md border border-neutral-300 px-3 py-2 text-sm font-normal outline-none focus:border-neutral-500 focus:ring-2 focus:ring-neutral-100 disabled:bg-neutral-50" /></label>
            <label className="block text-sm font-medium">Tags<span className="ml-1 font-normal text-neutral-500">comma-separated</span><input value={editTags} onChange={(event) => setEditTags(event.target.value)} disabled={pending !== null} className="mt-1.5 block h-10 w-full rounded-md border border-neutral-300 px-3 text-sm font-normal outline-none focus:border-neutral-500 focus:ring-2 focus:ring-neutral-100 disabled:bg-neutral-50" /></label>
            {actionError && <p role="alert" className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{actionError}</p>}
            <div className="flex justify-end gap-2 border-t border-neutral-100 pt-4">
              <button type="button" disabled={pending !== null} onClick={() => setEditingAgent(null)} className="h-9 rounded-md border border-neutral-200 px-3 text-sm hover:bg-neutral-50 disabled:opacity-50">Cancel</button>
              <button type="submit" disabled={pending !== null || !editName.trim()} className="inline-flex h-9 items-center gap-2 rounded-md bg-neutral-950 px-4 text-sm font-medium text-white hover:bg-neutral-800 disabled:cursor-not-allowed disabled:opacity-50">{pending?.kind === "edit" && pending.agentId === editingAgent.id && <LoaderCircle className="h-4 w-4 animate-spin" />}{pending?.kind === "edit" && pending.agentId === editingAgent.id ? "Saving…" : "Save changes"}</button>
            </div>
          </form>
        </section>
      </div>}
    </DashboardShell>
  );
}
