"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  addEdge, applyEdgeChanges, applyNodeChanges, Background, Controls, Handle,
  MarkerType, MiniMap, Position, ReactFlow, type Connection, type Edge,
  type EdgeChange, type Node, type NodeChange, type NodeProps,
} from "@xyflow/react";
import { Plus, Save, Send, Trash2 } from "lucide-react";
import DashboardShell from "../components/dashboard-shell";
import { API_BASE_URL, getProjectId, pagedItems, responseError } from "../lib/api";

type NodeType = "start" | "end" | "llm" | "tool" | "rag" | "condition" | "transform";
type JsonValue = string | number | boolean | null | JsonValue[] | { [key: string]: JsonValue };
type Config = Record<string, JsonValue>;
type GraphNode = { id: string; type: NodeType; config: Config; position: { x: number; y: number }; metadata: Config };
type GraphEdge = { id: string; source: string; target: string; branch: string | null; metadata: Config };
type Graph = { nodes: GraphNode[]; edges: GraphEdge[] };
type Workflow = { id: string; name: string; description: string };
type Version = { id: string; version_n: number; status: "draft" | "published"; graph: Graph };
type CanvasNode = Node<{ label: string; nodeType: NodeType; config: Config; metadata: Config }, "workflowNode">;
type CanvasEdge = Edge<{ branch: string | null; metadata: Config }>;
type Member = { user_id: string; role: string };

const palette: NodeType[] = ["start", "llm", "rag", "tool", "condition", "transform", "end"];
const defaults: Record<NodeType, Config> = {
  start: {}, end: {}, llm: { prompt: "${input}" }, rag: { query: "${input}", limit: 5 },
  tool: { tool_name: "", arguments: {} }, condition: { variable: "input", equals: "" },
  transform: { template: "${last}" },
};

function WorkflowCanvasNode({ data, selected }: NodeProps<CanvasNode>) {
  const condition = data.nodeType === "condition";
  return (
    <div className={`min-w-36 rounded-lg border bg-white px-4 py-3 text-center shadow-sm ${selected ? "border-blue-600 ring-2 ring-blue-100" : "border-neutral-300"}`}>
      {data.nodeType !== "start" && <Handle type="target" position={Position.Top} />}
      <span className="text-[10px] font-semibold uppercase tracking-widest text-neutral-500">{data.nodeType}</span>
      <p className="mt-1 max-w-40 truncate text-sm font-medium text-neutral-900">{data.label}</p>
      {condition ? (
        <>
          <Handle type="source" id="true" position={Position.Bottom} style={{ left: "30%", background: "#16a34a" }} />
          <Handle type="source" id="false" position={Position.Bottom} style={{ left: "70%", background: "#dc2626" }} />
          <div className="mt-2 flex justify-between text-[10px]"><span className="text-green-700">True</span><span className="text-red-700">False</span></div>
        </>
      ) : data.nodeType !== "end" && <Handle type="source" position={Position.Bottom} />}
    </div>
  );
}

const nodeTypes = { workflowNode: WorkflowCanvasNode };

function toCanvas(graph: Graph): { nodes: CanvasNode[]; edges: CanvasEdge[]; argumentsText: Record<string, string> } {
  const argumentsText: Record<string, string> = {};
  const nodes: CanvasNode[] = graph.nodes.map((node) => {
    if (node.type === "tool") argumentsText[node.id] = JSON.stringify(node.config.arguments ?? {}, null, 2);
    return { id: node.id, type: "workflowNode", position: node.position,
      data: { label: node.id, nodeType: node.type, config: node.config, metadata: node.metadata ?? {} } };
  });
  const edges: CanvasEdge[] = graph.edges.map((edge) => ({
    id: edge.id, source: edge.source, target: edge.target,
    sourceHandle: edge.branch ?? undefined, markerEnd: { type: MarkerType.ArrowClosed },
    label: edge.branch ?? undefined, data: { branch: edge.branch, metadata: edge.metadata ?? {} },
  }));
  return { nodes, edges, argumentsText };
}

