"""Bounded ASGI ingress and shared authentication rate admission."""

from hashlib import sha256

from fastapi import Request
from sqlalchemy import text
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.errors import AppError


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, *, limit: int) -> None:
        self.app = app
        self.limit = limit

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        try:
            declared = int(headers.get(b"content-length", b"0"))
        except ValueError:
            declared = self.limit + 1
        if declared > self.limit:
            await JSONResponse(
                {"code": "body_too_large", "message": "Request body too large"}, status_code=413
            )(scope, receive, send)
            return
        used = 0
        oversized = False
        rejected = False

        async def bounded_receive() -> Message:
            nonlocal used, oversized
            message = await receive()
            used += len(message.get("body", b""))
            if used > self.limit:
                oversized = True
                raise AppError(
                    code="body_too_large", message="Request body too large", status_code=413
                )
            return message

        async def bounded_send(message: Message) -> None:
            nonlocal rejected
            # FastAPI may translate an exception during JSON parsing into 400.
            # Preserve the ingress rejection without buffering the request body.
            if oversized:
                if not rejected:
                    rejected = True
                    await JSONResponse(
                        {"code": "body_too_large", "message": "Request body too large"},
                        status_code=413,
                    )(scope, receive, send)
                return
            await send(message)

        await self.app(scope, bounded_receive, bounded_send)


def auth_admission(request: Request) -> None:
    settings = get_settings()
    if not settings.auth_jwt_secret:
        raise AppError(
            code="auth_not_configured", message="Authentication is not configured", status_code=503
        )
    address = request.client.host if request.client else "unknown"
    bucket = sha256((settings.auth_jwt_secret + ":" + address).encode()).hexdigest()
    with get_session_factory(settings).begin() as sql:
        count = sql.scalar(
            text(
                "INSERT INTO auth_rate_buckets (bucket, window_start, requests) "
                "VALUES (:key, date_trunc('minute', clock_timestamp()), 1) "
                "ON CONFLICT (bucket) DO UPDATE SET "
                "requests = CASE WHEN auth_rate_buckets.window_start = "
                "date_trunc('minute', clock_timestamp()) "
                "THEN auth_rate_buckets.requests + 1 ELSE 1 END, "
                "window_start = date_trunc('minute', clock_timestamp()) "
                "RETURNING requests"
            ),
            {"key": bucket},
        )
    if int(count or 0) > settings.auth_requests_per_minute:
        from xymphony_api.metrics_state import rejection

        rejection("auth")
        raise AppError(
            code="auth_rate_limited", message="Too many attempts; try again later", status_code=429
        )
