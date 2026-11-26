"""Explicitly gated, loopback-only customer test-link issuance."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import secrets
from datetime import timedelta
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from xymphony_api.auth import current_user_id, require_project_access
from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.access_models import AccessGrantRow
from xymphony_api.claims.contracts import utcnow
from xymphony_api.claims.customer_access import secret_digest
from xymphony_api.claims.local_access_models import LocalAccessIssuanceRow
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.config import Settings, get_settings
from xymphony_api.deps import get_db_session
from xymphony_api.errors import AppError, NotFoundError
from xymphony_api.models import OrganizationRow, ProjectRow

router = APIRouter(
    prefix="/v1/projects/{project_id}/claims/{claim_id}",
    tags=["local-customer-access"],
    dependencies=[Depends(require_project_access)],
)
RequestKey = Header(alias="Idempotency-Key", min_length=1, max_length=128)
_LOCAL_HOSTS = {"localhost", "127.0.0.1"}


def _deny_local_access() -> AppError:
    return AppError(
        code="local_customer_access_unavailable",
        message="Local customer access is unavailable",
        status_code=404,
    )


def _enabled(settings: Settings) -> bool:
    return settings.xymphony_env != "production" and settings.local_customer_link_issuance_enabled


def _approved_local_origin(request: Request, settings: Settings) -> AccessSettings:
    access = AccessSettings()
    access.require()
    approved = urlsplit(access.customer_public_origin)
    host_header = request.headers.get("host", "")
    host = urlsplit("//" + host_header)
    try:
        port = host.port
        valid_host = (
            host.path in {"", "/"}
            and not host.query
            and not host.fragment
            and (port is None or 1 <= port <= 65535)
        )
    except ValueError:
        valid_host = False
    client = request.client.host if request.client else ""
    try:
        client_ip = ipaddress.ip_address(client)
        client_is_loopback = client_ip.is_loopback
    except ValueError:
        client_ip = None
        client_is_loopback = client.lower() == "localhost"
    # Docker Desktop forwards a host-loopback published-port connection from
    # the bridge gateway. Trust only an explicitly configured private peer,
    # while local issuance is enabled; never infer trust from forwarded headers.
    configured_host_peer = settings.local_customer_link_issuance_trusted_host_peer
    client_is_configured_host_peer = (
        settings.xymphony_env != "production"
        and settings.local_customer_link_issuance_enabled
        and configured_host_peer is not None
        and client_ip == configured_host_peer
    )
    if (
        request.headers.get("origin") != access.customer_public_origin.rstrip("/")
        or approved.hostname not in _LOCAL_HOSTS
        or host.hostname not in _LOCAL_HOSTS
        or host.username
        or host.password
        or not valid_host
        or not (client_is_loopback or client_is_configured_host_peer)
    ):
        raise AppError(
            code="local_customer_origin_invalid",
            message=(
                "Local customer access is available only from the approved loopback browser origin"
            ),
            status_code=403,
        )
    return access


def _owner_or_admin(role: str) -> None:
    if role not in {"owner", "admin"}:
        raise AppError(
            code="forbidden",
            message="Only project owners and admins can issue local customer links",
            status_code=403,
        )


@router.get("/local-access-link-capability")
def capability(
    request: Request,
    response: Response,
    role: str = Depends(require_project_access),
    settings: Settings = Depends(get_settings),
) -> dict[str, bool]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    if not _enabled(settings):
        return {"enabled": False}
    _owner_or_admin(role)
    _approved_local_origin(request, settings)
    return {"enabled": True}


@router.post("/local-access-link", status_code=201)
def issue_local_access_link(
    project_id: UUID,
    claim_id: UUID,
    request: Request,
    response: Response,
    key: str = RequestKey,
    role: str = Depends(require_project_access),
    actor_id: UUID = Depends(current_user_id),
    settings: Settings = Depends(get_settings),
    sql: Session = Depends(get_db_session),
) -> dict[str, str]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    if not _enabled(settings):
        raise _deny_local_access()
    _owner_or_admin(role)
    access = _approved_local_origin(request, settings)
    if not 1 <= len(key) <= 128 or any(ord(char) < 33 or ord(char) > 126 for char in key):
        raise AppError(
            code="claim_invalid_idempotency_key",
            message="Invalid request key",
            status_code=422,
        )

    # Match the established lock order: authorization's organization lock first,
    # followed by the claim aggregate lock used by the notification workflow.
    sql.scalar(
        select(OrganizationRow.id)
        .join(ProjectRow)
        .where(ProjectRow.id == project_id)
        .with_for_update(of=OrganizationRow)
    )
    claim = sql.scalar(
        select(ClaimRequestRow)
        .where(ClaimRequestRow.id == claim_id, ClaimRequestRow.project_id == project_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if claim is None:
        raise NotFoundError("Claim not found")

    prior = sql.scalar(
        select(LocalAccessIssuanceRow.id).where(
            LocalAccessIssuanceRow.project_id == project_id,
            LocalAccessIssuanceRow.request_key == key,
        )
    )
    if prior is not None:
        # Deliberately do not return the prior token or URL on an ambiguous retry.
        raise AppError(
            code="local_customer_issuance_uncertain",
            message=(
                "This issuance request already has a receipt. Inspect and revoke its grant "
                "before issuing another link."
            ),
            status_code=409,
        )

    now = sql.scalar(select(func.clock_timestamp()))
    active = sql.scalar(
        select(AccessGrantRow.id)
        .where(
            AccessGrantRow.project_id == project_id,
            AccessGrantRow.claim_id == claim_id,
            AccessGrantRow.revoked_at.is_(None),
            AccessGrantRow.expires_at > now,
        )
        .with_for_update()
        .limit(1)
    )
    if active is not None:
        raise AppError(
            code="local_customer_active_grant_exists",
            message="Revoke the existing unexpired customer grant before issuing a local test link",
            status_code=409,
        )

    fingerprint = hashlib.sha256(
        json.dumps(
            {"project": str(project_id), "claim": str(claim_id), "actor": str(actor_id)},
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    token = secrets.token_urlsafe(32)
    generation = 1
    grant = AccessGrantRow(
        id=uuid4(),
        replaces_grant_id=None,
        project_id=project_id,
        claim_id=claim_id,
        generation=generation,
        token_hash=secret_digest(token),
        issued_by=actor_id,
        expires_at=utcnow() + timedelta(seconds=access.customer_link_seconds),
    )
    receipt = LocalAccessIssuanceRow(
        id=uuid4(),
        project_id=project_id,
        claim_id=claim_id,
        actor_id=actor_id,
        grant_id=grant.id,
        generation=generation,
        request_key=key,
        input_hash=fingerprint,
    )
    sql.add_all([grant, receipt])
    sql.flush()
    # Commit the grant and token-free receipt before the one-time credential is
    # serialized. A failed commit must never send a link without persisted authority.
    sql.commit()
    url = access.customer_public_origin.rstrip("/") + "/claims/access#token=" + token
    return {"url": url}
