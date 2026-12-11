"""Atomic aggregate reservations; durable intent precedes external tool dispatch."""

import hashlib
import json
from datetime import datetime, timedelta
from typing import cast
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.execution_models import (
    ExecutionBudgetRow,
    ExecutionReservationRow,
    ExecutionTurnLinkRow,
    ToolInvocationRow,
)
from xymphony_api.mapping import version_to_contract
from xymphony_api.models import AgentVersionRow, SessionRow, TurnReceiptRow
from xymphony_api.persistence.scoped import Guard
from xymphony_contracts.intelligence import IntelligencePolicy
from xymphony_contracts.llm import LLMToolCall
from xymphony_contracts.tools import ToolErrorCode, ToolResult
from xymphony_runtime.context import RuntimeContext
from xymphony_runtime.execution_control import ExecutionControlError


def _now(sql: Session) -> datetime:
    return cast(datetime, sql.execute(select(func.clock_timestamp())).scalar_one())


class PostgresExecutionControl:
    def __init__(
        self,
        factory: sessionmaker[Session],
        context: RuntimeContext,
        policy: IntelligencePolicy,
        guard: Guard | None = None,
    ) -> None:
        self.factory, self.context, self.policy, self.guard = factory, context, policy, guard

    def _check_scope(self, sql: Session, turn_id: UUID) -> None:
        if self.guard:
            self.guard(sql)
        receipt = sql.get(TurnReceiptRow, turn_id, populate_existing=True)
        now = _now(sql)
        if (
            receipt is None
            or receipt.session_id != self.context.session_id
            or receipt.organization_id != self.context.organization_id
            or receipt.project_id != self.context.project_id
            or receipt.status not in {"accepted", "running"}
            or receipt.lease_expires_at <= now
        ):
            raise ExecutionControlError("Execution ownership lost")

    def _row(self, sql: Session, turn_id: UUID) -> ExecutionBudgetRow:
        link = sql.get(ExecutionTurnLinkRow, turn_id, with_for_update=True)
        if link is None:
            raise ExecutionControlError("Execution link not found")
        anchor = self.context.workflow_run_id
        if anchor is not None and link.execution_id != anchor:
            sql.get(SessionRow, self.context.session_id, with_for_update=True)
            initial = sql.get(ExecutionBudgetRow, link.execution_id)
            root = sql.get(ExecutionBudgetRow, anchor)
            if root is None:
                assert initial is not None
                root = ExecutionBudgetRow(
                    id=anchor,
                    organization_id=initial.organization_id,
                    project_id=initial.project_id,
                    session_id=initial.session_id,
                    agent_version_id=initial.agent_version_id,
                    policy=initial.policy,
                    consumed=dict(initial.consumed),
                    deadline_at=initial.deadline_at,
                )
                sql.add(root)
                sql.flush()
            link.execution_id = anchor
            sql.flush()
        row = sql.get(
            ExecutionBudgetRow, link.execution_id, with_for_update=True, populate_existing=True
        )
        if (
            row is None
            or row.session_id != self.context.session_id
            or row.project_id != self.context.project_id
            or row.organization_id != self.context.organization_id
            or row.agent_version_id != self.context.agent_version_id
        ):
            raise ExecutionControlError("Execution budget scope mismatch")
        self._check_scope(sql, turn_id)
        if IntelligencePolicy.model_validate(row.policy).model_dump(
            mode="json"
        ) != self.policy.model_dump(mode="json"):
            raise ExecutionControlError("Execution policy changed")
        if anchor is not None:
            from xymphony_api.plan_models import PlanExecutionRow

            plan = sql.get(PlanExecutionRow, anchor)
            if plan is not None and plan.status == "cancelled":
                raise ExecutionControlError("Plan was cancelled; no further dispatch is allowed")
        return row

    def _remaining(self, sql: Session, row: ExecutionBudgetRow) -> float:
        remaining = (row.deadline_at - _now(sql)).total_seconds()
        if remaining <= 0:
            raise ExecutionControlError("Execution deadline exceeded")
        return remaining

    def begin(self, turn_id: UUID) -> None:
        with self.factory.begin() as sql:
            self._check_scope(sql, turn_id)
            session = sql.get(SessionRow, self.context.session_id, with_for_update=True)
            version = sql.get(AgentVersionRow, self.context.agent_version_id)
            if (
                session is None
                or session.agent_version_id != self.context.agent_version_id
                or version is None
                or version.project_id != self.context.project_id
                or version_to_contract(version).intelligence != self.policy
            ):
                raise ExecutionControlError("Execution is not pinned to the supplied policy")
            if self.policy.execution.budget.estimated_cost_microunits is not None:
                raise ExecutionControlError(
                    "Cost limits require validated model pricing; unavailable for this strategy"
                )
            row = sql.get(ExecutionBudgetRow, turn_id)
            if row is None:
                sql.add(
                    ExecutionBudgetRow(
                        id=turn_id,
                        organization_id=self.context.organization_id,
                        project_id=self.context.project_id,
                        session_id=self.context.session_id,
                        agent_version_id=self.context.agent_version_id,
                        policy=self.policy.model_dump(mode="json"),
                        consumed={},
                        deadline_at=_now(sql)
                        + timedelta(seconds=self.policy.execution.budget.deadline_seconds),
                    )
                )
            else:
                self._row(sql, turn_id)

            sql.flush()
            if sql.get(ExecutionTurnLinkRow, turn_id) is None:
                sql.add(ExecutionTurnLinkRow(turn_id=turn_id, execution_id=turn_id))

    def _consume(self, row: ExecutionBudgetRow, amounts: dict[str, int]) -> None:
        limits = self.policy.execution.budget.model_dump()
        limits.update(
            plan_steps=self.policy.planning.max_steps, replans=self.policy.planning.max_replans
        )
        consumed = dict(row.consumed)
        for key, value in amounts.items():
            if value < 0 or key not in limits or consumed.get(key, 0) + value > limits[key]:
                raise ExecutionControlError(f"Aggregate {key} budget exceeded")
            consumed[key] = consumed.get(key, 0) + value
        row.consumed = consumed

    def reserve_model(
        self, turn_id: UUID, request_id: UUID, input_estimate: int, output_reserve: int
    ) -> float:
        with self.factory.begin() as sql:
            row = self._row(sql, turn_id)
            remaining = self._remaining(sql, row)
            if sql.get(ExecutionReservationRow, request_id) is not None:
                raise ExecutionControlError("Model dispatch already reserved; not replayed")
            amounts = {
                "model_calls": 1,
                "input_tokens": input_estimate,
                "output_tokens": output_reserve,
            }
            self._consume(row, amounts)
            sql.add(
                ExecutionReservationRow(
                    id=request_id,
                    execution_id=row.id,
                    kind="model",
                    reserved=amounts,
                    status="running",
                )
            )
            return remaining

    def settle_model(
        self, turn_id: UUID, request_id: UUID, output_estimate: int, completed: bool
    ) -> None:
        with self.factory.begin() as sql:
            row = self._row(sql, turn_id)
            reservation = sql.get(ExecutionReservationRow, request_id, with_for_update=True)
            if reservation is None or reservation.execution_id != row.id:
                raise ExecutionControlError("Model reservation scope mismatch")
            if reservation.status != "running":
                return
            if completed:
                if not 0 <= output_estimate <= reservation.reserved["output_tokens"]:
                    raise ExecutionControlError("Invalid output settlement")
                consumed = dict(row.consumed)
                consumed["output_tokens"] -= reservation.reserved["output_tokens"] - output_estimate
                row.consumed = consumed
            reservation.status = "completed" if completed else "uncertain"

    def permit_fallback(self, turn_id: UUID, rejected_request_id: UUID) -> bool:
        """Only a definitively rejected first model dispatch, before any action/output."""
        if not self.policy.models.fallbacks:
            return False
        with self.factory.begin() as sql:
            row = self._row(sql, turn_id)
            self._remaining(sql, row)
            reservation = sql.get(
                ExecutionReservationRow, rejected_request_id, with_for_update=True
            )
            if (
                reservation is None
                or reservation.execution_id != row.id
                or reservation.status != "uncertain"
                or reservation.kind != "model"
            ):
                return False
            reservations = list(
                sql.scalars(
                    select(ExecutionReservationRow).where(
                        ExecutionReservationRow.execution_id == row.id
                    )
                )
            )
            if (
                len(reservations) != 1
                or row.consumed.get("plan_steps", 0)
                or sql.scalar(
                    select(ToolInvocationRow.execution_id)
                    .where(ToolInvocationRow.execution_id == row.id)
                    .limit(1)
                )
                is not None
            ):
                return False
            # Retain every reservation/token debit. The next model must obtain a
            # new reservation under the same deadline and aggregate budget.
            reservation.status = "rejected"
            return True

    def begin_tool(self, turn_id: UUID, call: LLMToolCall, side_effect: str) -> None:
        try:
            canonical = json.dumps(
                json.loads(call.arguments), sort_keys=True, separators=(",", ":")
            )
        except (ValueError, RecursionError):
            canonical = call.arguments
        digest = hashlib.sha256(canonical.encode()).hexdigest()
        with self.factory.begin() as sql:
            row = self._row(sql, turn_id)
            intent = hashlib.sha256(
                f"{row.id}:{self.context.workflow_node_id}:{call.name}:{digest}".encode()
            ).hexdigest()
            self._remaining(sql, row)
            existing = sql.scalar(
                select(ToolInvocationRow).where(
                    ToolInvocationRow.execution_id == row.id,
                    (ToolInvocationRow.invocation_id == call.id)
                    | (ToolInvocationRow.idempotency_key == intent),
                )
            )
            if existing is not None:
                raise ExecutionControlError(
                    "Tool invocation already exists; it will not be replayed"
                )
            self._consume(row, {"tool_calls": 1})
            sql.add(
                ToolInvocationRow(
                    execution_id=row.id,
                    invocation_id=call.id,
                    step_id=self.context.workflow_node_id,
                    tool_name=call.name,
                    input_hash=digest,
                    idempotency_key=intent,
                    status="not_dispatched",
                    side_effect=side_effect,
                    result_metadata={},
                    attempt=1,
                    owner_generation=self.context.assignment_generation,
                )
            )

    def dispatch_tool(self, turn_id: UUID, invocation_id: str) -> float:
        with self.factory.begin() as sql:
            row = self._row(sql, turn_id)
            remaining = self._remaining(sql, row)
            receipt = sql.get(ToolInvocationRow, (row.id, invocation_id), with_for_update=True)
            if (
                receipt is None
                or receipt.status != "not_dispatched"
                or receipt.owner_generation != self.context.assignment_generation
            ):
                raise ExecutionControlError("Tool dispatch ownership lost")
            receipt.status, receipt.started_at = (
                "running",
                _now(sql),
            )
            return remaining

    def settle_tool(
        self, turn_id: UUID, call: LLMToolCall, result: ToolResult | None
    ) -> ToolResult | None:
        with self.factory.begin() as sql:
            row = self._row(sql, turn_id)
            receipt = sql.get(ToolInvocationRow, (row.id, call.id), with_for_update=True)
            if receipt is None or receipt.owner_generation != self.context.assignment_generation:
                raise ExecutionControlError("Tool settlement ownership lost")
            if receipt.status not in {"not_dispatched", "running"}:
                raise ExecutionControlError("Tool invocation is already settled")
            dispatched = receipt.status == "running"
            status = "uncertain" if dispatched else "cancelled_before_dispatch"
            metadata = {}
            if result is not None:
                handler_succeeded = result.success
                encoded = json.dumps(result.model_dump(mode="json"), ensure_ascii=False).encode()
                size = len(encoded)
                metadata = {
                    "result_bytes": size,
                    "result_hash": hashlib.sha256(encoded).hexdigest(),
                }
                if (
                    row.consumed.get("tool_result_bytes", 0) + size
                    > self.policy.execution.budget.tool_result_bytes
                ):
                    consumed = dict(row.consumed)
                    consumed["tool_result_bytes"] = self.policy.execution.budget.tool_result_bytes
                    row.consumed = consumed
                    result = ToolResult.failure_result(
                        tool_call_id=call.id,
                        tool_name=call.name,
                        error="Aggregate tool result size exceeded; result withheld.",
                        error_code=ToolErrorCode.OUTPUT_LIMIT,
                    )
                else:
                    self._consume(row, {"tool_result_bytes": size})
                status = (
                    "completed"
                    if handler_succeeded
                    else (
                        "uncertain"
                        if dispatched
                        and (
                            result.error_code in {ToolErrorCode.TIMEOUT, ToolErrorCode.CANCELLED}
                            or receipt.side_effect == "write"
                        )
                        else "failed_safely"
                    )
                )
                receipt.error_category = str(result.error_code) if result.error_code else None
            receipt.status, receipt.result_metadata = status, metadata
            receipt.ended_at = _now(sql)
            return result

    def reserve_operation(self, turn_id: UUID, key: str, kind: str) -> None:
        if kind not in {"plan_steps", "replans"} or len(key) > 256:
            raise ExecutionControlError("Invalid operation reservation")
        with self.factory.begin() as sql:
            row = self._row(sql, turn_id)
            self._remaining(sql, row)
            operation_id = uuid5(NAMESPACE_URL, f"xymphony:{row.id}:{kind}:{key}")
            existing = sql.get(ExecutionReservationRow, operation_id)
            if existing is not None:
                if existing.execution_id != row.id or existing.kind != kind:
                    raise ExecutionControlError("Operation scope mismatch")
                return
            self._consume(row, {kind: 1})
            sql.add(
                ExecutionReservationRow(
                    id=operation_id,
                    execution_id=row.id,
                    kind=kind,
                    reserved={kind: 1},
                    status="completed",
                )
            )
