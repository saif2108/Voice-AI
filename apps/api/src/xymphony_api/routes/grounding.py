from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from xymphony_api.auth import require_project_access
from xymphony_api.deps import get_db_session
from xymphony_api.errors import NotFoundError
from xymphony_api.grounding import PostgresGroundingRepository
from xymphony_api.knowledge_models import GroundingManifestRow
from xymphony_api.models import ContextSnapshotRow, SessionRow
from xymphony_contracts.grounding import GroundingManifest
from xymphony_runtime.context import RuntimeContext

router = APIRouter(
    prefix="/v1/projects/{project_id}",
    tags=["grounding"],
    dependencies=[Depends(require_project_access)],
)


@router.get("/sessions/{session_id}/grounding")
def inspect_grounding(
    project_id: UUID,
    session_id: UUID,
    offset: int = Query(0, ge=0),
    sql: Session = Depends(get_db_session),
) -> dict[str, object]:
    if (
        sql.scalar(
            select(SessionRow.id).where(
                SessionRow.id == session_id, SessionRow.project_id == project_id
            )
        )
        is None
    ):
        raise NotFoundError("Session not found")
    rows = sql.execute(
        select(ContextSnapshotRow, GroundingManifestRow)
        .join(GroundingManifestRow, GroundingManifestRow.request_id == ContextSnapshotRow.id)
        .where(
            ContextSnapshotRow.project_id == project_id, ContextSnapshotRow.session_id == session_id
        )
        .order_by(ContextSnapshotRow.created_at.desc(), ContextSnapshotRow.id.desc())
        .offset(offset)
        .limit(21)
    ).all()
    return {
        "items": [
            {
                "request_id": context.id,
                "turn_id": context.turn_id,
                "manifest": GroundingManifest.model_validate(row.manifest),
            }
            for context, row in rows[:20]
        ],
        "next_offset": offset + 20 if len(rows) > 20 else None,
    }


@router.get("/grounding/{request_id}/sources/{chunk_id}")
def source_content(
    project_id: UUID, request_id: UUID, chunk_id: UUID, sql: Session = Depends(get_db_session)
) -> dict[str, object]:
    request = sql.scalar(
        select(ContextSnapshotRow).where(
            ContextSnapshotRow.id == request_id, ContextSnapshotRow.project_id == project_id
        )
    )
    row = sql.get(GroundingManifestRow, request_id) if request else None
    if request is None or row is None:
        raise NotFoundError("Grounding request not found")
    source = next(
        (
            s
            for s in GroundingManifest.model_validate(row.manifest).sources
            if s.chunk_id == chunk_id
        ),
        None,
    )
    session = sql.get(SessionRow, request.session_id)
    if source is None or session is None:
        raise NotFoundError("Passage not available to this request")
    context = RuntimeContext(
        session_id=session.id,
        organization_id=session.organization_id,
        project_id=session.project_id,
        agent_id=session.agent_id,
        agent_version_id=session.agent_version_id,
        config_hash=session.config_hash,
    )
    # Revalidate SQL scope, generation, hash and span at inspection time too.
    from xymphony_api.config import get_settings
    from xymphony_api.db import get_session_factory

    repository = PostgresGroundingRepository(get_session_factory(get_settings()))
    verified = repository._verify(sql, context, source)
    return {"source": source, "content": verified.content[source.start : source.end]}
