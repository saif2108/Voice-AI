"""Dedicated cookie-authenticated customer surface. No staff credentials issued."""

from typing import Annotated, Any
from uuid import UUID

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
from xymphony_api.claims.intake import NewConversation
from xymphony_api.claims.streams import reserve, stream
from xymphony_api.config import Settings, get_settings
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


class CustomerVoiceStart(Contract):
    connection_id: UUID


class CustomerVoiceStop(Contract):
    room_name: str | None = Field(default=None, min_length=1, max_length=256)


@router.post("/claim/voice-new")
def customer_voice_new(
    body: NewConversation,
    request: Request,
    response: Response,
    sql: Session = Depends(get_db_session),
) -> dict[str, str]:
    from xymphony_api.claims.intake import CustomerIntake

    response.headers["Cache-Control"] = "no-store, private"
    return CustomerIntake(customer(request, sql)).new_conversation(body)


@router.post("/claim/voice-token")
def customer_voice_token(
    body: CustomerVoiceStart,
    request: Request,
    response: Response,
    sql: Session = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    from xymphony_api.claims.intake import CustomerIntake
    from xymphony_api.routes.sessions import VoiceConnectionRequest, start_session_voice
    from xymphony_api.services import SessionService
    from xymphony_api.voice_policy import VoicePolicy

    claims = customer(request, sql)
    # Admission before any persistent session creation; never probe providers.
    if not VoicePolicy(settings.voice_enabled, settings.livekit_configured).allowed:
        raise AppError(
            code="livekit_not_configured",
            message="Browser voice is disabled or unavailable",
            status_code=503,
        )
    runtime = CustomerIntake(claims).prepare(body.connection_id)
    credentials = start_session_voice(
        claims.repo.project_id,
        runtime.id,
        SessionService(sql),
        settings,
        VoiceConnectionRequest(connection_id=body.connection_id),
    )
    response.headers["Cache-Control"] = "no-store"
    return {**credentials.model_dump(mode="json"), "session_id": str(runtime.id)}


@router.get("/claim/voice")
def customer_voice_status(
    request: Request, response: Response, sql: Session = Depends(get_db_session)
) -> dict[str, Any]:
    from xymphony_api.claims.intake import CustomerIntake, customer_voice_valid, voice_settling

    response.headers["Cache-Control"] = "no-store, private"

    claims = customer(request, sql)
    admission(request, "customer-read", str(claims.repo.customer.id))
    intake = CustomerIntake(claims)
    receipt = intake.current()
    if receipt and receipt.customer_session_id != claims.repo.customer.id:
        from xymphony_api.models import SessionRow

        previous = sql.get(SessionRow, UUID(receipt.result["runtime_session_id"]))
        if (
            previous is not None
            and previous.project_id == claims.repo.project_id
            and previous.status == "completed"
            and not customer_voice_valid(sql, previous.id)
        ):
            # Expose only this authorized claim's settled history. Ownership is
            # recovered by the existing explicit, CSRF-protected voice-new POST.
            return {
                "session_id": str(previous.id),
                "status": "completed",
                "settled": not voice_settling(sql, claims.repo.customer.claim_id),
            }
        return {"session_id": None, "status": "recovery_required"}
    runtime = intake.runtime()
    return {
        "session_id": str(runtime.id) if runtime else None,
        "status": runtime.status if runtime else "ready",
        "settled": not voice_settling(sql, claims.repo.customer.claim_id),
    }


@router.get("/claim/voice/messages")
def customer_voice_messages(
    request: Request, response: Response, sql: Session = Depends(get_db_session)
) -> dict[str, Any]:
    from sqlalchemy import select

    from xymphony_api.claims.intake import CustomerIntake, customer_voice_runtime_ids
    from xymphony_api.claims.models import ClaimSessionRow
    from xymphony_api.mapping import message_to_contract
    from xymphony_api.models import ConversationMessageRow, SessionRow

    response.headers["Cache-Control"] = "no-store, private"

    claims = customer(request, sql)
    admission(request, "customer-read", str(claims.repo.customer.id))
    intake = CustomerIntake(claims)
    receipt = intake.current()
    if receipt and receipt.customer_session_id != claims.repo.customer.id:
        return {"items": []}
    runtime = intake.runtime()
    if runtime is None:
        return {"items": []}
    # Keep visible transcript history aligned with the model context: only runtime
    # sessions explicitly issued to this authenticated customer session are shown.
    runtime_ids = customer_voice_runtime_ids(
        sql,
        claims.repo.customer.id,
        claims.repo.customer.claim_id,
        claims.repo.project_id,
    )
    if not runtime_ids:
        return {"items": []}
    rows = sql.scalars(
        select(ConversationMessageRow)
        .join(
            ClaimSessionRow, ClaimSessionRow.runtime_session_id == ConversationMessageRow.session_id
        )
        .join(SessionRow, SessionRow.id == ConversationMessageRow.session_id)
        .where(
            ConversationMessageRow.session_id.in_(runtime_ids),
            ClaimSessionRow.claim_id == claims.repo.customer.claim_id,
            ClaimSessionRow.project_id == claims.repo.project_id,
            SessionRow.project_id == claims.repo.project_id,
            ConversationMessageRow.organization_id == SessionRow.organization_id,
        )
        .order_by(ConversationMessageRow.created_at.desc(), ConversationMessageRow.sequence.desc())
        .limit(200)
    ).all()
    items = [message_to_contract(row) for row in reversed(rows)]
    return {
        "items": [
            {
                "role": item.role.value,
                "content": "".join(
                    str(part.payload["text"])
                    for part in item.parts
                    if part.type == "text" and isinstance(part.payload.get("text"), str)
                ),
            }
            for item in items
            if item.role.value in {"user", "assistant"}
        ]
    }


@router.post("/claim/voice-stop")
def customer_voice_stop(
    body: CustomerVoiceStop,
    request: Request,
    sql: Session = Depends(get_db_session),
) -> dict[str, Any]:
    from xymphony_api.claims.intake import CustomerIntake
    from xymphony_api.services import SessionService

    claims = customer(request, sql)
    runtime = CustomerIntake(claims).runtime()
    if runtime is not None and runtime.status not in {"completed", "failed", "terminated"}:
        if body.room_name is None:
            raise AppError(
                code="voice_room_required", message="Connection is required", status_code=422
            )
        stopped = SessionService(sql).stop_session(
            claims.repo.project_id, runtime.id, expected_room=body.room_name
        )
        return {"state": stopped.status.value}
    return {"state": runtime.status if runtime is not None else "ready"}


@router.post("/claim/voice-end")
def customer_voice_end(
    body: CustomerVoiceStop,
    request: Request,
    sql: Session = Depends(get_db_session),
) -> dict[str, str]:
    from xymphony_api.claims.intake import CustomerIntake

    return CustomerIntake(customer(request, sql)).end(body.room_name)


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
