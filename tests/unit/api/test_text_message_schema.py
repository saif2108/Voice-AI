import pytest
from pydantic import ValidationError

from xymphony_api.schemas import TextMessageRequest, TextMessageResponse


def test_text_message_request_requires_non_empty_content() -> None:
    assert TextMessageRequest(content="Hello").content == "Hello"
    with pytest.raises(ValidationError):
        TextMessageRequest(content=" ")


def test_text_message_request_rejects_unexpected_fields() -> None:
    with pytest.raises(ValidationError):
        TextMessageRequest.model_validate({"content": "Hello", "role": "assistant"})


def test_text_message_response_has_assistant_role() -> None:
    response = TextMessageResponse(content="Hello")
    assert response.model_dump() == {"role": "assistant", "content": "Hello"}
