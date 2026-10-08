"use client";

import { useParams } from "next/navigation";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { API_BASE_URL, getProjectId, pagedItems, responseError } from "../../../lib/api";

type ToolDefinition = {
  id: string;
  name: string;
  description: string;
  tool_type: "function" | "api" | "webhook";
  parameters: Record<string, unknown>;
  config: Record<string, unknown>;
  enabled: boolean;
};
type Version = { id: string; version_n: number; status: string };
type ToolPage = { items: ToolDefinition[]; next_cursor: string | null };
type ToolForm = { name: string; description: string; tool_type: ToolDefinition["tool_type"]; parameters: string; config: string; enabled: boolean };

const EMPTY_SCHEMA = '{\n  "type": "object",\n  "properties": {},\n  "additionalProperties": false\n}';
const EMPTY_CONFIG = "{}";
const EMPTY_FORM: ToolForm = { name: "", description: "", tool_type: "function", parameters: EMPTY_SCHEMA, config: EMPTY_CONFIG, enabled: true };
const PAGE_SIZE = 20;

type Capability = { source: string; risk: string; side_effect: string; idempotent: boolean; timeout_seconds: number; output_limit_bytes: number };

function toForm(tool?: ToolDefinition): ToolForm {
  if (!tool) return { ...EMPTY_FORM };
  return {
    name: tool.name,
    description: tool.description,
    tool_type: tool.tool_type,
    parameters: JSON.stringify(tool.parameters, null, 2),
    config: JSON.stringify(tool.config, null, 2),
    enabled: tool.enabled,
  };
}

function parseObject(value: string, label: string): Record<string, unknown> {
  const parsed: unknown = JSON.parse(value);
  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw new Error(`${label} must be a JSON object.`);
  return parsed as Record<string, unknown>;
}

