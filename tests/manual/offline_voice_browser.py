"""Opt-in real browser/WebRTC/SQL acceptance; only vendor SDK/HTTP boundaries doubled.

Never runs against the source database: setup clones the existing synthetic database
into a fresh retained local test DB. Claim UUID, tenant, schema and agent are preserved.
Run setup, api and worker from the repository root. No external provider is contacted.
"""

import argparse
import asyncio
import json
import math
import os
import struct
import subprocess
import wave
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[2]
STATE_NAME = os.getenv("XYMPHONY_OFFLINE_STATE", "offline-browser.json")
assert Path(STATE_NAME).name == STATE_NAME and STATE_NAME.startswith("offline-browser")
STATE = ROOT / ".venv/acceptance-evidence" / STATE_NAME
CLAIM = "9aa7ea9d-b92d-4d9b-99fd-d965f400fe9c"
PROJECT = "c9f5cfd8-0919-42a5-9509-66e5b308a296"
ACTOR = "ab0b8cd3-b0a5-4097-b444-6d0044b98984"
VERSION = "d8fb1e2b-8610-4970-93d3-4bc38d81cb93"
SCRIPTS = [
    "I'm reporting a car accident. It happened yesterday around 6 PM India time. "
    "My car was damaged on the front bumper.",
    "The incident location was Synthetic Cedar Road.",
    "Correction: the rear bumper was damaged, not the front bumper.",
    "The rear bumper has a visible dent.",
    "The car was parked when it was hit.",
    "No one was injured in this accident.",
    "I do not have any other vehicle details.",
    "That is all for now. Please keep the rear bumper correction.",
]
# Runner contract: save the manual location after turn 2; await 16 new saved
# messages after turn 8. Every later proposal deliberately repeats Cedar Road
# to verify that it cannot overwrite the saved manual location correction.
BURST_START_SECONDS = (3, 25, 48, 71, 94, 117, 140, 163)
BURST_DURATION_SECONDS = 2
WAV_DURATION_SECONDS = 190
assert len(SCRIPTS) == len(BURST_START_SECONDS) == 8


def configuration():
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url
    from sqlalchemy.orm import sessionmaker
    from tests.manual.approved_voice_fixture import environment

    from xymphony_api.config import get_settings

    settings, _ = environment()
    state = json.loads(STATE.read_text())
    assert state["database"].startswith("xymphony_test_claims_browser_")
    url = make_url(settings.database_url).set(database=state["database"])
    os.environ.update(
        DATABASE_URL=url.render_as_string(hide_password=False),
        LIVEKIT_URL="ws://127.0.0.1:7880",
        LIVEKIT_API_KEY="devkey",
        LIVEKIT_API_SECRET="secret",
        ASSEMBLYAI_API_KEY="offline-only",
        GROQ_API_KEY="offline-only",
        SARVAM_API_KEY="offline-only",
        VOICE_ENABLED="true",
        CUSTOMER_PUBLIC_ORIGIN="http://localhost:3002"
        if os.getenv("XYMPHONY_OFFLINE_REUSE_DASHBOARD") == "1"
        else "http://localhost:3012",
        CUSTOMER_COOKIE_SECURE="false",
        CORS_ORIGINS=json.dumps(
            [
                "http://localhost:3002"
                if os.getenv("XYMPHONY_OFFLINE_REUSE_DASHBOARD") == "1"
                else "http://localhost:3012"
            ]
        ),
        CUSTOMER_VOICE_VERSIONS=json.dumps({PROJECT: VERSION}),
    )
    get_settings.cache_clear()
    return get_settings(), sessionmaker(
        create_engine(url, hide_parameters=True), expire_on_commit=False
    )


def setup():
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    from tests.manual.approved_voice_fixture import environment

    assert not STATE.exists(), "Preserve prior browser evidence; do not overwrite"
    settings, _ = environment()
    source = make_url(settings.database_url).set(database="xymphony_test_claims_4eb5621f8c4746b2")
    name = "xymphony_test_claims_browser_" + uuid4().hex[:12]
    dump = STATE.with_suffix(".dump")
    with dump.open("xb") as out:
        subprocess.run(
            [
                "docker",
                "exec",
                "xymphony-postgres",
                "pg_dump",
                "-U",
                source.username,
                "-Fc",
                source.database,
            ],
            stdout=out,
            check=True,
        )
    engine = create_engine(
        source.set(database="postgres"), isolation_level="AUTOCOMMIT", hide_parameters=True
    )
    with engine.connect() as sql:
        sql.execute(text(f'CREATE DATABASE "{name}"'))
    with dump.open("rb") as inp:
        subprocess.run(
            [
                "docker",
                "exec",
                "-i",
                "xymphony-postgres",
                "pg_restore",
                "-U",
                source.username,
                "-d",
                name,
                "--no-owner",
            ],
            stdin=inp,
            check=True,
        )
    STATE.write_text(json.dumps({"database": name, "claim_id": CLAIM}))
    # A controlled synthetic source has energy bursts and silence; no device capture.
    audio = STATE.with_suffix(".wav")
    with wave.open(str(audio), "wb") as wav:
        wav.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
        for second in range(WAV_DURATION_SECONDS):
            active = any(
                start <= second < start + BURST_DURATION_SECONDS for start in BURST_START_SECONDS
            )
            wav.writeframes(
                b"".join(
                    struct.pack(
                        "<h", int(12000 * math.sin(i * 2 * math.pi * 260 / 48000)) if active else 0
                    )
                    for i in range(48000)
                )
            )
    print("Created isolated browser copy; original database unchanged:", name)


