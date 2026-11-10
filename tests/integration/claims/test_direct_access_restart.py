"""No running services: fresh ASGI apps share only an isolated disposable database."""
# ruff: noqa: F811

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from tests.integration.claims.test_browser_intake import intake  # noqa: F401
from tests.integration.claims.test_customer_delivery import delivery, login  # noqa: F401
from tests.integration.claims.test_runtime import bound  # noqa: F401
from tests.manual.direct_claim_access import install_direct_access, prepare_synthetic_intake

from xymphony_api.claims.access_models import (
    AccessGrantRow,
    CustomerOperationRow,
    CustomerSessionRow,
)
from xymphony_api.claims.contracts import utcnow
from xymphony_api.claims.customer_access import authenticate, secret_digest

OPEN = "/v1/customer/acceptance/open"
ORIGIN = {"Origin": "http://localhost:3002"}


def server(d, test_settings, request, **kwargs):
    app = FastAPI()
    install_direct_access(
        app,
        d["factory"],
        test_settings,
        enabled=True,
        claim_id=d["claim"],
        project_id=d["project"],
        actor_id=d["actor"],
        **kwargs,
    )
    app.mount("/", d["client"].app)
    client = TestClient(app)
    request.addfinalizer(client.close)
    return client


def principal(d, client):
    with d["factory"]() as sql:
        row = authenticate(sql, client.cookies.get("xymphony_claim_session"))
        return row.id, row.grant_id, row.expires_at, row.csrf_hash


def headers(d, client):
    return {
        **ORIGIN,
        "X-Claim-Context": str(d["claim"]),
        "X-CSRF-Token": client.cookies.get("xymphony_claim_csrf", ""),
    }


def test_restart_explicit_enrollment_csrf_recovery_and_parallel_renewal(
    intake, test_settings, request
):
    d = intake
    first = server(d, test_settings, request, prepare=prepare_synthetic_intake)
    assert first.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 303
    customer_id, grant_id, _, _ = principal(d, first)
    restarted = server(d, test_settings, request, prepare=prepare_synthetic_intake)
    restarted.cookies.update(first.cookies)
    restarted.cookies.delete("xymphony_claim_csrf")
    near_expiry = utcnow() + timedelta(minutes=10)
    with d["factory"].begin() as sql:
        sql.get(CustomerSessionRow, customer_id).expires_at = near_expiry
        sql.get(AccessGrantRow, grant_id).expires_at = near_expiry
    assert restarted.get("/v1/customer/claim").status_code == 200
    assert principal(d, restarted)[2] == near_expiry  # No adoption on ordinary reads.
    assert restarted.cookies.get("xymphony_claim_csrf") is None
    assert (
        restarted.post(
            "/v1/customer/claim/voice-end", headers=headers(d, restarted), json={}
        ).status_code
        == 403
    )
    assert restarted.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 303
    assert principal(d, restarted)[0] == customer_id
    assert principal(d, restarted)[2] > utcnow() + timedelta(hours=23)
    csrf = restarted.cookies.get("xymphony_claim_csrf")
    assert principal(d, restarted)[3] == secret_digest(csrf)
    # Bound any regression to a SQL timeout instead of hanging the suite.
    engine = d["factory"].kw["bind"]

    def bounded(dbapi, *_):
        with dbapi.cursor() as cursor:
            cursor.execute("SET statement_timeout = '5s'")
            cursor.execute("SET lock_timeout = '3s'")

    event.listen(engine, "checkout", bounded)
    try:
        with ThreadPoolExecutor(max_workers=3) as executor:
            responses = list(executor.map(lambda _: restarted.get("/v1/customer/claim"), range(3)))
        assert [r.status_code for r in responses] == [200, 200, 200]
        ended = restarted.post(
            "/v1/customer/claim/voice-end", headers=headers(d, restarted), json={}
        )
        assert ended.status_code == 200
        # Re-entry after completion restores access without resetting the runtime.
        assert restarted.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 303
        assert restarted.get("/v1/customer/claim/voice").json()["status"] == "completed"
    finally:
        event.remove(engine, "checkout", bounded)


