"""Project-scoped deterministic evaluation APIs."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session as SqlSession

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.evaluation import (
    CaseCreate,
    CaseView,
    DatasetCreate,
    DatasetView,
    EvaluationService,
    ResultView,
    RunCreate,
    RunView,
)
from xymphony_api.models import EvaluationDatasetRow

router = APIRouter(
    prefix="/v1/projects/{project_id}/evaluations",
    tags=["evaluations"],
    dependencies=[Depends(require_project_access)],
)


class DatasetList(BaseModel):
    items: list[DatasetView]


class CaseList(BaseModel):
    items: list[CaseView]


class RunList(BaseModel):
    items: list[RunView]


class ResultList(BaseModel):
    items: list[ResultView]


@router.post("/datasets", response_model=DatasetView, status_code=status.HTTP_201_CREATED)
def create_dataset(
    project_id: UUID,
    body: DatasetCreate,
    sql: SqlSession = Depends(get_db_session),
    user_id: UUID = Depends(current_user_id),
) -> DatasetView:
    return DatasetView.model_validate(
        EvaluationService(sql).create_dataset(project_id, body, created_by=user_id)
    )


@router.get("/datasets", response_model=DatasetList)
def list_datasets(project_id: UUID, sql: SqlSession = Depends(get_db_session)) -> DatasetList:
    rows = sql.scalars(
        select(EvaluationDatasetRow)
        .where(EvaluationDatasetRow.project_id == project_id)
        .order_by(EvaluationDatasetRow.created_at.desc())
        .limit(100)
    ).all()
    return DatasetList(items=[DatasetView.model_validate(row) for row in rows])


@router.get("/datasets/{dataset_id}", response_model=DatasetView)
def get_dataset(
    project_id: UUID, dataset_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> DatasetView:
    return DatasetView.model_validate(EvaluationService(sql).dataset(project_id, dataset_id))


@router.post(
    "/datasets/{dataset_id}/cases",
    response_model=CaseView,
    status_code=status.HTTP_201_CREATED,
)
def add_case(
    project_id: UUID,
    dataset_id: UUID,
    body: CaseCreate,
    sql: SqlSession = Depends(get_db_session),
) -> CaseView:
    return CaseView.model_validate(EvaluationService(sql).add_case(project_id, dataset_id, body))


@router.get("/datasets/{dataset_id}/cases", response_model=CaseList)
def list_cases(
    project_id: UUID, dataset_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> CaseList:
    return CaseList(
        items=[
            CaseView.model_validate(row)
            for row in EvaluationService(sql).cases(project_id, dataset_id)
        ]
    )


@router.post("/datasets/{dataset_id}/runs", response_model=RunView)
async def run_evaluation(
    project_id: UUID,
    dataset_id: UUID,
    body: RunCreate,
    sql: SqlSession = Depends(get_db_session),
) -> RunView:
    return RunView.model_validate(
        await EvaluationService(sql).execute(project_id, dataset_id, body)
    )


@router.get("/datasets/{dataset_id}/runs", response_model=RunList)
def list_runs(
    project_id: UUID, dataset_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> RunList:
    return RunList(
        items=[
            RunView.model_validate(row)
            for row in EvaluationService(sql).runs(project_id, dataset_id)
        ]
    )


@router.get("/runs/{run_id}", response_model=RunView)
def get_run(project_id: UUID, run_id: UUID, sql: SqlSession = Depends(get_db_session)) -> RunView:
    return RunView.model_validate(EvaluationService(sql).run(project_id, run_id))


@router.get("/runs/{run_id}/results", response_model=ResultList)
def list_results(
    project_id: UUID, run_id: UUID, sql: SqlSession = Depends(get_db_session)
) -> ResultList:
    return ResultList(
        items=[
            ResultView.model_validate(row)
            for row in EvaluationService(sql).results(project_id, run_id)
        ]
    )
