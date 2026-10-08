"""Pure authorization shared by plan preflight and actual dispatch."""

from typing import Any

from xymphony_contracts.intelligence import ExecutionPolicy
from xymphony_tools.domain import Tool


def policy_denies(tool: Tool, arguments: dict[str, Any], policy: ExecutionPolicy) -> bool:
    capability = next((item for item in policy.tools if item.tool_name == tool.name), None)
    method = str(arguments.get("method", "GET")).upper()
    action = arguments.get("action")
    return (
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
        or (action is not None and (capability is None or action not in capability.allowed_actions))
    )
