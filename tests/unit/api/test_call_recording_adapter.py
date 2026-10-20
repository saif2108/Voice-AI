"""Installed SDK request/observation contract, with no network or paid calls."""

import pytest
from livekit import api

from xymphony_api.claims.call_recording import LiveKitRecording, MediaSettings, PrivateRecordings


def test_livekit_sdk_requests_and_scoped_reconciliation(monkeypatch, tmp_path):
    recorded = []
    key = "a" * 32 + ".ogg"
    info = api.EgressInfo(
        egress_id="EG_test",
        room_name="room-test",
        status=api.EGRESS_ACTIVE,
        room_composite=api.RoomCompositeEgressRequest(
            file_outputs=[api.EncodedFileOutput(filepath="/private/" + key)]
        ),
    )

    class Egress:
        async def start_room_composite_egress(self, request):
            recorded.append(request)
            return info

        async def list_egress(self, request):
            recorded.append(request)
            return api.ListEgressResponse(items=[info])

        async def stop_egress(self, request):
            recorded.append(request)
            return info

    class Client:
        def __init__(self, *args):
            self.egress = Egress()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(api, "LiveKitAPI", Client)
    adapter = LiveKitRecording(MediaSettings(root=tmp_path, egress_root="/private"))
    assert adapter.start("room-test", key).state == "recording"
    assert recorded[0].audio_only and recorded[0].file_outputs[0].filepath == "/private/" + key
    assert adapter.observe("room-test", key, None).provider_id == "EG_test"
    assert adapter.observe("wrong-room", key, None).state == "unavailable"
    assert adapter.observe("room-test", key, "wrong-egress").state == "unavailable"
    adapter.stop("EG_test")
    assert recorded[-1].egress_id == "EG_test"


def test_recording_storage_rejects_corrupt_and_oversize_objects(tmp_path):
    settings = MediaSettings(root=tmp_path, max_bytes=1024)
    store = PrivateRecordings(settings)
    key = "b" * 32 + ".ogg"
    path = tmp_path / key
    path.write_bytes(b"not audio")
    with pytest.raises(ValueError):
        store.read(key)
    path.write_bytes(b"OggS" + b"\x00" * 1025)
    with pytest.raises(ValueError):
        store.read(key)
    assert not MediaSettings().enabled
    assert MediaSettings().root is None


def test_audio_transcript_contract_preserves_unknown_and_rejects_conflicting_sources():
    from pydantic import ValidationError

    from xymphony_api.claims.transcription import AudioSegment, AudioTranscript

    first = AudioSegment(source_id="one", sequence=1, text="Synthetic fixture")
    assert first.speaker == "unknown" and first.start_ms is None and first.confidence is None
    for invalid in ({"confidence": 1.1}, {"start_ms": 20, "end_ms": 10}):
        with pytest.raises(ValidationError):
            AudioSegment.model_validate({**first.model_dump(), **invalid})
    with pytest.raises(ValidationError):
        AudioTranscript(provider="test_stt", revision=1, state="partial", segments=(first, first))
