"""Twilio URL/form signature verification; never trust a supplied claim ID."""

from urllib.parse import parse_qsl
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from xymphony_api.claims.messaging import MessagingSettings, verify_twilio
from xymphony_api.claims.notification_jobs import callback
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError

router = APIRouter(tags=["messaging-webhooks"])


@router.post("/v1/webhooks/messaging/twilio", status_code=204)
async def twilio(
    request: Request, attempt: UUID, sql: Session = Depends(get_db_session)
) -> Response:
    if list(request.query_params.multi_items()) != [("attempt", str(attempt))]:
        raise AppError(
            code="messaging_webhook_invalid", message="Invalid callback", status_code=422
        )
    body = await request.body()
    if (
        len(body) > 16384
        or request.headers.get("content-type", "").split(";")[0]
        != "application/x-www-form-urlencoded"
    ):
        raise AppError(
            code="messaging_webhook_invalid", message="Invalid callback", status_code=422
        )
    try:
        pairs = parse_qsl(body.decode("utf-8"), strict_parsing=True, max_num_fields=50)
        parameters = dict(pairs)
        if len(parameters) != len(pairs):
            raise ValueError("duplicate")
    except (ValueError, UnicodeError):
        raise AppError(
            code="messaging_webhook_invalid", message="Invalid callback", status_code=422
        ) from None
    settings = MessagingSettings()
    verify_twilio(settings, request.headers.get("x-twilio-signature", ""), parameters, str(attempt))
    assert settings.twilio_account_sid is not None
    callback(sql, attempt, parameters, settings.twilio_account_sid.get_secret_value())
    sql.commit()  # Evidence is durable before acknowledgement.
    return Response(status_code=204)
