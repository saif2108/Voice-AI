"use client";

import { useParams } from "next/navigation";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { API_BASE_URL, getProjectId, responseError } from "../../../lib/api";

type ToolDefinition = {
  id: string;
  name: string;
  description: string;
  enabled: boolean;
  parameters: Record<string, unknown>;
};
type Version = { id: string; version_n: number; status: string };

const EXECUTABLE_TOOLS = ["calculate", "get_current_time", "text_stats", "calculator", "customer_lookup", "weather_lookup"];
const EMPTY_SCHEMA = '{\n  "type": "object",\n  "properties": {},\n  "additionalProperties": false\n}';

export default function ToolsPage() {
  const { id: agentId } = useParams<{ id: string }>();
  const projectPath = `/v1/projects/${getProjectId()}`;
  const [tools, setTools] = useState<ToolDefinition[]>([]);
  const [attachedIds, setAttachedIds] = useState<string[]>([]);
  const [draftVersion, setDraftVersion] = useState<Version | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [schema, setSchema] = useState(EMPTY_SCHEMA);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    if (!getProjectId()) return;
    setLoading(true);
    setError("");
    try {
      const [toolsResponse, versionsResponse] = await Promise.all([
        fetch(`${API_BASE_URL}${projectPath}/tools`),
        fetch(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions`),
      ]);
      if (!toolsResponse.ok) throw await responseError(toolsResponse);
      if (!versionsResponse.ok) throw await responseError(versionsResponse);
      const toolData: { items: ToolDefinition[] } = await toolsResponse.json();
      const versionData: { items: Version[] } = await versionsResponse.json();
      const draft = versionData.items.find((version) => version.status === "draft") ?? null;
      setTools(toolData.items);
      setDraftVersion(draft);
      if (draft) {
        const attachedResponse = await fetch(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions/${draft.id}/tools`);
        if (!attachedResponse.ok) throw await responseError(attachedResponse);
        const attachedData: { items: ToolDefinition[] } = await attachedResponse.json();
        setAttachedIds(attachedData.items.map((tool) => tool.id));
      } else setAttachedIds([]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load tool definitions.");
    } finally { setLoading(false); }
  }, [agentId, projectPath]);

  useEffect(() => { void load(); }, [load]);

  async function createTool(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    let parameters: Record<string, unknown>;
    try {
      const parsed: unknown = JSON.parse(schema);
      if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) throw new Error("Schema must be a JSON object.");
      parameters = parsed as Record<string, unknown>;
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Invalid JSON schema.");
      return;
    }
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/tools`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, description, tool_type: "function", parameters, config: {}, enabled: true }),
      });
      if (!response.ok) throw await responseError(response);
      setName(""); setDescription(""); setSchema(EMPTY_SCHEMA);
      await load();
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to create tool definition."); }
  }

  async function toggleTool(tool: ToolDefinition) {
    if (!draftVersion) return;
    setError("");
    try {
      const attached = attachedIds.includes(tool.id);
      const response = await fetch(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions/${draftVersion.id}/tools/${tool.id}`, { method: attached ? "DELETE" : "POST" });
      if (!response.ok) throw await responseError(response);
      await load();
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to update version tools."); }
  }

  return <section className="mx-auto max-w-[1000px] px-8 py-8">
    <h2 className="text-2xl font-semibold">Tools</h2>
    <p className="mt-1 text-sm text-neutral-500">Tool definitions and draft-version associations come from the API. Runtime execution is restricted to tools with registered server handlers.</p>
    {error && <p role="alert" className="mt-4 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
    {!draftVersion && <p className="mt-4 rounded border bg-neutral-50 p-3 text-sm text-neutral-600">Create a draft AgentVersion before attaching tools.</p>}
    <form onSubmit={createTool} className="mt-5 space-y-3 rounded-xl border p-5">
      <h3 className="font-semibold">Create a persisted tool definition</h3>
      <p className="text-sm text-neutral-500">Runnable names: {EXECUTABLE_TOOLS.join(", ")}. Other definitions can be stored but cannot be attached for execution.</p>
      <div className="grid gap-3 md:grid-cols-2">
        <input required value={name} onChange={(event) => setName(event.target.value)} placeholder="Tool name (for example, calculate)" className="h-10 rounded border px-3 text-sm" />
        <input value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Description" className="h-10 rounded border px-3 text-sm" />
      </div>
      <textarea value={schema} onChange={(event) => setSchema(event.target.value)} rows={5} aria-label="JSON Schema parameters" className="w-full rounded border p-3 font-mono text-xs" />
      <button className="rounded bg-neutral-950 px-3 py-2 text-sm text-white">Save definition</button>
    </form>
    <div className="mt-5 space-y-3">
      {loading ? <p className="text-sm text-neutral-500">Loading tools…</p> : tools.length ? tools.map((tool) => <article key={tool.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border p-4">
        <div><h3 className="font-mono text-sm font-semibold">{tool.name}</h3><p className="mt-1 text-sm text-neutral-500">{tool.description || "No description"}</p><p className="mt-1 text-xs text-neutral-400">{EXECUTABLE_TOOLS.includes(tool.name) ? "Registered runtime handler" : "Definition only · no runtime handler"}</p></div>
        <button type="button" disabled={!draftVersion || !EXECUTABLE_TOOLS.includes(tool.name)} onClick={() => void toggleTool(tool)} className="rounded border px-3 py-2 text-sm disabled:opacity-40">{attachedIds.includes(tool.id) ? "Detach from draft" : "Attach to draft"}</button>
      </article>) : <p className="rounded border border-dashed p-5 text-sm text-neutral-500">No persisted tool definitions yet.</p>}
    </div>
  </section>;
}
