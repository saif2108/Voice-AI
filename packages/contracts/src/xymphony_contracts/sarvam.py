"""Sarvam's non-secret selection constraints, shared by API and adapters.

Catalog snapshot: official Voices guide, verified 2026-10-22. JSON is also
consumed by the dashboard. No network calls are made when validating config.
"""

import json
from collections.abc import Mapping
from importlib.resources import files

from pydantic import JsonValue

V4_SPEAKERS: frozenset[str] = frozenset(
    json.loads(files("xymphony_contracts").joinpath("sarvam_voices.json").read_text("utf-8"))
)
V3_SPEAKERS = frozenset(
    "shubh aditya ritu priya neha rahul pooja rohan simran kavya amit dev ishita shreya "
    "ratan varun manan sumit roopa kabir aayan ashutosh advait anand tanya tarun sunny "
    "mani gokul vijay shruti suhani mohit kavitha rehan soham rupali".split()
)
LANGUAGES = frozenset("en-IN hi-IN bn-IN ta-IN te-IN gu-IN kn-IN ml-IN mr-IN pa-IN od-IN".split())
DEFAULT_MODEL = "bulbul:v4-flash"
DEFAULT_SPEAKER = "simran_en_customer"


def sarvam_language(locale: str) -> str:
    """Map the agent's short locale to Sarvam's BCP-47 code; reject other regions."""
    return locale + "-IN" if "-" not in locale else locale


def validate_sarvam(
    voice_ref: str, params: Mapping[str, JsonValue], *, locale: str | None = None
) -> None:
    if set(params) - {
        "model_id",
        "speed",
        "output_format",
        "language_code",
        "temperature",
        "streaming",
        "dict_id",
    }:
        raise ValueError("Unsupported Sarvam TTS parameter")
    dictionary = params.get("dict_id")
    # Opaque vendor resource ID, not an inline pronunciation map. This local
    # bound validates configuration only; existence/ownership requires the vendor.
    if dictionary is not None and (
        not isinstance(dictionary, str)
        or not 1 <= len(dictionary) <= 256
        or any(not 33 <= ord(character) <= 126 for character in dictionary)
    ):
        raise ValueError("Sarvam dict_id must be a nonempty opaque ID without whitespace")
    if not isinstance(params.get("streaming", True), bool):
        raise ValueError("Sarvam streaming must be a boolean")
    model = params.get("model_id", DEFAULT_MODEL)
    if not isinstance(model, str) or model not in {"bulbul:v4-flash", "bulbul:v3"}:
        raise ValueError("Sarvam model must be bulbul:v4-flash or bulbul:v3")
    if voice_ref not in (V4_SPEAKERS if model == DEFAULT_MODEL else V3_SPEAKERS):
        raise ValueError("Sarvam speaker must belong to the selected model's voice catalog")
    language = params.get("language_code", "en-IN") if locale is None else sarvam_language(locale)
    if (
        not isinstance(language, str)
        or language not in LANGUAGES
        or (model == DEFAULT_MODEL and language in {"ml-IN", "od-IN"})
    ):
        raise ValueError("Unsupported language for the selected Sarvam model")
    if params.get("output_format", "pcm_16000") != "pcm_16000":
        raise ValueError("Sarvam runtime output_format must be pcm_16000")
    speed = params.get("speed", 1.0)
    if isinstance(speed, bool) or not isinstance(speed, int | float) or not 0.5 <= speed <= 2:
        raise ValueError("Sarvam speaking speed must be between 0.5 and 2.0")
    temperature = params.get("temperature", 0.6)
    if (
        isinstance(temperature, bool)
        or not isinstance(temperature, int | float)
        or not 0.01 <= temperature <= 1
    ):
        raise ValueError("Sarvam temperature must be between 0.01 and 1.0")
