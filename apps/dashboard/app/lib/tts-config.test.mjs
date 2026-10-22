import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { registerHooks } from "node:module";
import test from "node:test";
import ts from "typescript";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";

registerHooks({
  resolve(specifier, context, next) {
    try { return next(specifier, context); } catch (caught) {
      if (caught.code === "ERR_MODULE_NOT_FOUND" && specifier.startsWith(".") && !/\.[a-z]+$/i.test(specifier)) return next(`${specifier}.ts`, context);
      throw caught;
    }
  },
  load(url, context, next) {
    if (url.endsWith(".tsx")) return { format: "module", shortCircuit: true, source: ts.transpileModule(readFileSync(new URL(url), "utf8"), { compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.ESNext } }).outputText };
    return next(url, context);
  },
});
const { changeTtsModel, changeTtsProvider, sarvamVoices, ttsError } = await import("./tts-config.ts");
const { default: TtsSettings } = await import("../components/tts-settings.tsx");

test("provider change resets model, speaker and provider-specific parameters", () => {
  const sarvam = changeTtsProvider("sarvam");
  assert.equal(sarvam.params.model_id, "bulbul:v4-flash");
  assert.equal(sarvam.voice_ref, "simran_en_customer");
  assert.equal(ttsError(sarvam, "en"), null);
  const v3 = changeTtsModel(sarvam, "bulbul:v3");
  assert.equal(v3.voice_ref, "shubh");
  assert.equal(ttsError(v3, "ml"), null);
  assert.match(ttsError(sarvam, "ml"), /not supported/);
  const eleven = changeTtsProvider("elevenlabs");
  assert.equal(eleven.params.model_id, "eleven_flash_v2");
  assert.equal(eleven.voice_ref, "voice_default");
  assert.equal(eleven.params.speed, 0.85);
});

test("model-specific voices, languages, formats and speeds are validated", () => {
  const selection = changeTtsProvider("sarvam");
  assert.equal(sarvamVoices("bulbul:v4-flash").length, 222);
  for (const invalid of [
    { ...selection, voice_ref: "shubh" },
    { ...selection, params: { model_id: "eleven_flash_v2" } },
    { ...selection, params: { output_format: "mp3" } },
    { ...selection, params: { speed: 3 } },
  ]) assert.ok(ttsError(invalid, "en"));
  assert.ok(ttsError(selection, "fr"));
});

test("actual configuration component renders provider-specific models and voices", () => {
  const render = (value) => renderToStaticMarkup(React.createElement(TtsSettings, { value, locale: "en", onChange() {} }));
  const eleven = render({ provider_key: "elevenlabs", voice_ref: "legacy-private-voice", params: {} });
  assert.match(eleven, /ElevenLabs/); assert.match(eleven, /Sarvam AI/);
  assert.match(eleven, /legacy-private-voice/); assert.match(eleven, /Custom ElevenLabs/);
  const v4 = render(changeTtsProvider("sarvam"));
  assert.match(v4, /bulbul:v4-flash/); assert.match(v4, /simran_en_customer/);
  assert.doesNotMatch(v4, /Custom ElevenLabs/);
  const v3 = render(changeTtsModel(changeTtsProvider("sarvam"), "bulbul:v3"));
  assert.match(v3, /value="shubh"/);
  assert.doesNotMatch(v3, /value="simran_en_customer"/);
});
