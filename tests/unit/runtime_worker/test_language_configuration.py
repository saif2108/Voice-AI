"""Conversation language comes from the immutable version, not live agent state."""

import pytest
from tests.helpers import make_agent_version

from xymphony_runtime_worker.bootstrap import runtime_configs_from_version


@pytest.mark.parametrize(("locale", "name"), [("en", "English"), ("hi", "Hindi")])
def test_language_reaches_llm_stt_tts(locale, name):
    version = make_agent_version(locale=locale)
    llm, stt, tts = runtime_configs_from_version(version)
    assert f"Respond in {name}" in llm.system_instructions
    assert stt.language == locale
    assert tts.params["language_code"] == locale


def test_legacy_default_and_pinned_version_language():
    pinned = make_agent_version()
    assert pinned.locale == "en"
    newer = pinned.model_copy(update={"locale": "hi", "version_n": 2}).with_config_hash()
    assert newer.config_hash != pinned.config_hash
    assert runtime_configs_from_version(pinned)[1].language == "en"
    assert runtime_configs_from_version(newer)[1].language == "hi"
