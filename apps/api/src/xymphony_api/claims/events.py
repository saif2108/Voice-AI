"""Transactional metadata invalidation. Stream locks are always acquired last."""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, event, inspect, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from xymphony_api.claims.access_models import ClaimEventRow, ClaimStreamRow, CustomerAttestationRow
from xymphony_api.claims.contracts import utcnow
from xymphony_api.claims.models import ClaimFormRow, ClaimRequestRow, ClaimSchemaRow


def watermark(sql: Session, claim_id: UUID) -> int:
    return (
        sql.scalar(select(ClaimStreamRow.sequence).where(ClaimStreamRow.claim_id == claim_id)) or 0
    )


def append_change(
    sql: Session,
    claim_id: UUID,
    project_id: UUID,
    fields: tuple[str, ...] = (),
    *,
    category: str = "claim",
) -> None:
    sql.flush()

    claim = sql.get(ClaimRequestRow, claim_id)
    form = sql.scalar(select(ClaimFormRow).where(ClaimFormRow.claim_id == claim_id))
    if claim is None or form is None or claim.project_id != project_id:
        raise ValueError("Invalid claim event scope")
    schema = sql.get(ClaimSchemaRow, claim.schema_id)
    assert schema is not None
    # Proof invalidation shares the domain transaction, including transitive changes.
    if fields:
        for proof in sql.scalars(
            select(CustomerAttestationRow).where(
                CustomerAttestationRow.claim_id == claim_id,
                CustomerAttestationRow.field_id.in_(fields),
                CustomerAttestationRow.invalidated_at.is_(None),
            )
        ):
            proof.invalidated_at = utcnow()
    sql.execute(
        insert(ClaimStreamRow)
        .values(claim_id=claim_id, project_id=project_id, sequence=0)
        .on_conflict_do_nothing()
    )
    stream = sql.scalar(
        select(ClaimStreamRow)
        .where(ClaimStreamRow.claim_id == claim_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert stream is not None
    stream.sequence += 1
    event_id = uuid4()
    now = utcnow()
    payload: dict[str, Any] = dict(
        type="ClaimChanged",
        event_contract_version=1,
        event_id=str(event_id),
        sequence=stream.sequence,
        claim_id=str(claim_id),
        claim_revision=claim.revision,
        form_revision=form.revision,
        schema_id=str(schema.id),
        schema_version=schema.version,
        changed_field_ids=list(fields),
        changes=[category, "progress"] if fields else [category],
        at=now.isoformat(),
    )
    sql.add(
        ClaimEventRow(
            id=event_id,
            claim_id=claim_id,
            project_id=project_id,
            sequence=stream.sequence,
            payload=payload,
            created_at=now,
        )
    )
    from xymphony_api.claims.access_config import AccessSettings

    sql.execute(
        delete(ClaimEventRow).where(
            ClaimEventRow.claim_id == claim_id,
            ClaimEventRow.created_at
            < now - timedelta(seconds=AccessSettings().claim_event_retention_seconds),
        )
    )
    sql.flush()


@event.listens_for(Session, "before_flush")
def remember_calls(sql: Session, context: Any, instances: Any) -> None:
    """Remember changes even when an intermediate domain flush clears history."""
    from xymphony_api.telephony.models import CallRequestRow

    calls = [
        row
        for row in list(sql.new) + list(sql.dirty)
        if isinstance(row, CallRequestRow)
        and (row in sql.new or inspect(row).attrs.revision.history.has_changes())
    ]
    for row in calls:
        sql.info.setdefault("claim_call_invalidations", {})[id(row)] = row


@event.listens_for(Session, "after_rollback")
def forget_calls(sql: Session) -> None:
    sql.info.pop("claim_call_invalidations", None)


@event.listens_for(Session, "before_commit")
def call_invalidations(sql: Session) -> None:
    """Acquire stream rows after domain locks; publication shares the commit."""
    sql.flush()
    calls = sql.info.pop("claim_call_invalidations", {}).values()
    for row in calls:
        append_change(sql, row.claim_id, row.project_id, category="call")
