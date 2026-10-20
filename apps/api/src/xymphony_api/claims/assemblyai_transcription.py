"""Opt-in post-call STT. Durable intent precedes upload/billable submission.

An ambiguous POST is never automatically repeated. The existing media job carries
the checkpoint into successor jobs; no credentials, upload URL or text are stored
in it. Recording consent does not enable this separately authorized upload gate.
"""

import hashlib
import os
import re
import time
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.claims.media_models import CallMediaRow
from xymphony_api.claims.transcription import AudioSegment, AudioTranscript
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.telephony.contracts import TERMINAL
from xymphony_api.telephony.models import CallAttemptRow
from xymphony_contracts.provider import ProviderError, ProviderErrorCode

CHECKPOINT = "audio_stt"


class AudioSTTSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="claim_audio_stt_", extra="ignore")
    enabled: bool = False
    upload_authorized: bool = False
    # Explicit model choice, independent of the streaming STT binding.
    model: str = Field(default="universal-2", pattern=r"^[a-z0-9-]{1,64}$")
    deadline_seconds: float = Field(default=45, ge=1, le=120)
    poll_seconds: float = Field(default=2, ge=0.1, le=10)


def failure(code: str, *, retryable: bool = False) -> ProviderError:
    return ProviderError(
        code=ProviderErrorCode.PROVIDER,
        message=code,
        provider_key="assemblyai",
        retryable=retryable,
    )


class Checkpoint(Protocol):
    def read(self, content_hash: str) -> dict[str, Any]: ...
    def save(self, state: dict[str, Any]) -> None: ...


class JobCheckpoint:
    def __init__(self, factory: sessionmaker[Session], job: JobRow):
        self.factory, self.job = factory, job

    def _scope(self, sql: Session) -> tuple[JobRow, CallMediaRow]:
        # Match aggregate-before-ledger lock order used by media publication.
        from xymphony_api.claims.media_jobs import lock_scope

        attempt = sql.get(CallAttemptRow, UUID(self.job.payload["attempt_id"]))
        if attempt is None or attempt.project_id != self.job.project_id:
            raise failure("audio_scope_invalid")
        lock_scope(sql, attempt.project_id, attempt.claim_id)
        row = JobLedger.assert_owner(sql, self.job)
        media = sql.get(CallMediaRow, attempt.id, populate_existing=True)
        if (
            media is None
            or media.consent != "granted"
            or media.recording_state != "available"
            or media.expires_at <= datetime.now(UTC)
            or attempt.state not in TERMINAL
        ):
            raise failure("audio_consent_or_artifact_unavailable")
        return row, media

    def read(self, content_hash: str) -> dict[str, Any]:
        with self.factory.begin() as sql:
            row, media = self._scope(sql)
            state = dict(row.payload.get(CHECKPOINT, {}))
            if state and state.get("hash") != content_hash:
                raise failure("audio_checkpoint_hash_mismatch")
            if media.content_hash != content_hash:
                raise failure("audio_recording_hash_mismatch")
            if not state and media.audio_recording_hash:
                # A purged/lost job is not authority to submit another paid job.
                raise failure("audio_submission_checkpoint_missing")
            return state

    def save(self, state: dict[str, Any]) -> None:
        with self.factory.begin() as sql:
            row, media = self._scope(sql)
            if media.content_hash != state["hash"]:
                raise failure("audio_recording_hash_mismatch")
            row.payload = {**row.payload, CHECKPOINT: dict(state)}
            media.audio_provider = "assemblyai"
            media.audio_recording_hash = state["hash"]
            media.audio_state = "processing"