export default function ToolsPage() {
  const { id: agentId } = useParams<{ id: string }>();
  const projectId = getProjectId();
  const projectPath = `/v1/projects/${projectId}`;
  const [tools, setTools] = useState<ToolDefinition[]>([]);
  const [capabilities, setCapabilities] = useState<Record<string, Capability>>({});
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [cursorHistory, setCursorHistory] = useState<(string | undefined)[]>([undefined]);
  const [pageIndex, setPageIndex] = useState(0);
  const [draftVersion, setDraftVersion] = useState<Version | null>(null);
  const [attachedIds, setAttachedIds] = useState<string[]>([]);
  const [createForm, setCreateForm] = useState<ToolForm>({ ...EMPTY_FORM });
  const [editing, setEditing] = useState<ToolDefinition | null>(null);
  const [editForm, setEditForm] = useState<ToolForm>({ ...EMPTY_FORM });
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [mutationError, setMutationError] = useState("");
  const [notice, setNotice] = useState("");
  const [creating, setCreating] = useState(false);
  const [savingEdit, setSavingEdit] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<string | null>(null);
  const [pendingAssociation, setPendingAssociation] = useState<string | null>(null);

  const load = useCallback(async (cursor?: string, index = 0) => {
    if (!projectId) {
      setListError("No project is selected. Choose a project and retry.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setListError("");
    try {
      const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
      if (cursor) query.set("cursor", cursor);
      const [toolsResponse, versionItems, capabilityResponse] = await Promise.all([
        fetch(`${API_BASE_URL}${projectPath}/tools?${query}`),
        pagedItems<Version>(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions`),
        fetch(`${API_BASE_URL}${projectPath}/tool-capabilities`),
      ]);
      if (!toolsResponse.ok) throw await responseError(toolsResponse);
      if (!capabilityResponse.ok) throw await responseError(capabilityResponse);
      setCapabilities(await capabilityResponse.json());
      const toolData: ToolPage = await toolsResponse.json();
      const versionData = { items: versionItems };
      const draft = versionData.items.find((version) => version.status === "draft") ?? null;
      let attached: string[] = [];
      if (draft) {
        const response = await fetch(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions/${draft.id}/tools`);
        if (!response.ok) throw await responseError(response);
        const data: { items: ToolDefinition[] } = await response.json();
        attached = data.items.map((tool) => tool.id);
      }
      setTools(toolData.items);
      setNextCursor(toolData.next_cursor);
      setDraftVersion(draft);
      setAttachedIds(attached);
      setPageIndex(index);
    } catch (caught) {
      setListError(caught instanceof Error ? caught.message : "Unable to load tool definitions.");
    } finally {
      setLoading(false);
    }
  }, [agentId, projectId, projectPath]);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- Load project tools and draft associations on entry.
  useEffect(() => { void load(); }, [load]);

  async function createTool(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (creating) return;
    setMutationError(""); setNotice("");
    let parameters: Record<string, unknown>;
    let config: Record<string, unknown>;
    try {
      parameters = parseObject(createForm.parameters, "Parameters");
      config = parseObject(createForm.config, "Configuration");
    } catch (caught) { setMutationError(caught instanceof Error ? caught.message : "Check the JSON fields."); return; }
    setCreating(true);
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/tools`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: createForm.name.trim(), description: createForm.description, tool_type: createForm.tool_type, parameters, config, enabled: createForm.enabled }),
      });
      if (!response.ok) throw await responseError(response);
      setCreateForm({ ...EMPTY_FORM });
      setNotice("Tool definition created.");
      setCursorHistory([undefined]);
      await load();
    } catch (caught) { setMutationError(caught instanceof Error ? caught.message : "Unable to create tool definition."); }
    finally { setCreating(false); }
  }

  async function saveEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!editing || savingEdit) return;
    setMutationError(""); setNotice("");
    let parameters: Record<string, unknown>;
    let config: Record<string, unknown>;
    try {
      parameters = parseObject(editForm.parameters, "Parameters");
      config = parseObject(editForm.config, "Configuration");
    } catch (caught) { setMutationError(caught instanceof Error ? caught.message : "Check the JSON fields."); return; }
    setSavingEdit(true);
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/tools/${editing.id}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: editForm.name.trim(), description: editForm.description, tool_type: editForm.tool_type, parameters, config, enabled: editForm.enabled }),
      });
      if (!response.ok) throw await responseError(response);
      const updated: ToolDefinition = await response.json();
      setTools((current) => current.map((tool) => tool.id === updated.id ? updated : tool));
      setEditing(null); setNotice("Tool definition updated.");
    } catch (caught) { setMutationError(caught instanceof Error ? caught.message : "Unable to update tool definition."); }
    finally { setSavingEdit(false); }
  }

  async function deleteTool(tool: ToolDefinition) {
    if (!window.confirm(`Delete the tool definition “${tool.name}”? This cannot be undone.`)) return;
    setMutationError(""); setNotice(""); setPendingDelete(tool.id);
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/tools/${tool.id}`, { method: "DELETE" });
      if (!response.ok) throw await responseError(response);
      setTools((current) => current.filter((item) => item.id !== tool.id));
      setAttachedIds((current) => current.filter((id) => id !== tool.id));
      setNotice(`“${tool.name}” was deleted.`);
      if (tools.length === 1 && pageIndex > 0) await load(cursorHistory[pageIndex - 1], pageIndex - 1);
    } catch (caught) { setMutationError(caught instanceof Error ? caught.message : "Unable to delete tool definition."); }
    finally { setPendingDelete(null); }
  }

  async function toggleAssociation(tool: ToolDefinition) {
    if (!draftVersion) return;
    setMutationError(""); setNotice(""); setPendingAssociation(tool.id);
    const isAttached = attachedIds.includes(tool.id);
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions/${draftVersion.id}/tools/${tool.id}`, { method: isAttached ? "DELETE" : "POST" });
      if (!response.ok) throw await responseError(response);
      setAttachedIds((current) => isAttached ? current.filter((id) => id !== tool.id) : [...current, tool.id]);
      setNotice(isAttached ? "Tool detached from the draft version." : "Tool attached to the draft version.");
    } catch (caught) { setMutationError(caught instanceof Error ? caught.message : "Unable to update this draft version's tools."); }
    finally { setPendingAssociation(null); }
  }

  function changePage(direction: 1 | -1) {
    const nextIndex = pageIndex + direction;
    const nextCursorValue = direction === 1 ? nextCursor ?? undefined : cursorHistory[nextIndex];
    if (direction === 1 && !nextCursor) return;
    const history = cursorHistory.slice(0, nextIndex + 1);
    if (direction === 1) history[nextIndex] = nextCursorValue;
    setCursorHistory(history);
    void load(nextCursorValue, nextIndex);
  }

  function formFields(form: ToolForm, setForm: (value: ToolForm) => void, prefix: string) {
    return <>
      <label className="block text-sm font-medium">Name<input required maxLength={128} value={form.name} onChange={(event) => setForm({ ...form, name: event.target.value })} className="mt-1 h-10 w-full rounded border px-3 text-sm" /></label>
      <label className="block text-sm font-medium">Description<input maxLength={4000} value={form.description} onChange={(event) => setForm({ ...form, description: event.target.value })} className="mt-1 h-10 w-full rounded border px-3 text-sm" /></label>
      <label className="block text-sm font-medium">Tool type<select value={form.tool_type} onChange={(event) => setForm({ ...form, tool_type: event.target.value as ToolForm["tool_type"] })} className="mt-1 h-10 w-full rounded border bg-white px-3 text-sm"><option value="function">Function</option><option value="api">API</option><option value="webhook">Webhook</option></select></label>
      <label className="block text-sm font-medium">Parameters (JSON object)<textarea required aria-label={`${prefix} parameters JSON`} value={form.parameters} onChange={(event) => setForm({ ...form, parameters: event.target.value })} rows={6} className="mt-1 w-full rounded border p-3 font-mono text-xs" /></label>
      <label className="block text-sm font-medium">Configuration (JSON object)<textarea required aria-label={`${prefix} configuration JSON`} value={form.config} onChange={(event) => setForm({ ...form, config: event.target.value })} rows={4} className="mt-1 w-full rounded border p-3 font-mono text-xs" /></label>
      <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.enabled} onChange={(event) => setForm({ ...form, enabled: event.target.checked })} />Enabled</label>
    </>;
  }

  return <section className="mx-auto max-w-[1000px] px-4 py-6 sm:px-8 sm:py-8">
    <h2 className="text-2xl font-semibold">Tools</h2>
    <p className="mt-1 text-sm text-neutral-500">Project tool definitions are separate from the tools associated with this agent’s draft version. Association changes do not publish the version.</p>
    {!draftVersion && <p className="mt-4 rounded border bg-neutral-50 p-3 text-sm text-neutral-600">No draft version exists. Create a draft AgentVersion before attaching tools; existing published versions remain unchanged.</p>}
    {mutationError && <p role="alert" className="mt-4 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{mutationError}</p>}
    {notice && <p role="status" className="mt-4 rounded border border-green-200 bg-green-50 p-3 text-sm text-green-800">{notice}</p>}

    <form onSubmit={createTool} className="mt-5 space-y-4 rounded-xl border p-4 sm:p-5">
      <div><h3 className="font-semibold">Create a tool definition</h3><p className="mt-1 text-sm text-neutral-500">Only registered runtime handlers can execute. Current handlers: {Object.keys(capabilities).join(", ") || "Loading catalog"}. Customer and weather lookups are local demonstrations, not live external services.</p></div>
      <div className="grid gap-3 md:grid-cols-2">{formFields(createForm, setCreateForm, "New tool")}</div>
      <button disabled={creating} className="rounded bg-neutral-950 px-3 py-2 text-sm text-white disabled:cursor-not-allowed disabled:opacity-50">{creating ? "Creating…" : "Create tool"}</button>
    </form>

    {editing && <div className="fixed inset-0 z-50 flex items-center justify-center overflow-y-auto bg-black/40 p-3 sm:p-6" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !savingEdit) setEditing(null); }}>
      <form onSubmit={saveEdit} role="dialog" aria-modal="true" aria-labelledby="edit-tool-title" className="my-auto max-h-[95vh] w-full max-w-2xl space-y-4 overflow-y-auto rounded-xl bg-white p-4 shadow-xl sm:p-6">
        <div className="flex items-start justify-between gap-3"><div><h3 id="edit-tool-title" className="text-lg font-semibold">Edit {editing.name}</h3><p className="text-sm text-neutral-500">Changes apply to the project definition; the agent association is unchanged.</p></div><button type="button" disabled={savingEdit} onClick={() => setEditing(null)} className="rounded border px-3 py-1.5 text-sm disabled:opacity-50">Close</button></div>
        {formFields(editForm, setEditForm, "Edit tool")}
        <div className="flex justify-end gap-2"><button type="button" disabled={savingEdit} onClick={() => setEditing(null)} className="rounded border px-3 py-2 text-sm">Cancel</button><button disabled={savingEdit} className="rounded bg-neutral-950 px-3 py-2 text-sm text-white disabled:opacity-50">{savingEdit ? "Saving…" : "Save changes"}</button></div>
      </form>
    </div>}

    <div className="mt-6">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">Project tool definitions</h3><span className="text-xs text-neutral-500">{draftVersion ? `Agent draft v${draftVersion.version_n}` : "No editable draft"}</span></div>
      {listError && <div role="alert" className="rounded border border-red-200 bg-red-50 p-4 text-sm text-red-700"><p>{listError}</p><button type="button" onClick={() => void load(cursorHistory[pageIndex], pageIndex)} className="mt-2 rounded border border-red-300 px-3 py-1.5 font-medium">Retry</button></div>}
      {loading ? <p role="status" className="rounded border p-5 text-sm text-neutral-500">Loading tool definitions…</p> : !listError && tools.length === 0 ? <p className="rounded border border-dashed p-5 text-sm text-neutral-500">{pageIndex > 0 ? "No tools on this page." : "No persisted tool definitions yet. Create one above to get started."}</p> : !listError && <div className="space-y-3">{tools.map((tool) => {
        const attached = attachedIds.includes(tool.id);
        const capability = capabilities[tool.name];
        const hasHandler = Boolean(capability);
        return <article key={tool.id} className="min-w-0 rounded-xl border p-4">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0 flex-1"><div className="flex flex-wrap items-center gap-2"><h4 className="break-all font-mono text-sm font-semibold">{tool.name}</h4><span className="rounded bg-neutral-100 px-2 py-0.5 text-xs text-neutral-600">{tool.tool_type}</span><span className={`rounded px-2 py-0.5 text-xs ${tool.enabled ? "bg-green-50 text-green-800" : "bg-neutral-100 text-neutral-600"}`}>{tool.enabled ? "Enabled" : "Disabled"}</span></div><p className="mt-1 break-words text-sm text-neutral-500">{tool.description || "No description"}</p><p className="mt-2 text-xs text-neutral-500">{hasHandler ? "Registered runtime handler" : "Definition only · no registered runtime handler"} · {attached ? "Attached to this draft" : "Not attached to this draft"}</p></div>
            <div className="flex flex-wrap gap-2 sm:justify-end"><button type="button" onClick={() => { setEditing(tool); setEditForm(toForm(tool)); setMutationError(""); }} className="rounded border px-3 py-2 text-sm">Edit</button><button type="button" disabled={!draftVersion || !hasHandler || pendingAssociation === tool.id} onClick={() => void toggleAssociation(tool)} className="rounded border px-3 py-2 text-sm disabled:cursor-not-allowed disabled:opacity-40">{pendingAssociation === tool.id ? "Updating…" : attached ? "Detach from draft" : "Attach to draft"}</button><button type="button" disabled={pendingDelete === tool.id} onClick={() => void deleteTool(tool)} className="rounded border border-red-300 px-3 py-2 text-sm text-red-700 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-50">{pendingDelete === tool.id ? "Deleting…" : "Delete"}</button></div>
          </div>
          {capability && <p className="mt-3 text-xs text-neutral-600">Source: {capability.source} | Risk: {capability.risk} | Side effect: {capability.side_effect} | Idempotent: {capability.idempotent ? "yes" : "no"} | Timeout: {capability.timeout_seconds}s | Output limit: {capability.output_limit_bytes} bytes</p>}
        </article>;
      })}</div>}
      <div className="mt-4 flex items-center justify-between gap-3"><button type="button" disabled={loading || pageIndex === 0} onClick={() => changePage(-1)} className="rounded border px-3 py-2 text-sm disabled:opacity-40">Previous</button><span className="text-sm text-neutral-500">Page {pageIndex + 1}</span><button type="button" disabled={loading || !nextCursor} onClick={() => changePage(1)} className="rounded border px-3 py-2 text-sm disabled:opacity-40">Next</button></div>
    </div>
  </section>;
}
