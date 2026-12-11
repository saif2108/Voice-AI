"""Small documented capability allowlist for explicit strategies, not an availability cache."""

from dataclasses import dataclass

from xymphony_api.errors import ConflictError
from xymphony_contracts.agent import AgentVersion
from xymphony_contracts.providers import LLMBinding
from xymphony_providers.registry import normalize_llm_provider_key


# Provider documentation reviewed 2026-10-08. Account access is checked separately.
# https://console.groq.com/docs/models
# https://console.groq.com/docs/tool-use/overview
# https://developers.openai.com/api/docs/models/gpt-4o-mini
@dataclass(frozen=True)
class ModelCapabilities:
    context_window: int
    streaming: bool = True
    tools: bool = True
    text_generation: bool = True
    structured_output: bool = False  # Current adapters do not send response_format.


CAPABILITIES = {
    ("groq", "openai/gpt-oss-20b"): ModelCapabilities(131072),
    ("groq", "openai/gpt-oss-120b"): ModelCapabilities(131072),
    ("groq", "llama-3.3-70b-versatile"): ModelCapabilities(131072),
    ("openai", "gpt-4o-mini"): ModelCapabilities(128000),
}


def validate_strategy(version: AgentVersion) -> list[LLMBinding]:
    primary = version.response_llm()
    policy = version.intelligence
    if policy is None:
        return [primary]
    strategy = policy.models
    bindings = [primary] + [b for b in (strategy.summary, strategy.extraction) if b is not None]
    bindings.extend(strategy.fallbacks)
    if len(strategy.fallbacks) > 1:
        raise ConflictError("fallback_limit", "Only one explicit fallback is supported")
    if not any(
        (
            strategy.primary,
            strategy.summary,
            strategy.extraction,
            strategy.fallbacks,
            strategy.required_capabilities,
        )
    ):
        return bindings  # Preserve legacy strategies; adapters keep existing validation.
    if "structured_output" in strategy.required_capabilities:
        # Current streaming adapters do not send a strict response_format. Prompted
        # JSON with deterministic validation is not schema-constrained generation.
        raise ConflictError(
            "capability_unsupported", "Strict structured output is not supported by these adapters"
        )
    for binding in bindings:
        key = normalize_llm_provider_key(binding.provider_key), binding.model
        capabilities = CAPABILITIES.get(key)
        if capabilities is None:
            raise ConflictError(
                "capability_unverified",
                "Model capabilities are not verified for this explicit strategy",
            )
        if not capabilities.text_generation or any(
            not getattr(capabilities, name) for name in strategy.required_capabilities
        ):
            raise ConflictError("capability_unsupported", "Selected model cannot perform this task")
        if policy.context.context_window_tokens > capabilities.context_window:
            raise ConflictError(
                "model_context_limit", "Configured context window exceeds the selected model limit"
            )
    for fallback in strategy.fallbacks:
        if (normalize_llm_provider_key(fallback.provider_key), fallback.model) == (
            normalize_llm_provider_key(primary.provider_key),
            primary.model,
        ):
            raise ConflictError("fallback_duplicate", "Fallback must select a different model")
        if fallback.params.get("max_input_tokens", 8192) != primary.params.get(
            "max_input_tokens", 8192
        ):
            raise ConflictError(
                "fallback_context_incompatible", "Fallback input limit must match the primary"
            )
    return bindings


def openai_model_available(model: str, api_key: str) -> bool:
    from openai import NotFoundError, OpenAI

    if not api_key:
        return False
    client = OpenAI(api_key=api_key, timeout=8.0, max_retries=0)
    try:
        return client.models.retrieve(model).id == model
    except NotFoundError:
        return False
    finally:
        client.close()
