/* eslint-disable react-hooks/set-state-in-effect */
"use client";

import { API_BASE_URL, getProjectId, responseError } from "../../../lib/api";

import Link from "next/link";
import { AlertCircle, ArrowLeft, CheckCircle2, Loader2, Play, RefreshCw, Rocket, Sparkles } from "lucide-react";
import { useParams } from "next/navigation";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

const DEFAULT_FORM = {
  name: "",
  description: "",
  tags: [] as string[],
  instructions: "You are a helpful and professional voice agent.",
  personality: "Friendly, concise, and clear.",
  locale: "en",
  llmProvider: "openai",
  llmModel: "gpt-4o-mini",
  sttProvider: "assemblyai",
  sttModel: "universal-streaming",
  ttsProvider: "elevenlabs",
  ttsVoice: "voice_default",
};

type Agent = {
  id: string;
  name: string;
  description?: string | null;
  status?: string | null;
  tags?: string[];
  created_at?: string;
  updated_at?: string;
};

type AgentVersion = {
  id: string;
  version_n: number;
  status: string;
  instructions: string;
  personality: string;
  locale: string;
  llm?: {
    provider_key?: string;
    model?: string;
    params?: Record<string, unknown>;
  };
  stt?: {
    provider_key?: string;
    model?: string;
    params?: Record<string, unknown>;
  };
  tts?: {
    provider_key?: string;
    voice_ref?: string;
    params?: Record<string, unknown>;
  };
};

