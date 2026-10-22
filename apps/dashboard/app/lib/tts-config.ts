import v4Voices from "../../../../packages/contracts/src/xymphony_contracts/sarvam_voices.json" with { type: "json" };

export type TtsSelection = { provider_key: string; voice_ref: string; params: Record<string, unknown> };
export const SARVAM_MODELS = ["bulbul:v4-flash", "bulbul:v3"];
export const SARVAM_V3_VOICES = "shubh aditya ritu priya neha rahul pooja rohan simran kavya amit dev ishita shreya ratan varun manan sumit roopa kabir aayan ashutosh advait anand tanya tarun sunny mani gokul vijay shruti suhani mohit kavitha rehan soham rupali".split(" ");
export const SARVAM_LANGUAGES = ["en-IN", "hi-IN", "bn-IN", "ta-IN", "te-IN", "gu-IN", "kn-IN", "ml-IN", "mr-IN", "pa-IN", "od-IN"];
export const ELEVEN_MODELS = ["eleven_flash_v2", "eleven_turbo_v2_5", "eleven_multilingual_v2"];
export function sarvamVoices(model: string) { return model === "bulbul:v3" ? SARVAM_V3_VOICES : v4Voices; }
export function changeTtsProvider(provider: string): TtsSelection {
  return provider === "sarvam"
    ? { provider_key: provider, voice_ref: "simran_en_customer", params: { model_id: "bulbul:v4-flash", speed: 1, output_format: "pcm_16000" } }
    : { provider_key: "elevenlabs", voice_ref: "voice_default", params: { model_id: "eleven_flash_v2", speed: 0.85, output_format: "pcm_16000" } };
}
export function changeTtsModel(selection: TtsSelection, model: string): TtsSelection {
  return { ...selection, voice_ref: selection.provider_key === "sarvam" ? (model === "bulbul:v3" ? "shubh" : "simran_en_customer") : selection.voice_ref, params: { ...selection.params, model_id: model } };
}
export function ttsError(selection: TtsSelection, locale: string): string | null {
  if (selection.provider_key !== "sarvam") return null;
  const model = String(selection.params.model_id ?? "bulbul:v4-flash");
  if (!SARVAM_MODELS.includes(model)) return "Choose a supported Sarvam model.";
  if (!sarvamVoices(model).includes(selection.voice_ref)) return "Choose a speaker from this model’s catalog.";
  const language = locale.includes("-") ? locale : `${locale}-IN`;
  if (!SARVAM_LANGUAGES.includes(language) || (model === "bulbul:v4-flash" && ["ml-IN", "od-IN"].includes(language))) return "This conversation language is not supported by the selected Sarvam model. Choose another language or Bulbul v3.";
  const speed = selection.params.speed ?? 1;
  if (typeof speed !== "number" || !Number.isFinite(speed) || speed < 0.5 || speed > 2) return "Sarvam speed must be between 0.5 and 2.";
  if ((selection.params.output_format ?? "pcm_16000") !== "pcm_16000") return "Sarvam requires pcm_16000 output.";
  return null;
}
