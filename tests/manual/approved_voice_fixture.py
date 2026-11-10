"""Loopback-only, one-claim acceptance preparation. Never sends notifications."""

import argparse
import asyncio
import json
import os
import secrets
import signal
import threading
import time
from datetime import datetime
from functools import wraps
from http.cookies import SimpleCookie
from pathlib import Path
from uuid import UUID, uuid4

from dotenv import load_dotenv


def continuous_mode(state):
    if not state.get("until_stopped", False):
        return False
    if (
        os.environ.get("XYMPHONY_ACCEPTANCE_UNTIL_STOPPED") != "1"
        or os.environ.get("XYMPHONY_ENV", "development") not in {"development", "test"}
        or state.get("database") != "xymphony_test_claims_4eb5621f8c4746b2"
        or state.get("claim_id") != "9aa7ea9d-b92d-4d9b-99fd-d965f400fe9c"
    ):
        raise ValueError("Continuous acceptance requires explicit isolated synthetic scope")
    return True


def window_open(state, now):
    continuous = continuous_mode(state)
    if (
        state.get("pending_start_monotonic") is not None
        and now - state["pending_start_monotonic"] >= 15
    ):
        return False
    started = state.get("started_monotonic", state["started_at"])
    return state["status"] in {"armed", "running"} and (
        continuous or started is None or now - started < 270
    )


def hard_stop_due(state, now):
    if continuous_mode(state):
        return False
    started = state.get("started_monotonic", state["started_at"])
    return started is not None and now - started >= 295


def worker_error_closes_window(entry, *, session_id=None, started_at=None):
    if session_id is not None and entry.get("session_id") != session_id:
        return False
    if started_at is not None:
        try:
            if datetime.fromisoformat(entry["timestamp"]).timestamp() < started_at:
                return False
        except (KeyError, TypeError, ValueError):
            return False
    if entry.get("msg") == "stt_provider_error" and (
        entry.get("failure_category") == "session_start_rate"
        and isinstance(entry.get("retry_after_seconds"), (int, float))
        and 0 <= entry["retry_after_seconds"] <= 60
    ):
        return False  # A locally denied start never contacted the speech provider.
    if (
        entry.get("msg") == "llm_provider_error"
        and entry.get("failure_category") in {"rate_limit", "timeout", "provider"}
        and entry.get("retryable") is True
    ):
        return False  # A recoverable failed turn does not revoke the whole intake.
    if (
        entry.get("msg") == "voice_turn_failed"
        and entry.get("stage") == "stt"
        and entry.get("failure_category") in {"timeout", "provider", "rate_limit"}
        and entry.get("retryable") is True
    ):
        return False  # Only the failed speech turn ended; retain the existing approval.
    return entry.get("msg") in {
        "voice_turn_failed",
        "stt_provider_error",
        "llm_provider_error",
        "voice_worker_failed",
    }


class ApprovalWindow:
    """One durable attempt; an invalid HTTP request never consumes authorization."""

    def __init__(self, path, state, *, clock=time.monotonic, wall=time.time):
        self.path, self.state, self.clock, self.wall = path, state, clock, wall
        self.lock = threading.RLock()

    def record(self, event):
        history = self.state.setdefault("transitions", [])
        history.append({"event": event, "at": self.wall(), "status": self.state["status"]})
        self.state["transitions"] = history[-32:]
        save(self.path, self.state)

    def reserve(self):
        with self.lock:
            if not window_open(self.state, self.clock()):
                return False
            if self.state["started_at"] is None:
                self.state.update(
                    pending_start_monotonic=self.clock(), pending_start_at=self.wall()
                )
                self.record("start_reserved")
            return True

    def finish(self, successful):
        with self.lock:
            if self.state["status"] == "closed":
                return False
            if successful and self.state["started_at"] is None:
                self.state.update(
                    started_at=self.state["pending_start_at"],
                    started_monotonic=self.state["pending_start_monotonic"],
                    status="running",
                )
            self.state.pop("pending_start_at", None)
            self.state.pop("pending_start_monotonic", None)
            self.record("start_accepted" if successful else "start_rejected")
            return True

    def close(self, reason):
        with self.lock:
            if self.state["status"] == "closed":
                return False
            self.state.update(status="closed", closed_reason=reason, closed_at=self.wall())
            self.record("closed")
            return True

    def rejection(self):
        state = self.state
        reason = state.get("closed_reason")
        if reason == "270_second_cutoff_30_second_cleanup_margin" or (
            state["started_at"] is not None
            and not window_open(state, self.clock())
            and reason is None
        ):
            reason = "expired"
        if reason is None:
            reason = "unarmed"
        return {
            "code": "approval_closed",
            "message": "This voice test is closed"
            if state["status"] == "closed"
            else "Voice authorization is not available",
            "reason": reason,
            "retryable": False,
        }


