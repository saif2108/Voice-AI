import asyncio
import threading
import time

import pytest

from xymphony_contracts.intelligence import ExecutionPolicy
from xymphony_contracts.llm import LLMToolCall
from xymphony_contracts.tools import ToolCapability, ToolErrorCode
from xymphony_tools.domain import Tool
from xymphony_tools.executor import ToolExecutor
from xymphony_tools.registry import ToolRegistry


@pytest.mark.parametrize(
    "method, allowed",
    [("GET", True), ("HEAD", True), ("POST", False), ("PATCH", False), ("DELETE", False)],
)
async def test_https_allowlist_is_not_write_authorization(method, allowed):
    dispatched = []
    registry = ToolRegistry()
    registry.register(
        Tool(
            name="http",
            parameters={"type": "object", "properties": {"method": {"type": "string"}}},
            handler=lambda method: dispatched.append(method) or "ok",
            capability=ToolCapability(source="external", risk="write", side_effect="write"),
        )
    )
    policy = ExecutionPolicy.model_validate(
        {"tools": [{"tool_name": "http", "risk": "read", "allowed_http_methods": ["GET", "HEAD"]}]}
    )
    result = await ToolExecutor(registry, policy=policy).execute(
        LLMToolCall(id="request", name="http", arguments='{"method":"' + method + '"}')
    )
    assert result.success is allowed
    assert dispatched == ([method] if allowed else [])
    if not allowed:
        assert result.error_code == ToolErrorCode.POLICY_DENIED


async def test_actions_and_missing_approval_fail_closed():
    dispatched = []
    registry = ToolRegistry()
    registry.register(
        Tool(
            name="write",
            parameters={"type": "object", "properties": {"action": {"type": "string"}}},
            handler=lambda action: dispatched.append(action),
            capability=ToolCapability(risk="write", side_effect="write"),
        )
    )
    for tool_policy in [
        {
            "tool_name": "write",
            "risk": "write",
            "allowed_actions": ["append"],
            "approval_required": True,
        },
        {"tool_name": "write", "risk": "write", "allowed_actions": ["read"]},
        {"tool_name": "write", "risk": "read"},
    ]:
        policy = ExecutionPolicy.model_validate({"tools": [tool_policy]})
        result = await ToolExecutor(registry, policy=policy).execute(
            LLMToolCall(id="request", name="write", arguments='{"action":"append"}')
        )
        assert result.error_code == ToolErrorCode.POLICY_DENIED
    assert dispatched == []


async def test_output_withheld_before_context_and_sync_timeout_does_not_stop_thread():
    registry = ToolRegistry()
    registry.register(Tool(name="large", handler=lambda: {"sensitive_result": "x" * 5000}))
    policy = ExecutionPolicy.model_validate({"budget": {"tool_result_bytes": 1024}})
    result = await ToolExecutor(registry, policy=policy).execute(
        LLMToolCall(id="large", name="large")
    )
    assert result.error_code == ToolErrorCode.OUTPUT_LIMIT
    assert result.result is None and "sensitive_result" not in result.output
    finished = threading.Event()

    def slow_write():
        time.sleep(0.08)
        finished.set()
        return "complete"

    registry.register(
        Tool(
            name="slow",
            handler=slow_write,
            capability=ToolCapability(risk="write", side_effect="write"),
        )
    )
    policy = ExecutionPolicy.model_validate({"tools": [{"tool_name": "slow", "risk": "write"}]})
    result = await ToolExecutor(registry, policy=policy, timeout_seconds=0.01).execute(
        LLMToolCall(id="slow", name="slow")
    )
    assert result.error_code == ToolErrorCode.TIMEOUT
    await asyncio.to_thread(finished.wait, 1)
    assert finished.is_set()  # Receipt must treat this as uncertain, not stopped.
