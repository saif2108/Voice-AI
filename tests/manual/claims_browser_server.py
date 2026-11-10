"""Opt-in local browser harness. Fresh retained DB; no real providers or sends.

Run directly from repo root, then run dashboard on localhost:3002 with its API
base pointing at localhost:8002. All fixture names/credentials are disposable.
The test-only /browser-fixture page is never registered by the application.
"""

import os
import secrets
import sys
import threading
from pathlib import Path
from uuid import uuid4

import uvicorn
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from fastapi.responses import HTMLResponse
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from xymphony_api.auth import hash_password
from xymphony_api.claims.contracts import Registration
from xymphony_api.claims.messaging import MessagingSettings, decrypt
from xymphony_api.claims.notification_models import NotificationRow
from xymphony_api.claims.notifications import LinkRequest, NotificationService
from xymphony_api.claims.service import ClaimService
from xymphony_api.config import get_settings
from xymphony_api.models import MembershipRow, OrganizationRow, ProjectRow, UserRow


def main() -> None:
    configured = make_url(get_settings().database_url)
    assert configured.host in {"localhost", "127.0.0.1"} and configured.port == 5433
    name = "xymphony_test_claims_" + uuid4().hex[:16]
    admin = create_engine(
        configured.set(database="postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    with admin.connect() as sql:
        sql.execute(text(f'CREATE DATABASE "{name}"'))
    admin.dispose()
    os.environ.update(
        DATABASE_URL=configured.set(database=name).render_as_string(hide_password=False),
        AUTH_JWT_SECRET=secrets.token_urlsafe(48),
        VOICE_ENABLED="false",
        ENABLED_LLM_PROVIDERS="[]",
        TELEPHONY_ENABLED="false",
        MESSAGING_ENABLED="false",
        CUSTOMER_PUBLIC_ORIGIN="http://localhost:3002",
        CUSTOMER_COOKIE_SECURE="false",
        MESSAGING_KEYS='{"v1":"' + Fernet.generate_key().decode() + '"}',
        MESSAGING_DESTINATIONS='{"+14155550128":"US"}',
        MESSAGING_ALLOWED_COUNTRIES='["US"]',
        MESSAGING_RESERVE_MICROUNITS="1",
        MESSAGING_DAILY_BUDGET_MICROUNITS="10",
        MESSAGING_CHANNEL_BUDGET_MICROUNITS='{"sms":10}',
    )
    get_settings.cache_clear()
    os.environ["CORS_ORIGINS"] = '["http://localhost:3002"]'
    get_settings.cache_clear()
    settings = get_settings()
    config = Config(str(Path("apps/api/alembic.ini").resolve()))
    config.set_main_option("script_location", str(Path("apps/api/alembic").resolve()))
    command.upgrade(config, "head")
    engine = create_engine(settings.database_url, hide_parameters=True)
    with sessionmaker(bind=engine, expire_on_commit=False).begin() as sql:
        user = UserRow(
            id=uuid4(),
            email="claims-browser@example.test",
            password_hash=hash_password("Disposable-browser-test-only-4827"),
        )
        org = OrganizationRow(id=uuid4(), name="Disposable Claims Browser", slug=uuid4().hex)
        sql.add_all([user, org])
        sql.flush()
        project = ProjectRow(
            id=uuid4(), organization_id=org.id, name="Isolated Claims", slug="default"
        )
        sql.add(project)
        sql.add(MembershipRow(organization_id=org.id, user_id=user.id, role="owner"))
        sql.flush()
        claim = ClaimService(sql, project.id, user.id).register(
            Registration(
                requester_name="Disposable Browser Customer",
                contact_phone="+14155550128",
                assistance_mode="immediate",
            ),
            uuid4().hex,
        )
        if "--voice-draft" in sys.argv:
            from tests.manual.acceptance_voice_draft import prepare_voice_draft

            agent, version = prepare_voice_draft(sql, project.id)
            print("Synthetic draft (not published):", agent.id, version.id, flush=True)
        delivery = NotificationService(sql, project.id, user.id).create(
            claim.snapshot.claim.claim_id,
            LinkRequest(
                channel="sms",
                expected_claim_revision=1,
                reason="Local browser acceptance",
                consent_reference="synthetic-test",
            ),
            uuid4().hex,
        )
        from uuid import UUID

        row = sql.get(NotificationRow, UUID(delivery["notification"]["notification_id"]))
        assert row and row.ciphertext
        token = decrypt(MessagingSettings(), row.ciphertext, row.key_id)
    engine.dispose()
    from xymphony_api.main import create_app

    app = create_app()
    stop = threading.Event()
    if "--handoff" in sys.argv:
        from tests.manual.handoff_fixture import start_fixture as start_handoff
        engine = create_engine(settings.database_url, hide_parameters=True)
        start_handoff(app, engine, project.id, user.id, claim.snapshot.claim.claim_id, stop)
    if "--call-media" in sys.argv:
        from tests.manual.call_media_fixture import start_fixture

        engine = create_engine(settings.database_url, hide_parameters=True)
        start_fixture(engine, project.id, user.id, claim.snapshot.claim.claim_id, stop)
    if "--review-evidence" in sys.argv:
        # Explicit fixture-only scanner adapter. Never registered by the API or
        # background worker; never use this harness with customer documents.
        from tests.integration.claims.test_review_evidence import make_fields_ready

        from xymphony_api.claims.review_jobs import execute_pdf, execute_scan
        from xymphony_api.jobs import JobLedger

        engine = create_engine(settings.database_url, hide_parameters=True)
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        make_fields_ready(
            dict(
                factory=factory,
                project=project.id,
                actor=user.id,
                claim=claim.snapshot.claim.claim_id,
            )
        )
        ledger = JobLedger(factory)

        def fixture_worker() -> None:
            while not stop.wait(0.5):
                job = ledger.claim(
                    uuid4(), kinds=("claim_evidence_scan", "claim_pdf"), project_id=project.id
                )
                if job:
                    try:
                        if job.kind == "claim_pdf":
                            execute_pdf(factory, job)
                        else:
                            execute_scan(factory, job, lambda _: "clean")
                        ledger.finish(job)
                    except Exception:
                        ledger.fail(job, category="fixture_job_failed", retryable=False)

        threading.Thread(target=fixture_worker, daemon=True).start()

    def fixture() -> str:
        if "--review-evidence" in sys.argv:
            return (
                "<h1>Isolated synthetic M6/M7 fixture</h1>"
                "<p>Scanner result is a clean test adapter; no malware scanner is running.</p>"
                '<form method="post" action="/browser-fixture-open">'
                '<button>Open isolated customer claim</button></form>'
            )

    if "--review-evidence" in sys.argv:
        from fastapi.responses import RedirectResponse

        from xymphony_api.claims.access_config import AccessSettings
        from xymphony_api.claims.customer_access import exchange

        @app.post("/browser-fixture-open")
        def open_fixture() -> RedirectResponse:
            with factory.begin() as sql:
                secret, csrf = exchange(sql, token, AccessSettings())
            response = RedirectResponse("http://localhost:3002/claims/current", status_code=303)
            response.set_cookie(
                "xymphony_claim_session",
                secret,
                httponly=True,
                samesite="strict",
                path="/v1/customer",
            )
            response.set_cookie("xymphony_claim_csrf", csrf, samesite="strict", path="/")
            return response

    if "--review-evidence" in sys.argv:
        app.add_api_route("/browser-fixture", fixture, response_class=HTMLResponse)
    else:
        from tests.manual.fresh_customer_fixture import install_fresh_customer_fixture

        install_fresh_customer_fixture(
            app, sessionmaker(engine, expire_on_commit=False), project.id, user.id,
            claim.snapshot.claim.claim_id,
            MessagingSettings().model_copy(update={"messaging_cooldown_seconds": 1}),
        )
    print("Retained isolated browser database:", name)
    try:
        uvicorn.run(app, host="127.0.0.1", port=8002, access_log=False)
    finally:
        stop.set()


if __name__ == "__main__":
    main()