@pytest.mark.parametrize(
    "invalid",
    ["session_expired", "grant_expired", "session_revoked", "grant_revoked"],
)
def test_invalid_synthetic_credentials_never_renew_or_issue_replacement(
    delivery, test_settings, request, invalid
):
    d = delivery
    client = server(d, test_settings, request)
    assert client.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 303
    customer_id, grant_id, _, _ = principal(d, client)
    with d["factory"].begin() as sql:
        customer, grant = (
            sql.get(CustomerSessionRow, customer_id),
            sql.get(AccessGrantRow, grant_id),
        )
        if invalid == "session_expired":
            customer.expires_at = utcnow() - timedelta(seconds=1)
        elif invalid == "grant_expired":
            grant.expires_at = utcnow() - timedelta(seconds=1)
        elif invalid == "session_revoked":
            customer.revoked_at = utcnow()
        elif invalid == "grant_revoked":
            grant.revoked_at = utcnow()
        before = (customer.expires_at, grant.expires_at)
        count = sql.scalar(
            select(func.count())
            .select_from(AccessGrantRow)
            .where(AccessGrantRow.claim_id == d["claim"])
        )
    assert client.get("/v1/customer/claim").status_code == 401
    assert client.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 401
    with d["factory"]() as sql:
        assert (
            sql.get(CustomerSessionRow, customer_id).expires_at,
            sql.get(AccessGrantRow, grant_id).expires_at,
        ) == before
        assert (
            sql.scalar(
                select(func.count())
                .select_from(AccessGrantRow)
                .where(AccessGrantRow.claim_id == d["claim"])
            )
            == count
        )


def test_explicit_entry_refuses_normal_grant_even_same_scope(delivery, test_settings, request):
    d = delivery
    login(d)
    client = server(d, test_settings, request)
    client.cookies.update(d["client"].cookies)
    before = principal(d, client)
    assert client.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 403
    assert principal(d, client) == before
    assert client.get("/v1/customer/claim").status_code == 200


def test_committed_prepare_callback_failure_can_retry_without_new_principal(
    intake, test_settings, request
):
    d = intake
    calls = []

    def prepared(runtime_id):
        calls.append(runtime_id)
        if len(calls) == 1:
            raise OSError("Injected state persistence failure")

    client = server(d, test_settings, request, prepare=prepare_synthetic_intake, prepared=prepared)
    response = client.post(OPEN, headers=ORIGIN, follow_redirects=False)
    assert response.status_code == 503
    customer_id = principal(d, client)[0]
    assert client.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 303
    assert principal(d, client)[0] == customer_id
    assert calls[0] == calls[1]
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(CustomerOperationRow)
                .where(
                    CustomerOperationRow.claim_id == d["claim"],
                    CustomerOperationRow.request_key == "acceptance-synthetic-v1",
                )
            )
            == 1
        )


def test_prepare_failure_rolls_back_enrollment_and_csrf_restores_only_on_entry(
    delivery, test_settings, request
):
    d = delivery
    calls = []

    def prepare(sql, secret):
        calls.append(True)
        if len(calls) == 1:
            raise HTTPException(409, "Injected transactional preparation failure")

    client = server(d, test_settings, request, prepare=prepare)
    assert client.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 409
    assert client.cookies.get("xymphony_claim_session") is None
    with d["factory"]() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(CustomerSessionRow)
                .where(CustomerSessionRow.claim_id == d["claim"])
            )
            == 0
        )
    assert client.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 303
    customer_id, grant_id, _, _ = principal(d, client)
    client.cookies.delete("xymphony_claim_csrf")
    near_expiry = utcnow() + timedelta(minutes=10)
    with d["factory"].begin() as sql:
        sql.get(CustomerSessionRow, customer_id).expires_at = near_expiry
        sql.get(AccessGrantRow, grant_id).expires_at = near_expiry
    assert client.post("/v1/customer/access/logout", headers=ORIGIN).status_code == 403
    assert principal(d, client)[2] == near_expiry  # Invalid writes cannot renew authority.
    assert client.get("/v1/customer/claim").status_code == 200
    assert client.cookies.get("xymphony_claim_csrf") is None
    assert client.post(OPEN, headers=ORIGIN, follow_redirects=False).status_code == 303
    assert client.cookies.get("xymphony_claim_csrf") is not None
