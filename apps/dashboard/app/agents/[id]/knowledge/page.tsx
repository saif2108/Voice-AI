"use client";

import { ChangeEvent, DragEvent, FormEvent, useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { BookOpen, Database, FileText, LoaderCircle, Plus, RefreshCw } from "lucide-react";
import { API_BASE_URL, getProjectId, pagedItems, responseError } from "../../../lib/api";
import { useProjectWriteAccess } from "../../../lib/m3";
import DatasetInspector from "../../../components/dataset-inspector";

type KnowledgeBase = { id: string; project_id: string; name: string; description: string; created_at: string };
type Document = { id: string; name: string; created_at: string; indexed?: boolean; chunk_count?: number; indexing_status?: string; job_id?: string | null };
type Version = { id: string; version_n: number; status: string };
type PendingAction = "create-base" | "delete-base" | "ingest-document" | "upload-document" | "association" | null;

const MAX_UPLOAD_SIZE = 10 * 1024 * 1024;
const SUPPORTED_FILE_TYPES: Record<string, string[]> = {
  pdf: ["application/pdf"],
  docx: ["application/vnd.openxmlformats-officedocument.wordprocessingml.document"],
  txt: ["text/plain"],
  md: ["text/plain", "text/markdown"],
  csv: ["text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"],
  json: ["application/json", "text/json", "text/plain"],
};

function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Date unavailable" : date.toLocaleString();
}

function messageFor(error: unknown, fallback: string) {
  return error instanceof Error ? error.message : fallback;
}

