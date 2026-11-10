"""Explicit synthetic entry uses real customer authorization after bootstrap."""

from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from tests.integration.claims.test_browser_intake import intake  # noqa: F401
from tests.integration.claims.test_customer_delivery import delivery  # noqa: F401
from tests.integration.claims.test_runtime import bound  # noqa: F401
from tests.manual.direct_claim_access import install_direct_access


def test_direct_access_scope_csrf_refresh_and_no_fallback(delivery, test_settings):  # noqa: F811
    d = delivery
    app = FastAPI()
    kwargs = dict(claim_id=d["claim"], project_id=d["project"], actor_id=d["actor"])
    install_direct_access(app, d["factory"], test_settings, enabled=False, **kwargs)
    assert d["client"].get("/acceptance-customer").status_code == 404
    with pytest.raises(ValueError):
        install_direct_access(
            app,
            d["factory"],
            test_settings.model_copy(update={"xymphony_env": "production"}),
            enabled=True,
            **kwargs,
        )
    with pytest.raises(ValueError):
        install_direct_access(
            app, d["factory"], test_settings, enabled=True, **{**kwargs, "project_id": uuid4()}
        )
    install_direct_access(app, d["factory"], test_settings, enabled=True, **kwargs)
    assert d["client"].get("/v1/customer/claim").status_code == 401


def test_direct_entry_prepares_normal_intake_and_preserves_access_across_pause(
    intake,  # noqa: F811
    test_settings,
    request,
):
    from tests.manual.direct_claim_access import prepare_synthetic_intake

    d = intake
    prepared = []

    def prepare(sql, secret):
        return prepare_synthetic_intake(sql, secret)

    app = FastAPI()
    install_direct_access(
        app,
        d["factory"],
        test_settings,
        enabled=True,
        claim_id=d["claim"],
        project_id=d["project"],
        actor_id=d["actor"],
        prepare=prepare,
        prepared=prepared.append,
    )
    app.mount("/", d["client"].app)
    client = TestClient(app)
    request.addfinalizer(client.close)
    d = {**d, "client": client}
    response = d["client"].post(
        "/v1/customer/acceptance/open",
        headers={"Origin": "http://localhost:3002"},
        follow_redirects=False,
    )
    assert response.status_code == 303 and prepared
    headers = {
        "Origin": "http://localhost:3002",
        "X-Claim-Context": str(d["claim"]),
        "X-CSRF-Token": d["client"].cookies.get("xymphony_claim_csrf"),
    }
    for _ in range(2):
        started = d["client"].post(
            "/v1/customer/claim/voice-token", headers=headers, json={"connection_id": str(uuid4())}
        )
        assert started.status_code == 200
        assert started.json()["session_id"] == prepared[0]
        assert (
            d["client"]
            .post(
                "/v1/customer/claim/voice-stop",
                headers=headers,
                json={"room_name": started.json()["room_name"]},
            )
            .status_code
            == 200
        )
        assert d["client"].get("/v1/customer/claim").status_code == 200
    endpoint = "/v1/customer/acceptance/open"
    assert d["client"].post(endpoint, headers={"Origin": "https://evil.example"}).status_code == 403
    assert (
        d["client"]
        .post(endpoint + "?claim=other", headers={"Origin": "http://localhost:3002"})
        .status_code
        == 403
    )
    response = d["client"].post(
        endpoint, headers={"Origin": "http://localhost:3002"}, follow_redirects=False
    )
    assert response.status_code == 303
    for _ in range(3):
        response = d["client"].get("/v1/customer/claim")
        assert response.status_code == 200
        assert response.json()["claim"]["claim_id"] == str(d["claim"])
    from datetime import timedelta

    from sqlalchemy import select

    from xymphony_api.claims.access_models import CustomerSessionRow
    from xymphony_api.claims.contracts import utcnow
    from xymphony_api.claims.customer_access import secret_digest

    with d["factory"]() as sql:
        principal = sql.scalar(
            select(CustomerSessionRow).where(
                CustomerSessionRow.secret_hash
                == secret_digest(client.cookies.get("xymphony_claim_session"))
            )
        )
        assert principal.expires_at > utcnow() + timedelta(hours=23)
        principal_id = principal.id
    with d["factory"].begin() as sql:
        sql.get(CustomerSessionRow, principal_id).revoked_at = utcnow()
    assert client.get("/v1/customer/claim").status_code == 401
    d["client"].cookies.clear()
    assert d["client"].get("/v1/customer/claim").status_code == 401
