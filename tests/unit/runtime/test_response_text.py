"""Presentation cleanup must preserve facts and technical content."""

import pytest

from xymphony_runtime.response_text import normalize_response


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("**bold**", "bold"),
        ("*italic* and __strong__", "italic and strong"),
        ("`code_value`", "code_value"),
        ("# Heading\n\n- First\n- Second", "Heading\n\nFirst\n\nSecond"),
        ("```python\nx = 27 * 13\n```", "x = 27 * 13"),
        ("AURORA-4827, 3.14, user@example.com!", "AURORA-4827, 3.14, user@example.com!"),
        ("27 * 13 = 351; x_y; a-b; don't.", "27 * 13 = 351; x_y; a-b; don't."),
        ("https://example.com/a_b?q=3.14", "https://example.com/a_b?q=3.14"),
        ("[Docs](https://example.com/a_b)", "Docs (https://example.com/a_b)"),
        ("**Fact:** `AURORA-4827`\n\n_Confirmed._", "Fact: AURORA-4827\n\nConfirmed."),
        ("  Hello   world.\n\n\n\nNext paragraph.  ", "Hello world.\n\nNext paragraph."),
        ("", ""),
        ("***\n\n", ""),
        ("**", ""),
        ("*", ""),
        ("``", ""),
        ("C# and x_y", "C# and x_y"),
        ("```python\nif x:\n    return 3.14\n```", "if x:\n    return 3.14"),
        ('{"first":"27*13","second":"351*2","final_result":702}',
         '{"first":"27*13","second":"351*2","final_result":702}'),
        ('[{"literal":"**keep**", "id":"AURORA-MOD-4827"}]',
         '[{"literal":"**keep**", "id":"AURORA-MOD-4827"}]'),
    ],
)
def test_normalize_response(raw: str, expected: str) -> None:
    assert normalize_response(raw) == expected


@pytest.mark.asyncio
async def test_split_markdown_has_one_final_display_storage_and_speech_answer() -> None:
    from tests.unit.runtime.test_conversation_persistence import make_conversation_runtime

    from xymphony_contracts.enums import EventType
    from xymphony_providers.fake_llm import FakeLLMProvider
    from xymphony_runtime import RuntimeInput
    from xymphony_runtime.conversation import message_text

    runtime, _, conversation = make_conversation_runtime(
        llm_provider=FakeLLMProvider(chunks=["*", "*Project", "**: `AURORA-4827`"])
    )
    await runtime.start()
    await runtime.handle_input(RuntimeInput.text_input("What is the project?"))
    final = next(event for event in runtime.admitted_events if event.type == EventType.LLM_RESPONSE)
    assert final.payload.text == "Project: AURORA-4827"
    assert runtime._tts_provider.requests[0].text == final.payload.text
    messages = conversation.list_messages(
        runtime.context.session_id, organization_id=runtime.context.organization_id
    )
    assert message_text(messages[-1]) == final.payload.text
    assert len(runtime._tts_provider.requests) == 1


def test_source_provenance_is_preserved_in_text_but_not_read_aloud():
    from xymphony_runtime.response_text import speech_response

    text = "The project is ORCHID-FJORD-482.\n[source:599e19f0-b142-4c34-8fab-df4456c7efe8]"
    assert "[source:" in normalize_response(text)
    assert speech_response(normalize_response(text)) == "The project is ORCHID-FJORD-482."
