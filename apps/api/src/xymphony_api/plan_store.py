"""Short fenced transactions for generated WorkflowEngine graphs and step intent."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.elements import ColumnElement

from xymphony_api.execution_control import PostgresExecutionControl
from xymphony_api.execution_models import ToolInvocationRow
from xymphony_api.plan_models import PlanExecutionRow, PlanRevisionRow, PlanStepRow
from xymphony_contracts.planning import Plan
from xymphony_contracts.workflow import WorkflowRun, WorkflowRunStatus
from xymphony_runtime.execution_control import ExecutionControlError
from xymphony_runtime.planning import PreparedPlan


class PostgresPlanRepository:
    def __init__(self, control: PostgresExecutionControl) -> None:
        self.control = control
        self.factory: sessionmaker[Session] = control.factory
        self.turn_id: UUID | None = None

    def _scope(self) -> tuple[ColumnElement[bool], ...]:
        context = self.control.context
        return (
            PlanExecutionRow.organization_id == context.organization_id,
            PlanExecutionRow.project_id == context.project_id,
            PlanExecutionRow.session_id == context.session_id,
            PlanExecutionRow.agent_version_id == context.agent_version_id,
            PlanExecutionRow.config_hash == context.config_hash,
        )

    def pending(self, turn_id: UUID, input_text: str) -> PreparedPlan | None:
        self.turn_id = turn_id
        with self.factory() as sql:
            row = sql.scalar(
                select(PlanExecutionRow)
                .where(
                    *self._scope(), PlanExecutionRow.status.in_(["paused", "running", "uncertain"])
                )
                .order_by(PlanExecutionRow.created_at.desc())
                .limit(1)
            )
            if row is None:
                return None
            if row.status != "paused":
                raise ExecutionControlError("Existing plan requires recovery review; not replayed")
            run = WorkflowRun.model_validate(row.checkpoint)
            if run.variables.get("input") != input_text:
                raise ExecutionControlError("Resume the original planned input or cancel its plan")
            return PreparedPlan(
                row.id, Plan.model_validate(row.definition), PostgresPlanRunStore(self, row.id)
            )

    def create(self, turn_id: UUID, input_text: str, definition: Plan) -> PreparedPlan:
        self.turn_id = turn_id
        now = datetime.now(UTC)
        context = self.control.context
        start = next(node.id for node in definition.graph.nodes if node.type.value == "start")
        run = WorkflowRun(
            id=turn_id,
            organization_id=context.organization_id,
            project_id=context.project_id,
            session_id=context.session_id,
            workflow_version_id=turn_id,
            status=WorkflowRunStatus.PAUSED,
            current_node_id=start,
            variables={"input": input_text, "last": input_text},
            created_at=now,
            updated_at=now,
        )
        with self.factory.begin() as sql:
            self.control._check_scope(sql, turn_id)
            row = PlanExecutionRow(
                id=turn_id,
                organization_id=context.organization_id,
                project_id=context.project_id,
                session_id=context.session_id,
                agent_version_id=context.agent_version_id,
                config_hash=context.config_hash,
                revision=1,
                definition=definition.model_dump(mode="json"),
                checkpoint=run.model_dump(mode="json"),
                status="paused",
            )
            sql.add(row)
            sql.flush()
            sql.add(PlanRevisionRow(plan_id=turn_id, revision=1, definition=row.definition))
        return PreparedPlan(turn_id, definition, PostgresPlanRunStore(self, turn_id))


class PostgresPlanRunStore:
    def __init__(self, repository: PostgresPlanRepository, plan_id: UUID) -> None:
        self.repository, self.plan_id = repository, plan_id

    def _row(self, sql: Session) -> PlanExecutionRow:
        row = sql.scalar(
            select(PlanExecutionRow)
            .where(PlanExecutionRow.id == self.plan_id, *self.repository._scope())
            .with_for_update()
        )
        if row is None or row.status == "cancelled":
            raise ExecutionControlError("Plan unavailable or cancelled")
        guard = self.repository.control.guard
        if guard:
            guard(sql)
        if self.repository.turn_id is None:
            raise ExecutionControlError("Plan has no admitted turn")
        self.repository.control._check_scope(sql, self.repository.turn_id)
        return row

    def active_run(self, session_id: UUID, workflow_version_id: UUID) -> WorkflowRun | None:
        if (
            session_id != self.repository.control.context.session_id
            or workflow_version_id != self.plan_id
        ):
            raise ExecutionControlError("Plan run scope mismatch")
        with self.repository.factory.begin() as sql:
            row = self._row(sql)
            if row.status != "paused":
                raise ExecutionControlError(
                    "Plan cannot automatically replay an active or failed step"
                )
            row.status = "running"
            return WorkflowRun.model_validate(row.checkpoint)

    def start_node(self, node_id: str) -> None:
        with self.repository.factory.begin() as sql:
            self._row(sql)
            step = sql.get(PlanStepRow, (self.plan_id, node_id), with_for_update=True)
            if step is not None and step.status in {"running", "uncertain", "completed"}:
                raise ExecutionControlError("Plan step may not be replayed")
            if step is None:
                sql.add(
                    PlanStepRow(plan_id=self.plan_id, step_id=node_id, status="running", attempt=1)
                )
            else:
                step.status = "running"
                step.attempt += 1

    def save(self, run: WorkflowRun) -> None:
        if run.id != self.plan_id or run.session_id != self.repository.control.context.session_id:
            raise ExecutionControlError("Plan checkpoint scope mismatch")
        with self.repository.factory.begin() as sql:
            row = self._row(sql)
            previous = WorkflowRun.model_validate(row.checkpoint)
            if not set(previous.completed_node_ids).issubset(run.completed_node_ids):
                raise ExecutionControlError("Completed plan steps cannot be removed")
            if len(run.model_dump_json().encode()) > 262144:
                raise ExecutionControlError("Plan checkpoint size exceeded")
            row.checkpoint, row.status, row.updated_at = (
                run.model_dump(mode="json"),
                run.status.value,
                run.updated_at,
            )
            for step in sql.scalars(select(PlanStepRow).where(PlanStepRow.plan_id == self.plan_id)):
                if step.step_id in run.completed_node_ids:
                    step.status = "completed"
                elif step.status == "running" and run.status in {
                    WorkflowRunStatus.FAILED,
                    WorkflowRunStatus.PAUSED,
                }:
                    # Interrupted dispatched work is never inferred to have stopped.
                    receipts = list(
                        sql.scalars(
                            select(ToolInvocationRow).where(
                                ToolInvocationRow.execution_id == self.plan_id,
                                ToolInvocationRow.step_id == step.step_id,
                            )
                        )
                    )
                    safe_failure = bool(receipts) and all(
                        receipt.status in {"failed_safely", "cancelled_before_dispatch"}
                        for receipt in receipts
                    )
                    step.status = "failed_safely" if safe_failure else "uncertain"
                    row.status = "failed" if safe_failure else "uncertain"
                step.updated_at = run.updated_at