def api():
    import uvicorn
    from fastapi import Request, Response
    from tests.manual.fresh_customer_fixture import install_fresh_customer_fixture

    from xymphony_api.claims.messaging import MessagingSettings
    from xymphony_api.main import create_app

    _, factory = configuration()
    app = create_app()
    messaging = MessagingSettings().model_copy(
        update={
            "messaging_enabled": False,
            "messaging_destinations": {"+14155550128": "US"},
            "messaging_allowed_countries": ["US"],
            "messaging_cooldown_seconds": 1,
            "messaging_reserve_microunits": 1,
            "messaging_daily_budget_microunits": 100,
            "messaging_channel_budget_microunits": {"sms": 100},
        }
    )
    install_fresh_customer_fixture(
        app,
        factory,
        UUID(PROJECT),
        UUID(ACTOR),
        UUID(CLAIM),
        messaging,
        recover_paused_owner=True,
    )
    # Preparation uses the existing authenticated application route, not an auth bypass.
    from functools import wraps
    from http.cookies import SimpleCookie

    from xymphony_api.claims.customer_access import CustomerClaimService
    from xymphony_api.claims.intake import CustomerIntake
    from xymphony_api.routes.customer_claims import router

    route = next(r for r in router.routes if r.path == "/v1/customer/access/exchange")
    original = route.endpoint

    @wraps(original)
    def prepare(**kwargs):
        result = original(**kwargs)
        cookies = SimpleCookie()
        for header in kwargs["response"].headers.getlist("set-cookie"):
            cookies.load(header)
        service = CustomerClaimService(kwargs["sql"], cookies["xymphony_claim_session"].value)
        assert str(service.repo.customer.claim_id) == CLAIM
        CustomerIntake(service).prepare(uuid4())
        return result

    route.dependant.call = prepare

    # Deny all routes capable of sending externally even in a misconfigured test.
    @app.middleware("http")
    async def no_external(request: Request, call_next):
        if any(part in request.url.path for part in ["call-requests", "notifications", "submit"]):
            return Response(status_code=403)
        return await call_next(request)

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=8002 if os.getenv("XYMPHONY_OFFLINE_REUSE_DASHBOARD") == "1" else 8012,
        access_log=False,
    )


def speech_double(script):
    """SDK boundary double: one final per PCM burst, reusable until disconnect.

    Silence endpoints model vendor end_of_turn. force_endpoint models local VAD
    completion. Neither ends the SDK connection or emits twice for one burst.
    """
    from assemblyai.streaming.v3 import RealTimeEvents, TurnEvent

    class Speech:
        def __init__(self, *args, **kwargs):
            self.handlers = {}
            self._websocket = NS(close_code=None)
            self._stop_event = asyncio.Event()
            self._pending_speech = False
            self._silence_ms = 0
            self._turn_order = 0
            self._sample_rate = 16_000

        def on(self, kind, callback):
            self.handlers[kind] = callback

        async def connect(self, params):
            self._sample_rate = params.sample_rate
            await self.handlers[RealTimeEvents.Begin](self, NS(id="offline-" + uuid4().hex))

        async def stream(self, data):
            if self._stop_event.is_set():
                return
            # The synthetic source is signed 16-bit mono tone/silence. Do not
            # emit immediately on the first frame: the same burst spans many
            # frames and must not become several utterances on a reused socket.
            samples = struct.iter_unpack("<h", data[: len(data) - len(data) % 2])
            voiced = any(abs(value) >= 1000 for (value,) in samples)
            if voiced:
                self._pending_speech = True
                self._silence_ms = 0
            elif self._pending_speech:
                self._silence_ms += len(data) * 1000 / (2 * self._sample_rate)
                if self._silence_ms >= 400:
                    await self.force_endpoint()

        async def force_endpoint(self):
            if self._stop_event.is_set() or not self._pending_speech:
                return
            self._pending_speech = False
            self._silence_ms = 0
            index = script["index"]
            if index >= len(SCRIPTS):
                return
            script["index"] += 1
            turn_order = self._turn_order
            self._turn_order += 1
            await self.handlers[RealTimeEvents.Turn](
                self,
                TurnEvent(
                    type="Turn",
                    turn_order=turn_order,
                    turn_is_formatted=False,
                    end_of_turn=True,
                    transcript=SCRIPTS[index],
                    end_of_turn_confidence=1,
                    words=[],
                ),
            )

        async def disconnect(self, *, terminate):
            if self._stop_event.is_set():
                return
            if terminate:
                await self.force_endpoint()
                await self.handlers[RealTimeEvents.Termination](self, NS())
            self._pending_speech = False
            self._stop_event.set()
            self._websocket.close_code = 1000

    return Speech