def install_approval_gate(app, window, factory, project, claim, close):
    from fastapi.responses import JSONResponse

    from xymphony_api.claims.intake import CustomerIntake, customer_voice_valid
    from xymphony_api.errors import AppError
    from xymphony_api.models import SessionRow
    from xymphony_api.routes.customer_claims import customer

    serial = asyncio.Lock()

    @app.middleware("http")
    async def approved_start(request, call_next):
        if not request.url.path.endswith("/voice-token"):
            return await call_next(request)
        if request.url.path != "/v1/customer/claim/voice-token":
            return JSONResponse({"code": "acceptance_scope", "message": "Not approved"}, 403)
        with factory() as sql:
            try:
                service = customer(request, sql)  # Same cookie, origin, CSRF and context checks.
                if (
                    service.repo.customer.claim_id != claim
                    or service.repo.customer.project_id != project
                    or (
                        window.state.get("authorized_grant_id") is not None
                        and str(service.repo.customer.grant_id)
                        != window.state["authorized_grant_id"]
                    )
                ):
                    return JSONResponse(
                        {"code": "acceptance_scope", "message": "Not approved"}, 403
                    )
                receipt = CustomerIntake(service).current()
                runtime = (
                    sql.get(SessionRow, UUID(receipt.result["runtime_session_id"]))
                    if receipt else None
                )
                if (
                    receipt is not None
                    and receipt.customer_session_id != service.repo.customer.id
                    and runtime is not None
                    and customer_voice_valid(sql, runtime.id)
                ):
                    return JSONResponse(
                        {"code": "intake_owned_elsewhere", "message": "Operator recovery required"},
                        409,
                    )
                if runtime is None or str(runtime.id) != window.state.get("runtime_id"):
                    return JSONResponse(
                        {
                            "code": "acceptance_runtime_mismatch",
                            "message": "Prepare the authorized intake first",
                        },
                        409,
                    )
            except AppError as exc:
                return JSONResponse(
                    {"code": exc.code, "message": "Customer authorization failed"}, exc.status_code
                )
        async with serial:
            if not window.reserve():
                if window.state["status"] != "closed" and window.state["started_at"] is not None:
                    close("270_second_cutoff_30_second_cleanup_margin")
                return JSONResponse(window.rejection(), 409)
            try:
                response = await call_next(request)
            except BaseException:
                close("start_outcome_unknown")
                raise
            if not window.finish(200 <= response.status_code < 300):
                return JSONResponse(window.rejection(), 409)
            return response


