"use client";

import TtsSettings from "../../../components/tts-settings";
import { changeTtsProvider, ttsError, type TtsSelection } from "../../../lib/tts-config";

import { getProjectId, pagedItems, responseError } from "../../../lib/api";

import { useParams } from "next/navigation";
import { FormEvent, useCallback, useEffect, useState } from "react";
import { CheckCircle2, Loader2, Volume2, Mic } from "lucide-react";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

type AgentVersion = {
  id: string;
  status: string;
  instructions: string;
  personality: string;
  locale: string;
  require_knowledge?: boolean;
  intelligence?: unknown;
  tools?: unknown[];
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

export default function VoicePage() {
  const params = useParams<{ id: string }>();
  const agentId = params?.id ?? "";

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [currentVersion, setCurrentVersion] = useState<AgentVersion | null>(null);

  // Form state
  const [sttProvider, setSttProvider] = useState("assemblyai");
  const [sttModel, setSttModel] = useState("universal-streaming");
  const [tts, setTts] = useState<TtsSelection>(changeTtsProvider("elevenlabs"));

  const loadData = useCallback(async () => {
    if (!agentId) return;

    try {
      setLoading(true);
      setError("");

      const items = await pagedItems<AgentVersion>(
        `${API_BASE_URL}/v1/projects/${getProjectId()}/agents/${agentId}/versions`
      );

      const data = { items };
      const version =
        data.items?.find((v) => v.status === "draft") ?? data.items?.[0] ?? null;

      if (version) {
        setCurrentVersion(version);
        if (version.stt?.provider_key) setSttProvider(version.stt.provider_key);
        if (version.stt?.model) setSttModel(version.stt.model);
        if (version.tts?.provider_key) setTts({
          provider_key: version.tts.provider_key,
          voice_ref: version.tts.voice_ref ?? "voice_default",
          params: version.tts.params ?? {},
        });
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Error loading configuration");
    } finally {
      setLoading(false);
    }
  }, [agentId]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!agentId) return;

    setSaving(true);
    setError("");
    setSuccess("");

    const validation = ttsError(tts, currentVersion?.locale ?? "en");
    if (validation) { setError(validation); setSaving(false); return; }

    try {
      if (currentVersion?.id && currentVersion.status === "draft") {
        // Patch draft version
        const response = await fetch(
          `${API_BASE_URL}/v1/projects/${getProjectId()}/agents/${agentId}/versions/${currentVersion.id}`,
          {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              stt: {
                provider_key: sttProvider,
                model: sttModel.trim(),
                params: currentVersion?.stt?.params ?? {},
              },
              tts,
            }),
          }
        );

        if (!response.ok) {
          throw await responseError(response);
        }
      } else {
        // Create new draft version
        const response = await fetch(
          `${API_BASE_URL}/v1/projects/${getProjectId()}/agents/${agentId}/versions`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              instructions: currentVersion?.instructions || "You are a helpful voice assistant.",
              personality: currentVersion?.personality || "Clear and professional.",
              locale: currentVersion?.locale || "en",
              require_knowledge: currentVersion?.require_knowledge ?? false,
              intelligence: currentVersion?.intelligence ?? null,
              tools: currentVersion?.tools ?? [],
              llm: currentVersion?.llm ?? {
                provider_key: "openai",
                model: "gpt-4o-mini",
                params: {},
              },
              stt: {
                provider_key: sttProvider,
                model: sttModel.trim(),
                params: currentVersion?.stt?.params ?? {},
              },
              tts,
            }),
          }
        );

        if (!response.ok) {
          throw await responseError(response);
        }
      }

      await loadData();
      setSuccess("Voice configuration saved to draft.");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Unable to save voice configuration");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mx-auto max-w-[1100px] px-8 py-10">
      <div className="mb-6">
        <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-neutral-400">
          Agent configuration
        </p>
        <h2 className="mt-2 text-[22px] font-semibold tracking-[-0.03em]">
          Voice & Speech
        </h2>
        <p className="mt-1 text-[13px] text-neutral-500">
          Configure real-time speech recognition and text-to-speech providers for this agent.
        </p>
      </div>

      {loading && (
        <div className="rounded-xl border border-neutral-200 bg-neutral-50 px-4 py-12 text-center text-[12px] text-neutral-500">
          Loading voice settings...
        </div>
      )}

      {error && !loading && (
        <div className="mb-6 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-[12px] text-red-700">
          {error}
        </div>
      )}

      {!loading && (
        <form onSubmit={handleSave} className="space-y-6">
          {/* TTS Card */}
          <div className="rounded-xl border border-neutral-200 bg-white p-6 sm:p-8">
            <div className="mb-6 flex items-center gap-3 border-b border-neutral-100 pb-4">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-neutral-200 bg-neutral-50">
                <Volume2 className="h-4 w-4 text-neutral-700" />
              </div>
              <div>
                <h3 className="text-[15px] font-semibold text-neutral-900">
                  Text-to-Speech (TTS)
                </h3>
                <p className="text-[12px] text-neutral-500">
                  Controls how the agent speaks and sounds during live voice calls.
                </p>
              </div>
            </div>

            <TtsSettings value={tts} locale={currentVersion?.locale ?? "en"} onChange={setTts} />
          </div>

          {/* STT Card */}
          <div className="rounded-xl border border-neutral-200 bg-white p-6 sm:p-8">
            <div className="mb-6 flex items-center gap-3 border-b border-neutral-100 pb-4">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-neutral-200 bg-neutral-50">
                <Mic className="h-4 w-4 text-neutral-700" />
              </div>
              <div>
                <h3 className="text-[15px] font-semibold text-neutral-900">
                  Speech-to-Text (STT)
                </h3>
                <p className="text-[12px] text-neutral-500">
                  Real-time streaming transcription of caller audio.
                </p>
              </div>
            </div>

            <div className="grid gap-6 sm:grid-cols-2">
              <div>
                <label className="mb-2 block text-[12px] font-medium text-neutral-700">
                  STT Provider
                </label>
                <select
                  value={sttProvider}
                  onChange={(e) => setSttProvider(e.target.value)}
                  className="h-10 w-full rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus:border-neutral-500 focus:ring-2 focus:ring-neutral-100"
                >
                  <option value="assemblyai">AssemblyAI (Streaming)</option>
                </select>
                <p className="mt-1.5 text-[11px] text-neutral-400">
                  Low-latency streaming speech recognition adapter.
                </p>
              </div>

              <div>
                <label className="mb-2 block text-[12px] font-medium text-neutral-700">
                  Model
                </label>
                <input
                  type="text"
                  value={sttModel}
                  onChange={(e) => setSttModel(e.target.value)}
                  className="h-10 w-full rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus:border-neutral-500 focus:ring-2 focus:ring-neutral-100"
                />
                <p className="mt-1.5 text-[11px] text-neutral-400">
                  Default model: <code className="font-mono">universal-streaming</code>
                </p>
              </div>
            </div>
          </div>

          {/* Action Footer */}
          <div className="flex items-center justify-between rounded-xl border border-neutral-200 bg-white p-4">
            <div className="text-[12px]">
              {success && (
                <span className="inline-flex items-center gap-2 text-emerald-600">
                  <CheckCircle2 className="h-4 w-4" />
                  {success}
                </span>
              )}
            </div>

            <button
              type="submit"
              disabled={saving}
              className="inline-flex h-10 items-center gap-2 rounded-lg bg-neutral-950 px-4 text-[12px] font-medium text-white transition-colors hover:bg-neutral-800 disabled:cursor-not-allowed disabled:bg-neutral-300"
            >
              {saving ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Saving...
                </>
              ) : (
                "Save voice settings"
              )}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
