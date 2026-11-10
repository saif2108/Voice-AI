"""Build contract Event envelopes from runtime context."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from xymphony_contracts import Event
from xymphony_contracts.enums import EventSource, EventType, InterruptReason
from xymphony_contracts.events import (
    AgentInterruptedPayload,
    ErrorPayload,
    EventPayload,
    LLMResponsePayload,
    LLMTokenPayload,
    SessionEndedPayload,
    SessionStartedPayload,
    TextRange,
    TraceContext,
    TranscriptFramePayload,
    TTSChunkPayload,
    UserSpeechEndedPayload,
    UserSpeechStartedPayload,
)
from xymphony_contracts.usage import Usage
from xymphony_runtime.context import RuntimeContext
from xymphony_runtime.observability import current_span_id


def build_event(
    context: RuntimeContext,
    *,
    event_type: EventType,
    payload: EventPayload,
    turn_id: UUID | None = None,
    source: EventSource = EventSource.RUNTIME,
    correlation_id: UUID | None = None,
    causation_id: UUID | None = None,
) -> Event:
    return Event(
        id=uuid4(),
        type=event_type,
        timestamp=datetime.now(UTC),
        session_id=context.session_id,
        organization_id=context.organization_id,
        project_id=context.project_id,
        agent_id=context.agent_id,
        agent_version_id=context.agent_version_id,
        deployment_id=context.deployment_id,
        turn_id=turn_id,
        sequence=context.next_event_sequence(),
        source=source,
        correlation_id=correlation_id or context.session_id,
        causation_id=causation_id,
        payload=payload,
        trace=TraceContext(trace_id=context.trace_id, span_id=current_span_id()),
    )


def session_started_event(context: RuntimeContext) -> Event:
    return build_event(
        context,
        event_type=EventType.SESSION_STARTED,
        payload=SessionStartedPayload(),
        source=EventSource.SYSTEM,
    )


def session_ended_event(context: RuntimeContext, *, reason: str) -> Event:
    return build_event(
        context,
        event_type=EventType.SESSION_ENDED,
        payload=SessionEndedPayload(reason=reason),
        source=EventSource.SYSTEM,
    )


def user_speech_started_event(context: RuntimeContext, *, turn_id: UUID) -> Event:
    return build_event(
        context,
        event_type=EventType.USER_SPEECH_STARTED,
        payload=UserSpeechStartedPayload(),
        turn_id=turn_id,
        source=EventSource.VAD,
    )


def user_speech_ended_event(
    context: RuntimeContext,
    *,
    turn_id: UUID,
    duration_ms: int = 0,
) -> Event:
    return build_event(
        context,
        event_type=EventType.USER_SPEECH_ENDED,
        payload=UserSpeechEndedPayload(duration_ms=duration_ms),
        turn_id=turn_id,
        source=EventSource.VAD,
    )


def agent_interrupted_event(context: RuntimeContext, *, turn_id: UUID) -> Event:
    return build_event(
        context,
        event_type=EventType.AGENT_INTERRUPTED,
        payload=AgentInterruptedPayload(
            interrupted_turn_id=turn_id,
            reason=InterruptReason.USER_SPEECH,
        ),
        turn_id=turn_id,
        source=EventSource.RUNTIME,
    )


def error_event(
    context: RuntimeContext,
    *,
    code: str,
    message: str,
    turn_id: UUID | None = None,
    retryable: bool = False,
    stage: str | None = None,
    provider_key: str | None = None,
    failure_category: str | None = None,
    retry_after_seconds: float | None = None,
) -> Event:
    return build_event(
        context,
        event_type=EventType.ERROR,
        payload=ErrorPayload(
            code=code,
            message=message,
            retryable=retryable,
            stage=stage,
            provider_key=provider_key,
            failure_category=failure_category or code,
            retry_after_seconds=retry_after_seconds,
        ),
        turn_id=turn_id,
        source=EventSource.RUNTIME,
    )


def llm_token_event(context: RuntimeContext, *, turn_id: UUID, delta: str) -> Event:
    return build_event(
        context,
        event_type=EventType.LLM_TOKEN,
        payload=LLMTokenPayload(delta=delta),
        turn_id=turn_id,
        source=EventSource.LLM,
    )


def llm_response_event(
    context: RuntimeContext,
    *,
    turn_id: UUID,
    text: str,
    finish_reason: str,
    usage: Usage | None = None,
) -> Event:
    return build_event(
        context,
        event_type=EventType.LLM_RESPONSE,
        payload=LLMResponsePayload(text=text, finish_reason=finish_reason, usage=usage),
        turn_id=turn_id,
        source=EventSource.LLM,
    )


def transcript_frame_event(
    context: RuntimeContext,
    *,
    turn_id: UUID,
    text: str,
    is_final: bool,
    start_ms: int = 0,
    end_ms: int = 0,
    confidence: float | None = None,
) -> Event:
    return build_event(
        context,
        event_type=EventType.TRANSCRIPT_FRAME,
        payload=TranscriptFramePayload(
            text=text,
            is_final=is_final,
            start_ms=start_ms,
            end_ms=end_ms,
            confidence=confidence,
        ),
        turn_id=turn_id,
        source=EventSource.STT,
    )


def tts_chunk_event(
    context: RuntimeContext,
    *,
    turn_id: UUID,
    audio_ref: str,
    text_range: TextRange | None = None,
    is_final: bool = False,
) -> Event:
    return build_event(
        context,
        event_type=EventType.TTS_CHUNK,
        payload=TTSChunkPayload(audio_ref=audio_ref, text_range=text_range, is_final=is_final),
        turn_id=turn_id,
        source=EventSource.TTS,
    )
