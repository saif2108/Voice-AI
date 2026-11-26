from __future__ import annotations

from datetime import UTC, datetime
from ipaddress import IPv4Address
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import sessionmaker

from xymphony_api.claims.access_models import AccessGrantRow, CustomerSessionRow
from xymphony_api.claims.customer_access import secret_digest
from xymphony_api.claims.local_access_models import LocalAccessIssuanceRow
from xymphony_api.claims.notification_models import (
    NotificationAttemptRow,
    NotificationCommandRow,
    NotificationRow,
)
from xymphony_api.config import Settings
from xymphony_api.job_models import JobRow
from xymphony_api.models import MembershipRow, ProjectRow

ORIGIN = "http://localhost:3002"


@pytest.fixture(autouse=True)
def local_customer_origin(monkeypatch):
    monkeypatch.setenv("CUSTOMER_PUBLIC_ORIGIN", ORIGIN)
    monkeypatch.setenv("CUSTOMER_COOKIE_SECURE", "false")
    monkeypatch.setenv("CUSTOMER_LINK_SECONDS", "600")


@pytest.fixture
def loopback_client(client):
    # The shared TestClient defaults to the non-IP peer name "testclient".
    client._transport.client = ("127.0.0.1", 43120)
    return client


def create_claim(client: TestClient, project_id: str) -> UUID:
    result = client.post(
        f"/v1/projects/{project_id}/claims",
        headers={"Idempotency-Key": uuid4().hex},
        json={
            "requester_name": "Local Link Test Customer",
            "contact_phone": "+14155550123",
            "assistance_mode": "immediate",
        },
    )
    assert result.status_code == 201, result.text
    return UUID(result.json()["snapshot"]["claim"]["claim_id"])


def local_headers(key: str | None = None) -> dict[str, str]:
    headers = {"Origin": ORIGIN, "Host": "localhost:8000"}
    if key:
        headers["Idempotency-Key"] = key
    return headers


def issue(client: TestClient, project_id: str, claim_id: UUID, key: str | None = None):
    return client.post(
        f"/v1/projects/{project_id}/claims/{claim_id}/local-access-link",
        headers=local_headers(key or uuid4().hex),
    )


def test_owner_issues_hash_only_local_grant_without_delivery_side_effects(
    loopback_client, project_id, test_settings, test_engine, monkeypatch, caplog
):
    client = loopback_client
    monkeypatch.setattr(test_settings, "local_customer_link_issuance_enabled", True)
    claim_id = create_claim(client, project_id)
    staff_token = client.headers.pop("Authorization")
    unauthenticated = issue(client, project_id, claim_id)
    client.headers["Authorization"] = staff_token
    assert unauthenticated.status_code == 401
    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    with factory() as sql:
        before = (
            sql.scalar(select(func.count()).select_from(NotificationRow)),
            sql.scalar(select(func.count()).select_from(NotificationCommandRow)),
            sql.scalar(select(func.count()).select_from(NotificationAttemptRow)),
            sql.scalar(select(func.count()).select_from(JobRow)),
            sql.scalar(
                select(func.count())
                .select_from(CustomerSessionRow)
                .where(CustomerSessionRow.claim_id == claim_id)
            ),
        )
    key = uuid4().hex
    response = issue(client, project_id, claim_id, key)

    assert response.status_code == 201, response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    url = urlsplit(response.json()["url"])
    assert (url.scheme, url.hostname, url.path, url.query) == (
        "http",
        "localhost",
        "/claims/access",
        "",
    )
    token = url.fragment.removeprefix("token=")
    assert len(token) >= 40

    with factory() as sql:
        grant = sql.scalar(select(AccessGrantRow).where(AccessGrantRow.claim_id == claim_id))
        receipt = sql.scalar(
            select(LocalAccessIssuanceRow).where(LocalAccessIssuanceRow.claim_id == claim_id)
        )
        assert grant is not None and grant.project_id == UUID(project_id)
        assert grant.issued_by is not None and grant.generation == 1
        assert grant.token_hash == secret_digest(token)
        remaining = (grant.expires_at - datetime.now(UTC)).total_seconds()
        assert 590 <= remaining <= 600
        assert grant.token_hash != token
        assert receipt is not None and receipt.request_key == key
        assert receipt.actor_id == grant.issued_by and receipt.grant_id == grant.id
        assert not {"token", "url"}.intersection(receipt.__table__.columns.keys())
        after = (
            sql.scalar(select(func.count()).select_from(NotificationRow)),
            sql.scalar(select(func.count()).select_from(NotificationCommandRow)),
            sql.scalar(select(func.count()).select_from(NotificationAttemptRow)),
            sql.scalar(select(func.count()).select_from(JobRow)),
            sql.scalar(
                select(func.count())
                .select_from(CustomerSessionRow)
                .where(CustomerSessionRow.claim_id == claim_id)
            ),
        )
        assert after == before
        assert (
            sql.scalar(
                select(func.count())
                .select_from(CustomerSessionRow)
                .where(CustomerSessionRow.claim_id == claim_id)
            )
            == 0
        )
    assert token not in caplog.text


