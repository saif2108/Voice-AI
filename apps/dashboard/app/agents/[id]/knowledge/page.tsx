"use client";

import { useParams } from "next/navigation";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { API_BASE_URL, getProjectId, responseError } from "../../../lib/api";

type KnowledgeBase = { id: string; name: string; description: string; project_id: string };
type Document = { id: string; name: string; created_at: string };
type Version = { id: string; version_n: number; status: string };

export default function KnowledgePage() {
  const { id: agentId } = useParams<{ id: string }>();
  const projectPath = `/v1/projects/${getProjectId()}`;
  const [bases, setBases] = useState<KnowledgeBase[]>([]);
  const [selectedBase, setSelectedBase] = useState("");
  const [documents, setDocuments] = useState<Document[]>([]);
  const [versions, setVersions] = useState<Version[]>([]);
  const [draftVersionId, setDraftVersionId] = useState("");
  const [attached, setAttached] = useState<string[]>([]);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [documentName, setDocumentName] = useState("");
  const [content, setContent] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    if (!getProjectId()) return;
    setLoading(true);
    setError("");
    try {
      const [baseResponse, versionResponse] = await Promise.all([
        fetch(`${API_BASE_URL}${projectPath}/knowledge-bases`),
        fetch(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions`),
      ]);
      if (!baseResponse.ok) throw await responseError(baseResponse);
      if (!versionResponse.ok) throw await responseError(versionResponse);
      const baseData: { items: KnowledgeBase[] } = await baseResponse.json();
      const versionData: { items: Version[] } = await versionResponse.json();
      setBases(baseData.items);
      setVersions(versionData.items);
      const selected = baseData.items.find((item) => item.id === selectedBase)?.id ?? baseData.items[0]?.id ?? "";
      setSelectedBase(selected);
      const draft = versionData.items.find((item) => item.status === "draft");
      setDraftVersionId(draft?.id ?? "");
      if (draft) {
        const attachedResponse = await fetch(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions/${draft.id}/knowledge-bases`);
        if (!attachedResponse.ok) throw await responseError(attachedResponse);
        const attachedData: { items: KnowledgeBase[] } = await attachedResponse.json();
        setAttached(attachedData.items.map((item) => item.id));
      } else setAttached([]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to load knowledge bases.");
    } finally {
      setLoading(false);
    }
  }, [agentId, projectPath, selectedBase]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    async function loadDocuments() {
      if (!selectedBase) { setDocuments([]); return; }
      try {
        const response = await fetch(`${API_BASE_URL}/v1/knowledge-bases/${selectedBase}/documents`);
        if (!response.ok) throw await responseError(response);
        const data: { items: Document[] } = await response.json();
        setDocuments(data.items);
      } catch (caught) {
        setError(caught instanceof Error ? caught.message : "Unable to load documents.");
      }
    }
    void loadDocuments();
  }, [selectedBase]);

  async function createBase(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    try {
      const response = await fetch(`${API_BASE_URL}${projectPath}/knowledge-bases`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, description }),
      });
      if (!response.ok) throw await responseError(response);
      const base: KnowledgeBase = await response.json();
      setName(""); setDescription("");
      await load(); setSelectedBase(base.id);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to create knowledge base."); }
  }

  async function ingestDocument(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedBase) return;
    setError("");
    try {
      const response = await fetch(`${API_BASE_URL}/v1/knowledge-bases/${selectedBase}/documents`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: documentName, content }),
      });
      if (!response.ok) throw await responseError(response);
      setDocumentName(""); setContent("");
      const listResponse = await fetch(`${API_BASE_URL}/v1/knowledge-bases/${selectedBase}/documents`);
      if (!listResponse.ok) throw await responseError(listResponse);
      const data: { items: Document[] } = await listResponse.json();
      setDocuments(data.items);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Document ingestion failed."); }
  }

  async function toggleAttachment() {
    if (!selectedBase || !draftVersionId) return;
    setError("");
    try {
      const isAttached = attached.includes(selectedBase);
      const response = await fetch(`${API_BASE_URL}${projectPath}/agents/${agentId}/versions/${draftVersionId}/knowledge-bases${isAttached ? `/${selectedBase}` : ""}`, {
        method: isAttached ? "DELETE" : "POST",
        ...(isAttached ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ knowledge_base_id: selectedBase }) }),
      });
      if (!response.ok) throw await responseError(response);
      await load();
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Unable to update the version association."); }
  }

  return <section className="mx-auto max-w-[1000px] px-8 py-8">
    <h2 className="text-2xl font-semibold">Knowledge bases</h2>
    <p className="mt-1 text-sm text-neutral-500">Documents and version associations are stored by the API. Ingestion chunks and embeds content for runtime retrieval.</p>
    {error && <p role="alert" className="mt-4 rounded border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
    <div className="mt-6 grid gap-6 lg:grid-cols-2">
      <form onSubmit={createBase} className="space-y-3 rounded-xl border p-5">
        <h3 className="font-semibold">Create a knowledge base</h3>
        <input required value={name} onChange={(event) => setName(event.target.value)} placeholder="Name" className="h-10 w-full rounded border px-3 text-sm" />
        <input value={description} onChange={(event) => setDescription(event.target.value)} placeholder="Description" className="h-10 w-full rounded border px-3 text-sm" />
        <button className="rounded bg-neutral-950 px-3 py-2 text-sm text-white">Create</button>
      </form>
      <div className="space-y-3 rounded-xl border p-5">
        <h3 className="font-semibold">Attach to a draft version</h3>
        <select value={selectedBase} onChange={(event) => setSelectedBase(event.target.value)} className="h-10 w-full rounded border px-3 text-sm">
          <option value="">Select a knowledge base</option>{bases.map((base) => <option key={base.id} value={base.id}>{base.name}</option>)}
        </select>
        <select aria-label="Draft version" value={draftVersionId} onChange={(event) => setDraftVersionId(event.target.value)} className="h-10 w-full rounded border px-3 text-sm">
          <option value="">{versions.some((version) => version.status === "draft") ? "Select draft" : "Create a draft version first"}</option>{versions.filter((version) => version.status === "draft").map((version) => <option key={version.id} value={version.id}>Version {version.version_n}</option>)}
        </select>
        <button type="button" onClick={() => void toggleAttachment()} disabled={!draftVersionId || !selectedBase} className="rounded border px-3 py-2 text-sm disabled:opacity-40">{attached.includes(selectedBase) ? "Detach from version" : "Attach to version"}</button>
      </div>
    </div>
    <div className="mt-6 rounded-xl border p-5">
      <label className="block text-sm font-semibold" htmlFor="kb-select">Selected knowledge base</label>
      <select id="kb-select" value={selectedBase} onChange={(event) => setSelectedBase(event.target.value)} className="mt-2 h-10 w-full rounded border px-3 text-sm">
        <option value="">No knowledge base</option>{bases.map((base) => <option key={base.id} value={base.id}>{base.name}</option>)}
      </select>
      <form onSubmit={ingestDocument} className="mt-4 space-y-3">
        <input required disabled={!selectedBase} value={documentName} onChange={(event) => setDocumentName(event.target.value)} placeholder="Document name" className="h-10 w-full rounded border px-3 text-sm disabled:bg-neutral-100" />
        <textarea required disabled={!selectedBase} value={content} onChange={(event) => setContent(event.target.value)} placeholder="Paste document text to ingest" rows={5} className="w-full rounded border p-3 text-sm disabled:bg-neutral-100" />
        <button disabled={!selectedBase} className="rounded bg-neutral-950 px-3 py-2 text-sm text-white disabled:opacity-40">Ingest document</button>
      </form>
      <h3 className="mt-6 font-semibold">Persisted documents</h3>
      {loading ? <p className="mt-2 text-sm text-neutral-500">Loading…</p> : documents.length ? <ul className="mt-2 divide-y">{documents.map((document) => <li key={document.id} className="py-3 text-sm">{document.name}<span className="ml-2 text-neutral-400">{new Date(document.created_at).toLocaleString()}</span></li>)}</ul> : <p className="mt-2 text-sm text-neutral-500">No documents in this knowledge base.</p>}
    </div>
  </section>;
}
