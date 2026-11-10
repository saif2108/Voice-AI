"""Authentication diagnostics must identify the boundary without leaking secrets."""

import json
import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from xymphony_api.claims.customer_access import denied
from xymphony_api.errors import register_exception_handlers
from xymphony_api.logging import JsonFormatter


def test_failed_customer_request_records_route_and_cookie_presence_only(caplog):
    app = FastAPI()
    register_exception_handlers(app)

    @app.post("/v1/customer/claim/voice-token")
    def rejected():
        raise denied()

    secret = "synthetic-secret-must-not-be-logged"
    with TestClient(app) as client, caplog.at_level(logging.WARNING):
        response = client.post(
            "/v1/customer/claim/voice-token?token=" + secret,
            headers={"Cookie": "xymphony_claim_session=" + secret},
        )
    assert response.status_code == 401
    record = next(r for r in caplog.records if r.getMessage() == "app_error")
    payload = json.loads(JsonFormatter().format(record))
    assert payload["route_template"] == "/v1/customer/claim/voice-token"
    assert payload["method"] == "POST"
    assert payload["customer_cookie_present"] is True
    assert secret not in json.dumps(payload)