class AssemblyAIPostCall:
    post_call_only = True

    def __init__(
        self,
        checkpoint: Checkpoint,
        *,
        api_key: str,
        settings: AudioSTTSettings,
        client: httpx.Client | None = None,
    ):
        self.checkpoint, self.api_key, self.settings = checkpoint, api_key, settings
        self.client = client

    def transcribe(self, audio: bytes, media_type: str, content_hash: str) -> AudioTranscript:
        if not self.settings.enabled or not self.settings.upload_authorized or not self.api_key:
            raise failure("audio_upload_not_authorized")
        if (
            not audio
            or len(audio) > 128 * 1024 * 1024
            or media_type not in {"audio/ogg", "audio/wav"}
            or hashlib.sha256(audio).hexdigest() != content_hash
        ):
            raise failure("audio_input_invalid")
        client = self.client or httpx.Client(follow_redirects=False)
        try:
            return self._run(client, audio, content_hash)
        finally:
            if self.client is None:
                client.close()

    def _run(self, client: httpx.Client, audio: bytes, sha: str) -> AudioTranscript:
        deadline = time.monotonic() + self.settings.deadline_seconds

        def request(method: str, path: str, **kwargs: Any) -> dict[str, Any]:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise failure("audio_poll_deadline", retryable=True)
            # Revalidate lease/consent immediately before every network operation.
            self.checkpoint.read(sha)
            try:
                with client.stream(
                    method,
                    "https://api.assemblyai.com/v2/" + path,
                    headers={
                        "authorization": self.api_key,
                        **(
                            {"content-type": "application/octet-stream"} if path == "upload" else {}
                        ),
                    },
                    timeout=min(10.0, remaining),
                    **kwargs,
                ) as response:
                    if response.status_code >= 300:
                        raise failure(
                            "audio_provider_http_error",
                            retryable=method == "GET"
                            and (response.status_code == 429 or response.status_code >= 500),
                        )
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        if time.monotonic() >= deadline:
                            raise failure("audio_poll_deadline", retryable=method == "GET")
                        raw.extend(chunk)
                        if len(raw) > 8 * 1024 * 1024:
                            raise failure("audio_provider_response_too_large")
                    import json

                    data = json.loads(raw)
                    if not isinstance(data, dict):
                        raise failure("audio_provider_response_invalid")
                    return data
            except httpx.HTTPError:
                # POST state remains ambiguous; retry can only observe known IDs.
                raise failure("audio_provider_transport", retryable=method == "GET") from None

        state = self.checkpoint.read(sha)
        if state.get("phase") in {"uploading", "submitting"}:
            raise failure("audio_submission_uncertain")
        if not state:
            state = {"hash": sha, "phase": "uploading", "model": self.settings.model}
            self.checkpoint.save(state)
            uploaded = request("POST", "upload", content=audio)
            url = uploaded.get("upload_url", "")
            parsed = urlsplit(url) if isinstance(url, str) else urlsplit("")
            if (
                parsed.scheme != "https"
                or parsed.hostname != "cdn.assemblyai.com"
                or parsed.username
                or parsed.password
                or parsed.port not in {None, 443}
                or not parsed.path.startswith("/upload/")
            ):
                raise failure("audio_upload_response_invalid")
            state = {**state, "phase": "submitting"}
            self.checkpoint.save(state)
            created = request(
                "POST",
                "transcript",
                json={
                    "audio_url": url,
                    "speech_models": [self.settings.model],
                    "speaker_labels": True,
                },
            )
            identifier = created.get("id", "")
            if not isinstance(identifier, str) or not re.fullmatch(
                r"[A-Za-z0-9-]{1,128}", identifier
            ):
                raise failure("audio_submission_response_invalid")
            state = {**state, "phase": "submitted", "id": identifier}
            self.checkpoint.save(state)
        identifier = state.get("id", "")
        if state.get("phase") != "submitted" or not re.fullmatch(
            r"[A-Za-z0-9-]{1,128}", identifier
        ):
            raise failure("audio_checkpoint_invalid")
        while True:
            data = request("GET", "transcript/" + identifier)
            if data.get("id") != identifier:
                raise failure("audio_provider_identity_mismatch")
            if data.get("status") == "error":
                raise failure("audio_provider_transcription_failed")
            if data.get("status") == "completed":
                try:
                    return convert(data)
                except (KeyError, TypeError, ValueError):
                    raise failure("audio_provider_response_invalid") from None
            if data.get("status") not in {"queued", "processing"}:
                raise failure("audio_provider_status_invalid")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise failure("audio_poll_deadline", retryable=True)
            time.sleep(min(self.settings.poll_seconds, remaining))


def convert(data: dict[str, Any]) -> AudioTranscript:
    utterances = data.get("utterances")
    if utterances is None or utterances == []:
        # Missing diarization must not silently turn an entire call into one speaker.
        if data.get("text"):
            utterances = [{"text": data["text"]}]
        else:
            utterances = []
    if not isinstance(utterances, list) or len(utterances) > 500:
        raise failure("audio_segments_invalid")
    segments = tuple(
        AudioSegment(
            source_id=f"assemblyai-{index}",
            sequence=index,
            speaker="unknown",
            text=item["text"],
            start_ms=item.get("start"),
            end_ms=item.get("end"),
            confidence=item.get("confidence"),
            language=data.get("language_code"),
        )
        for index, item in enumerate(utterances, 1)
    )
    # Diarization A/B is not authority to identify customer versus assistant.
    return AudioTranscript(provider="assemblyai", revision=1, state="complete", segments=segments)


def configured_transcriber(
    factory: sessionmaker[Session],
    job: JobRow,
) -> AssemblyAIPostCall | None:
    settings = AudioSTTSettings()
    key = os.getenv("ASSEMBLYAI_API_KEY", "")
    if not settings.enabled or not settings.upload_authorized or not key:
        return None
    return AssemblyAIPostCall(JobCheckpoint(factory, job), api_key=key, settings=settings)
