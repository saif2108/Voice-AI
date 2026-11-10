"""Staff and cookie-authenticated customer M6/M7 routes share domain services."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy.orm import Session

from xymphony_api.claims.contracts import ExpectedClaim
from xymphony_api.claims.evidence_files import MAX_BYTES, validate_file
from xymphony_api.claims.intake import SubmitIntake
from xymphony_api.claims.review import (
    ConfirmReview,
    EvidenceDecision,
    ReviewExpected,
    ReviewService,
    UploadEvidence,
)
from xymphony_api.claims.service import ClaimService
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError
from xymphony_api.routes.claims import service
from xymphony_api.routes.customer_claims import admission, customer

staff = APIRouter(prefix="/v1/projects/{project_id}/claims/{claim_id}", tags=["claim-review"])
public = APIRouter(prefix="/v1/customer/claim", tags=["customer-review"])
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


def customer_service(request: Request, sql: Session = Depends(get_db_session)) -> ClaimService:
    claims = customer(request, sql)
    if request.method == "GET":
        admission(request, "customer-read", str(claims.repo.customer.id))
    return claims


def customer_id(store: ClaimService) -> UUID:
    return store.repo.customer.claim_id  # type: ignore[attr-defined,no-any-return]


async def upload(
    request: Request,
    store: ClaimService,
    claim_id: UUID,
    key: str,
    requirement_id: str,
    expected_claim_revision: int,
    filename: str,
    replaces_id: UUID | None,
) -> dict[str, Any]:
    # Admit/authenticate before reading the stream, release authorization locks
    # before network I/O, then reauthorize inside the mutation transaction.
    store.repo.authorize()
    store.repo.claim(claim_id)
    store.sql.rollback()
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_BYTES:
            raise AppError(
                code="evidence_size_invalid", message="File exceeds 5 MiB", status_code=413
            )
        content.extend(chunk)
    data = bytes(content)
    name, media = validate_file(filename, request.headers.get("content-type", ""), data)
    body = UploadEvidence(
        requirement_id=requirement_id,
        expected_claim_revision=expected_claim_revision,
        replaces_id=replaces_id,
    )
    return ReviewService(store).upload(claim_id, body, key, name, media, data)


def download(store: ClaimService, claim_id: UUID, object_id: UUID, export: bool) -> Response:
    data, media = ReviewService(store).content(claim_id, object_id, export)
    # Bounded single buffered response. Authorization is rechecked in the content
    # transaction, so no reusable URL or streaming grant survives revocation.
    name = (
        "claim-summary.pdf"
        if export
        else "evidence"
        + {"application/pdf": ".pdf", "image/png": ".png", "image/jpeg": ".jpg"}[media]
    )
    return Response(
        data,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Referrer-Policy": "no-referrer",
        },
    )


@staff.get("/final-review")
def staff_review(
    claim_id: UUID, response: Response, store: ClaimService = Depends(service)
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return ReviewService(store).review(claim_id)


@public.get("/final-review")
def customer_review(
    response: Response, store: ClaimService = Depends(customer_service)
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    return ReviewService(store).review(customer_id(store))


@public.post("/confirm")
def confirm(
    body: ConfirmReview, key: Key, store: ClaimService = Depends(customer_service)
) -> dict[str, Any]:
    return ReviewService(store).confirm(customer_id(store), body, key)


@staff.post("/evidence")
async def staff_upload(
    request: Request,
    claim_id: UUID,
    key: Key,
    requirement_id: str = Query(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$"),
    expected_claim_revision: int = Query(ge=1),
    filename: str = Query(max_length=120),
    replaces_id: UUID | None = None,
    store: ClaimService = Depends(service),
) -> dict[str, Any]:
    return await upload(
        request,
        store,
        claim_id,
        key,
        requirement_id,
        expected_claim_revision,
        filename,
        replaces_id,
    )


@public.post("/evidence")
async def customer_upload(
    request: Request,
    key: Key,
    requirement_id: str = Query(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,63}$"),
    expected_claim_revision: int = Query(ge=1),
    filename: str = Query(max_length=120),
    replaces_id: UUID | None = None,
    store: ClaimService = Depends(customer_service),
) -> dict[str, Any]:
    return await upload(
        request,
        store,
        customer_id(store),
        key,
        requirement_id,
        expected_claim_revision,
        filename,
        replaces_id,
    )


@staff.post("/evidence/{evidence_id}/review")
def decide(
    claim_id: UUID,
    evidence_id: UUID,
    body: EvidenceDecision,
    key: Key,
    store: ClaimService = Depends(service),
) -> dict[str, Any]:
    return ReviewService(store).decide(claim_id, evidence_id, body, key)


@staff.post("/evidence/{evidence_id}/rescan")
def rescan(
    claim_id: UUID,
    evidence_id: UUID,
    body: ExpectedClaim,
    key: Key,
    store: ClaimService = Depends(service),
) -> dict[str, Any]:
    return ReviewService(store).rescan(claim_id, evidence_id, body, key)


@staff.get("/evidence/{evidence_id}/download")
def staff_evidence(
    claim_id: UUID, evidence_id: UUID, store: ClaimService = Depends(service)
) -> Response:
    return download(store, claim_id, evidence_id, False)


@public.get("/evidence/{evidence_id}/download")
def customer_evidence(
    evidence_id: UUID, store: ClaimService = Depends(customer_service)
) -> Response:
    return download(store, customer_id(store), evidence_id, False)


@staff.post("/exports")
def staff_export(
    claim_id: UUID, body: ReviewExpected, key: Key, store: ClaimService = Depends(service)
) -> dict[str, Any]:
    return ReviewService(store).request_export(claim_id, body, key)


@public.post("/exports")
def customer_export(
    body: ReviewExpected, key: Key, store: ClaimService = Depends(customer_service)
) -> dict[str, Any]:
    return ReviewService(store).request_export(customer_id(store), body, key)


@public.post("/submit")
def customer_submit(
    body: SubmitIntake,
    key: Key,
    store: ClaimService = Depends(customer_service),
) -> dict[str, Any]:
    from xymphony_api.claims.customer_access import CustomerClaimService
    from xymphony_api.claims.intake import CustomerIntake

    assert isinstance(store, CustomerClaimService)
    return CustomerIntake(store).submit(body, key)


@staff.get("/exports/{export_id}")
def staff_export_status(
    claim_id: UUID, export_id: UUID, store: ClaimService = Depends(service)
) -> dict[str, Any]:
    review = ReviewService(store)
    review.lock(claim_id)
    return review.export_view(review.export(claim_id, export_id))


@public.get("/exports/{export_id}")
def customer_export_status(
    export_id: UUID, store: ClaimService = Depends(customer_service)
) -> dict[str, Any]:
    review = ReviewService(store)
    claim_id = customer_id(store)
    review.lock(claim_id)
    return review.export_view(review.export(claim_id, export_id))


@staff.get("/exports/{export_id}/download")
def staff_pdf(claim_id: UUID, export_id: UUID, store: ClaimService = Depends(service)) -> Response:
    return download(store, claim_id, export_id, True)


@public.get("/exports/{export_id}/download")
def customer_pdf(export_id: UUID, store: ClaimService = Depends(customer_service)) -> Response:
    return download(store, customer_id(store), export_id, True)
