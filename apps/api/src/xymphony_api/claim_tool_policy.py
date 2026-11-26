"""Publication and deployment guard for claim-field write capabilities."""

from xymphony_api.errors import ConflictError
from xymphony_contracts import AgentVersion


def validate_claim_tool_policy(version: AgentVersion) -> None:
    """Require explicit write authority whenever claim proposals are enabled."""
    enabled_tools = {tool.tool_name for tool in version.tools if tool.enabled}
    if "propose_claim_fields" not in enabled_tools:
        return
    policies = version.intelligence.execution.tools if version.intelligence else ()
    proposal_policy = next(
        (policy for policy in policies if policy.tool_name == "propose_claim_fields"),
        None,
    )
    if (
        proposal_policy is None
        or proposal_policy.risk != "write"
        or proposal_policy.approval_required
    ):
        raise ConflictError(
            "tool_policy_mismatch",
            "The enabled claim proposal tool requires an explicit write policy "
            "with approval disabled",
        )
