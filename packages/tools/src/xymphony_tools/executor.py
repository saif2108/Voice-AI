"""Deterministic tool execution boundary. No vendor SDKs."""

from __future__ import annotations

import asyncio
import inspect
import json
import math
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import JsonValue

from xymphony_contracts.intelligence import ExecutionPolicy
from xymphony_contracts.llm import CancellationToken, LLMToolCall
from xymphony_contracts.tools import ToolErrorCode, ToolResult
from xymphony_tools.domain import ToolExecutionContext, ToolOutput
from xymphony_tools.errors import ToolArgumentValidationError, ToolExecutionFailure
from xymphony_tools.registry import ToolRegistry
from xymphony_tools.validation import validate_tool_arguments

__all__ = [
    "ToolExecutor",
]


class _ToolCancelled(Exception):
    pass


class _ToolTimedOut(Exception):
    pass


class ToolExecutor:
    """Executes registered tools with bounded waits and normalized failures.

    Synchronous handlers run in the event loop's worker pool. A timeout or
    cancellation stops waiting for that worker but cannot forcibly stop Python
    code that is already running in its thread.
    """

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        timeout_seconds: float = 10.0,
        policy: ExecutionPolicy | None = None,
    ) -> None:
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be a finite positive number")
        self._registry = registry
        self._timeout_seconds = timeout_seconds
        self._policy = policy
        self._pending_handlers: set[asyncio.Task[Any]] = set()

    @property
    def timeout_seconds(self) -> float:
        """Default maximum duration for one handler invocation."""
        return self._timeout_seconds

    @property
    def registry(self) -> ToolRegistry:
        return self._registry

    async def execute(
        self,
        tool_call: LLMToolCall,
        *,
        context: ToolExecutionContext | None = None,
        cancel: CancellationToken | None = None,
        dispatch_guard: Callable[[], Awaitable[float]] | None = None,
    ) -> ToolResult:
        """Execute a tool call and return a normalized ToolResult.

        All execution errors, invalid arguments, schema violations, and cancellation
        are normalized into ToolResult failures and never leak raw exceptions.
        """
        # 1. Pre-execution cancellation check
        if cancel is not None and cancel.cancelled:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error="Tool execution was cancelled before start.",
                error_code=ToolErrorCode.CANCELLED,
            )

        # 2. Tool resolution
        tool = self._registry.get(tool_call.name)
        if tool is None:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error=f"Tool '{tool_call.name}' is not registered.",
                error_code=ToolErrorCode.TOOL_NOT_FOUND,
            )

        # 3. Argument JSON parsing
        raw_args_str = tool_call.arguments.strip()
        parsed_args: dict[str, Any]
        if not raw_args_str:
            parsed_args = {}
        else:
            try:
                parsed_val = json.loads(raw_args_str)
            except json.JSONDecodeError:
                return ToolResult.failure_result(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    error="Malformed JSON arguments.",
                    error_code=ToolErrorCode.INVALID_ARGUMENTS,
                )

            if not isinstance(parsed_val, dict):
                return ToolResult.failure_result(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    error=f"Tool arguments must be a JSON object, got {type(parsed_val).__name__}.",
                    error_code=ToolErrorCode.INVALID_ARGUMENTS,
                )
            parsed_args = parsed_val

        # 4. Parameter schema validation (BEFORE execution)
        try:
            validate_tool_arguments(tool.parameters, parsed_args)
        except ToolArgumentValidationError as exc:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error=str(exc),
                error_code=ToolErrorCode.VALIDATION_FAILED,
            )

        # 5. Pre-invocation cancellation check
        timeout = self._timeout_seconds
        if self._policy is not None:
            capability = next(
                (item for item in self._policy.tools if item.tool_name == tool_call.name), None
            )
            method = str(parsed_args.get("method", "GET")).upper()
            action = parsed_args.get("action")
            forbidden = (
                tool.capability.approval_required
                or (capability is not None and capability.approval_required)
                or (
                    tool.capability.source == "external"
                    and (capability is None or method not in capability.allowed_http_methods)
                )
                or (
                    method in {"POST", "PUT", "PATCH", "DELETE"}
                    and (capability is None or capability.risk != "write")
                )
                or (
                    tool.capability.risk == "write"
                    and tool.capability.source != "external"
                    and (capability is None or capability.risk != "write")
                )
                or (
                    action is not None
                    and (capability is None or action not in capability.allowed_actions)
                )
            )
            if forbidden:
                return ToolResult.failure_result(
                    tool_call_id=tool_call.id,
                    tool_name=tool_call.name,
                    error="Tool policy denied this action or requires unavailable approval.",
                    error_code=ToolErrorCode.POLICY_DENIED,
                )
            timeout = min(
                timeout,
                tool.capability.timeout_seconds,
                capability.timeout_seconds if capability else 10,
            )
        if cancel is not None and cancel.cancelled:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error="Tool execution was cancelled.",
                error_code=ToolErrorCode.CANCELLED,
            )

        # 6. Prepare invocation kwargs
        kwargs = dict(parsed_args)
        try:
            sig = inspect.signature(tool.handler)
            param_names = set(sig.parameters.keys())
            has_var_keyword = any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
            )

            if context is not None and ("context" in param_names or has_var_keyword):
                kwargs["context"] = context

            if cancel is not None and ("cancel" in param_names or has_var_keyword):
                kwargs["cancel"] = cancel
        except (ValueError, TypeError):
            pass

        # 7. Execute the handler with one deadline and cancellation watcher.
        if dispatch_guard is not None:
            timeout = min(timeout, await dispatch_guard())
        try:
            raw_output = await self._invoke_with_deadline(
                tool.handler,
                kwargs,
                cancel=cancel,
                timeout_seconds=timeout,
            )
        except _ToolTimedOut:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error=f"Tool execution exceeded {self._timeout_seconds:g} seconds.",
                error_code=ToolErrorCode.TIMEOUT,
            )
        except _ToolCancelled:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error="Tool execution was cancelled.",
                error_code=ToolErrorCode.CANCELLED,
            )
        except asyncio.CancelledError:
            current = asyncio.current_task()
            if current is not None and current.cancelling():
                raise
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error="Tool execution was cancelled.",
                error_code=ToolErrorCode.CANCELLED,
            )
        except ToolExecutionFailure as exc:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error=exc.message,
                error_code=exc.error_code,
            )
        except Exception as exc:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error=(
                    f"{type(exc).__name__}: {exc}"
                    if tool.expose_error_details
                    else f"Tool handler raised {type(exc).__name__}."
                ),
                error_code=ToolErrorCode.EXECUTION_FAILED,
            )

        # Cancellation wins if it was requested at handler completion.
        if cancel is not None and cancel.cancelled:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error="Tool execution was cancelled.",
                error_code=ToolErrorCode.CANCELLED,
            )

        # 9. Normalize successful result
        output_str: str
        structured_result: JsonValue | None = None

        if isinstance(raw_output, ToolOutput):
            output_str = raw_output.output
            structured_result = raw_output.result
        elif raw_output is None:
            output_str = ""
        elif isinstance(raw_output, str):
            output_str = raw_output
        elif isinstance(raw_output, (dict, list, int, float, bool)):
            try:
                output_str = json.dumps(raw_output)
                structured_result = raw_output
            except Exception:
                output_str = str(raw_output)
        else:
            output_str = str(raw_output)

        result_bytes = len(output_str.encode())
        if self._policy is not None:
            result_bytes += len(json.dumps(structured_result, ensure_ascii=False).encode())
        output_limit = tool.capability.output_limit_bytes
        if self._policy is not None:
            output_limit = min(output_limit, self._policy.budget.tool_result_bytes)
        if result_bytes > output_limit:
            return ToolResult.failure_result(
                tool_call_id=tool_call.id,
                tool_name=tool_call.name,
                error="Tool output limit exceeded; result withheld.",
                error_code=ToolErrorCode.OUTPUT_LIMIT,
            )

        return ToolResult.success_result(
            tool_call_id=tool_call.id,
            tool_name=tool_call.name,
            output=output_str,
            result=structured_result,
        )

    async def _invoke_with_deadline(
        self,
        handler: Callable[..., Any],
        kwargs: dict[str, Any],
        *,
        cancel: CancellationToken | None,
        timeout_seconds: float,
    ) -> Any:
        async def invoke() -> Any:
            if inspect.iscoroutinefunction(handler):
                return await handler(**kwargs)
            result = await asyncio.to_thread(handler, **kwargs)
            if inspect.isawaitable(result):
                return await result
            return result

        handler_task = asyncio.create_task(invoke(), name="tool-handler")
        cancel_task: asyncio.Task[None] | None = None
        if cancel is not None:
            cancel_task = asyncio.create_task(
                self._wait_for_cancellation(cancel), name="tool-cancellation-watch"
            )

        wait_set: set[asyncio.Task[Any]] = {handler_task}
        if cancel_task is not None:
            wait_set.add(cancel_task)

        try:
            done, _ = await asyncio.wait(
                wait_set,
                timeout=timeout_seconds,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if cancel is not None and cancel.cancelled:
                await self._stop_handler(handler_task)
                raise _ToolCancelled
            if handler_task in done:
                return handler_task.result()
            await self._stop_handler(handler_task)
            raise _ToolTimedOut
        except asyncio.CancelledError:
            await self._stop_handler(handler_task)
            raise
        finally:
            if cancel_task is not None:
                cancel_task.cancel()
                await asyncio.gather(cancel_task, return_exceptions=True)

    @staticmethod
    async def _wait_for_cancellation(cancel: CancellationToken) -> None:
        wait = getattr(cancel, "wait", None)
        if callable(wait):
            result = wait()
            if inspect.isawaitable(result):
                await result
                return
        while not cancel.cancelled:
            await asyncio.sleep(0.01)

    async def _stop_handler(self, task: asyncio.Task[Any]) -> None:
        if task.done():
            return
        task.cancel()
        done, _ = await asyncio.wait({task}, timeout=0.1)
        if done:
            await asyncio.gather(task, return_exceptions=True)
        else:
            # Some coroutines suppress cancellation. Keep the task observed so
            # its eventual exception is consumed; never block the caller on it.
            self._pending_handlers.add(task)
            task.add_done_callback(self._finish_background_handler)

    def _finish_background_handler(self, task: asyncio.Task[Any]) -> None:
        self._pending_handlers.discard(task)
        if not task.cancelled():
            task.exception()