export default function WorkflowsPage() {
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [workflowId, setWorkflowId] = useState("");
  const [versions, setVersions] = useState<Version[]>([]);
  const [versionId, setVersionId] = useState("");
  const [nodes, setNodes] = useState<CanvasNode[]>([]);
  const [edges, setEdges] = useState<CanvasEdge[]>([]);
  const [argumentsText, setArgumentsText] = useState<Record<string, string>>({});
  const [selectedNodeId, setSelectedNodeId] = useState("");
  const [sourceId, setSourceId] = useState("");
  const [targetId, setTargetId] = useState("");
  const [sourceBranch, setSourceBranch] = useState("true");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [newName, setNewName] = useState("");
  const [newDescription, setNewDescription] = useState("");
  const [canEdit, setCanEdit] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [validation, setValidation] = useState<string[]>([]);

  const selectedWorkflow = workflows.find((item) => item.id === workflowId);
  const selectedVersion = versions.find((item) => item.id === versionId);
  const selectedNode = nodes.find((item) => item.id === selectedNodeId);
  const editable = canEdit && selectedVersion?.status === "draft";
  const base = `${API_BASE_URL}/v1/projects/${getProjectId()}/workflows`;

  const request = useCallback(async <T,>(url: string, init?: RequestInit): Promise<T> => {
    const response = await fetch(url, init);
    if (!response.ok) throw await responseError(response);
    if (response.status === 204) return undefined as T;
    return await response.json() as T;
  }, []);

  function chooseVersion(version: Version) {
    const canvas = toCanvas(version.graph);
    setVersionId(version.id);
    setNodes(canvas.nodes);
    setEdges(canvas.edges);
    setArgumentsText(canvas.argumentsText);
    setSelectedNodeId("");
    setSourceId(""); setTargetId("");
    setDirty(false);
    setValidation([]);
    setError("");
    setNotice("");
  }

  const loadWorkflow = useCallback(async (workflow: Workflow) => {
    const result = { items: await pagedItems<Version>(`${base}/${workflow.id}/versions`) };
    setWorkflowId(workflow.id);
    setName(workflow.name);
    setDescription(workflow.description);
    setVersions(result.items);
    const latest = result.items[0];
    if (latest) {
      const canvas = toCanvas(latest.graph);
      setVersionId(latest.id);
      setNodes(canvas.nodes);
      setEdges(canvas.edges);
      setArgumentsText(canvas.argumentsText);
    } else {
      setVersionId(""); setNodes([]); setEdges([]); setArgumentsText({});
    }
    setSelectedNodeId("");
    setSourceId(""); setTargetId("");
    setDirty(false);
    setValidation([]);
    setError("");
    setNotice("");
  }, [base]);

  useEffect(() => {
    let cancelled = false;
    async function load() {
      try {
        if (!getProjectId()) throw new Error("Select a project before opening workflows.");
        const [list, members] = await Promise.all([
          pagedItems<Workflow>(base).then((items) => ({ items })),
          request<Member[]>(`${API_BASE_URL}/v1/projects/${getProjectId()}/memberships`),
        ]);
        if (cancelled) return;
        setWorkflows(list.items);
        const self = members.find((member) => member.user_id === localStorage.getItem("xymphony_user_id"));
        setCanEdit(Boolean(self && self.role !== "viewer"));
        if (list.items[0]) await loadWorkflow(list.items[0]);
      } catch (caught) {
        if (!cancelled) setError(caught instanceof Error ? caught.message : "Unable to load workflows.");
      } finally { if (!cancelled) setLoading(false); }
    }
    void load();
    return () => { cancelled = true; };
  }, [base, loadWorkflow, request]);

  function safeToLeave(): boolean {
    return !dirty || window.confirm("Discard unsaved workflow changes?");
  }

  async function createWorkflow(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!newName.trim() || !safeToLeave()) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const workflow = await request<Workflow>(base, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: newName.trim(), description: newDescription.trim() }),
      });
      const draft = await request<Version>(`${base}/${workflow.id}/versions`, { method: "POST" });
      setWorkflows((items) => [workflow, ...items]);
      setWorkflowId(workflow.id); setName(workflow.name); setDescription(workflow.description);
      setVersions([draft]); chooseVersion(draft);
      setNewName(""); setNewDescription(""); setNotice("Workflow and draft created.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to create workflow."); }
    finally { setBusy(false); }
  }

  async function chooseWorkflow(id: string) {
    if (!safeToLeave()) return;
    const workflow = workflows.find((item) => item.id === id);
    if (!workflow) return;
    setBusy(true);
    try { await loadWorkflow(workflow); }
    catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to load workflow."); }
    finally { setBusy(false); }
  }

  async function deleteWorkflow() {
    if (!canEdit || !selectedWorkflow || !window.confirm(
      `Delete ${selectedWorkflow.name} and all its versions? Workflows used by sessions cannot be deleted.`
    )) return;
    setBusy(true); setError(""); setNotice("");
    try {
      await request<void>(`${base}/${selectedWorkflow.id}`, { method: "DELETE" });
      const remaining = workflows.filter((item) => item.id !== selectedWorkflow.id);
      setWorkflows(remaining);
      if (remaining[0]) await loadWorkflow(remaining[0]);
      else {
        setWorkflowId(""); setVersionId(""); setVersions([]); setNodes([]); setEdges([]);
        setSelectedNodeId(""); setDirty(false);
      }
      setNotice("Workflow deleted.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to delete workflow."); }
    finally { setBusy(false); }
  }

  async function createDraft() {
    if (!workflowId || !safeToLeave()) return;
    setBusy(true); setError("");
    try {
      const draft = await request<Version>(`${base}/${workflowId}/versions`, { method: "POST" });
      setVersions((items) => [draft, ...items]); chooseVersion(draft);
      setNotice(`Draft v${draft.version_n} created. Published versions remain unchanged.`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to create draft."); }
    finally { setBusy(false); }
  }

  function addNode(type: NodeType) {
    if (!editable) return;
    if (type === "start" && nodes.some((node) => node.data.nodeType === "start")) {
      setError("A workflow can have only one Start node."); return;
    }
    const id = `${type}-${crypto.randomUUID().slice(0, 8)}`;
    setNodes((items) => [...items, { id, type: "workflowNode",
      position: { x: 100 + items.length * 35, y: 80 + items.length * 70 },
      data: { label: id, nodeType: type, config: structuredClone(defaults[type]), metadata: {} } }]);
    if (type === "tool") setArgumentsText((current) => ({ ...current, [id]: "{}" }));
    setSelectedNodeId(id); setDirty(true); setError(""); setValidation([]);
  }

  function removeSelected() {
    if (!editable || !selectedNode) return;
    if ((selectedNode.data.nodeType === "start" || selectedNode.data.nodeType === "end") &&
      nodes.filter((node) => node.data.nodeType === selectedNode.data.nodeType).length === 1) {
      setError(`Keep at least one ${selectedNode.data.nodeType} node in the graph.`); return;
    }
    setNodes((items) => items.filter((node) => node.id !== selectedNode.id));
    setEdges((items) => items.filter((edge) => edge.source !== selectedNode.id && edge.target !== selectedNode.id));
    setSelectedNodeId(""); setDirty(true); setValidation([]);
  }

  function setConfig(key: string, value: JsonValue) {
    if (!selectedNode || !editable) return;
    setNodes((items) => items.map((node) => node.id === selectedNode.id
      ? { ...node, data: { ...node.data, config: { ...node.data.config, [key]: value } } } : node));
    setDirty(true); setValidation([]);
  }

  function reaches(start: string, target: string): boolean {
    const seen = new Set<string>();
    const visit = (id: string): boolean => {
      if (id === target) return true;
      if (seen.has(id)) return false;
      seen.add(id);
      return edges.filter((edge) => edge.source === id).some((edge) => visit(edge.target));
    };
    return visit(start);
  }

  function connect(connection: Connection) {
    if (!editable || !connection.source || !connection.target) return;
    const source = nodes.find((node) => node.id === connection.source);
    const target = nodes.find((node) => node.id === connection.target);
    if (!source || !target) return;
    const branch = source.data.nodeType === "condition" ? connection.sourceHandle : null;
    if (source.id === target.id || source.data.nodeType === "end" || target.data.nodeType === "start" ||
      reaches(target.id, source.id) || (source.data.nodeType === "condition" && branch !== "true" && branch !== "false") ||
      edges.some((edge) => edge.source === source.id && (branch === null || edge.data?.branch === branch))) {
      setError("That connection would create a cycle or violate node connection rules."); return;
    }
    setEdges((items) => addEdge({
      ...connection, id: crypto.randomUUID(), markerEnd: { type: MarkerType.ArrowClosed },
      label: branch ?? undefined, data: { branch, metadata: {} },
    }, items));
    setDirty(true); setError(""); setValidation([]);
  }

  function removeEdge(id: string) {
    if (!editable) return;
    setEdges((items) => items.filter((edge) => edge.id !== id));
    setDirty(true); setValidation([]);
  }

  function graphForSave(): Graph {
    const graphNodes: GraphNode[] = nodes.map((node) => {
      let config = node.data.config;
      if (node.data.nodeType === "tool") {
        const parsed: unknown = JSON.parse(argumentsText[node.id] ?? "{}");
        if (!parsed || Array.isArray(parsed) || typeof parsed !== "object") {
          throw new Error(`Tool node ${node.id} arguments must be a JSON object.`);
        }
        config = { ...config, arguments: parsed as Config };
      }
      return { id: node.id, type: node.data.nodeType, config, position: node.position, metadata: node.data.metadata };
    });
    return { nodes: graphNodes, edges: edges.map((edge) => ({
      id: edge.id, source: edge.source, target: edge.target,
      branch: edge.data?.branch ?? null, metadata: edge.data?.metadata ?? {},
    })) };
  }

  async function save(): Promise<boolean> {
    if (!editable || !selectedWorkflow || !selectedVersion) return false;
    setBusy(true); setError(""); setNotice("");
    try {
      const updated = await request<Workflow>(`${base}/${workflowId}`, {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), description: description.trim() }),
      });
      const version = await request<Version>(`${base}/${workflowId}/versions/${versionId}`, {
        method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(graphForSave()),
      });
      setWorkflows((items) => items.map((item) => item.id === updated.id ? updated : item));
      setVersions((items) => items.map((item) => item.id === version.id ? version : item));
      setDirty(false); setNotice("Draft saved to the project.");
      return true;
    } catch (caught) {
      setError(caught instanceof SyntaxError ? "Tool arguments must be valid JSON." :
        caught instanceof Error ? caught.message : "Unable to save draft.");
      return false;
    } finally { setBusy(false); }
  }

  async function validate() {
    if (!selectedVersion) return;
    if (editable && !(await save())) return;
    setBusy(true);
    try {
      const result = await request<{ valid: boolean; errors: string[] }>(
        `${base}/${workflowId}/versions/${versionId}/validate`, { method: "POST" });
      setValidation(result.errors);
      setNotice(result.valid ? "The saved graph is valid." : "The saved graph needs changes before publishing.");
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to validate workflow."); }
    finally { setBusy(false); }
  }

  async function publish() {
    if (!editable || !(await save())) return;
    setBusy(true); setError("");
    try {
      const check = await request<{ valid: boolean; errors: string[] }>(
        `${base}/${workflowId}/versions/${versionId}/validate`, { method: "POST" });
      setValidation(check.errors);
      if (!check.valid) { setNotice("Resolve the validation errors before publishing."); return; }
      const version = await request<Version>(
        `${base}/${workflowId}/versions/${versionId}/publish`, { method: "POST" });
      setVersions((items) => items.map((item) => item.id === version.id ? version : item));
      setNotice(`Version ${version.version_n} published. Create a new draft to edit it.`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to publish workflow."); }
    finally { setBusy(false); }
  }

  return (
    <DashboardShell breadcrumb="Workflows" showCreateAgent={false}>
      <div className="mx-auto max-w-[1700px] space-y-5 p-6">
        <div><h1 className="text-2xl font-semibold">Workflows</h1>
          <p className="mt-1 text-sm text-neutral-500">Connect executable nodes, save a draft, then publish a version for sessions.</p></div>
        {error && <p role="alert" className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>}
        {notice && <p role="status" className="rounded border border-green-200 bg-green-50 p-3 text-sm text-green-800">{notice}</p>}
        {!canEdit && !loading && <p className="rounded border p-3 text-sm text-neutral-600">Read-only access. An editor, admin, or owner role is required to change workflows.</p>}
        {loading ? <p className="text-sm text-neutral-500">Loading workflows…</p> : (
          <div className="grid gap-5 xl:grid-cols-[260px_minmax(0,1fr)_280px]">
            <aside className="space-y-4 rounded-lg border bg-white p-4">
              <h2 className="font-semibold">Project workflows</h2>
              {workflows.length === 0 && <p className="text-sm text-neutral-500">No workflows yet. Create one below.</p>}
              <div className="space-y-1">{workflows.map((workflow) => (
                <button key={workflow.id} type="button" disabled={busy}
                  onClick={() => void chooseWorkflow(workflow.id)}
                  className={`w-full rounded px-3 py-2 text-left text-sm ${workflow.id === workflowId ? "bg-neutral-900 text-white" : "hover:bg-neutral-100"}`}>
                  {workflow.name}</button>
              ))}</div>
              {canEdit && selectedWorkflow && <button type="button" disabled={busy}
                onClick={() => void deleteWorkflow()}
                className="flex items-center gap-1 text-xs text-red-700 underline disabled:opacity-50">
                <Trash2 size={13} /> Delete selected workflow
              </button>}
              {canEdit && <form onSubmit={(event) => void createWorkflow(event)} className="space-y-2 border-t pt-4">
                <label className="block text-xs font-medium" htmlFor="new-workflow-name">New workflow</label>
                <input id="new-workflow-name" required maxLength={200} value={newName} onChange={(event) => setNewName(event.target.value)}
                  placeholder="Name" className="w-full rounded border px-2 py-2 text-sm" />
                <textarea value={newDescription} onChange={(event) => setNewDescription(event.target.value)}
                  maxLength={4000} placeholder="Description" className="w-full rounded border px-2 py-2 text-sm" />
                <button disabled={busy} className="flex items-center gap-2 rounded bg-neutral-900 px-3 py-2 text-xs text-white disabled:opacity-50"><Plus size={14} /> Create</button>
              </form>}
            </aside>
            <section className="min-w-0 space-y-3">
              {!selectedWorkflow ? <div className="rounded-lg border bg-white p-8 text-sm text-neutral-500">Select or create a workflow to begin.</div> : <>
                <div className="space-y-3 rounded-lg border bg-white p-4">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex gap-2">
                      <select aria-label="Workflow version" value={versionId}
                        onChange={(event) => { if (!safeToLeave()) return; const version = versions.find((item) => item.id === event.target.value); if (version) chooseVersion(version); }}
                        className="rounded border px-2 py-2 text-sm">
                        {versions.map((version) => <option key={version.id} value={version.id}>Version {version.version_n} · {version.status}</option>)}
                      </select>
                      {canEdit && <button type="button" disabled={busy} onClick={() => void createDraft()} className="rounded border px-3 py-2 text-xs hover:bg-neutral-50">New draft</button>}
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <button type="button" disabled={busy || !selectedVersion} onClick={() => void validate()} className="rounded border px-3 py-2 text-xs disabled:opacity-50">Validate</button>
                      {editable && <>
                        <button type="button" disabled={busy} onClick={() => void save()} className="flex items-center gap-1 rounded border px-3 py-2 text-xs disabled:opacity-50"><Save size={14} /> Save draft{dirty ? " *" : ""}</button>
                        <button type="button" disabled={busy} onClick={() => void publish()} className="flex items-center gap-1 rounded bg-neutral-900 px-3 py-2 text-xs text-white disabled:opacity-50"><Send size={14} /> Publish</button>
                      </>}
                    </div>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2">
                    <label className="text-xs">Name<input maxLength={200} disabled={!editable} value={name}
                      onChange={(event) => { setName(event.target.value); setDirty(true); }}
                      className="mt-1 w-full rounded border px-2 py-2 text-sm disabled:bg-neutral-50" /></label>
                    <label className="text-xs">Description<input maxLength={4000} disabled={!editable} value={description}
                      onChange={(event) => { setDescription(event.target.value); setDirty(true); }}
                      className="mt-1 w-full rounded border px-2 py-2 text-sm disabled:bg-neutral-50" /></label>
                  </div>
                  {selectedVersion?.status === "published" && <p className="text-xs text-neutral-500">This version is immutable. Create a new draft to make changes.</p>}
                  {validation.length > 0 && <ul role="alert" className="list-disc rounded border border-amber-200 bg-amber-50 p-3 pl-7 text-xs text-amber-900">
                    {validation.map((item) => <li key={item}>{item}</li>)}</ul>}
                </div>
                {editable && <div className="flex flex-wrap gap-2 rounded-lg border bg-white p-3" aria-label="Node palette">
                  {palette.map((type) => <button key={type} type="button" onClick={() => addNode(type)}
                    className="rounded border px-3 py-1.5 text-xs capitalize hover:bg-neutral-100">+ {type}</button>)}
                </div>}
                <div className="h-[570px] overflow-hidden rounded-lg border bg-neutral-50" aria-label="Workflow canvas">
                  <ReactFlow<CanvasNode, CanvasEdge> nodes={nodes} edges={edges} nodeTypes={nodeTypes}
                    onNodesChange={(changes: NodeChange<CanvasNode>[]) => {
                      if (!editable) return;
                      const allowed = changes.filter((change) => {
                        if (change.type !== "remove") return true;
                        const node = nodes.find((item) => item.id === change.id);
                        if (!node || (node.data.nodeType !== "start" && node.data.nodeType !== "end")) return true;
                        return nodes.filter((item) => item.data.nodeType === node.data.nodeType).length > 1;
                      });
                      setNodes((items) => applyNodeChanges(allowed, items));
                      if (changes.some((change) => change.type !== "select" && change.type !== "dimensions")) setDirty(true);
                    }}
                    onEdgesChange={(changes: EdgeChange<CanvasEdge>[]) => {
                      if (!editable) return;
                      setEdges((items) => applyEdgeChanges(changes, items));
                      if (changes.some((change) => change.type !== "select")) setDirty(true);
                    }}
                    onConnect={connect} onNodeClick={(_event, node) => setSelectedNodeId(node.id)}
                    nodesDraggable={editable} nodesConnectable={editable} elementsSelectable
                    deleteKeyCode={null} fitView>
                    <Background /><MiniMap pannable zoomable /><Controls />
                  </ReactFlow>
                </div>
                {editable && <div className="space-y-3 rounded-lg border bg-white p-4">
                  <p className="text-xs text-neutral-500">Drag between node handles, or connect nodes using the controls below.</p>
                  <div className="grid gap-2 sm:grid-cols-[1fr_1fr_auto_auto]">
                    <select aria-label="Connection source" value={sourceId} onChange={(event) => setSourceId(event.target.value)} className="rounded border px-2 py-2 text-xs">
                      <option value="">From node…</option>{nodes.filter((node) => node.data.nodeType !== "end").map((node) => <option key={node.id} value={node.id}>{node.id}</option>)}
                    </select>
                    <select aria-label="Connection target" value={targetId} onChange={(event) => setTargetId(event.target.value)} className="rounded border px-2 py-2 text-xs">
                      <option value="">To node…</option>{nodes.filter((node) => node.data.nodeType !== "start").map((node) => <option key={node.id} value={node.id}>{node.id}</option>)}
                    </select>
                    {nodes.find((node) => node.id === sourceId)?.data.nodeType === "condition" && <select aria-label="Condition branch" value={sourceBranch} onChange={(event) => setSourceBranch(event.target.value)} className="rounded border px-2 py-2 text-xs"><option value="true">True</option><option value="false">False</option></select>}
                    <button type="button" disabled={!sourceId || !targetId} onClick={() => connect({ source: sourceId, target: targetId,
                      sourceHandle: nodes.find((node) => node.id === sourceId)?.data.nodeType === "condition" ? sourceBranch : null,
                      targetHandle: null })} className="rounded bg-neutral-900 px-3 py-2 text-xs text-white disabled:opacity-50">Connect</button>
                  </div>
                  {edges.length > 0 && <ul className="space-y-1 text-xs">{edges.map((edge) => <li key={edge.id} className="flex items-center justify-between gap-2 rounded border px-2 py-1">
                    <span className="truncate">{edge.source} → {edge.target}{edge.data?.branch ? ` (${edge.data.branch})` : ""}</span>
                    <button type="button" onClick={() => removeEdge(edge.id)} className="text-red-700 underline">Remove connection</button>
                  </li>)}</ul>}
                </div>}
              </>}
            </section>
            <aside className="space-y-4 rounded-lg border bg-white p-4">
              <h2 className="font-semibold">Node configuration</h2>
              {!selectedNode && <p className="text-sm text-neutral-500">Select a node on the canvas to configure it.</p>}
              {selectedNode && <>
                <p className="break-all text-xs text-neutral-500">{selectedNode.id}</p>
                {selectedNode.data.nodeType !== "start" && <p className="text-xs text-neutral-500">Use {"${input}"} for the current message or {"${last}"} for the previous node result.</p>}
                {selectedNode.data.nodeType === "llm" && <label className="block text-xs">Prompt template<textarea disabled={!editable} value={String(selectedNode.data.config.prompt ?? "")} onChange={(event) => setConfig("prompt", event.target.value)} className="mt-1 min-h-28 w-full rounded border p-2 text-sm" /></label>}
                {selectedNode.data.nodeType === "rag" && <>
                  <label className="block text-xs">Query template<textarea disabled={!editable} value={String(selectedNode.data.config.query ?? "")} onChange={(event) => setConfig("query", event.target.value)} className="mt-1 min-h-20 w-full rounded border p-2 text-sm" /></label>
                  <label className="block text-xs">Result limit<input type="number" min={1} max={20} disabled={!editable} value={Number(selectedNode.data.config.limit ?? 5)} onChange={(event) => setConfig("limit", Number(event.target.value))} className="mt-1 w-full rounded border p-2 text-sm" /></label>
                </>}
                {selectedNode.data.nodeType === "tool" && <>
                  <label className="block text-xs">Registered tool name<input disabled={!editable} value={String(selectedNode.data.config.tool_name ?? "")} onChange={(event) => setConfig("tool_name", event.target.value)} className="mt-1 w-full rounded border p-2 text-sm" /></label>
                  <label className="block text-xs">Arguments (JSON object)<textarea disabled={!editable} value={argumentsText[selectedNode.id] ?? "{}"}
                    onChange={(event) => { setArgumentsText((items) => ({ ...items, [selectedNode.id]: event.target.value })); setDirty(true); }}
                    className="mt-1 min-h-28 w-full rounded border p-2 font-mono text-xs" /></label>
                </>}
                {selectedNode.data.nodeType === "condition" && <>
                  <label className="block text-xs">Variable<input disabled={!editable} value={String(selectedNode.data.config.variable ?? "")} onChange={(event) => setConfig("variable", event.target.value)} className="mt-1 w-full rounded border p-2 text-sm" /></label>
                  <label className="block text-xs">Equals<input disabled={!editable} value={String(selectedNode.data.config.equals ?? "")} onChange={(event) => setConfig("equals", event.target.value)} className="mt-1 w-full rounded border p-2 text-sm" /></label>
                </>}
                {selectedNode.data.nodeType === "transform" && <label className="block text-xs">Template<textarea disabled={!editable} value={String(selectedNode.data.config.template ?? "")} onChange={(event) => setConfig("template", event.target.value)} className="mt-1 min-h-28 w-full rounded border p-2 text-sm" /></label>}
                {selectedNode.data.nodeType === "end" && <label className="block text-xs">Final value template (optional)<textarea disabled={!editable} value={String(selectedNode.data.config.value ?? "")} onChange={(event) => {
                  if (event.target.value) setConfig("value", event.target.value);
                  else { setNodes((items) => items.map((node) => node.id === selectedNode.id ? { ...node, data: { ...node.data, config: {} } } : node)); setDirty(true); }
                }} className="mt-1 min-h-20 w-full rounded border p-2 text-sm" /></label>}
                {selectedNode.data.nodeType === "start" && <p className="text-xs text-neutral-500">Entry point. No configuration required.</p>}
                {editable && <button type="button" onClick={removeSelected} className="flex items-center gap-1 rounded border border-red-200 px-3 py-2 text-xs text-red-700 hover:bg-red-50"><Trash2 size={13} /> Remove node</button>}
              </>}
            </aside>
          </div>
        )}
      </div>
    </DashboardShell>
  );
}
