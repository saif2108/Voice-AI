import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from xymphony_api.config import get_settings
from xymphony_api.db import get_engine, reset_engine
from xymphony_api.errors import register_exception_handlers
from xymphony_api.ingress import BodyLimitMiddleware
from xymphony_api.logging import configure_logging
from xymphony_api.routes.agents import router as agents_router
from xymphony_api.routes.auth import router as auth_router
from xymphony_api.routes.claim_calls import router as claim_calls_router
from xymphony_api.routes.claim_notifications import events_router as claim_events_router
from xymphony_api.routes.claim_notifications import router as claim_notifications_router
from xymphony_api.routes.claims import router as claims_router
from xymphony_api.routes.customer_claims import router as customer_claims_router
from xymphony_api.routes.datasets import router as datasets_router
from xymphony_api.routes.deployments import router as deployments_router
from xymphony_api.routes.dev_livekit import router as dev_livekit_router
from xymphony_api.routes.dev_pages import router as dev_pages_router
from xymphony_api.routes.documents import router as documents_router
from xymphony_api.routes.evaluations import router as evaluations_router
from xymphony_api.routes.execution import router as execution_router
from xymphony_api.routes.execution_controls import router as execution_controls_router
from xymphony_api.routes.feedback import router as feedback_router
from xymphony_api.routes.grounding import router as grounding_router
from xymphony_api.routes.health import router as health_router
from xymphony_api.routes.jobs import router as jobs_router
from xymphony_api.routes.knowledge_bases import router as knowledge_bases_router
from xymphony_api.routes.local_customer_access import router as local_customer_access_router
from xymphony_api.routes.memberships import router as memberships_router
from xymphony_api.routes.memory import router as memory_router
from xymphony_api.routes.messaging_webhooks import router as messaging_webhooks_router
from xymphony_api.routes.metrics import router as metrics_router
from xymphony_api.routes.overview import router as overview_router
from xymphony_api.routes.plans import router as plans_router
from xymphony_api.routes.sessions import router as sessions_router
from xymphony_api.routes.telephony_webhooks import router as telephony_webhooks_router
from xymphony_api.routes.tools import router as tools_router
from xymphony_api.routes.workflows import router as workflows_router


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        supplied_id = request.headers.get("x-request-id", "")
        request_id = (
            supplied_id
            if 0 < len(supplied_id) <= 128
            and all(
                character.isascii() and (character.isalnum() or character in "-_.")
                for character in supplied_id
            )
            else str(uuid4())
        )
        trace_id = uuid4().hex
        request.state.request_id = request_id
        request.state.trace_id = trace_id
        scope = None
        try:
            scope = trace.get_tracer("xymphony.api").start_as_current_span(
                "http.request", record_exception=False, set_status_on_exception=False
            )
            span = scope.__enter__()
            span.set_attribute("http.method", request.method)
            span.set_attribute("xymphony.trace_id", trace_id)
        except Exception:
            logging.getLogger(__name__).warning("http_trace_start_failed", exc_info=True)
            scope = None
        started = perf_counter()
        try:
            response = await call_next(request)
            if scope is not None:
                try:
                    span.set_attribute("http.status_code", response.status_code)
                    if response.status_code >= 500:
                        span.set_status(Status(StatusCode.ERROR, "http_server_error"))
                except Exception:
                    logging.getLogger(__name__).warning("http_trace_update_failed")
        except BaseException as exc:
            if scope is not None:
                try:
                    span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
                except Exception:
                    logging.getLogger(__name__).warning("http_trace_update_failed")
            raise
        finally:
            if scope is not None:
                try:
                    route = request.scope.get("route")
                    span.set_attribute("http.route", getattr(route, "path", "unmatched"))
                    scope.__exit__(None, None, None)
                except Exception:
                    logging.getLogger(__name__).warning("http_trace_finish_failed", exc_info=True)
        from xymphony_api.metrics_state import http

        http(response.status_code, perf_counter() - started)
        response.headers["x-request-id"] = request_id
        response.headers["x-trace-id"] = trace_id
        return response


def create_app() -> FastAPI:
    load_dotenv()
    settings = get_settings()
    configure_logging(settings.log_level)
    logging.getLogger(__name__).info(
        "server_voice_policy",
        extra={
            "voice_enabled": settings.voice_enabled,
            "livekit_configured": settings.livekit_configured,
            "sarvam_key_present": bool(settings.sarvam_api_key),
        },
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        get_engine(settings)
        try:
            yield
        finally:
            from xymphony_api.telemetry import shutdown

            await asyncio.to_thread(shutdown)
            reset_engine()

    app = FastAPI(title="Xymphony Voice API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(BodyLimitMiddleware, limit=settings.request_body_bytes)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(feedback_router)
    app.include_router(jobs_router)
    app.include_router(metrics_router)
    app.include_router(auth_router)
    app.include_router(claims_router)
    app.include_router(customer_claims_router)
    from xymphony_api.routes.claim_review import public, staff

    app.include_router(staff)
    app.include_router(public)
    app.include_router(claim_notifications_router)
    app.include_router(local_customer_access_router)
    app.include_router(claim_events_router)
    app.include_router(messaging_webhooks_router)
    app.include_router(claim_calls_router)
    from xymphony_api.routes.call_history import router as call_history_router

    app.include_router(call_history_router)
    from xymphony_api.routes.handoffs import router as handoffs_router

    app.include_router(handoffs_router)
    app.include_router(telephony_webhooks_router)
    app.include_router(agents_router)
    app.include_router(sessions_router)
    app.include_router(dev_livekit_router)
    app.include_router(dev_pages_router)
    app.include_router(tools_router)
    app.include_router(workflows_router)
    app.include_router(knowledge_bases_router)
    app.include_router(memberships_router)
    app.include_router(memory_router)
    app.include_router(execution_controls_router)
    app.include_router(plans_router)
    app.include_router(datasets_router)
    app.include_router(grounding_router)
    app.include_router(overview_router)
    app.include_router(documents_router)
    app.include_router(execution_router)
    app.include_router(deployments_router)
    app.include_router(evaluations_router)
    return app


app = create_app()