def test_local_grant_uses_existing_single_use_exchange_and_revoke(
    loopback_client, project_id, test_settings, test_engine, monkeypatch
):
    client = loopback_client
    monkeypatch.setattr(test_settings, "local_customer_link_issuance_enabled", True)
    claim_id = create_claim(client, project_id)
    issued = issue(client, project_id, claim_id)
    token = urlsplit(issued.json()["url"]).fragment.removeprefix("token=")
    exchange = client.post(
        "/v1/customer/access/exchange", headers={"Origin": ORIGIN}, json={"token": token}
    )
    assert exchange.status_code == 200
    assert exchange.headers["cache-control"] == "no-store"
    assert exchange.headers["referrer-policy"] == "no-referrer"
    assert (
        client.post(
            "/v1/customer/access/exchange", headers={"Origin": ORIGIN}, json={"token": token}
        ).status_code
        == 401
    )
    with sessionmaker(bind=test_engine, expire_on_commit=False)() as sql:
        grant = sql.scalar(select(AccessGrantRow).where(AccessGrantRow.claim_id == claim_id))
        customer = sql.scalar(
            select(CustomerSessionRow).where(CustomerSessionRow.claim_id == claim_id)
        )
        assert grant and grant.consumed_at
        assert customer and customer.grant_id == grant.id
    revoked = client.post(
        f"/v1/projects/{project_id}/claims/{claim_id}/access-links/{grant.id}/revoke",
        headers={"Idempotency-Key": uuid4().hex},
        json={"reason": "End local acceptance access"},
    )
    assert revoked.status_code == 200, revoked.text
    with sessionmaker(bind=test_engine, expire_on_commit=False)() as sql:
        customer = sql.scalar(
            select(CustomerSessionRow).where(CustomerSessionRow.claim_id == claim_id)
        )
        assert customer and customer.revoked_at
    assert client.get("/v1/customer/claim", headers={"Origin": ORIGIN}).status_code == 401


def test_capability_defaults_off_and_issuance_rejects_disabled_and_production(
    loopback_client, project_id, test_settings, monkeypatch
):
    client = loopback_client
    assert Settings.model_fields["local_customer_link_issuance_enabled"].default is False
    claim_id = create_claim(client, project_id)
    monkeypatch.setattr(test_settings, "local_customer_link_issuance_enabled", False)
    capability = client.get(
        f"/v1/projects/{project_id}/claims/{claim_id}/local-access-link-capability",
        headers=local_headers(),
    )
    assert capability.status_code == 200 and capability.json() == {"enabled": False}
    assert capability.headers["cache-control"] == "no-store"
    assert issue(client, project_id, claim_id).status_code == 404
    with pytest.raises(ValidationError, match="local customer link issuance"):
        Settings(
            _env_file=None, xymphony_env="production", local_customer_link_issuance_enabled=True
        )
    with pytest.raises(ValidationError, match="host peer"):
        Settings(
            _env_file=None,
            xymphony_env="production",
            local_customer_link_issuance_trusted_host_peer="172.19.0.1",
        )
    with pytest.raises(ValidationError, match="host peer"):
        Settings(
            _env_file=None,
            local_customer_link_issuance_enabled=False,
            local_customer_link_issuance_trusted_host_peer="172.19.0.1",
        )

    # Exercise the route's defense in depth independently of settings validation.
    monkeypatch.setattr(test_settings, "local_customer_link_issuance_enabled", True)
    monkeypatch.setattr(test_settings, "xymphony_env", "production")
    assert issue(client, project_id, claim_id).status_code == 404


def test_capability_accepts_only_explicit_loopback_published_host_peer(
    client, project_id, test_settings, test_engine, monkeypatch
):
    monkeypatch.setattr(test_settings, "local_customer_link_issuance_enabled", True)
    monkeypatch.setattr(
        test_settings, "local_customer_link_issuance_trusted_host_peer", IPv4Address("172.19.0.1")
    )
    claim_id = create_claim(client, project_id)
    path = f"/v1/projects/{project_id}/claims/{claim_id}/local-access-link-capability"

    with TestClient(client.app, client=("172.19.0.1", 43120)) as host_forwarded:
        host_forwarded.headers.update(client.headers)
        enabled = host_forwarded.get(path, headers=local_headers())
        assert enabled.status_code == 200
        assert enabled.json() == {"enabled": True}

        wrong_origin = host_forwarded.get(
            path, headers={**local_headers(), "Origin": "https://attacker.example"}
        )
        assert wrong_origin.status_code == 403
        assert wrong_origin.json()["code"] == "local_customer_origin_invalid"

        wrong_host = host_forwarded.get(
            path, headers={**local_headers(), "Host": "attacker.example"}
        )
        assert wrong_host.status_code == 403
        assert wrong_host.json()["code"] == "local_customer_origin_invalid"

    # A different network peer cannot claim the trusted host address through
    # client-controlled forwarding headers.
    with TestClient(client.app, client=("192.0.2.55", 43121)) as remote:
        remote.headers.update(client.headers)
        spoofed = remote.get(
            path,
            headers={
                **local_headers(),
                "X-Forwarded-For": "172.19.0.1",
                "X-Real-IP": "172.19.0.1",
                "Forwarded": "for=172.19.0.1;host=localhost:8000;proto=http",
            },
        )
    assert spoofed.status_code == 403
    assert spoofed.json()["code"] == "local_customer_origin_invalid"

    with sessionmaker(bind=test_engine, expire_on_commit=False)() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(AccessGrantRow)
                .where(AccessGrantRow.claim_id == claim_id)
            )
            == 0
        )