def environment(path=None):
    load_dotenv(".env")
    load_dotenv(".env.customer-fixture", override=True)
    os.environ.update(
        VOICE_ENABLED="false",
        ENABLED_LLM_PROVIDERS='["groq"]',
        TELEPHONY_ENABLED="false",
        MESSAGING_ENABLED="false",
        CLAIM_MEDIA_ENABLED="false",
        CLAIM_AUDIO_STT_ENABLED="false",
        CLAIM_AUDIO_STT_UPLOAD_AUTHORIZED="false",
        HANDOFF_ENABLED="false",
    )
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import sessionmaker

    from xymphony_api.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    url = make_url(settings.database_url)
    assert url.host in {"localhost", "127.0.0.1"} and url.port == 5433
    assert url.database == "xymphony_test_claims_88f97a4087264903"
    if path is not None:
        state = json.loads(path.read_text())
        continuous_mode(state)
        if state.get("database") is not None:
            assert state["database"] == "xymphony_test_claims_4eb5621f8c4746b2"
            assert state["claim_id"] == "9aa7ea9d-b92d-4d9b-99fd-d965f400fe9c"
            os.environ["DATABASE_URL"] = url.set(database=state["database"]).render_as_string(
                hide_password=False
            )
            os.environ["CUSTOMER_VOICE_VERSIONS"] = json.dumps(
                {state["project_id"]: state["agent_version_id"]}
            )
            # Match the documented browser fixture, not the operator's real recipient
            # policy. This is after the exact isolated DB/claim checks above; sending
            # stays disabled and existing encryption/signing authority is not rotated.
            os.environ.update(
                MESSAGING_DESTINATIONS='{"+14155550128":"US"}',
                MESSAGING_ALLOWED_COUNTRIES='["US"]',
                MESSAGING_RESERVE_MICROUNITS="1",
                MESSAGING_DAILY_BUDGET_MICROUNITS="100",
                MESSAGING_CHANNEL_BUDGET_MICROUNITS='{"sms":100}',
            )
            get_settings.cache_clear()
            settings = get_settings()
    engine = create_engine(settings.database_url, hide_parameters=True)
    return settings, sessionmaker(engine, expire_on_commit=False)


def save(path, state):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2), encoding="utf-8")
    # Windows readers may briefly hold the destination without delete sharing.
    # Keep writes atomic; bounded retries never extend the approval clock.
    for attempt in range(50):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == 49:
                raise
            time.sleep(0.01)


