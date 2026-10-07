"""Provider registry unit tests."""

from __future__ import annotations

import pytest

from xymphony_contracts.llm import ProviderError, ProviderErrorCode
from xymphony_providers.registry import create_llm_provider


def test_registry_rejects_unknown_provider() -> None:
    with pytest.raises(ProviderError) as exc_info:
        create_llm_provider("anthropic", model="claude-3")
    assert exc_info.value.code == ProviderErrorCode.INVALID_REQUEST


def test_registry_creates_openai_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        create_llm_provider("openai", model="gpt-4o-mini")


def test_explicit_model_is_not_overridden_by_environment(monkeypatch):
    captured = {}

    def build(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setenv("OPENAI_MODEL", "environment-model")
    monkeypatch.setattr("xymphony_providers.registry.OpenAILLMProvider", build)
    create_llm_provider("openai", model="published-model")
    assert captured["model"] == "published-model"
