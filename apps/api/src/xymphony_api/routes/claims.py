"""Staff-authenticated intake API; no public customer access or live transport."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.claims.contracts import (
    AttemptCreate,
    AttemptTransition,
    AttemptView,
    ClaimSnapshot,
    ClaimStatus,
    ClaimTransition,
    ClaimView,
    ExpectedClaim,
    FieldMutation,
    FieldUpdate,
    FormSchema,
    FormView,
    MutationResult,
    OperationView,
    Progress,
    RecoverStaleAttempt,
    Registration,
)
from xymphony_api.claims.service import ClaimService
from xymphony_api.deps import get_db_session

router = APIRouter(
    prefix="/v1/projects/{project_id}",
    tags=["claims"],
    dependencies=[Depends(require_project_access)],
)
RequestKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


def service(
    project_id: UUID,
    actor_id: UUID = Depends(current_user_id),
    sql: Session = Depends(get_db_session),
) -> ClaimService:
    return ClaimService(sql, project_id, actor_id)


@router.post("/claims", response_model=MutationResult, status_code=201)
def register_claim(
    body: Registration, key: RequestKey, store: ClaimService = Depends(service)
) -> MutationResult:
    return store.register(body, key)


@router.get("/claims", response_model=list[ClaimView])
def list_claims(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    store: ClaimService = Depends(service),
    q: str | None = Query(default=None, max_length=200),
    status: ClaimStatus | None = Query(default=None),
    claim_type: str | None = Query(default=None, min_length=1, max_length=64),
) -> list[ClaimView]:
    return store.list_claims(limit, offset, q=q, status=status, claim_type=claim_type)


@router.get("/claims/{claim_id}", response_model=ClaimSnapshot)
def get_claim(claim_id: UUID, store: ClaimService = Depends(service)) -> ClaimSnapshot:
    return store.get(claim_id)


@router.get("/claims/{claim_id}/form", response_model=FormView)
def get_form(claim_id: UUID, store: ClaimService = Depends(service)) -> FormView:
    return store.get(claim_id).form


@router.get("/claims/{claim_id}/progress", response_model=Progress)
def get_progress(claim_id: UUID, store: ClaimService = Depends(service)) -> Progress:
    return store.get(claim_id).form.progress


@router.get("/claim-form-schemas/{schema_id}", response_model=FormSchema)
def get_schema(schema_id: UUID, store: ClaimService = Depends(service)) -> FormSchema:
    return store.schema(schema_id)


@router.patch("/claims/{claim_id}/form/fields/{field_id}", response_model=MutationResult)
def update_field(
    claim_id: UUID,
    field_id: str,
    body: FieldUpdate,
    key: RequestKey,
    store: ClaimService = Depends(service),
) -> MutationResult:
    return store.mutate_field(claim_id, field_id, body, key, body.action)


@router.post("/claims/{claim_id}/form/fields/{field_id}/confirm", response_model=MutationResult)
def confirm_field(
    claim_id: UUID,
    field_id: str,
    body: FieldMutation,
    key: RequestKey,
    store: ClaimService = Depends(service),
) -> MutationResult:
    return store.mutate_field(claim_id, field_id, body, key, "confirmed")


@router.post(
    "/claims/{claim_id}/form/fields/{field_id}/not-applicable", response_model=MutationResult
)
def not_applicable(
    claim_id: UUID,
    field_id: str,
    body: FieldMutation,
    key: RequestKey,
    store: ClaimService = Depends(service),
) -> MutationResult:
    return store.mutate_field(claim_id, field_id, body, key, "marked_not_applicable")


@router.post("/claims/{claim_id}/transitions", response_model=MutationResult)
def transition_claim(
    claim_id: UUID, body: ClaimTransition, key: RequestKey, store: ClaimService = Depends(service)
) -> MutationResult:
    return store.transition(claim_id, body, key)


@router.post("/claims/{claim_id}/reopen", response_model=MutationResult)
def reopen_claim(
    claim_id: UUID, body: ExpectedClaim, key: RequestKey, store: ClaimService = Depends(service)
) -> MutationResult:
    return store.reopen(claim_id, body, key)


@router.post("/claims/{claim_id}/sessions", response_model=MutationResult, status_code=201)
def create_attempt(
    claim_id: UUID, body: AttemptCreate, key: RequestKey, store: ClaimService = Depends(service)
) -> MutationResult:
    return store.create_attempt(claim_id, body, key)


@router.get("/claims/{claim_id}/sessions", response_model=list[AttemptView])
def list_attempts(
    claim_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    store: ClaimService = Depends(service),
) -> list[AttemptView]:
    return store.attempts(claim_id, limit, offset)


@router.post(
    "/claims/{claim_id}/sessions/{claim_session_id}/transitions", response_model=MutationResult
)
def transition_attempt(
    claim_id: UUID,
    claim_session_id: UUID,
    body: AttemptTransition,
    key: RequestKey,
    store: ClaimService = Depends(service),
) -> MutationResult:
    return store.transition_attempt(claim_id, claim_session_id, body, key)


@router.post(
    "/claims/{claim_id}/sessions/{claim_session_id}/recover-failed-runtime",
    response_model=MutationResult,
)
def recover_failed_runtime(
    claim_id: UUID,
    claim_session_id: UUID,
    body: RecoverStaleAttempt,
    key: RequestKey,
    store: ClaimService = Depends(service),
) -> MutationResult:
    """Resolve only a stale context-budget failure with persisted uncertain evidence."""
    return store.recover_stale_failed_attempt(claim_id, claim_session_id, body, key)


@router.get("/claims/{claim_id}/sessions/{claim_session_id}", response_model=AttemptView)
def get_attempt(
    claim_id: UUID, claim_session_id: UUID, store: ClaimService = Depends(service)
) -> AttemptView:
    return store.get_attempt(claim_id, claim_session_id)


@router.get("/claims/{claim_id}/operations", response_model=list[OperationView])
def list_operations(
    claim_id: UUID,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    store: ClaimService = Depends(service),
) -> list[OperationView]:
    return store.operations(claim_id, limit, offset)


@router.get("/claims/{claim_id}/operations/{operation_id}", response_model=MutationResult)
def get_operation(
    claim_id: UUID, operation_id: UUID, store: ClaimService = Depends(service)
) -> MutationResult:
    return store.operation(claim_id, operation_id)
