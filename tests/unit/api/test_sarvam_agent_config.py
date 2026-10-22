"""Agent save validation with mocked persistence; no acceptance DB writes."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tests.helpers import make_agent_version, tts_binding
from xymphony_api.errors import AppError
from xymphony_api.schemas import AgentVersionUpdateRequest
from xymphony_api.services import AgentService


def service_and_row():
    version = make_agent_version()
    row = SimpleNamespace(**version.model_dump(mode="python"))
    service = AgentService(Mock())
    service.require_project = Mock(
        return_value=SimpleNamespace(id=version.project_id, organization_id=version.organization_id)
    )
    service._versions = Mock()
    service._versions.get_for_agent.return_value = row
    return service, row


def test_save_sarvam_preserves_selection_in_persistence_and_response():
    service, row = service_and_row()
    binding = tts_binding(
        provider_key="sarvam",
        voice_ref="simran_en_customer",
        params={"model_id": "bulbul:v4-flash", "speed": 0.9},
    )
    saved = service.update_version(
        row.project_id, row.agent_id, row.id, AgentVersionUpdateRequest(tts=binding)
    )
    assert row.tts == binding.model_dump(mode="json")
    assert saved.tts == binding
    assert saved.config_hash == saved.compute_config_hash()
    service._session.flush.assert_called_once()


def test_partial_locale_change_is_validated_before_persistence():
    service, row = service_and_row()
    row.tts = tts_binding(provider_key="sarvam", voice_ref="simran_en_customer").model_dump()
    with pytest.raises(AppError) as caught:
        service.update_version(
            row.project_id, row.agent_id, row.id, AgentVersionUpdateRequest(locale="ml")
        )
    assert caught.value.code == "invalid_tts_configuration"
    assert caught.value.status_code == 422
    assert row.locale == "en"
    service._session.flush.assert_not_called()
