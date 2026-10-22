"use client";

import { changeTtsModel, changeTtsProvider, ELEVEN_MODELS, SARVAM_MODELS, sarvamVoices, ttsError, type TtsSelection } from "../lib/tts-config";

const elevenVoices = [
  ["voice_default", "Default Voice"], ["21m00Tcm4TlvDq8ikWAM", "Rachel"],
  ["ErXwobaYiN019PkySvjV", "Antoni"], ["pNInz6obpgDQGcFmaJgB", "Adam"],
  ["EXAVITQu4vr4xnSDxMaL", "Bella"], ["yoZ06aMxZJJ28mfd3POQ", "Sam"],
];
const inputClass = "h-10 w-full rounded-lg border border-neutral-300 bg-white px-3 text-[13px] outline-none focus:border-neutral-500 focus:ring-2 focus:ring-neutral-100";

export default function TtsSettings({ value, locale, onChange }: { value: TtsSelection; locale: string; onChange: (value: TtsSelection) => void }) {
  const sarvam = value.provider_key === "sarvam";
  const model = String(value.params.model_id ?? (sarvam ? "bulbul:v4-flash" : "eleven_flash_v2"));
  const models = sarvam ? SARVAM_MODELS : ELEVEN_MODELS;
  const voices = sarvam ? sarvamVoices(model).map((id) => [id, id]) : elevenVoices;
  const error = ttsError(value, locale);
  return <div className="space-y-4">
    <div className="grid gap-6 sm:grid-cols-2">
      <label className="block text-[12px] font-medium text-neutral-700">TTS provider
        <select aria-label="TTS provider" className={inputClass} value={value.provider_key} onChange={(e) => onChange(changeTtsProvider(e.target.value))}>
          <option value="elevenlabs">ElevenLabs (Streaming)</option><option value="sarvam">Sarvam AI (Streaming)</option>
        </select>
      </label>
      <label className="block text-[12px] font-medium text-neutral-700">TTS model
        <select aria-label="TTS model" className={inputClass} value={model} onChange={(e) => onChange(changeTtsModel(value, e.target.value))}>
          {!models.includes(model) && <option value={model}>{model} (saved model)</option>}
          {models.map((id) => <option key={id} value={id}>{id}</option>)}
        </select>
      </label>
      <label className="block text-[12px] font-medium text-neutral-700">Speaker / voice preset
        <select aria-label="TTS speaker" className={inputClass} value={value.voice_ref} onChange={(e) => onChange({ ...value, voice_ref: e.target.value })}>
          {!voices.some(([id]) => id === value.voice_ref) && <option value={value.voice_ref}>{value.voice_ref} (saved voice)</option>}
          {voices.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
      </label>
      <label className="block text-[12px] font-medium text-neutral-700">Speaking speed ({Number(value.params.speed ?? (sarvam ? 1 : 0.85)).toFixed(2)}×)
        <input aria-label="TTS speaking speed" type="range" min={sarvam ? 0.5 : 0.75} max={sarvam ? 2 : 1.15} step="0.05" className="h-10 w-full accent-neutral-950" value={Number(value.params.speed ?? (sarvam ? 1 : 0.85))} onChange={(e) => onChange({ ...value, params: { ...value.params, speed: Number(e.target.value) } })} />
      </label>
    </div>
    {!sarvam && <label className="block text-[12px] font-medium text-neutral-700">Custom ElevenLabs voice ID (overrides preset)
      <input aria-label="Custom ElevenLabs voice ID" className={inputClass} value={elevenVoices.some(([id]) => id === value.voice_ref) ? "" : value.voice_ref} onChange={(e) => onChange({ ...value, voice_ref: e.target.value || "voice_default" })} />
    </label>}
    <p className="text-xs text-neutral-500">Language follows the agent’s conversation language ({locale}). Output: 16 kHz mono 16-bit PCM. {sarvam && "Audio streams as it arrives. Credentials are configured on the server."}</p>
    {error && <p role="alert" className="text-xs text-red-700">{error}</p>}
  </div>;
}