def stable_fixture_jwt(settings, directory=None):
    """Persistent signing authority for one isolated fixture DB; never use in production."""
    from sqlalchemy.engine import make_url

    url = make_url(settings.database_url)
    if (
        settings.xymphony_env not in {"development", "test"}
        or url.host not in {"localhost", "127.0.0.1"}
        or url.port != 5433
        or not url.database
        or not url.database.startswith("xymphony_test_claims_")
    ):
        raise ValueError("Stable fixture JWT requires an isolated local test database")
    # .venv is ignored; no secret is committed, logged, returned by an endpoint,
    # or inherited from a production AUTH_JWT_SECRET environment variable.
    directory = directory or Path(__file__).resolve().parents[2] / ".venv" / "acceptance-config"
    directory.mkdir(parents=True, exist_ok=True)
    import hashlib

    scope = f"{url.host}:{url.port}/{url.database}"
    path = directory / (hashlib.sha256(scope.encode()).hexdigest() + ".json")
    candidate = {"scope": scope, "jwt_secret": secrets.token_urlsafe(48)}
    # Publish a complete file atomically, without replacing another launcher's
    # signing authority. A failed/truncated config is refused, never regenerated.
    temporary = directory / ("jwt-" + secrets.token_hex(16) + ".tmp")
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(candidate, output)
            output.flush()
            os.fsync(output.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            pass
    finally:
        temporary.unlink(missing_ok=True)
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
        secret = config["jwt_secret"]
        if (
            config["scope"] != scope
            or not isinstance(secret, str)
            or len(secret) != 64
            or any(
                c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_"
                for c in secret
            )
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError) as from_error:
        raise ValueError(
            "Invalid isolated fixture JWT configuration; refusing to rotate"
        ) from from_error
    return secret


def prepare(path):
    assert not path.exists(), "Preserve existing campaign; choose a new state path"
    _, factory = environment()
    from sqlalchemy import select

    from xymphony_api.claims.access_config import AccessSettings
    from xymphony_api.claims.contracts import Registration
    from xymphony_api.claims.service import ClaimService
    from xymphony_api.models import AgentVersionRow, SessionRow, UserRow

    project = UUID("9e885e5b-8718-42cd-bf30-6d7da5113f25")
    with factory.begin() as sql:
        assert not sql.scalar(select(SessionRow.id).where(SessionRow.livekit_room.is_not(None)))
        actor = sql.scalar(select(UserRow).where(UserRow.email == "claims-browser@example.test"))
        assert actor is not None
        version_id = AccessSettings().customer_voice_versions[str(project)]
        version = sql.get(AgentVersionRow, version_id)
        assert version and version.project_id == project and version.status == "published"
        result = ClaimService(sql, project, actor.id).register(
            Registration(
                requester_name="Synthetic Voice Acceptance Customer",
                contact_phone="+14155550128",
                assistance_mode="immediate",
            ),
            uuid4().hex,
        )
        state = dict(
            claim_id=str(result.snapshot.claim.claim_id),
            project_id=str(project),
            actor_id=str(actor.id),
            agent_version_id=str(version_id),
            runtime_id=None,
            status="prepared",
            started_at=None,
            closed_reason=None,
            heartbeat=time.time(),
        )
    save(path, state)
    print(json.dumps(state), flush=True)


def fixture(path):
    settings, factory = environment(path)
    state = json.loads(path.read_text())
    assert state["started_at"] is None and state["status"] in {"prepared", "ready", "armed"}
    if state["status"] == "armed":
        state["status"] = "ready"  # Restart before consumption; existing arm marker is retained.
    window = ApprovalWindow(path, state)
    lock = window.lock
    from sqlalchemy import select
    from tests.manual.fresh_customer_fixture import install_fresh_customer_fixture

    from xymphony_api.claims.customer_access import CustomerClaimService
    from xymphony_api.claims.intake import CustomerIntake
    from xymphony_api.claims.messaging import MessagingSettings
    from xymphony_api.config import get_settings
    from xymphony_api.main import create_app
    from xymphony_api.models import SessionRow
    from xymphony_api.services import SessionService

    os.environ["AUTH_JWT_SECRET"] = stable_fixture_jwt(settings)
    get_settings.cache_clear()
    settings = get_settings()
    app = create_app()
    project, actor, claim = (UUID(state[k]) for k in ("project_id", "actor_id", "claim_id"))
    messaging = MessagingSettings().model_copy(
        update={
            "messaging_enabled": False,
            "messaging_destinations": {"+14155550128": "US"},
            "messaging_allowed_countries": ["US"],
            "messaging_reserve_microunits": 1,
            "messaging_daily_budget_microunits": 100,
            "messaging_channel_budget_microunits": {"sms": 100},
            "messaging_cooldown_seconds": 1,
        }
    )
    install_fresh_customer_fixture(
        app, factory, project, actor, claim, messaging, recover_paused_owner=True
    )
    from tests.manual.direct_claim_access import install_direct_access

    def prepare_direct(sql, secret):
        from xymphony_api.errors import AppError

        with lock:
            if state["status"] == "closed" or state["started_at"] is not None:
                raise AppError(
                    code="approval_closed", message="Campaign already consumed", status_code=409
                )
        from tests.manual.direct_claim_access import prepare_synthetic_intake

        return prepare_synthetic_intake(sql, secret)

    def direct_prepared(runtime_id):
        with lock:
            state["runtime_id"] = runtime_id
            if state["status"] == "prepared":
                state["status"] = "ready"
            save(path, state)

    install_direct_access(
        app,
        factory,
        settings,
        enabled=os.environ.get("XYMPHONY_ACCEPTANCE_DIRECT_ACCESS") == "1",
        claim_id=claim,
        project_id=project,
        actor_id=actor,
        prepare=prepare_direct,
        prepared=direct_prepared,
    )
    # Fixture-only hook after the normal authorized exchange, in its existing
    # transaction. Prepare an intake, not a LiveKit token/room or provider call.
    from xymphony_api.routes.customer_claims import router as customer_router

    route = next(r for r in customer_router.routes if r.path == "/v1/customer/access/exchange")
    exchange = route.endpoint

    @wraps(exchange)
    def exchange_and_prepare(**kwargs):
        from xymphony_api.errors import AppError

        with lock:
            if state["started_at"] is not None or state["status"] == "closed":
                raise AppError(
                    code="approval_closed",
                    message="This test cannot issue another intake",
                    status_code=409,
                )
        result = exchange(**kwargs)
        cookies = SimpleCookie()
        for header in kwargs["response"].headers.getlist("set-cookie"):
            cookies.load(header)
        service = CustomerClaimService(kwargs["sql"], cookies["xymphony_claim_session"].value)
        assert service.repo.customer.claim_id == claim
        try:
            runtime = CustomerIntake(service).prepare(uuid4())
        except Exception as exc:
            # Schema metadata only; never print SQL, bound values or customer secrets.
            import logging

            original = getattr(exc, "orig", None)
            logging.getLogger(__name__).warning(
                "fixture_prepare_rejected",
                extra={
                    "code": getattr(getattr(original, "diag", None), "constraint_name", None),
                    "cause_code": getattr(original, "sqlstate", None),
                },
            )
            raise
        with lock:
            armed = path.with_suffix(".arm").exists()
            state.update(runtime_id=str(runtime.id), status="armed" if armed else "ready")
            if armed:
                # Do not leave an authorized click racing the watchdog's next tick.
                settings.voice_enabled = True
                os.environ["VOICE_ENABLED"] = "true"
            save(path, state)
        return result

    route.dependant.call = exchange_and_prepare
    route.endpoint = exchange_and_prepare

    def close(reason):
        first = window.close(reason)
        if not first and not state.get("cleanup_pending"):
            return
        with lock:
            settings.voice_enabled = False
            os.environ["VOICE_ENABLED"] = "false"
            state["cleanup_pending"] = True
            state["cleanup_attempts"] = state.get("cleanup_attempts", 0) + 1
            state["cleanup_retry_at"] = time.monotonic() + 1
            save(path, state)
        try:
            if state["runtime_id"]:
                with factory.begin() as sql:
                    row = sql.get(SessionRow, UUID(state["runtime_id"]), with_for_update=True)
                    if (
                        row
                        and row.livekit_room
                        and row.status not in {"completed", "failed", "terminated"}
                    ):
                        SessionService(sql).stop_session(
                            project, row.id, expected_room=row.livekit_room
                        )
        except Exception as exc:
            state["cleanup_error_type"] = type(exc).__name__
        else:
            state["cleanup_pending"] = False
            state.pop("cleanup_error_type", None)
        with lock:
            save(path, state)

    install_approval_gate(app, window, factory, project, claim, close)

    def watchdog():
        log = path.with_suffix(".worker.log")
        offset = 0
        while True:
            try:
                with lock:
                    if (
                        path.with_suffix(".arm").exists()
                        and state["status"] == "ready"
                        and state["started_at"] is None
                    ):
                        state["status"] = "armed"
                        settings.voice_enabled = True
                        os.environ["VOICE_ENABLED"] = "true"
                    state["heartbeat"] = time.time()
                    save(path, state)
                if state["started_at"] is not None and state["status"] != "closed":
                    if not window_open(state, time.monotonic()):
                        close("270_second_cutoff_30_second_cleanup_margin")
                    with factory() as sql:
                        row = sql.get(SessionRow, UUID(state["runtime_id"]))
                        unexpected = sql.scalar(
                            select(SessionRow.id).where(
                                SessionRow.livekit_room.is_not(None),
                                SessionRow.id != row.id,
                            )
                        )
                        if unexpected:
                            close("unexpected_voice_session")
                        elif row.status in {"completed", "failed", "terminated"}:
                            close("session_" + row.status)
                    if log.exists():
                        with log.open(encoding="utf-8", errors="replace") as source:
                            source.seek(offset)
                            lines = source.readlines()
                            offset = source.tell()
                        for line in lines:
                            try:
                                entry = json.loads(line)
                            except ValueError:
                                continue
                            if worker_error_closes_window(
                                entry,
                                session_id=state["runtime_id"],
                                started_at=state["started_at"],
                            ):
                                state["closed_event"] = {
                                    k: entry.get(k)
                                    for k in (
                                        "timestamp",
                                        "msg",
                                        "session_id",
                                        "turn_id",
                                        "failure_category",
                                    )
                                }
                                close("provider_or_worker_error")
                elif (
                    state["status"] != "closed" and state.get("pending_start_monotonic") is not None
                ):
                    if time.monotonic() - state["pending_start_monotonic"] >= 15:
                        close("start_timeout")
                if (
                    state["status"] == "closed"
                    and state.get("cleanup_pending")
                    and state.get("cleanup_attempts", 0) < 5
                    and time.monotonic() >= state["cleanup_retry_at"]
                ):
                    close(state["closed_reason"])
                time.sleep(0.25)
            except Exception as exc:
                print("Approval watchdog fail-closed:", type(exc).__name__, flush=True)
                state["watchdog_error_type"] = type(exc).__name__
                close("watchdog_error")
                return

    threading.Thread(target=watchdog, daemon=True).start()
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8002, access_log=False)


