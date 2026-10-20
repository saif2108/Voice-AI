"""Dedicated cookie-authenticated customer surface. No staff credentials issued."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy.orm import Session

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.contracts import Contract, FieldMutation, FieldUpdate, utcnow
from xymphony_api.claims.customer_access import (
    CustomerClaimService,
    admit,
    authenticate,
    check_csrf,
    exchange,
)
from xymphony_api.claims.streams import reserve, stream
from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError

router = APIRouter(prefix="/v1/customer", tags=["customer-claims"])
COOKIE = "xymphony_claim_session"
CSRF = "xymphony_claim_csrf"
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


class Exchange(Contract):
    token: str = Field(min_length=40, max_length=128, repr=False)


class Attest(FieldMutation):
    field_id: str = Field(min_length=1, max_length=64)
    text_version: str = Field(pattern="^customer-accuracy-v1$")


def origin(request: Request) -> AccessSettings:
    settings = AccessSettings()
    settings.require()
    if request.method not in {"GET", "HEAD"} and request.headers.get(
        "origin"
    ) != settings.customer_public_origin.rstrip("/"):
        raise AppError(
            code="customer_origin_invalid",
            message="Request origin is not permitted",
            status_code=403,
        )
    return settings


def admission(request: Request, purpose: str, subject: str | None = None) -> None:
    settings = AccessSettings()
    # Separate transaction: failed exchange attempts must still consume admission.
    factory = get_session_factory(get_settings())
    with factory.begin() as sql:
        admit(
            sql,
            purpose,
            request.client.host if request.client else "unknown",
            settings.customer_ip_requests_per_minute,
        )
        if subject is not None:
            admit(sql, purpose + "-principal", subject, settings.customer_requests_per_minute)


def customer(request: Request, sql: Session) -> CustomerClaimService:
    origin(request)
    service = CustomerClaimService(sql, request.cookies.get(COOKIE, ""))
    if request.method not in {"GET", "HEAD"}:
        check_csrf(service.repo.customer, request.headers.get("x-csrf-token", ""))
        if request.url.path != "/v1/customer/access/logout" and request.headers.get(
            "x-claim-context"
        ) != str(service.repo.customer.claim_id):
            raise AppError(
                code="claim_context_changed",
                message="Claim access changed in another tab; reload before saving",
                status_code=409,
            )
        admission(request, "customer-write", str(service.repo.customer.id))
    return service


@router.post("/access/exchange")
def access_exchange(
    body: Exchange, request: Request, response: Response, sql: Session = Depends(get_db_session)
) -> dict[str, bool]:
    settings = origin(request)
    from xymphony_api.claims.customer_access import secret_digest

    admission(request, "exchange", secret_digest(body.token))
    secret, csrf = exchange(sql, body.token, settings)
    from sqlalchemy import select

    from xymphony_api.claims.access_models import CustomerSessionRow

    previous = sql.scalar(
        select(CustomerSessionRow).where(
            CustomerSessionRow.secret_hash == secret_digest(request.cookies.get(COOKIE, ""))
        )
    )
    if previous is not None:
        previous.revoked_at = utcnow()
    response.set_cookie(
        COOKIE,
        secret,
        max_age=settings.customer_session_seconds,
        httponly=True,
        secure=settings.customer_cookie_secure,
        samesite="strict",
        path="/v1/customer",
    )
    response.set_cookie(
        CSRF,
        csrf,
        max_age=settings.customer_session_seconds,
        secure=settings.customer_cookie_secure,
        samesite="strict",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return {"authenticated": True}


@router.get("/claim")
def get_claim(
    request: Request, response: Response, sql: Session = Depends(get_db_session)
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    service = customer(request, sql)
    admission(request, "customer-read", str(service.repo.customer.id))
    return service.snapshot()


@router.patch("/claim/form/fields/{field_id}")
def edit(
    field_id: str,
    body: FieldUpdate,
    key: Key,
    request: Request,
    sql: Session = Depends(get_db_session),
) -> dict[str, Any]:
    return customer(request, sql).mutate(field_id, body, key, body.action)


@router.post("/claim/form/fields/{field_id}/not-applicable")
def not_applicable(
    field_id: str,
    body: FieldMutation,
    key: Key,
    request: Request,
    sql: Session = Depends(get_db_session),
) -> dict[str, Any]:
    return customer(request, sql).mutate(field_id, body, key, "marked_not_applicable")


@router.post("/claim/attestations")
def attest(
    body: Attest, key: Key, request: Request, sql: Session = Depends(get_db_session)
) -> dict[str, Any]:
    return customer(request, sql).mutate(body.field_id, body, key, "attested")


@router.post("/access/logout", status_code=204)
def logout(request: Request, response: Response, sql: Session = Depends(get_db_session)) -> None:
    service = customer(request, sql)
    service.repo.customer.revoked_at = utcnow()
    response.delete_cookie(COOKIE, path="/v1/customer")
    response.delete_cookie(CSRF, path="/")


@router.post("/access/recovery", status_code=202)
def recovery(request: Request) -> dict[str, str]:
    origin(request)
    admission(request, "recovery")
    # No anonymous destination lookup or sending: staff must re-establish authority.
    return {"message": "Contact your claims operator to request a new access link."}


@router.get("/claim/events")
def events(request: Request, after: int = 0) -> StreamingResponse:
    settings = origin(request)
    raw = request.headers.get("last-event-id", str(after))
    if not raw.isdecimal() or len(raw) > 16:
        raise AppError(code="claim_cursor_invalid", message="Invalid event cursor", status_code=422)
    factory = get_session_factory(get_settings())
    secret = request.cookies.get(COOKIE, "")
    with factory.begin() as sql:
        principal = authenticate(sql, secret)
        claim_id, project_id = principal.claim_id, principal.project_id
    connection = reserve(factory, settings, claim_id, project_id, None, secret)
    return StreamingResponse(
        stream(factory, settings, connection, claim_id, project_id, int(raw), secret=secret),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
