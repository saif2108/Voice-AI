"""Explicit fallback only on a rejected first dispatch; no uncertain action replay."""

import asyncio
from collections.abc import AsyncIterator, Callable
from uuid import UUID

from xymphony_contracts.llm import CancellationToken, LLMProvider, LLMRequest, LLMStreamChunk
from xymphony_contracts.provider import ProviderError, ProviderErrorCode
from xymphony_runtime.context import RuntimeContext
from xymphony_runtime.context_manifest import ContextManifestRecorder
from xymphony_runtime.execution_control import ControlledLLMProvider, ExecutionControl
from xymphony_runtime.llm_config import LLMRuntimeConfig


class ConservativeFallbackProvider:
    def __init__(
        self,
        primary: LLMProvider,
        fallback: tuple[LLMProvider, LLMRuntimeConfig],
        control: ExecutionControl,
        context: RuntimeContext,
        current_turn: Callable[[], UUID | None],
        recorder: ContextManifestRecorder,
    ) -> None:
        self.primary, self.fallback = primary, fallback
        self.control, self.context, self.current_turn, self.recorder = (
            control,
            context,
            current_turn,
            recorder,
        )
        self.provider_key = primary.provider_key

    async def stream(
        self, request: LLMRequest, *, cancel: CancellationToken
    ) -> AsyncIterator[LLMStreamChunk]:
        exposed = False
        iterator = self.primary.stream(request, cancel=cancel)
        try:
            async for chunk in iterator:
                exposed = True  # even protocol-only chunks conservatively prevent replacement
                yield chunk
            return
        except ProviderError as exc:
            reason = exc.code
            if (
                exposed
                or cancel.cancelled
                or reason
                not in {
                    ProviderErrorCode.AUTH,
                    ProviderErrorCode.INVALID_REQUEST,
                    ProviderErrorCode.RATE_LIMIT,
                }
            ):
                raise
            turn_id, previous_id = self.current_turn(), self.context.provider_call_id
            if turn_id is None or previous_id is None:
                raise
            allowed = await asyncio.to_thread(
                self.control.permit_fallback, turn_id, UUID(previous_id)
            )
            if not allowed:
                raise
        finally:
            close = getattr(iterator, "aclose", None)
            if close is not None:
                await close()
        provider, config = self.fallback
        request_id = await asyncio.to_thread(
            self.recorder.fork,
            self.context,
            turn_id,
            UUID(previous_id),
            config.provider_key,
            config.model,
            reason.value,
        )
        self.context.provider_call_id = request_id.hex
        fallback_request = request.model_copy(
            update={
                "provider_key": config.provider_key,
                "model": config.model,
                "params": config.params,
                "temperature": config.temperature,
                "top_p": config.top_p,
                # Never increase the output reserve of the already assembled context.
                "max_output_tokens": min(
                    request.max_output_tokens or 4096, config.max_output_tokens or 4096
                ),
            }
        )
        controlled = ControlledLLMProvider(provider, self.control, self.context, self.current_turn)
        stream = controlled.stream(fallback_request, cancel=cancel)
        try:
            async for chunk in stream:
                yield chunk
        finally:
            close = getattr(stream, "aclose", None)
            if close is not None:
                await close()
            self.context.provider_call_id = previous_id

    async def aclose(self) -> None:
        try:
            close = getattr(self.primary, "aclose", None)
            if close is not None:
                await close()
        finally:
            close = getattr(self.fallback[0], "aclose", None)
            if close is not None:
                await close()