export default function KnowledgePage() {
  const { canWrite } = useProjectWriteAccess();
  const { id: agentId } = useParams<{ id: string }>();
  const [bases, setBases] = useState<KnowledgeBase[]>([]);
  const [selectedBase, setSelectedBase] = useState("");
  const [basesLoading, setBasesLoading] = useState(true);
  const [basesLoaded, setBasesLoaded] = useState(false);
  const [basesError, setBasesError] = useState("");
  const [versions, setVersions] = useState<Version[]>([]);
  const [draftVersionId, setDraftVersionId] = useState("");
  const [versionsLoading, setVersionsLoading] = useState(true);
  const [versionsError, setVersionsError] = useState("");
  const [attachedBaseIds, setAttachedBaseIds] = useState<string[]>([]);
  const [associationLoading, setAssociationLoading] = useState(false);
  const [associationError, setAssociationError] = useState("");
  const [documents, setDocuments] = useState<Document[]>([]);
  const [documentOffset, setDocumentOffset] = useState(0);
  const [nextDocumentOffset, setNextDocumentOffset] = useState<number | null>(null);
  const [documentsLoading, setDocumentsLoading] = useState(false);
  const [documentsError, setDocumentsError] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [documentName, setDocumentName] = useState("");
  const [content, setContent] = useState("");
  const [pending, setPending] = useState<PendingAction>(null);
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState("");
  const [isDraggingFile, setIsDraggingFile] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const documentRequestId = useRef(0);
  const documentsBaseId = useRef("");
  const attachmentRequestId = useRef(0);
  const attachedVersionId = useRef("");

  const loadBases = useCallback(async () => {
    setBasesLoading(true);
    setBasesError("");
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const data = { items: await pagedItems<KnowledgeBase>(`${API_BASE_URL}/v1/projects/${projectId}/knowledge-bases`) };
      if (!Array.isArray(data.items)) throw new Error("The knowledge-base response was invalid. Please retry.");
      setBases(data.items);
      setSelectedBase((current) => data.items.some((base) => base.id === current) ? current : data.items[0]?.id ?? "");
      setBasesLoaded(true);
    } catch (error) {
      setBasesError(messageFor(error, "Unable to load knowledge bases."));
    } finally {
      setBasesLoading(false);
    }
  }, []);

  const loadVersions = useCallback(async () => {
    setVersionsLoading(true);
    setVersionsError("");
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const data = { items: await pagedItems<Version>(`${API_BASE_URL}/v1/projects/${projectId}/agents/${agentId}/versions`) };
      if (!Array.isArray(data.items)) throw new Error("The agent-version response was invalid. Please retry.");
      const drafts = data.items.filter((version) => version.status === "draft");
      setVersions(data.items);
      setDraftVersionId((current) => drafts.some((version) => version.id === current) ? current : drafts[0]?.id ?? "");
    } catch (error) {
      setVersionsError(messageFor(error, "Unable to load agent versions."));
    } finally {
      setVersionsLoading(false);
    }
  }, [agentId]);

  // Initial data is loaded on entry; retry controls reuse the same request functions.
  // eslint-disable-next-line react-hooks/set-state-in-effect -- Load project-scoped data on entry.
  useEffect(() => { void loadBases(); }, [loadBases]);
  // eslint-disable-next-line react-hooks/set-state-in-effect -- Load agent versions on entry.
  useEffect(() => { void loadVersions(); }, [loadVersions]);

  const loadDocuments = useCallback(async (knowledgeBaseId: string) => {
    const requestId = ++documentRequestId.current;
    setDocumentsError("");
    if (!knowledgeBaseId) {
      setDocuments([]);
      documentsBaseId.current = "";
      setDocumentsLoading(false);
      return;
    }
    if (documentsBaseId.current !== knowledgeBaseId) {
      setDocuments([]);
      documentsBaseId.current = knowledgeBaseId;
    }
    setDocumentsLoading(true);
    try {
      const response = await fetch(`${API_BASE_URL}/v1/knowledge-bases/${knowledgeBaseId}/documents?limit=50&offset=${documentOffset}`);
      if (!response.ok) throw await responseError(response);
      const data = await response.json() as { items: Document[]; next_offset: number | null };
      if (!Array.isArray(data.items)) throw new Error("The document response was invalid. Please retry.");
      if (requestId === documentRequestId.current) { setDocuments(data.items); setNextDocumentOffset(data.next_offset); }
    } catch (error) {
      if (requestId === documentRequestId.current) setDocumentsError(messageFor(error, "Unable to load documents."));
    } finally {
      if (requestId === documentRequestId.current) setDocumentsLoading(false);
    }
  }, [documentOffset]);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- Reload documents when the selected knowledge base changes.
  useEffect(() => { void loadDocuments(selectedBase); }, [loadDocuments, selectedBase]);

  useEffect(() => {
    if (!selectedBase || !documents.some((document) => ["queued", "running"].includes(document.indexing_status ?? ""))) return;
    const interval = window.setInterval(() => { void loadDocuments(selectedBase); }, 2000);
    return () => window.clearInterval(interval);
  }, [documents, selectedBase, loadDocuments]);

  const loadAttachments = useCallback(async (versionId: string) => {
    const requestId = ++attachmentRequestId.current;
    setAssociationError("");
    if (!versionId) {
      setAttachedBaseIds([]);
      attachedVersionId.current = "";
      setAssociationLoading(false);
      return;
    }
    if (attachedVersionId.current !== versionId) setAttachedBaseIds([]);
    setAssociationLoading(true);
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/agents/${agentId}/versions/${versionId}/knowledge-bases`);
      if (!response.ok) throw await responseError(response);
      const data = await response.json() as { items: KnowledgeBase[] };
      if (!Array.isArray(data.items)) throw new Error("The version association response was invalid. Please retry.");
      if (requestId === attachmentRequestId.current) {
        attachedVersionId.current = versionId;
        setAttachedBaseIds(data.items.map((base) => base.id));
      }
    } catch (error) {
      if (requestId === attachmentRequestId.current) setAssociationError(messageFor(error, "Unable to load this version’s knowledge-base associations."));
    } finally {
      if (requestId === attachmentRequestId.current) setAssociationLoading(false);
    }
  }, [agentId]);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- Fetch association data when the selected draft changes.
  useEffect(() => { void loadAttachments(draftVersionId); }, [draftVersionId, loadAttachments]);

  async function deleteBase(base: KnowledgeBase) {
    if (pending !== null || !window.confirm(`Delete knowledge base “${base.name}”? Its documents and indexed knowledge will be permanently removed. Published versions prevent deletion.`)) return;
    setPending("delete-base"); setActionError(""); setNotice("");
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Sign in again to select your project.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/knowledge-bases/${base.id}`, { method: "DELETE" });
      if (!response.ok) throw await responseError(response);
      setBases((current) => current.filter((item) => item.id !== base.id));
      setAttachedBaseIds((current) => current.filter((id) => id !== base.id));
      if (selectedBase === base.id) {
        ++documentRequestId.current;
        setSelectedBase(""); setDocuments([]); setDocumentsError("");
      }
      setNotice(`Deleted knowledge base “${base.name}”.`);
      await loadBases();
      await loadAttachments(draftVersionId);
    } catch (error) {
      setActionError(messageFor(error, "Unable to delete the knowledge base."));
    } finally { setPending(null); }
  }

  async function createBase(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!name.trim() || pending) return;
    setPending("create-base"); setActionError(""); setNotice("");
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/knowledge-bases`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim(), description: description.trim() }),
      });
      if (!response.ok) throw await responseError(response);
      const created = await response.json() as KnowledgeBase;
      setBases((current) => [created, ...current.filter((base) => base.id !== created.id)]);
      setDocumentOffset(0);
      setSelectedBase(created.id);
      setBasesLoaded(true);
      setName(""); setDescription("");
      setNotice(`Knowledge base “${created.name}” created.`);
    } catch (error) {
      setActionError(messageFor(error, "Unable to create the knowledge base."));
    } finally { setPending(null); }
  }

  async function ingestDocument(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedBase || !documentName.trim() || !content.trim() || pending) return;
    const knowledgeBaseId = selectedBase;
    setPending("ingest-document"); setActionError(""); setNotice("");
    try {
      const response = await fetch(`${API_BASE_URL}/v1/knowledge-bases/${knowledgeBaseId}/documents`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: documentName.trim(), content }),
      });
      if (!response.ok) throw await responseError(response);
      const created = await response.json() as Document;
      setDocuments((current) => [created, ...current.filter((document) => document.id !== created.id)]);
      setDocumentName(""); setContent("");
      setNotice(`“${created.name}” was saved. Indexing is queued; status updates below. Publish a new version after indexing to include this document.`);
    } catch (error) {
      setActionError(messageFor(error, "Document ingestion failed."));
    } finally { setPending(null); }
  }

  function selectUploadFile(file: File | undefined) {
    setUploadError("");
    if (!file) return;
    const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
    const allowedMimeTypes = SUPPORTED_FILE_TYPES[extension];
    if (!allowedMimeTypes || (file.type && !allowedMimeTypes.includes(file.type))) {
      setUploadFile(null);
      setUploadError("Choose a PDF, DOCX, TXT, MD, CSV, or JSON file.");
      return;
    }
    if (file.size > MAX_UPLOAD_SIZE) {
      setUploadFile(null);
      setUploadError("The file is larger than 10 MB. Choose a smaller file.");
      return;
    }
    if (["csv", "json"].includes(extension) && file.size > 2 * 1024 * 1024) {
      setUploadFile(null); setUploadError("CSV/JSON datasets must be 2 MB or smaller."); return;
    }
    if (file.size === 0) {
      setUploadFile(null);
      setUploadError("The selected file is empty. Choose a file with content.");
      return;
    }
    setUploadFile(file);
  }

  async function uploadDocument() {
    if (!uploadFile || !selectedBase || pending) return;
    const knowledgeBaseId = selectedBase;
    setPending("upload-document"); setUploadError(""); setNotice("");
    try {
      const body = new FormData();
      body.append("file", uploadFile);
      const response = await fetch(`${API_BASE_URL}/v1/knowledge-bases/${knowledgeBaseId}/documents/upload`, {
        method: "POST", body,
      });
      if (!response.ok) throw await responseError(response);
      const created = await response.json() as Document;
      setUploadFile(null);
      await loadDocuments(knowledgeBaseId);
      setNotice(`“${created.name}” was uploaded. Indexing is queued; status updates below. Publish a new version after indexing to include this document.`);
    } catch (error) {
      setUploadError(messageFor(error, "Document upload or indexing failed."));
    } finally { setPending(null); }
  }

  async function manageIndexJob(document: Document, action: "cancel" | "retry") {
    if (!document.job_id || !canWrite || pending) return;
    setPending("ingest-document"); setActionError("");
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Sign in again to identify your project.");
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/jobs/${document.job_id}/${action}`, { method: "POST" });
      if (!response.ok) throw await responseError(response);
      await loadDocuments(selectedBase);
    } catch (error) { setActionError(messageFor(error, "Unable to change indexing job.")); }
    finally { setPending(null); }
  }

  function handleFileInput(event: ChangeEvent<HTMLInputElement>) {
    selectUploadFile(event.target.files?.[0]);
    // Allow selecting the same file again after removing it or correcting a validation error.
    event.target.value = "";
  }

  function handleFileDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setIsDraggingFile(false);
    selectUploadFile(event.dataTransfer.files[0]);
  }

  function formatFileSize(size: number) {
    return size < 1024 * 1024 ? `${Math.max(1, Math.round(size / 1024))} KB` : `${(size / (1024 * 1024)).toFixed(1)} MB`;
  }

  async function toggleAttachment() {
    if (!selectedBase || !draftVersionId || pending || associationLoading || versionsLoading) return;
    const knowledgeBaseId = selectedBase;
    const isAttached = attachedBaseIds.includes(knowledgeBaseId);
    setPending("association"); setActionError(""); setAssociationError(""); setNotice("");
    try {
      const projectId = getProjectId();
      if (!projectId) throw new Error("Your project could not be identified. Sign in again and retry.");
      const endpoint = `${API_BASE_URL}/v1/projects/${projectId}/agents/${agentId}/versions/${draftVersionId}/knowledge-bases`;
      const response = await fetch(`${endpoint}${isAttached ? `/${knowledgeBaseId}` : ""}`, {
        method: isAttached ? "DELETE" : "POST",
        ...(!isAttached && { headers: { "Content-Type": "application/json" }, body: JSON.stringify({ knowledge_base_id: knowledgeBaseId }) }),
      });
      if (!response.ok) throw await responseError(response);
      setAttachedBaseIds((current) => isAttached ? current.filter((id) => id !== knowledgeBaseId) : [...current, knowledgeBaseId]);
      setNotice(isAttached ? "Knowledge base detached from the draft version." : "Knowledge base attached to the draft version.");
    } catch (error) {
      setAssociationError(messageFor(error, "Unable to update the version association."));
    } finally { setPending(null); }
  }

  const selectedKnowledgeBase = bases.find((base) => base.id === selectedBase) ?? null;
  const drafts = versions.filter((version) => version.status === "draft");
  const isAttached = attachedBaseIds.includes(selectedBase);

  return <section className="mx-auto max-w-[1100px] space-y-6 px-5 py-6 sm:px-8 sm:py-8">
    <header>
      <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-neutral-400">Agent knowledge</p>
      <h1 className="mt-1 text-2xl font-semibold tracking-tight">Knowledge bases</h1>
      <p className="mt-2 max-w-3xl text-sm leading-6 text-neutral-500">Create project knowledge bases, ingest text documents, and attach a knowledge base to an agent draft version.</p>
    </header>

    {(actionError || notice) && <div className="space-y-2">
      {actionError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{actionError}</p>}
      {notice && <p role="status" className="rounded-lg border border-neutral-200 bg-white px-4 py-3 text-sm text-neutral-700">{notice}</p>}
    </div>}

    <div className="grid gap-5 lg:grid-cols-2">
      <form onSubmit={createBase} className="min-w-0 space-y-4 rounded-xl border border-neutral-200 bg-white p-5 sm:p-6">
        <div className="flex items-start gap-3"><Database className="mt-0.5 h-5 w-5 shrink-0 text-neutral-600" /><div><h2 className="text-sm font-semibold">Create a knowledge base</h2><p className="mt-1 text-xs leading-5 text-neutral-500">Knowledge bases are scoped to the current project.</p></div></div>
        <label className="block text-xs font-medium text-neutral-700">Name<input required value={name} onChange={(event) => setName(event.target.value)} disabled={pending !== null} className="mt-1.5 h-10 w-full rounded-md border border-neutral-300 px-3 text-sm font-normal disabled:bg-neutral-50" /></label>
        <label className="block text-xs font-medium text-neutral-700">Description <span className="font-normal text-neutral-400">Optional</span><textarea value={description} onChange={(event) => setDescription(event.target.value)} rows={3} disabled={pending !== null} className="mt-1.5 w-full resize-y rounded-md border border-neutral-300 px-3 py-2 text-sm font-normal disabled:bg-neutral-50" /></label>
        <button type="submit" disabled={!name.trim() || pending !== null} className="inline-flex h-9 items-center gap-2 rounded-md bg-neutral-950 px-3 text-sm font-medium text-white hover:bg-neutral-800 disabled:cursor-not-allowed disabled:opacity-50">{pending === "create-base" ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}{pending === "create-base" ? "Creating…" : "Create knowledge base"}</button>
      </form>

      <section className="min-w-0 rounded-xl border border-neutral-200 bg-white p-5 sm:p-6" aria-labelledby="bases-title">
        <div className="flex items-start justify-between gap-3"><div><h2 id="bases-title" className="text-sm font-semibold">Project knowledge bases</h2><p className="mt-1 text-xs text-neutral-500">Select one to inspect its documents and draft-version association.</p></div><button type="button" aria-label="Refresh knowledge bases" title="Refresh" onClick={() => void loadBases()} disabled={basesLoading} className="rounded-md border border-neutral-200 p-2 text-neutral-600 hover:bg-neutral-50 disabled:opacity-50"><RefreshCw className={`h-4 w-4 ${basesLoading ? "animate-spin" : ""}`} /></button></div>
        {basesLoading && bases.length === 0 && <p role="status" className="mt-5 text-sm text-neutral-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" />Loading knowledge bases…</p>}
        {basesError && <div className="mt-4 rounded-md border border-red-200 bg-red-50 p-3"><p role="alert" className="text-sm text-red-800">{basesError}</p><button type="button" disabled={basesLoading} onClick={() => void loadBases()} className="mt-2 rounded border border-red-300 px-2.5 py-1.5 text-xs text-red-900 hover:bg-red-100 disabled:opacity-50">Retry</button></div>}
        {!basesLoading && !basesError && bases.length === 0 && <p className="mt-5 rounded-md bg-neutral-50 p-4 text-sm text-neutral-600">No knowledge bases yet. Create one to add and index documents.</p>}
        {bases.length > 0 && <ul className="mt-4 max-h-64 space-y-2 overflow-y-auto" aria-label="Knowledge bases">
          {bases.map((base) => <li key={base.id} className="flex items-center gap-2"><button type="button" disabled={pending !== null} aria-pressed={selectedBase === base.id} onClick={() => { setDocumentOffset(0); setSelectedBase(base.id); setNotice(""); setDocumentsError(""); }} className={`min-w-0 flex-1 rounded-lg border p-3 text-left transition-colors disabled:cursor-not-allowed disabled:opacity-60 ${selectedBase === base.id ? "border-neutral-800 bg-neutral-50" : "border-neutral-200 hover:bg-neutral-50"}`}><span className="block truncate text-sm font-medium text-neutral-900">{base.name}</span><span className="mt-1 block line-clamp-2 text-xs text-neutral-500">{base.description || "No description"}</span></button><button type="button" disabled={pending !== null} aria-label={`Delete knowledge base ${base.name}`} onClick={() => void deleteBase(base)} className="shrink-0 rounded-md border border-red-200 px-2 py-2 text-xs text-red-700 hover:bg-red-50 disabled:opacity-50">Delete</button></li>)}
        </ul>}
        {basesLoaded && bases.length > 0 && <p className="mt-3 text-[11px] text-neutral-400">{bases.length} {bases.length === 1 ? "knowledge base" : "knowledge bases"}</p>}
      </section>
    </div>

    <section className="grid min-w-0 gap-5 xl:grid-cols-[minmax(0,1.15fr)_minmax(300px,0.85fr)]">
      <div className="min-w-0 rounded-xl border border-neutral-200 bg-white p-5 sm:p-6">
        <div className="flex items-start gap-3"><FileText className="mt-0.5 h-5 w-5 shrink-0 text-neutral-600" /><div><h2 className="text-sm font-semibold">Documents</h2><p className="mt-1 text-xs leading-5 text-neutral-500">Uploads are saved first and indexed by the background worker. Published versions retain their indexed knowledge snapshot.</p></div></div>
        {selectedKnowledgeBase ? <>
          <p className="mt-4 truncate rounded-md bg-neutral-50 px-3 py-2 text-xs text-neutral-600">Selected: <span className="font-medium text-neutral-900">{selectedKnowledgeBase.name}</span></p>
          <form onSubmit={ingestDocument} className="mt-4 space-y-3">
            <label className="block text-xs font-medium text-neutral-700">Document name<input required value={documentName} onChange={(event) => setDocumentName(event.target.value)} disabled={pending !== null || documentsLoading} className="mt-1.5 h-10 w-full rounded-md border border-neutral-300 px-3 text-sm font-normal disabled:bg-neutral-50" /></label>
            <label className="block text-xs font-medium text-neutral-700">Text content<textarea required value={content} onChange={(event) => setContent(event.target.value)} rows={7} disabled={pending !== null || documentsLoading} placeholder="Paste the text you want the agent to retrieve…" className="mt-1.5 min-h-36 w-full resize-y rounded-md border border-neutral-300 px-3 py-2 text-sm font-normal leading-6 disabled:bg-neutral-50" /></label>
            <p className="text-[11px] leading-5 text-neutral-400">Saved documents show their queued, indexing, completed, or failed state below.</p>
            <button type="submit" disabled={!documentName.trim() || !content.trim() || pending !== null || documentsLoading} className="inline-flex h-9 items-center gap-2 rounded-md bg-neutral-950 px-3 text-sm font-medium text-white hover:bg-neutral-800 disabled:cursor-not-allowed disabled:opacity-50">{pending === "ingest-document" ? <LoaderCircle className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}{pending === "ingest-document" ? "Indexing…" : "Add and index text"}</button>
          </form>
          <div className="mt-5 border-t border-neutral-100 pt-5">
            <h3 className="text-sm font-semibold">Upload Document</h3>
            <p className="mt-1 text-xs leading-5 text-neutral-500">Choose a text-based PDF, DOCX, TXT, MD, CSV, or JSON file (up to 10 MB). Scanned PDFs require OCR.</p>
            <div
              onDragEnter={(event) => { event.preventDefault(); setIsDraggingFile(true); }}
              onDragOver={(event) => { event.preventDefault(); setIsDraggingFile(true); }}
              onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setIsDraggingFile(false); }}
              onDrop={handleFileDrop}
              className={`mt-3 rounded-lg border border-dashed p-4 transition-colors sm:p-5 ${isDraggingFile ? "border-neutral-900 bg-neutral-100" : "border-neutral-300 bg-neutral-50"}`}
            >
              <input ref={fileInput} id="document-file-input" type="file" accept=".pdf,.docx,.txt,.md,.csv,.json" onChange={handleFileInput} disabled={pending !== null} className="sr-only" aria-label="Choose a PDF, DOCX, TXT, MD, CSV, or JSON document" />
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <div className="min-w-0">
                  {uploadFile ? <>
                    <p className="break-all text-sm font-medium text-neutral-900">{uploadFile.name}</p>
                    <p className="mt-1 text-xs text-neutral-500">{uploadFile.type || `${uploadFile.name.split(".").pop()?.toUpperCase()} file`} · {formatFileSize(uploadFile.size)}</p>
                  </> : <>
                    <p className="text-sm font-medium text-neutral-800">Drag a file here</p>
                    <p className="mt-1 text-xs text-neutral-500">PDF, DOCX, TXT, MD, CSV, or JSON · Maximum 10 MB</p>
                  </>}
                </div>
                <div className="flex shrink-0 flex-wrap gap-2">
                  <label htmlFor="document-file-input" className="inline-flex h-9 cursor-pointer items-center rounded-md border border-neutral-300 bg-white px-3 text-sm font-medium text-neutral-800 hover:bg-neutral-50">Browse files</label>
                  {uploadFile && <button type="button" onClick={() => { setUploadFile(null); setUploadError(""); }} className="h-9 rounded-md border border-neutral-300 px-3 text-sm text-neutral-700 hover:bg-white">Remove</button>}
                </div>
              </div>
            </div>
            {uploadError && <p role="alert" className="mt-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">{uploadError}</p>}
            <button type="button" onClick={() => void uploadDocument()} disabled={!uploadFile || pending !== null} className="mt-3 inline-flex h-9 items-center gap-2 rounded-md bg-neutral-900 px-3 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50">{pending === "upload-document" && <LoaderCircle className="h-4 w-4 animate-spin" />}{pending === "upload-document" ? "Uploading…" : "Upload and index"}</button>
          </div>
          <div className="mt-7 border-t border-neutral-100 pt-5">
            <div className="flex flex-wrap items-center justify-between gap-3"><h3 className="text-sm font-semibold">Stored documents</h3><button type="button" onClick={() => void loadDocuments(selectedBase)} disabled={documentsLoading || pending !== null} className="rounded-md border border-neutral-200 px-2.5 py-1.5 text-xs text-neutral-700 hover:bg-neutral-50 disabled:opacity-50">{documentsLoading ? "Loading…" : "Refresh"}</button></div>
            {documentsLoading && <p role="status" className="mt-3 text-sm text-neutral-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" />Loading documents…</p>}
            {documentsError && <div className="mt-3 rounded-md border border-red-200 bg-red-50 p-3"><p role="alert" className="text-sm text-red-800">{documentsError}</p><button type="button" disabled={documentsLoading} onClick={() => void loadDocuments(selectedBase)} className="mt-2 rounded border border-red-300 px-2.5 py-1.5 text-xs text-red-900 hover:bg-red-100 disabled:opacity-50">Retry</button></div>}
            {!documentsLoading && !documentsError && documents.length === 0 && <p className="mt-3 rounded-md bg-neutral-50 p-4 text-sm text-neutral-600">No documents in this knowledge base yet. Add text above to begin.</p>}
            <div className="mt-3 flex gap-2"><button type="button" disabled={documentsLoading || documentOffset === 0} onClick={() => setDocumentOffset(Math.max(0, documentOffset - 50))} className="rounded border px-2 py-1 text-xs disabled:opacity-50">Previous documents</button><button type="button" disabled={documentsLoading || nextDocumentOffset === null} onClick={() => setDocumentOffset(nextDocumentOffset ?? 0)} className="rounded border px-2 py-1 text-xs disabled:opacity-50">Next documents</button></div>
            {documents.length > 0 && <ul className="mt-3 max-h-80 divide-y divide-neutral-100 overflow-y-auto rounded-md border border-neutral-100" aria-label="Stored documents">{documents.map((document) => <li key={document.id} className="flex min-w-0 flex-wrap items-center justify-between gap-2 px-3 py-3"><span className="flex min-w-0 items-center gap-2 text-sm font-medium text-neutral-800"><FileText className="h-4 w-4 shrink-0 text-neutral-400" /><span className="break-all">{document.name}</span><span className="shrink-0 text-xs font-normal text-neutral-500">{document.indexed ? `Indexed · ${document.chunk_count} chunks` : "Not indexed"} · {document.indexing_status ?? "unknown"}</span></span>{canWrite && document.job_id && ["queued", "running", "failed"].includes(document.indexing_status ?? "") && <button type="button" disabled={pending !== null} onClick={() => void manageIndexJob(document, document.indexing_status === "failed" ? "retry" : "cancel")} className="rounded border px-2 py-1 text-xs disabled:opacity-50">{document.indexing_status === "failed" ? "Retry indexing" : "Cancel indexing"}</button>}<time dateTime={document.created_at} className="text-xs text-neutral-400">{formatDate(document.created_at)}</time></li>)}</ul>}
          </div>
        </> : <p className="mt-4 rounded-md bg-neutral-50 p-4 text-sm text-neutral-600">Create and select a knowledge base before adding documents.</p>}
      </div>

      <aside className="min-w-0 rounded-xl border border-neutral-200 bg-white p-5 sm:p-6">
        <div className="flex items-start gap-3"><BookOpen className="mt-0.5 h-5 w-5 shrink-0 text-neutral-600" /><div><h2 className="text-sm font-semibold">Draft version association</h2><p className="mt-1 text-xs leading-5 text-neutral-500">Attach a project knowledge base to this agent’s editable draft.</p></div></div>
        {versionsLoading && versions.length === 0 && <p role="status" className="mt-4 text-sm text-neutral-500"><LoaderCircle className="mr-2 inline h-4 w-4 animate-spin" />Loading draft versions…</p>}
        {versionsError && <div className="mt-4 rounded-md border border-red-200 bg-red-50 p-3"><p role="alert" className="text-sm text-red-800">{versionsError}</p><button type="button" disabled={versionsLoading} onClick={() => void loadVersions()} className="mt-2 rounded border border-red-300 px-2.5 py-1.5 text-xs text-red-900 hover:bg-red-100 disabled:opacity-50">Retry</button></div>}
        {!versionsLoading && !versionsError && drafts.length === 0 && <div className="mt-4 rounded-md bg-neutral-50 p-4 text-sm text-neutral-600">There is no draft version to attach to yet. <Link href={`/agents/${agentId}/versions`} className="font-medium text-neutral-900 underline underline-offset-2">Open Versions</Link> to create one.</div>}
        {drafts.length > 0 && <>
          <label className="mt-4 block text-xs font-medium text-neutral-700">Draft version<select value={draftVersionId} onChange={(event) => { setDraftVersionId(event.target.value); setAssociationError(""); }} disabled={versionsLoading || pending !== null} className="mt-1.5 h-10 w-full rounded-md border border-neutral-300 bg-white px-3 text-sm font-normal disabled:bg-neutral-50">{drafts.map((version) => <option key={version.id} value={version.id}>Version {version.version_n}</option>)}</select></label>
          {selectedKnowledgeBase ? <>
            <p className="mt-3 text-xs text-neutral-600">Selected knowledge base: <span className="font-medium text-neutral-900">{selectedKnowledgeBase.name}</span></p>
            {associationLoading && <p role="status" className="mt-3 text-xs text-neutral-500">Loading association…</p>}
            {associationError && <div className="mt-3 rounded-md border border-red-200 bg-red-50 p-3"><p role="alert" className="text-sm text-red-800">{associationError}</p><button type="button" disabled={associationLoading} onClick={() => void loadAttachments(draftVersionId)} className="mt-2 rounded border border-red-300 px-2.5 py-1.5 text-xs text-red-900 hover:bg-red-100 disabled:opacity-50">Retry association list</button></div>}
            {!associationError && <p className="mt-3 text-xs text-neutral-600">{associationLoading ? "Checking this draft…" : isAttached ? "Attached to this draft version." : "Not attached to this draft version."}</p>}
            <button type="button" onClick={() => void toggleAttachment()} disabled={!selectedBase || !draftVersionId || pending !== null || associationLoading || versionsLoading || Boolean(associationError)} className="mt-4 inline-flex h-9 items-center gap-2 rounded-md border border-neutral-300 px-3 text-sm font-medium text-neutral-800 hover:bg-neutral-50 disabled:cursor-not-allowed disabled:opacity-50">{pending === "association" && <LoaderCircle className="h-4 w-4 animate-spin" />}{pending === "association" ? "Saving…" : isAttached ? "Detach knowledge base" : "Attach knowledge base"}</button>
          </> : <p className="mt-3 text-sm text-neutral-500">Select a knowledge base to manage its association.</p>}
        </>}
      </aside>
    </section>
    <DatasetInspector versions={versions} />
  </section>;
}
