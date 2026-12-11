"""Provider-neutral execution control port and aggregate model accounting."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import Protocol
from uuid import UUID, uuid4

from xymphony_contracts.llm import (
    CancellationToken,
    LLMProvider,
    LLMRequest,
    LLMStreamChunk,
    LLMToolCall,
)
from xymphony_contracts.tools import ToolResult
from xymphony_runtime.context import RuntimeContext


class ExecutionControlError(Exception):
    code = "execution_control_rejected"


class ExecutionControl(Protocol):
    def begin(self, turn_id: UUID) -> None: ...
    def reserve_operation(self, turn_id: UUID, key: str, kind: str) -> None: ...
    def reserve_model(
        self, turn_id: UUID, request_id: UUID, input_estimate: int, output_reserve: int
    ) -> float: ...
    def settle_model(
        self, turn_id: UUID, request_id: UUID, output_estimate: int, completed: bool
    ) -> None: ...
    def permit_fallback(self, turn_id: UUID, rejected_request_id: UUID) -> bool: ...
    def begin_tool(self, turn_id: UUID, call: LLMToolCall, side_effect: str) -> None: ...
    def dispatch_tool(self, turn_id: UUID, invocation_id: str) -> float: ...
    def settle_tool(
        self, turn_id: UUID, call: LLMToolCall, result: ToolResult | None
    ) -> ToolResult | None: ...


class ControlledLLMProvider:
    """Shared by direct loops, summary calls and workflow callbacks.

    UTF-8 byte accounting is a conservative estimate, not billed token usage.
    Uncertain dispatches retain their output reservation rather than refunding it.
    """

    def __init__(
        self,
        provider: LLMProvider,
        controller: ExecutionControl,
        context: RuntimeContext,
        current_turn: Callable[[], UUID | None],
    ) -> None:
        self.provider, self.controller, self.context = provider, controller, context
        self.current_turn = current_turn
        self.provider_key = provider.provider_key

    async def stream(
        self, request: LLMRequest, *, cancel: CancellationToken
    ) -> AsyncIterator[LLMStreamChunk]:
        turn_id = self.current_turn()
        if turn_id is None:
            raise ExecutionControlError("Model request has no active execution")
        request_id = (
            UUID(hex=self.context.provider_call_id) if self.context.provider_call_id else uuid4()
        )
        input_estimate = (
            len(json.dumps(request.model_dump(mode="json"), ensure_ascii=False).encode()) + 128
        )
        output_reserve = request.max_output_tokens or 4096
        if cancel.cancelled:
            return
        remaining = await asyncio.to_thread(
            self.controller.reserve_model, turn_id, request_id, input_estimate, output_reserve
        )
        output_estimate, completed = 0, False
        iterator = self.provider.stream(request, cancel=cancel)
        try:
            async with asyncio.timeout(remaining):
                async for chunk in iterator:
                    output_estimate += len(chunk.delta.encode()) + sum(
                        len(call.arguments.encode()) + len(call.name.encode()) + 32
                        for call in chunk.tool_calls
                    )
                    if output_estimate > output_reserve:
                        raise ExecutionControlError(
                            "Estimated model output exceeded its reservation"
                        )
                    if cancel.cancelled:
                        return
                    yield chunk
                completed = not cancel.cancelled
        finally:
            close = getattr(iterator, "aclose", None)
            if close is not None:
                await close()
            await asyncio.to_thread(
                self.controller.settle_model, turn_id, request_id, output_estimate, completed
            )

    async def aclose(self) -> None:
        close = getattr(self.provider, "aclose", None)
        if close is not None:
            await close()