def worker(path):
    environment(path)
    from xymphony_api.config import get_settings

    def fence():
        signalled = False
        previous = None
        while True:
            try:
                state = json.loads(path.read_text())
                previous = state
            except (OSError, ValueError):
                # A lost approval file must not leave the worker enabled.
                state = dict(previous or {"started_at": None, "heartbeat": 0})
                state["status"] = "closed"
            healthy = 0 <= time.time() - state["heartbeat"] < 5
            try:
                enabled = healthy and window_open(state, time.monotonic())
            except ValueError:
                enabled = False
                state["status"] = "closed"
            os.environ["VOICE_ENABLED"] = "true" if enabled else "false"
            get_settings.cache_clear()
            if state["started_at"] is not None:
                if state["status"] == "closed" or not healthy:
                    if not signalled:
                        signalled = True
                        signal.raise_signal(signal.SIGINT)
                if hard_stop_due(state, time.monotonic()):
                    os._exit(124)  # Own process only; no paid execution past the approval.
            time.sleep(0.25)

    threading.Thread(target=fence, daemon=True).start()
    import sys

    from xymphony_runtime_worker.main import main

    sys.argv = ["xymphony-runtime-worker", "--serve"]
    main()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "fixture", "api", "worker", "arm", "status"])
    parser.add_argument("--state", type=Path, required=True)
    args = parser.parse_args()
    path = args.state.resolve()
    assert path.parent == Path(".venv/acceptance-evidence").resolve()
    if args.action == "prepare":
        prepare(path)
    elif args.action == "fixture":
        fixture(path)
    elif args.action == "worker":
        worker(path)
    elif args.action == "arm":
        state = json.loads(path.read_text())
        assert state["status"] in {"prepared", "ready"} and state["started_at"] is None
        assert state["status"] != "ready" or state["runtime_id"]
        assert 0 <= time.time() - state["heartbeat"] < 5
        with path.with_suffix(".arm").open("x", encoding="utf-8") as marker:
            marker.write("One approved synthetic session; maximum five minutes")
        print("Arm requested; the watchdog waits for an authenticated intake")
    elif args.action == "status":
        print(path.read_text())
    else:
        environment(path)
        import uvicorn

        uvicorn.run(
            "xymphony_api.main:create_app",
            factory=True,
            host="127.0.0.1",
            port=8000,
            access_log=False,
        )


if __name__ == "__main__":
    main()
