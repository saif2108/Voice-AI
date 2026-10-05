"use client";

import { useParams } from "next/navigation";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { CheckCircle2, Circle, Clock, Loader2, Rocket, Shield } from "lucide-react";
import { API_BASE_URL, getProjectId, responseError } from "../../../lib/api";

type AgentVersion = {
  id: string;
  version_n: number;
  status: string;
  instructions: string;
  personality: string;
  locale: string;
  llm?: { provider_key?: string; model?: string; params?: Record<string, unknown> };
  stt?: { provider_key?: string; model?: string; params?: Record<string, unknown> };
  tts?: { provider_key?: string; voice_ref?: string; params?: Record<string, unknown> };
  config_hash?: string;
  created_at?: string;
  published_at?: string;
};

function formatDateTime(value?: string | null) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en", { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }).format(date);
}

export default function VersionsPage() {
  const { id: agentId } = useParams<{ id: string }>();
  const [versions, setVersions] = useState<AgentVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [publishError, setPublishError] = useState("");
  const [publishing, setPublishing] = useState<string | null>(null);
  const [publishSuccess, setPublishSuccess] = useState("");
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const requestId = useRef(0);

  const loadVersions = useCallback(async () => {
    const currentRequest = ++requestId.current;
    const projectId = getProjectId();
    if (!agentId || !projectId) {
      setListError(!agentId ? "This page is missing an agent ID." : "No project is selected. Sign in again and retry.");
      setLoading(false);
      return;
    }
    setLoading(true);
    setListError("");
    try {
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/agents/${agentId}/versions`);
      if (!response.ok) throw await responseError(response);
      const data: { items?: AgentVersion[] } = await response.json();
      if (!Array.isArray(data.items)) throw new Error("The version history response was invalid. Please retry.");
      if (currentRequest !== requestId.current) return;
      setVersions(data.items);
      setExpandedId((current) => current && data.items?.some((version) => version.id === current) ? current : null);
    } catch (error) {
      if (currentRequest === requestId.current) setListError(error instanceof Error ? error.message : "Unable to load versions.");
    } finally {
      if (currentRequest === requestId.current) setLoading(false);
    }
  }, [agentId]);

  // eslint-disable-next-line react-hooks/set-state-in-effect -- Load version history on entry and when the agent changes.
  useEffect(() => { void loadVersions(); }, [loadVersions]);

  async function handlePublish(version: AgentVersion) {
    if (!agentId || publishing) return;
    const projectId = getProjectId();
    if (!projectId) {
      setPublishError("No project is selected. Sign in again and retry.");
      return;
    }
    setPublishing(version.id);
    setPublishError("");
    setPublishSuccess("");
    try {
      const response = await fetch(`${API_BASE_URL}/v1/projects/${projectId}/agents/${agentId}/versions/${version.id}/publish`, { method: "POST" });
      if (!response.ok) throw await responseError(response);
      const published: AgentVersion = await response.json();
      if (published.id !== version.id || published.status !== "published") {
        throw new Error("The publish response did not confirm this version as published. Refresh and check its status.");
      }
      setVersions((current) => current.map((item) => item.id === published.id ? published : item));
      setPublishSuccess(`Version ${published.version_n} published successfully.`);
      await loadVersions();
    } catch (error) {
      setPublishError(error instanceof Error ? error.message : "Unable to publish version.");
    } finally {
      setPublishing(null);
    }
  }

  const draft = versions.find((version) => version.status === "draft") ?? null;
  const latestPublished = versions.filter((version) => version.status === "published").reduce<AgentVersion | null>((latest, version) => !latest || version.version_n > latest.version_n ? version : latest, null);

  return <section className="mx-auto max-w-[1100px] px-4 py-6 sm:px-8 sm:py-10">
    <header className="mb-6">
      <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-neutral-400">Agent configuration</p>
      <h1 className="mt-2 text-2xl font-semibold tracking-tight">Version history</h1>
      <p className="mt-1 max-w-3xl text-sm leading-6 text-neutral-500">Review saved configuration snapshots. Drafts are editable from Overview; published versions are immutable and available to sessions.</p>
    </header>

    {(publishSuccess || publishError) && <div className="mb-4 space-y-2">
      {publishSuccess && <p role="status" className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800"><CheckCircle2 className="h-4 w-4 shrink-0" />{publishSuccess}</p>}
      {publishError && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">{publishError}</p>}
    </div>}

    {loading && versions.length === 0 && <p role="status" className="rounded-xl border border-neutral-200 bg-neutral-50 px-4 py-14 text-center text-sm text-neutral-500"><Loader2 className="mr-2 inline h-4 w-4 animate-spin" />Loading versions…</p>}
    {listError && <div className="rounded-xl border border-red-200 bg-red-50 p-4"><p role="alert" className="text-sm text-red-800">{listError}</p><button type="button" onClick={() => void loadVersions()} disabled={loading} className="mt-3 rounded-md border border-red-300 px-3 py-2 text-sm font-medium text-red-900 hover:bg-red-100 disabled:cursor-not-allowed disabled:opacity-50">{loading ? "Retrying…" : "Retry"}</button></div>}
    {loading && versions.length > 0 && <p role="status" className="mb-3 text-xs text-neutral-500"><Loader2 className="mr-1.5 inline h-3.5 w-3.5 animate-spin" />Refreshing version history…</p>}

    {!loading && !listError && versions.length === 0 && <div className="rounded-xl border border-neutral-200 bg-white px-4 py-12 text-center">
      <div className="mx-auto flex h-10 w-10 items-center justify-center rounded-full bg-neutral-100"><Clock className="h-4 w-4 text-neutral-400" /></div>
      <p className="mt-4 text-sm font-medium text-neutral-700">No versions yet</p>
      <p className="mt-1 text-sm text-neutral-500">Save a draft from Overview to create the first version.</p>
      <Link href={`/agents/${agentId}/overview`} className="mt-4 inline-flex rounded-md bg-neutral-950 px-3 py-2 text-sm font-medium text-white hover:bg-neutral-800">Open Overview</Link>
    </div>}

    {versions.length > 0 && <div className="space-y-3">
      {draft && <div className="flex flex-col gap-3 rounded-xl border border-blue-200 bg-blue-50 p-4 sm:flex-row sm:items-center sm:justify-between">
        <div><p className="text-sm font-semibold text-blue-950">Draft v{draft.version_n} is ready to edit</p><p className="mt-1 text-xs leading-5 text-blue-900">Changes are saved from Overview. Publish only after reviewing the draft configuration.</p></div>
        <Link href={`/agents/${agentId}/overview`} className="inline-flex shrink-0 items-center justify-center rounded-md border border-blue-300 bg-white px-3 py-2 text-sm font-medium text-blue-950 hover:bg-blue-100">Edit draft in Overview</Link>
      </div>}
      {versions.map((version) => {
        const isDraft = version.status === "draft";
        const isPublished = version.status === "published";
        const isLatestPublished = latestPublished?.id === version.id;
        const isExpanded = expandedId === version.id;
        const isBeingPublished = publishing === version.id;
        const toggleId = `version-toggle-${version.id}`;
        const detailsId = `version-details-${version.id}`;
        return <article key={version.id} className={`min-w-0 overflow-hidden rounded-xl border bg-white transition-shadow hover:shadow-sm ${isDraft ? "border-blue-200" : "border-neutral-200"}`}>
          <div className="flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-5 sm:py-4">
            <button id={toggleId} type="button" onClick={() => setExpandedId(isExpanded ? null : version.id)} aria-expanded={isExpanded} aria-controls={detailsId} className="flex min-w-0 flex-1 items-start gap-3 text-left">
              <span className={`mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${isPublished ? "bg-emerald-50 text-emerald-600" : isDraft ? "bg-blue-50 text-blue-700" : "bg-neutral-100 text-neutral-500"}`}>{isPublished ? <CheckCircle2 className="h-4 w-4" /> : <Circle className="h-4 w-4" />}</span>
              <span className="min-w-0 flex-1">
                <span className="flex flex-wrap items-center gap-2"><span className="text-sm font-semibold text-neutral-900">Version {version.version_n}</span><span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize ${isDraft ? "border-blue-200 bg-blue-50 text-blue-800" : isPublished ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-neutral-200 bg-neutral-50 text-neutral-600"}`}>{version.status}</span>{isDraft && <span className="rounded-full bg-blue-100 px-2 py-0.5 text-[10px] font-medium text-blue-900">Editable draft</span>}{isLatestPublished && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-medium text-emerald-900">Latest published</span>}</span>
                <span className="mt-1 block break-words text-xs text-neutral-500">Created {formatDateTime(version.created_at)}{version.published_at && ` · Published ${formatDateTime(version.published_at)}`}</span>
              </span>
              <span aria-hidden="true" className="shrink-0 text-lg leading-5 text-neutral-400">{isExpanded ? "−" : "+"}</span>
            </button>
            <div className="flex flex-wrap items-center gap-2 pl-12 sm:pl-0">
              {isDraft && <button type="button" onClick={() => void handlePublish(version)} disabled={publishing !== null} className="inline-flex h-9 items-center gap-1.5 rounded-md bg-neutral-950 px-3 text-xs font-medium text-white transition-colors hover:bg-neutral-800 disabled:cursor-not-allowed disabled:bg-neutral-300">{isBeingPublished ? <><Loader2 className="h-3.5 w-3.5 animate-spin" />Publishing…</> : <><Rocket className="h-3.5 w-3.5" />Publish draft</>}</button>}
              {isPublished && <span className="inline-flex items-center gap-1.5 text-xs text-emerald-700"><Shield className="h-3.5 w-3.5" />Immutable</span>}
            </div>
          </div>
          {isExpanded && <div id={detailsId} role="region" aria-labelledby={toggleId} className="border-t border-neutral-100 px-4 py-5 sm:px-5">
            <div className="grid min-w-0 gap-4 lg:grid-cols-2">
              <div className="min-w-0"><p className="mb-1.5 text-[11px] font-medium uppercase tracking-[0.1em] text-neutral-400">Instructions</p><p className="max-h-56 overflow-y-auto break-words whitespace-pre-wrap rounded-lg border border-neutral-100 bg-neutral-50 px-3 py-2.5 text-xs leading-relaxed text-neutral-700">{version.instructions || "—"}</p></div>
              <div className="min-w-0"><p className="mb-1.5 text-[11px] font-medium uppercase tracking-[0.1em] text-neutral-400">Personality</p><p className="max-h-56 overflow-y-auto break-words whitespace-pre-wrap rounded-lg border border-neutral-100 bg-neutral-50 px-3 py-2.5 text-xs leading-relaxed text-neutral-700">{version.personality || "—"}</p></div>
            </div>
            <dl className="mt-5 grid min-w-0 grid-cols-1 gap-4 border-t border-neutral-100 pt-4 sm:grid-cols-2 lg:grid-cols-4">
              <div className="min-w-0"><dt className="text-[10px] font-medium uppercase tracking-[0.1em] text-neutral-400">Locale</dt><dd className="mt-1 break-words text-xs font-medium text-neutral-700">{version.locale || "en"}</dd></div>
              <div className="min-w-0"><dt className="text-[10px] font-medium uppercase tracking-[0.1em] text-neutral-400">LLM</dt><dd className="mt-1 break-words text-xs font-medium text-neutral-700">{version.llm?.provider_key ?? "—"} / {version.llm?.model ?? "—"}</dd></div>
              <div className="min-w-0"><dt className="text-[10px] font-medium uppercase tracking-[0.1em] text-neutral-400">STT</dt><dd className="mt-1 break-words text-xs font-medium text-neutral-700">{version.stt?.provider_key ?? "—"} / {version.stt?.model ?? "—"}</dd></div>
              <div className="min-w-0"><dt className="text-[10px] font-medium uppercase tracking-[0.1em] text-neutral-400">TTS</dt><dd className="mt-1 break-words text-xs font-medium text-neutral-700">{version.tts?.provider_key ?? "—"} / {version.tts?.voice_ref ?? "—"}</dd></div>
            </dl>
            {version.config_hash && <div className="mt-4 min-w-0 border-t border-neutral-100 pt-3"><p className="text-[10px] text-neutral-400">Configuration hash</p><code className="mt-1 block break-all font-mono text-[11px] text-neutral-500">{version.config_hash}</code></div>}
            {isDraft && <Link href={`/agents/${agentId}/overview`} className="mt-4 inline-flex text-xs font-medium text-neutral-700 underline underline-offset-2 hover:text-neutral-950">Edit this draft in Overview</Link>}
          </div>}
        </article>;
      })}
    </div>}
  </section>;
}