def worker():
    import assemblyai.streaming.v3 as speech_sdk
    import httpx

    import xymphony_runtime_worker.bootstrap as bootstrap
    from xymphony_providers.assemblyai_stt import AssemblyAISTTProvider
    from xymphony_providers.groq_llm import GroqLLMProvider
    from xymphony_providers.sarvam_tts import SarvamTTSProvider

    configuration()
    from xymphony_api.logging import configure_logging

    configure_logging()
    script = {"index": 0, "requests": 0}

    speech_sdk.AsyncRealTimeTranscriber = speech_double(script)

    async def completion(**kwargs):
        script["requests"] += 1
        user = next(m["content"] for m in reversed(kwargs["messages"]) if m["role"] == "user")
        index = next(i for i, value in enumerate(SCRIPTS) if value == user)

        async def chunks():
            if kwargs["messages"][-1]["role"] != "tool":
                assert kwargs["parallel_tool_calls"] is False
                date = (datetime.now(UTC) - timedelta(days=1)).date().isoformat()
                proposals = (
                    [
                        {"field_id": "incidentDate", "value": date},
                        {
                            "field_id": "incidentDescription",
                            "value": "Car accident around 6 PM India time; front bumper damaged.",
                        },
                    ]
                    if index == 0
                    else [{"field_id": "incidentLocation", "value": "Synthetic Cedar Road"}]
                    if index == 1
                    else [
                        {
                            "field_id": "incidentDescription",
                            "value": "Car accident around 6 PM India time; rear bumper damaged.",
                        },
                        {"field_id": "incidentLocation", "value": "Synthetic Cedar Road"},
                    ]
                )
                args = json.dumps({"proposals": proposals})
                for n, fragment in enumerate([args[:25], args[25:]]):
                    delta = NS(
                        index=0,
                        id=f"offline-{index}" if n == 0 else None,
                        function=NS(
                            name="propose_claim_fields" if n == 0 else None, arguments=fragment
                        ),
                    )
                    yield NS(
                        choices=[NS(delta=NS(content=None, tool_calls=[delta]), finish_reason=None)]
                    )
                yield NS(
                    choices=[
                        NS(delta=NS(content=None, tool_calls=None), finish_reason="tool_calls")
                    ]
                )
            else:
                answer = [
                    "Where did the accident happen?",
                    "Which part of the car was damaged?",
                    "I have recorded the correction. Please review the saved details.",
                    "I have kept the rear bumper correction. Is there anything else?",
                    "Thank you. Was anyone injured?",
                    "Thank you for confirming. Do you have other vehicle details?",
                    "Understood. Is there anything else you would like to add?",
                    "Please review the saved details and your manual location correction.",
                ][index]
                yield NS(
                    choices=[NS(delta=NS(content=answer, tool_calls=None), finish_reason="stop")]
                )

        return chunks()

    bootstrap.create_llm_provider = lambda *a, **k: GroqLLMProvider(
        model="openai/gpt-oss-20b",
        api_key="offline-only",
        client=NS(chat=NS(completions=NS(create=completion))),
    )
    bootstrap.create_stt_provider = lambda *a, **k: AssemblyAISTTProvider(
        api_key="offline-browser-only", model="universal-streaming"
    )
    # Real Sarvam adapter/decoder, only the HTTP endpoint is doubled with PCM tones.
    pcm = b"".join(
        struct.pack("<h", int(6000 * math.sin(i * 2 * math.pi * 440 / 16000))) for i in range(16000)
    )
    bootstrap.create_tts_provider = lambda *a, **k: SarvamTTSProvider(
        api_key="offline-only",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=pcm, headers={"content-type": "audio/pcm"})
        ),
    )
    from xymphony_runtime_worker.main import serve_voice_sessions

    asyncio.run(serve_voice_sessions(poll_seconds=0.25))


def cleanup():
    from sqlalchemy import select

    from xymphony_api.claims.models import ClaimSessionRow
    from xymphony_api.models import SessionRow
    from xymphony_api.services import SessionService

    _, factory = configuration()
    with factory.begin() as sql:
        for row in sql.scalars(
            select(SessionRow)
            .join(ClaimSessionRow, ClaimSessionRow.runtime_session_id == SessionRow.id)
            .where(ClaimSessionRow.claim_id == UUID(CLAIM), SessionRow.project_id == UUID(PROJECT))
        ):
            if row.livekit_room:
                SessionService(sql).stop_session(
                    UUID(PROJECT), row.id, expected_room=row.livekit_room
                )
    print("Stopped only the isolated browser copy's rooms through SessionService")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["setup", "api", "worker", "cleanup"])
    action = parser.parse_args().action
    {"setup": setup, "api": api, "worker": worker, "cleanup": cleanup}[action]()