function formatDate(value?: string) {
  if (!value) return "—";

  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return "—";
  }

  return new Intl.DateTimeFormat("en", {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(date);
}

export default function AgentOverviewPage() {
  const params = useParams<{ id: string }>();
  const agentId = params?.id ?? "";

  const [agent, setAgent] = useState<Agent | null>(null);
  const [versions, setVersions] = useState<AgentVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [form, setForm] = useState(DEFAULT_FORM);
  const [tagInput, setTagInput] = useState("");
  const [savedFormSnapshot, setSavedFormSnapshot] = useState("");
  const loadRequest = useRef(0);
  const loadedAgentId = useRef("");

  const draftVersion = useMemo(
    () => versions.find((version) => version.status === "draft") ?? null,
    [versions],
  );

  const loadAgentData = useCallback(async () => {
    const request = ++loadRequest.current;
    if (!agentId) {
      setError("Missing agent id.");
      setLoading(false);
      return;
    }

    try {
      if (loadedAgentId.current !== agentId) setLoading(true);
      setError("");
      const projectId = getProjectId();
      if (!projectId) throw new Error("No project is selected. Sign in again to continue.");
      const projectPath = `/v1/projects/${encodeURIComponent(projectId)}`;
      const encodedAgentId = encodeURIComponent(agentId);

      const [agentResponse, versionsResponse] = await Promise.all([
        fetch(`${API_BASE_URL}${projectPath}/agents/${encodedAgentId}`),
        fetch(`${API_BASE_URL}${projectPath}/agents/${encodedAgentId}/versions`),
      ]);

      if (!agentResponse.ok) throw await responseError(agentResponse);
      if (!versionsResponse.ok) throw await responseError(versionsResponse);

      const agentData: Agent = await agentResponse.json();
      const versionsData: { items?: AgentVersion[] } = await versionsResponse.json();
      if (request !== loadRequest.current) return;
      if (!Array.isArray(versionsData.items)) throw new Error("Agent versions could not be read. Please retry.");

      const latestVersion = versionsData.items.find((item) => item.status === "draft")
        ?? versionsData.items[0]
        ?? null;

      const loadedForm = {
        name: agentData.name ?? "",
        description: agentData.description ?? "",
        tags: agentData.tags ?? [],
        instructions: latestVersion?.instructions ?? DEFAULT_FORM.instructions,
        personality: latestVersion?.personality ?? DEFAULT_FORM.personality,
        locale: latestVersion?.locale ?? DEFAULT_FORM.locale,
        llmProvider: latestVersion?.llm?.provider_key ?? DEFAULT_FORM.llmProvider,
        llmModel: latestVersion?.llm?.model ?? DEFAULT_FORM.llmModel,
        sttProvider: latestVersion?.stt?.provider_key ?? DEFAULT_FORM.sttProvider,
        sttModel: latestVersion?.stt?.model ?? DEFAULT_FORM.sttModel,
        ttsProvider: latestVersion?.tts?.provider_key ?? DEFAULT_FORM.ttsProvider,
        ttsVoice: latestVersion?.tts?.voice_ref ?? DEFAULT_FORM.ttsVoice,
      };

      setAgent(agentData);
      setVersions(versionsData.items);
      setForm(loadedForm);
      setSavedFormSnapshot(JSON.stringify(loadedForm));
      loadedAgentId.current = agentId;
    } catch (caughtError) {
      if (request === loadRequest.current) {
        setError(caughtError instanceof Error ? caughtError.message : "Unable to load agent.");
      }
    } finally {
      if (request === loadRequest.current) setLoading(false);
    }
  }, [agentId]);

  useEffect(() => {
    void loadAgentData();
    return () => { loadRequest.current += 1; };
  }, [loadAgentData]);

  const hasUnsavedChanges = Boolean(savedFormSnapshot) && JSON.stringify(form) !== savedFormSnapshot;

  useEffect(() => {
    if (!hasUnsavedChanges) return;
    const warnBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    const guardDashboardNavigation = (event: MouseEvent) => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const target = event.target;
      if (!(target instanceof Element)) return;
      const link = target.closest<HTMLAnchorElement>("a[href]");
      if (!link || link.target === "_blank" || link.hasAttribute("download")) return;
      const destination = new URL(link.href, window.location.href);
      if (destination.origin !== window.location.origin || destination.href === window.location.href) return;
      if (!window.confirm("You have unsaved agent changes. Leave this page and discard them?")) {
        event.preventDefault();
        event.stopPropagation();
        event.stopImmediatePropagation();
      }
    };
    window.addEventListener("beforeunload", warnBeforeUnload);
    document.addEventListener("click", guardDashboardNavigation, true);
    return () => {
      window.removeEventListener("beforeunload", warnBeforeUnload);
      document.removeEventListener("click", guardDashboardNavigation, true);
    };
  }, [hasUnsavedChanges]);

  function updateForm<K extends keyof typeof DEFAULT_FORM>(
    field: K,
    value: (typeof DEFAULT_FORM)[K],
  ) {
    setForm((current) => ({
      ...current,
      [field]: value,
    }));
  }

  function addTag() {
    const trimmedTag = tagInput.trim();

    if (!trimmedTag || form.tags.includes(trimmedTag)) {
      setTagInput("");
      return;
    }

    updateForm("tags", [...form.tags, trimmedTag]);
    setTagInput("");
  }

  function removeTag(tagToRemove: string) {
    updateForm(
      "tags",
      form.tags.filter((tag) => tag !== tagToRemove),
    );
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!agentId) {
      setError("Missing agent id.");
      return;
    }

    if (!form.name.trim()) {
      setError("Agent name is required.");
      return;
    }

    setSaving(true);
    setError("");
    setSuccess("");

    try {
      const patchedAgentResponse = await fetch(
        `${API_BASE_URL}/v1/projects/${getProjectId()}/agents/${agentId}`,
        {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            name: form.name.trim(),
            description: form.description.trim(),
            tags: form.tags,
          }),
        },
      );

      if (!patchedAgentResponse.ok) {
        throw new Error(`Unable to update agent (${patchedAgentResponse.status}).`);
      }

      const versionPayload = {
        instructions: form.instructions.trim(),
        personality: form.personality.trim(),
        locale: form.locale.trim() || "en",
        llm: {
          provider_key: form.llmProvider,
          model: form.llmModel.trim(),
          params: {},
        },
        stt: {
          provider_key: form.sttProvider,
          model: form.sttModel.trim(),
          params: {},
        },
        tts: {
          provider_key: form.ttsProvider,
          voice_ref: form.ttsVoice.trim(),
          params: {},
        },
      };

      if (draftVersion?.id) {
        const patchedVersionResponse = await fetch(
          `${API_BASE_URL}/v1/projects/${getProjectId()}/agents/${agentId}/versions/${draftVersion.id}`,
          {
            method: "PATCH",
            headers: {
              "Content-Type": "application/json",
            },
            body: JSON.stringify(versionPayload),
          },
        );

        if (!patchedVersionResponse.ok) {
          throw new Error(
            `Unable to update draft version (${patchedVersionResponse.status}).`,
          );
        }
      } else {
        const createdVersionResponse = await fetch(
          `${API_BASE_URL}/v1/projects/${getProjectId()}/agents/${agentId}/versions`,
          {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
            },
            body: JSON.stringify(versionPayload),
          },
        );

        if (!createdVersionResponse.ok) {
          throw new Error(
            `Unable to create draft version (${createdVersionResponse.status}).`,
          );
        }
      }

      await loadAgentData();
      setSuccess("Agent changes saved successfully.");
    } catch (caughtError) {
      setError(
        caughtError instanceof Error ? caughtError.message : "Unable to save agent.",
      );
    } finally {
      setSaving(false);
    }
  }

  async function handlePublish() {
    if (!agentId || !draftVersion?.id) return;
    if (hasUnsavedChanges) {
      setError("Save your draft changes before publishing.");
      return;
    }

    setPublishing(true);
    setError("");
    setSuccess("");

    try {
      const response = await fetch(
        `${API_BASE_URL}/v1/projects/${getProjectId()}/agents/${agentId}/versions/${draftVersion.id}/publish`,
        { method: "POST" }
      );

      if (!response.ok) {
        let message = "Unable to publish version.";
        try {
          const data = await response.json();
          if (typeof data?.message === "string") {
            message = data.message;
          }
        } catch {
          // Keep default message.
        }
        throw new Error(message);
      }

      await loadAgentData();
      setSuccess("Version published successfully. It is now active and immutable.");
    } catch (caughtError) {
      setError(
        caughtError instanceof Error ? caughtError.message : "Unable to publish version.",
      );
    } finally {
      setPublishing(false);
    }
  }

  return (
    <div className="mx-auto max-w-[1100px] px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3 sm:mb-8">
        <Link
          href="/agents"
          className="inline-flex items-center gap-2 rounded text-xs text-neutral-500 transition-colors hover:text-neutral-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to agents
        </Link>

        <div className="flex flex-wrap items-center gap-2 text-[11px] text-neutral-600" aria-live="polite">
          <Sparkles className="h-3.5 w-3.5" strokeWidth={1.8} />
          {draftVersion ? `Draft v${draftVersion.version_n}` : "No draft"}
          {hasUnsavedChanges && <span className="rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-900">Unsaved changes</span>}
        </div>
      </div>

      {loading && (
        <div role="status" className="flex items-center justify-center gap-2 rounded-xl border border-neutral-200 bg-neutral-50 px-4 py-10 text-sm text-neutral-500">
          <Loader2 className="h-4 w-4 animate-spin" />Loading agent configuration…
        </div>
      )}

      {!loading && error && (
        <div role="alert" className="flex flex-col gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800 sm:flex-row sm:items-center sm:justify-between">
          <span className="flex min-w-0 items-start gap-2 break-words"><AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />{error}</span>
          <button type="button" onClick={() => void loadAgentData()} disabled={loading} className="inline-flex shrink-0 items-center gap-2 self-start rounded-md px-2 py-1 text-xs font-medium underline underline-offset-2 hover:bg-red-100 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-red-900 disabled:opacity-50 sm:self-auto">
            <RefreshCw className="h-3.5 w-3.5" />Retry loading
          </button>
        </div>
      )}

      {!loading && !error && agent && (
        <form onSubmit={handleSubmit} className="space-y-4 sm:space-y-6">
          <div className="rounded-xl border border-neutral-200 bg-white p-4 sm:p-6 lg:p-8">
            <div className="mb-5 flex flex-col gap-3 border-b border-neutral-200 pb-5 sm:mb-6 sm:flex-row sm:items-start sm:justify-between">
              <div className="min-w-0">
                <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-neutral-400">
                  Agent overview
                </p>
                <h1 className="mt-2 break-words text-2xl font-semibold tracking-[-0.04em] sm:text-[28px]">
                  {agent.name || "Unnamed agent"}
                </h1>
                <p className="mt-1 break-words text-sm text-neutral-500">{agent.description?.trim() || "No description yet."}</p>
              </div>

              <div className="flex shrink-0 flex-wrap items-center gap-2">
                <span className="rounded-full border border-neutral-200 px-2.5 py-1 text-[10px] font-medium capitalize text-neutral-700">
                  {agent.status || "Status unavailable"}
                </span>
                {draftVersion && <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 text-[10px] font-medium text-amber-900">Draft v{draftVersion.version_n}</span>}
              </div>
            </div>

            <div className="grid min-w-0 gap-5 lg:grid-cols-[1.3fr_0.7fr] lg:gap-6">
              <div className="space-y-6">
                <div>
                  <label htmlFor="agent-name" className="mb-2 block text-[12px] font-medium text-neutral-700">
                    Agent name
                  </label>
                  <input
                    value={form.name}
                    id="agent-name"
                    required
                    maxLength={120}
                    onChange={(event) => updateForm("name", event.target.value)}
                    className="h-10 w-full min-w-0 rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                  />
                </div>

                <div>
                  <label htmlFor="agent-description" className="mb-2 block text-[12px] font-medium text-neutral-700">
                    Description
                  </label>
                  <textarea
                    value={form.description}
                    id="agent-description"
                    maxLength={2000}
                    onChange={(event) => updateForm("description", event.target.value)}
                    rows={4}
                    className="w-full min-w-0 resize-y rounded-lg border border-neutral-300 bg-white px-3 py-2.5 text-[13px] leading-6 outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                  />
                </div>

                <div>
                  <span className="mb-2 block text-[12px] font-medium text-neutral-700">
                    Tags
                  </span>
                  <div className="rounded-lg border border-neutral-300 px-2 py-2">
                    <div className="flex flex-wrap items-center gap-2">
                      {form.tags.map((tag) => (
                        <span
                          key={tag}
                          className="inline-flex items-center gap-1 rounded-full border border-neutral-200 bg-neutral-100 px-2 py-1 text-[10px] font-medium text-neutral-700"
                        >
                          {tag}
                          <button
                            type="button"
                            onClick={() => removeTag(tag)}
                            aria-label={`Remove tag ${tag}`}
                            className="rounded text-neutral-500 transition-colors hover:text-neutral-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900"
                          >
                            ×
                          </button>
                        </span>
                      ))}

                      <input
                        value={tagInput}
                        aria-label="Add agent tag"
                        onChange={(event) => setTagInput(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter" || event.key === ",") {
                            event.preventDefault();
                            addTag();
                          }
                        }}
                        onBlur={addTag}
                        placeholder={form.tags.length === 0 ? "Add tag..." : "Add another..."}
                        className="min-w-[120px] flex-1 border-0 bg-transparent px-1 text-[12px] outline-none placeholder:text-neutral-400"
                      />
                    </div>
                  </div>
                </div>
              </div>

              <div className="rounded-xl border border-neutral-200 bg-neutral-50 p-4">
                <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-neutral-400">
                  Summary
                </p>

                <dl className="mt-4 space-y-3 break-words text-[12px] text-neutral-600">
                  <div>
                    <dt className="text-neutral-400">Created</dt>
                    <dd className="mt-1 font-medium text-neutral-700">
                      {formatDate(agent.created_at)}
                    </dd>
                  </div>

                  <div>
                    <dt className="text-neutral-400">Updated</dt>
                    <dd className="mt-1 font-medium text-neutral-700">
                      {formatDate(agent.updated_at)}
                    </dd>
                  </div>

                  <div>
                    <dt className="text-neutral-400">Version</dt>
                    <dd className="mt-1 font-medium text-neutral-700">
                      {draftVersion ? `Draft v${draftVersion.version_n} · not published` : versions.find((version) => version.status === "published") ? `Published v${versions.find((version) => version.status === "published")?.version_n}` : "No version created"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-neutral-400">Tags</dt>
                    <dd className="mt-1 font-medium text-neutral-700">{agent.tags?.length ? agent.tags.join(", ") : "None"}</dd>
                  </div>
                </dl>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-neutral-200 bg-white p-4 sm:p-6 lg:p-8">
            <div className="mb-5">
              <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-neutral-400">
                Behavior
              </p>
              <h2 className="mt-2 text-[20px] font-semibold tracking-[-0.03em]">
                Agent configuration
              </h2>
            </div>

            <div className="grid min-w-0 gap-5 lg:grid-cols-2 lg:gap-6">
              <div>
                <label htmlFor="agent-instructions" className="mb-2 block text-[12px] font-medium text-neutral-700">
                  Instructions
                </label>
                <textarea
                  value={form.instructions}
                  id="agent-instructions"
                  onChange={(event) => updateForm("instructions", event.target.value)}
                  rows={6}
                  className="w-full min-w-0 resize-y rounded-lg border border-neutral-300 bg-white px-3 py-2.5 text-[13px] leading-6 outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                />
              </div>

              <div>
                <label htmlFor="agent-personality" className="mb-2 block text-[12px] font-medium text-neutral-700">
                  Personality
                </label>
                <textarea
                  value={form.personality}
                  id="agent-personality"
                  onChange={(event) => updateForm("personality", event.target.value)}
                  rows={6}
                  className="w-full min-w-0 resize-y rounded-lg border border-neutral-300 bg-white px-3 py-2.5 text-[13px] leading-6 outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                />
              </div>
            </div>

            <div className="mt-6 grid min-w-0 gap-5 sm:grid-cols-2 lg:grid-cols-3 lg:gap-6">
              <div>
                <label htmlFor="agent-locale" className="mb-2 block text-[12px] font-medium text-neutral-700">
                  Locale
                </label>
                <input
                  value={form.locale}
                  id="agent-locale"
                  onChange={(event) => updateForm("locale", event.target.value)}
                  className="h-10 w-full min-w-0 rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                />
              </div>

              <div>
                <label htmlFor="agent-llm-provider" className="mb-2 block text-[12px] font-medium text-neutral-700">
                  LLM provider
                </label>
                <select
                  value={form.llmProvider}
                  id="agent-llm-provider"
                  onChange={(event) => updateForm("llmProvider", event.target.value)}
                  className="h-10 w-full min-w-0 rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                >
                  <option value="openai">OpenAI</option>
                  <option value="groq">Groq</option>
                </select>
              </div>

              <div>
                <label htmlFor="agent-llm-model" className="mb-2 block text-[12px] font-medium text-neutral-700">
                  LLM model
                </label>
                <input
                  value={form.llmModel}
                  id="agent-llm-model"
                  onChange={(event) => updateForm("llmModel", event.target.value)}
                  className="h-10 w-full min-w-0 rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                />
              </div>

              <div>
                <label htmlFor="agent-stt-provider" className="mb-2 block text-[12px] font-medium text-neutral-700">
                  STT provider
                </label>
                <select
                  value={form.sttProvider}
                  id="agent-stt-provider"
                  onChange={(event) => updateForm("sttProvider", event.target.value)}
                  className="h-10 w-full min-w-0 rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                >
                  <option value="assemblyai">AssemblyAI</option>
                </select>
              </div>

              <div>
                <label htmlFor="agent-stt-model" className="mb-2 block text-[12px] font-medium text-neutral-700">
                  STT model
                </label>
                <input
                  value={form.sttModel}
                  id="agent-stt-model"
                  onChange={(event) => updateForm("sttModel", event.target.value)}
                  className="h-10 w-full min-w-0 rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                />
              </div>

              <div>
                <label htmlFor="agent-tts-provider" className="mb-2 block text-[12px] font-medium text-neutral-700">
                  TTS provider
                </label>
                <select
                  value={form.ttsProvider}
                  id="agent-tts-provider"
                  onChange={(event) => updateForm("ttsProvider", event.target.value)}
                  className="h-10 w-full min-w-0 rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                >
                  <option value="elevenlabs">ElevenLabs</option>
                </select>
              </div>

              <div className="lg:col-span-2">
                <label htmlFor="agent-tts-voice" className="mb-2 block text-[12px] font-medium text-neutral-700">
                  TTS voice reference
                </label>
                <input
                  value={form.ttsVoice}
                  id="agent-tts-voice"
                  onChange={(event) => updateForm("ttsVoice", event.target.value)}
                  className="h-10 w-full min-w-0 rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus-visible:border-neutral-500 focus-visible:ring-2 focus-visible:ring-neutral-100"
                />
              </div>
            </div>
          </div>

          <div className="flex flex-col gap-4 rounded-xl border border-neutral-200 bg-white p-4 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0 text-[12px] text-neutral-600" aria-live="polite">
              {hasUnsavedChanges && (
                <span className="mr-3 text-amber-800">Save your changes before publishing.</span>
              )}
              {success && (
                <span className="inline-flex items-center gap-2 text-emerald-600">
                  <CheckCircle2 className="h-4 w-4" />
                  {success}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2 sm:gap-3">
              <Link
                href={`/agents/${agentId}/playground`}
                className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-neutral-200 bg-white px-3.5 text-[12px] font-medium text-neutral-700 transition-colors hover:bg-neutral-50 hover:text-neutral-950 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900"
              >
                <Play className="h-3.5 w-3.5 fill-current" />
                Playground
              </Link>

              {draftVersion && (
                <button
                  type="button"
                  onClick={handlePublish}
                  disabled={publishing || saving || hasUnsavedChanges}
                  title={hasUnsavedChanges ? "Save draft changes before publishing" : undefined}
                  className="inline-flex h-10 items-center gap-1.5 rounded-lg border border-neutral-300 bg-white px-3.5 text-[12px] font-medium text-neutral-800 transition-colors hover:bg-neutral-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:cursor-not-allowed disabled:text-neutral-400"
                >
                  {publishing ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Publishing...
                    </>
                  ) : (
                    <>
                      <Rocket className="h-3.5 w-3.5" />
                      Publish draft
                    </>
                  )}
                </button>
              )}

              <button
                type="submit"
                disabled={saving || publishing || !form.name.trim()}
                className="inline-flex h-10 items-center gap-2 rounded-lg bg-neutral-950 px-4 text-[12px] font-medium text-white transition-colors hover:bg-neutral-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 disabled:cursor-not-allowed disabled:bg-neutral-300"
              >
                {saving ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Saving...
                  </>
                ) : (
                  "Save draft"
                )}
              </button>
            </div>
          </div>
        </form>
      )}
    </div >
  );
}