def test_idempotent_uncertain_retry_never_recovers_or_duplicates_token(
    loopback_client, project_id, test_settings, test_engine, monkeypatch
):
    client = loopback_client
    monkeypatch.setattr(test_settings, "local_customer_link_issuance_enabled", True)
    claim_id, key = create_claim(client, project_id), uuid4().hex
    first = issue(client, project_id, claim_id, key)
    assert first.status_code == 201
    second = issue(client, project_id, claim_id, key)
    assert (
        second.status_code == 409 and second.json()["code"] == "local_customer_issuance_uncertain"
    )
    assert "url" not in second.json()
    another_key = issue(client, project_id, claim_id)
    assert (
        another_key.status_code == 409
        and another_key.json()["code"] == "local_customer_active_grant_exists"
    )
    with sessionmaker(bind=test_engine, expire_on_commit=False)() as sql:
        assert (
            sql.scalar(
                select(func.count())
                .select_from(AccessGrantRow)
                .where(AccessGrantRow.claim_id == claim_id)
            )
            == 1
        )
        assert (
            sql.scalar(
                select(func.count())
                .select_from(LocalAccessIssuanceRow)
                .where(LocalAccessIssuanceRow.claim_id == claim_id)
            )
            == 1
        )


def test_viewer_unauthorized_project_cross_project_claim_and_unknown_claim_are_denied(
    loopback_client, project_id, identity, db_session, test_settings, monkeypatch
):
    client = loopback_client
    monkeypatch.setattr(test_settings, "local_customer_link_issuance_enabled", True)
    claim_id = create_claim(client, project_id)
    db_session.execute(
        update(MembershipRow).where(MembershipRow.user_id == identity[0]).values(role="viewer")
    )
    db_session.commit()
    assert issue(client, project_id, claim_id).status_code == 403

    # Restore owner for the remaining scoped checks.
    db_session.execute(
        update(MembershipRow).where(MembershipRow.user_id == identity[0]).values(role="owner")
    )
    organization_id = db_session.scalar(
        select(ProjectRow.organization_id).where(ProjectRow.id == UUID(project_id))
    )
    other_project = ProjectRow(
        id=uuid4(), organization_id=organization_id, name="Other", slug=f"other-{uuid4().hex[:8]}"
    )
    db_session.add(other_project)
    db_session.commit()
    other_claim_id = create_claim(client, str(other_project.id))
    assert issue(client, project_id, other_claim_id).status_code == 404
    assert issue(client, str(uuid4()), claim_id).status_code == 404
    assert issue(client, project_id, uuid4()).status_code == 404


def test_wrong_origin_and_remote_client_host_are_denied(
    loopback_client, project_id, identity, test_settings, monkeypatch
):
    client = loopback_client
    monkeypatch.setattr(test_settings, "local_customer_link_issuance_enabled", True)
    claim_id = create_claim(client, project_id)
    bad_origin = client.post(
        f"/v1/projects/{project_id}/claims/{claim_id}/local-access-link",
        headers={
            "Origin": "https://attacker.example",
            "Host": "localhost:8000",
            "Idempotency-Key": uuid4().hex,
        },
    )
    assert bad_origin.status_code == 403
    bad_host = client.post(
        f"/v1/projects/{project_id}/claims/{claim_id}/local-access-link",
        headers={"Origin": ORIGIN, "Host": "attacker.example", "Idempotency-Key": uuid4().hex},
    )
    assert bad_host.status_code == 403
    with TestClient(client.app, client=("192.0.2.55", 43120)) as remote:
        remote.headers.update(client.headers)
        response = remote.post(
            f"/v1/projects/{project_id}/claims/{claim_id}/local-access-link",
            headers={
                **local_headers(uuid4().hex),
                "X-Forwarded-For": "127.0.0.1",
                "X-Real-IP": "127.0.0.1",
                "Forwarded": "for=127.0.0.1;host=localhost:8000;proto=http",
            },
        )
    assert response.status_code == 403
