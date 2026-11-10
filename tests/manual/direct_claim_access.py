"""Opt-in synthetic login installed only by a local acceptance launcher."""

import hmac
import logging
import secrets
from datetime import timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import func, select

from xymphony_api.claims.access_models import (
    AccessGrantRow,
    CustomerOperationRow,
    CustomerSessionRow,
)
from xymphony_api.claims.contracts import utcnow
from xymphony_api.claims.customer_access import authenticate, secret_digest
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.errors import AppError
from xymphony_api.models import OrganizationRow, ProjectRow


def prepare_synthetic_intake(sql, secret):
    """Explicit local operator recovery; never transfer a running or leased intake."""
    from xymphony_api.claims.customer_access import CustomerClaimService
    from xymphony_api.claims.intake import CustomerIntake, voice_settling
    from xymphony_api.models import SessionRow

    service = CustomerClaimService(sql, secret)
    intake = CustomerIntake(service)
    receipt = intake.current()
    if receipt and receipt.customer_session_id == service.repo.customer.id:
        runtime = sql.get(SessionRow, UUID(receipt.result["runtime_session_id"]))
        if (
            runtime
            and runtime.project_id == service.repo.customer.project_id
            and runtime.status
            in {
                "completed",
                "failed",
                "terminated",
            }
        ):
            return str(runtime.id)  # Re-entry never resets a terminal intake.
    if receipt and receipt.customer_session_id != service.repo.customer.id:
        runtime = sql.get(
            SessionRow, UUID(receipt.result["runtime_session_id"]), with_for_update=True
        )
        if (
            runtime is None
            or runtime.project_id != service.repo.customer.project_id
            or runtime.status != "paused"
            or runtime.livekit_room
            or voice_settling(sql, service.repo.customer.claim_id)
        ):
            raise HTTPException(409, "Wait for the previous synthetic conversation to settle")
        previous = sql.get(CustomerSessionRow, receipt.customer_session_id, with_for_update=True)
        if previous:
            previous.revoked_at = utcnow()
    return str(intake.prepare(uuid4()).id)


