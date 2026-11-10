"""Loopback-only synthetic harness routes; never installed by the production API."""

from uuid import UUID, uuid4

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import select

from xymphony_api.claims.access_config import AccessSettings
from xymphony_api.claims.contracts import utcnow
from xymphony_api.claims.messaging import decrypt
from xymphony_api.claims.models import ClaimRequestRow
from xymphony_api.claims.notification_models import NotificationRow
from xymphony_api.claims.notifications import LinkRequest, NotificationService


def install_fresh_customer_fixture(
    app, factory, project_id, actor_id, claim_id, settings, *, recover_paused_owner=False
):
    url = factory.kw["bind"].engine.url
    assert url.host in {"localhost", "127.0.0.1"} and url.port == 5433
    assert url.database.startswith("xymphony_test_claims_")
    assert not settings.messaging_enabled

    @app.get("/browser-fixture", response_class=HTMLResponse)
    def fixture():
        return HTMLResponse(
            "<h1>Disposable local fixture only</h1>"
            "<p>Each deliberate click creates a fresh single-use synthetic claim link. "
            "No message is sent. An exchanged link cannot be reused.</p>"
            '<form method="post" action="/browser-fixture/open">'
            '<button type="submit">Open isolated customer claim</button></form>'
            f'<a href="{AccessSettings().customer_public_origin}/claims/current">'
            "Resume my claim</a>",
            # The page has no token. Preserve its origin for Chrome's form POST;
            # no-referrer can make navigation POST Origin opaque/null.
            headers={"Cache-Control": "no-store", "Referrer-Policy": "same-origin"},
        )

    @app.post("/browser-fixture/open")
    def open_fixture(request: Request):
        # This is a test-only local data issuer, not an alternate auth path.
        origin = request.headers.get("origin")
        if request.url.hostname not in {"localhost", "127.0.0.1", "testserver"} or origin != str(
            request.base_url
        ).rstrip("/"):
            raise HTTPException(403, "Local fixture origin required")
        with factory.begin() as sql:
            if recover_paused_owner:
                from sqlalchemy import func

                from xymphony_api.claims.access_models import CustomerSessionRow
                from xymphony_api.claims.intake import voice_receipt
                from xymphony_api.claims.models import ClaimSessionRow
                from xymphony_api.claims.notifications import Revoke
                from xymphony_api.models import SessionRow, WorkerAssignmentRow

                runtime = sql.scalar(
                    select(SessionRow)
                    .join(ClaimSessionRow, ClaimSessionRow.runtime_session_id == SessionRow.id)
                    .where(
                        ClaimSessionRow.claim_id == claim_id, SessionRow.project_id == project_id
                    )
                    .order_by(SessionRow.started_at.desc())
                    .limit(1)
                )
                receipt = voice_receipt(sql, runtime.id) if runtime else None
                owner = (
                    sql.get(CustomerSessionRow, receipt.customer_session_id) if receipt else None
                )
                if owner and owner.revoked_at is None:
                    leased = sql.scalar(
                        select(WorkerAssignmentRow.session_id).where(
                            WorkerAssignmentRow.session_id == runtime.id,
                            WorkerAssignmentRow.lease_expires_at > func.clock_timestamp(),
                        )
                    )
                    if runtime.status != "paused" or runtime.livekit_room or leased:
                        raise HTTPException(
                            409, "Fixture recovery requires a paused, unleased room"
                        )
                    NotificationService(sql, project_id, actor_id, settings).revoke(
                        claim_id,
                        owner.grant_id,
                        Revoke(reason="Recover paused synthetic browser fixture owner"),
                        uuid4().hex,
                    )
            claim = sql.scalar(
                select(ClaimRequestRow).where(
                    ClaimRequestRow.id == claim_id, ClaimRequestRow.project_id == project_id
                )
            )
            assert claim is not None
            result = NotificationService(sql, project_id, actor_id, settings).create(
                claim_id,
                LinkRequest(
                    channel="sms",
                    expected_claim_revision=claim.revision,
                    reason="Fresh local browser fixture",
                    consent_reference="synthetic-test",
                ),
                uuid4().hex,
            )
            row = sql.get(NotificationRow, UUID(result["notification"]["notification_id"]))
            assert row is not None and row.ciphertext
            token = decrypt(settings, row.ciphertext, row.key_id)
            from xymphony_api.claims.access_models import AccessGrantRow

            grant = sql.get(AccessGrantRow, row.grant_id)
            assert (
                grant
                and not grant.consumed_at
                and not grant.revoked_at
                and grant.expires_at > utcnow()
            )
        return RedirectResponse(
            AccessSettings().customer_public_origin + "/claims/access#token=" + token,
            status_code=303,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
