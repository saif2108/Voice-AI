"""Resumable evaluation cases over the real runtime and durable turn receipts."""

import asyncio
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from xymphony_api.errors import AppError
from xymphony_api.evaluation import DeterministicGrader, EvaluationService
from xymphony_api.evaluation_scenarios import execute_scenario
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.models import EvaluationCaseRow, EvaluationResultRow, EvaluationRunRow, SessionRow
from xymphony_api.schemas import SessionCreateRequest
from xymphony_api.services import SessionService
from xymphony_api.text_turn import run_text_turn
from xymphony_contracts.enums import Channel


async def execute_evaluation(factory: sessionmaker[Session], job: JobRow) -> None:
    def guard(sql: Session) -> None:
        JobLedger.assert_owner(sql, job)

    async def dispatch_guard() -> None:
        def check() -> None:
            with factory.begin() as sql:
                guard(sql)

        await asyncio.to_thread(check)

    run_id = UUID(job.payload["run_id"])
    with factory() as sql:
        run = sql.get(EvaluationRunRow, run_id)
        if (
            run is None
            or run.project_id != job.project_id
            or run.organization_id != job.organization_id
        ):
            raise ValueError("evaluation scope mismatch")
        guard(sql)
        run.status = "running"
        sql.commit()
        for case_id in [UUID(value) for value in job.payload["case_ids"]]:
            guard(sql)
            if (
                sql.scalar(
                    select(EvaluationResultRow.id).where(
                        EvaluationResultRow.run_id == run_id,
                        EvaluationResultRow.case_id == case_id,
                    )
                )
                is not None
            ):
                sql.commit()
                continue
            case = sql.get(EvaluationCaseRow, case_id)
            if (
                case is None
                or case.dataset_id != run.dataset_id
                or case.project_id != job.project_id
            ):
                raise ValueError("evaluation case scope mismatch")
            owned_job = JobLedger.assert_owner(sql, job)
            checkpoint = dict(owned_job.checkpoint)
            if checkpoint.get("case_id") == str(case_id):
                session_id = UUID(checkpoint["session_id"])
            else:
                session = SessionService(sql).create_session(
                    job.project_id,
                    SessionCreateRequest(
                        agent_id=run.agent_id,
                        agent_version_id=run.agent_version_id,
                        workflow_version_id=run.workflow_version_id,
                        channel=Channel.PUBLIC_API,
                    ),
                )
                session_id = session.id
                session_row = sql.get(SessionRow, session_id)
                if session_row is None:
                    raise RuntimeError("evaluation session was not persisted")
                session_row.deployment_id = run.deployment_id
                owned_job.checkpoint = {
                    "case_id": str(case_id),
                    "session_id": str(session_id),
                    "trace_id": uuid4().hex,
                }
            input_text, expected, grader = case.input_text, case.expected, case.grader
            sql.commit()
            actual = None
            score, passed, error_code = 0.0, False, None
            details: dict[str, Any] = {}
            trace_id = str(owned_job.checkpoint.get("trace_id", uuid4().hex))
            try:
                if grader == "scenario":
                    actual, score, passed, details = await execute_scenario(
                        sql,
                        job=job,
                        run=run,
                        case=case,
                        session_id=session_id,
                        trace_id=trace_id,
                        guard=guard,
                        dispatch_guard=dispatch_guard,
                        turn=run_text_turn,
                    )
                else:
                    actual = await run_text_turn(
                        sql,
                        project_id=job.project_id,
                        session_id=session_id,
                        content=input_text,
                        trace_id=trace_id,
                        idempotency_key=f"evaluation:{run_id}:{case_id}",
                        guard=guard,
                        execution_guard=dispatch_guard,
                    )
                    grade = DeterministicGrader(grader).grade(
                        actual, expected, EvaluationService(sql)._tool_exchanges(session_id)
                    )
                    score, passed, details = grade.score, grade.passed, grade.details
            except Exception as exc:
                sql.rollback()
                error_code = exc.code if isinstance(exc, AppError) else type(exc).__name__
                details = {"error": error_code}
            guard(sql)
            sql.add(
                EvaluationResultRow(
                    run_id=run_id,
                    case_id=case_id,
                    project_id=job.project_id,
                    session_id=session_id,
                    trace_id=trace_id,
                    actual_text=actual,
                    score=score,
                    passed=passed,
                    grader=grader,
                    expected=expected,
                    details=details,
                    error_code=error_code,
                )
            )
            owned_job = JobLedger.assert_owner(sql, job)
            owned_job.checkpoint = {}
            sql.commit()
        guard(sql)
        results = list(
            sql.scalars(select(EvaluationResultRow).where(EvaluationResultRow.run_id == run_id))
        )
        sql.refresh(run, with_for_update=True)
        run.passed = sum(result.passed for result in results)
        run.errors = sum(result.error_code is not None for result in results)
        run.failed = len(results) - run.passed - run.errors
        run.status = "failed" if run.errors else "completed"
        run.ended_at = sql.execute(select(func.clock_timestamp())).scalar_one()
        completed_job = JobLedger.assert_owner(sql, job)
        completed_job.status = "completed"
        completed_job.finished_at = run.ended_at
        sql.commit()
