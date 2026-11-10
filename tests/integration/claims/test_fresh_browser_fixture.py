from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from tests.integration.claims.test_customer_delivery import delivery  # noqa: F401
from tests.manual.fresh_customer_fixture import install_fresh_customer_fixture

from xymphony_api.claims.access_models import AccessGrantRow
from xymphony_api.claims.contracts import utcnow
from xymphony_api.claims.customer_access import secret_digest
from xymphony_api.claims.notification_models import NotificationRow


def test_fixture_issues_distinct_single_use_grants_instead_of_reusing_consumed_token(delivery):  # noqa: F811
    d = delivery
    app = FastAPI()
    install_fresh_customer_fixture(
        app, d["factory"], d["project"], d["actor"], d["claim"], d["settings"]
    )
    tokens = []
    with TestClient(app, follow_redirects=False) as http:
        page = http.get("/browser-fixture")
        assert page.status_code == 200 and "#token=" not in page.text
        assert page.headers["referrer-policy"] == "same-origin"
        assert (
            http.post(
                "/browser-fixture/open", headers={"Origin": "https://evil.example"}
            ).status_code
            == 403
        )
        for _ in range(2):
            with d["factory"].begin() as sql:
                sql.execute(
                    update(NotificationRow)
                    .where(NotificationRow.project_id == d["project"])
                    .values(created_at=utcnow() - timedelta(seconds=5))
                )
            issued = http.post("/browser-fixture/open", headers={"Origin": "http://testserver"})
            assert issued.status_code == 303
            target = urlsplit(issued.headers["location"])
            assert target.netloc == "localhost:3002" and target.path == "/claims/access"
            token = parse_qs(target.fragment)["token"][0]
            tokens.append(token)
            with d["factory"]() as sql:
                grant = sql.scalar(
                    select(AccessGrantRow).where(AccessGrantRow.token_hash == secret_digest(token))
                )
                assert grant.claim_id == d["claim"] and grant.project_id == d["project"]
                assert (
                    grant.consumed_at is None
                    and grant.revoked_at is None
                    and grant.expires_at > utcnow()
                )
            request = {"json": {"token": token}, "headers": {"Origin": "http://localhost:3002"}}
            exchanged = d["client"].post("/v1/customer/access/exchange", **request)
            assert exchanged.status_code == 200
            assert d["client"].post("/v1/customer/access/exchange", **request).status_code == 401
    assert tokens[0] != tokens[1]
