from fastapi import APIRouter, Depends, Request, Response
from livekit import api
from sqlalchemy.orm import Session

from xymphony_api.config import get_settings
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError
from xymphony_api.telephony.events import accept_event

router = APIRouter(tags=["telephony-webhooks"])


@router.post("/v1/webhooks/livekit", status_code=204)
async def livekit_webhook(request: Request, sql: Session = Depends(get_db_session)) -> Response:
    settings = get_settings()
    if not settings.livekit_configured:
        raise AppError(
            code="webhook_unavailable", message="Webhook is not configured", status_code=503
        )
    raw = await request.body()
    if len(raw) > 65536:
        raise AppError(code="webhook_too_large", message="Webhook too large", status_code=413)
    try:
        event = api.WebhookReceiver(
            api.TokenVerifier(settings.livekit_api_key, settings.livekit_api_secret)
        ).receive(raw.decode("utf-8"), request.headers.get("Authorization", ""))
    except Exception:
        raise AppError(
            code="webhook_invalid", message="Invalid authenticated webhook", status_code=401
        ) from None
    try:
        accept_event(sql, event)
    except ValueError:
        raise AppError(
            code="webhook_malformed", message="Malformed webhook", status_code=422
        ) from None
    return Response(status_code=204)
