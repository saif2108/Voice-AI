"""Resume only the configured synthetic DB, preserving its claim and published version."""

import secrets

from dotenv import load_dotenv
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker


def main():
    import argparse
    import os

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--approved-voice-test", action="store_true")
    args = parser.parse_args()
    load_dotenv(".env")
    load_dotenv(".env.customer-fixture", override=True)
    if args.approved_voice_test:
        os.environ.update(VOICE_ENABLED="true", ENABLED_LLM_PROVIDERS='["groq"]')
    os.environ["AUTH_JWT_SECRET"] = secrets.token_urlsafe(48)
    from xymphony_api.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    assert settings.voice_enabled is args.approved_voice_test
    engine = create_engine(settings.database_url, hide_parameters=True)
    assert engine.url.database.startswith("xymphony_test_claims_")
    assert engine.url.host in {"localhost", "127.0.0.1"} and engine.url.port == 5433
    from xymphony_api.claims.models import ClaimRequestRow
    from xymphony_api.models import UserRow

    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as sql:
        user = sql.scalar(select(UserRow).where(UserRow.email == "claims-browser@example.test"))
        assert user is not None
        claim = sql.scalar(select(ClaimRequestRow).where(ClaimRequestRow.created_by == user.id))
        assert claim is not None
        project, actor, claim_id, phone = claim.project_id, user.id, claim.id, claim.contact_phone
    from xymphony_api.claims.messaging import MessagingSettings

    # Explicit synthetic local-only policy; no sending worker or live adapter.
    messaging = MessagingSettings().model_copy(
        update={
            "messaging_enabled": False,
            "messaging_destinations": {phone: "US"},
            "messaging_allowed_countries": ["US"],
            "messaging_reserve_microunits": 1,
            "messaging_daily_budget_microunits": 100,
            "messaging_channel_budget_microunits": {"sms": 100},
            "messaging_cooldown_seconds": 1,
        }
    )
    from tests.manual.fresh_customer_fixture import install_fresh_customer_fixture

    from xymphony_api.main import create_app

    app = create_app()
    install_fresh_customer_fixture(app, factory, project, actor, claim_id, messaging)
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8002, access_log=False)


if __name__ == "__main__":
    main()