def install_direct_access(
    app,
    factory,
    settings,
    *,
    enabled,
    claim_id,
    project_id,
    actor_id,
    prepare=None,
    prepared=None,
):
    if not enabled:
        return
    url = factory.kw["bind"].engine.url
    if (
        settings.xymphony_env not in {"development", "test"}
        or url.host not in {"localhost", "127.0.0.1"}
        or url.port != 5433
        or not url.database
        or not url.database.startswith("xymphony_test_claims_")
    ):
        raise ValueError("Direct acceptance access requires an isolated local test database")
    with factory() as sql:
        claim = sql.get(ClaimRequestRow, claim_id)
        if claim is None or claim.project_id != project_id or claim.created_by != actor_id:
            raise ValueError("Synthetic claim scope does not match configured operator/project")

    # Durable creation receipt proves synthetic provenance. Renewal still requires
    # explicit enrollment in THIS process; restart never silently adopts cookies.
    issued = set()  # Secret digests only; CSRF authority stays in SQL.

    def synthetic(sql, customer):
        marker = sql.scalar(
            select(CustomerOperationRow).where(
                CustomerOperationRow.customer_session_id == customer.id,
                CustomerOperationRow.claim_id == claim_id,
                CustomerOperationRow.project_id == project_id,
                CustomerOperationRow.request_key == "acceptance-synthetic-v1",
            )
        )
        authority = sql.get(AccessGrantRow, customer.grant_id)
        claim = sql.get(ClaimRequestRow, claim_id)
        if (
            customer.claim_id != claim_id
            or customer.project_id != project_id
            or authority is None
            or authority.issued_by != actor_id
            or claim is None
            or claim.project_id != project_id
            or claim.created_by != actor_id
            or marker is None
            or marker.result != {"kind": "acceptance_synthetic", "grant_id": str(authority.id)}
        ):
            raise HTTPException(403, "Explicit synthetic enrollment required")
        return authority

    def cookies(response, secret, csrf=None):
        response.set_cookie(
            "xymphony_claim_session",
            secret,
            max_age=86400,
            httponly=True,
            samesite="strict",
            path="/v1/customer",
        )
        if csrf is not None:
            response.set_cookie(
                "xymphony_claim_csrf",
                csrf,
                max_age=86400,
                samesite="strict",
                path="/",
            )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.middleware("http")
    async def renew_active_synthetic_customer(request, call_next):
        secret = request.cookies.get("xymphony_claim_session", "")
        if (
            secret_digest(secret) not in issued
            or not request.url.path.startswith("/v1/customer/")
            or request.url.path == "/v1/customer/acceptance/open"
            or request.headers.get("origin")
            not in {None, "http://localhost:3002", "http://localhost:8002"}
        ):
            return await call_next(request)
        # Commit before route execution: yielded dependencies may retain locks
        # until the response finishes. Never renew behind those same locks.
        try:
            with factory.begin() as sql:
                customer = authenticate(sql, secret, lock=True)
                sql.refresh(customer, with_for_update=True)
                # Revalidate after obtaining the session lock (logout/expiry may
                # have committed while we waited for the grant lock).
                customer = authenticate(sql, secret, lock=True)
                authority = synthetic(sql, customer)
                enrolled = customer.csrf_hash
                if request.method not in {"GET", "HEAD"} and not hmac.compare_digest(
                    enrolled, secret_digest(request.headers.get("x-csrf-token", ""))
                ):
                    raise HTTPException(403, "CSRF required for renewal")
                customer.expires_at = sql.scalar(select(func.clock_timestamp())) + timedelta(
                    hours=24
                )
                authority.expires_at = customer.expires_at
        except (AppError, HTTPException):
            return await call_next(request)  # Normal authentication rejects invalid access.
        response = await call_next(request)
        if not 200 <= response.status_code < 300 or request.url.path.endswith("/logout"):
            return response
        csrf = request.cookies.get("xymphony_claim_csrf", "")
        return cookies(
            response, secret, csrf if hmac.compare_digest(enrolled, secret_digest(csrf)) else None
        )

    @app.get("/acceptance-customer", response_class=HTMLResponse)
    def entry():
        return HTMLResponse(
            "<h1>Local synthetic customer only</h1>"
            '<form method="post" action="/v1/customer/acceptance/open">'
            "<button>Open synthetic claim without a link</button></form>",
            headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin"},
        )

    @app.post("/v1/customer/acceptance/open")
    def open_synthetic_claim(request: Request):
        # Browser-supplied identities are never accepted. Same-origin proxy only.
        if request.url.hostname not in {
            "localhost",
            "127.0.0.1",
            "testserver",
        } or request.headers.get("origin") not in {
            "http://localhost:3002",
            "http://localhost:8002",
        }:
            raise HTTPException(403, "Local acceptance origin required")
        if request.query_params or request.headers.get("x-claim-context") not in {
            None,
            str(claim_id),
        }:
            raise HTTPException(403, "Fixed synthetic claim required")
        secret, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with factory.begin() as sql:
            # Match normal customer writer lock ordering: organization -> grant
            # -> session -> claim, including the optional prepare callback.
            sql.scalar(
                select(OrganizationRow.id)
                .join(ProjectRow)
                .where(ProjectRow.id == project_id)
                .with_for_update(of=OrganizationRow)
            )
            old_secret = request.cookies.get("xymphony_claim_session", "")
            existing = None
            if old_secret:
                try:
                    existing = authenticate(sql, old_secret, lock=True)
                    sql.refresh(existing, with_for_update=True)
                    existing = authenticate(sql, old_secret, lock=True)
                except AppError as error:
                    # A rejected credential is never revived or replaced by a
                    # fresh grant. An explicit cookie-free entry is a new login.
                    raise HTTPException(
                        401, "Synthetic access has expired or was revoked"
                    ) from error
            if existing is not None:
                authority = synthetic(sql, existing)
                secret = old_secret
                previous_csrf = request.cookies.get("xymphony_claim_csrf", "")
                if hmac.compare_digest(existing.csrf_hash, secret_digest(previous_csrf)):
                    csrf = previous_csrf
                existing.csrf_hash = secret_digest(csrf)
                existing.expires_at = sql.scalar(select(func.clock_timestamp())) + timedelta(
                    hours=24
                )
                authority.expires_at = existing.expires_at
                runtime_id = prepare(sql, secret) if prepare else None
            else:
                runtime_id = create(sql, secret, csrf)
        issued.add(secret_digest(secret))
        response = RedirectResponse("http://localhost:3002/claims/current", status_code=303)
        if prepared:
            try:
                prepared(runtime_id)
            except Exception:
                # SQL is durable already. Deliver the credential so explicit
                # re-entry can retry state-file synchronization without new grants.
                response = HTMLResponse(
                    "Synthetic preparation needs explicit retry", status_code=503
                )
        return cookies(response, secret, csrf)

    def create(sql, secret, csrf):
        claim = sql.scalar(
            select(ClaimRequestRow)
            .where(ClaimRequestRow.id == claim_id, ClaimRequestRow.project_id == project_id)
            .with_for_update()
        )
        if claim is None or claim.created_by != actor_id:
            raise HTTPException(403, "Synthetic scope changed")
        now = utcnow()
        # FK-backed authority only: no link token exists, is returned, or can be exchanged.
        grant = AccessGrantRow(
            claim_id=claim_id,
            project_id=project_id,
            issued_by=actor_id,
            generation=1,
            token_hash=secret_digest(secrets.token_urlsafe(48)),
            consumed_at=now,
            expires_at=now + timedelta(hours=24),
        )
        sql.add(grant)
        sql.flush()
        customer = CustomerSessionRow(
            grant_id=grant.id,
            claim_id=claim_id,
            project_id=project_id,
            generation=1,
            secret_hash=secret_digest(secret),
            csrf_hash=secret_digest(csrf),
            expires_at=grant.expires_at,
        )
        sql.add(customer)
        sql.flush()
        sql.add(
            CustomerOperationRow(
                claim_id=claim_id,
                project_id=project_id,
                customer_session_id=customer.id,
                request_key="acceptance-synthetic-v1",
                input_hash=secret_digest(str(grant.id)),
                result={"kind": "acceptance_synthetic", "grant_id": str(grant.id)},
            )
        )
        sql.flush()
        runtime_id = prepare(sql, secret) if prepare else None
        logging.getLogger(__name__).warning(
            "synthetic_direct_login",
            extra={"project_id": str(project_id), "claim_id": str(claim_id)},
        )
        return runtime_id
