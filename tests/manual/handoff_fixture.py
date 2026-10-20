"""Explicit browser-only M10 adapter; no production env can select this provider."""

import asyncio
import threading
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import Depends
from tests.manual.call_media_fixture import start_fixture as media_fixture

from xymphony_api.auth import current_user_id
from xymphony_api.deps import get_db_session
from xymphony_api.jobs import JobLedger
from xymphony_api.models import SessionRow
from xymphony_api.routes.handoffs import service
from xymphony_api.telephony.handoff import Handoffs
from xymphony_api.telephony.handoff_jobs import acknowledge_yield, execute_handoff, recover_handoffs
from xymphony_api.telephony.handoff_models import HandoffRow
from xymphony_api.telephony.handoff_provider import HandoffObservation, HandoffSettings
from xymphony_api.telephony.models import CallAttemptRow
from xymphony_api.worker_coordination import WorkerCoordinator


def start_fixture(app, engine, project, actor, claim, stop):
    factory, attempt_id = media_fixture(engine, project, actor, claim, stop, keep_connected=True)
    with factory.begin() as sql:
        a = sql.get(CallAttemptRow, attempt_id)
        runtime = sql.get(SessionRow, a.runtime_session_id)
        runtime.status, runtime.livekit_room = "active", a.room
        runtime_id, org = runtime.id, runtime.organization_id
    coordinator = WorkerCoordinator(factory)
    worker = coordinator.register(
        organization_id=org, project_id=project, identity="synthetic-handoff-worker"
    )
    assert coordinator.claim(worker, runtime_id)
    generation = coordinator.generation(worker, runtime_id)
    with factory.begin() as sql:
        a = sql.get(CallAttemptRow, attempt_id)
        a.worker_id, a.worker_generation = worker, generation
        a.dispatch_intent_at = datetime.now(UTC)
        a.provider_call_id = "synthetic-customer-" + a.id.hex
    settings = HandoffSettings(_env_file=None, enabled=True, operators={str(actor): "+14155550129"})

    user_dependency = Depends(current_user_id)
    sql_dependency = Depends(get_db_session)

    def fixture_service(project_id, user=user_dependency, sql=sql_dependency):

        return Handoffs(sql, UUID(str(project_id)), user, settings)

    app.dependency_overrides[service] = fixture_service

    class SyntheticHuman:
        calls = 0
        released = False

        async def invite(self, target):
            self.calls += 1
            return HandoffObservation("accepted", "synthetic-" + target.handoff_id)

        async def observe(self, target):
            return HandoffObservation(
                "missing" if self.released else "joined",
                None if self.released else "synthetic-" + target.handoff_id,
            )

        async def release(self, target):
            self.released = True

    from xymphony_api.config import get_settings
    from xymphony_api.telephony.config import TelephonySettings
    from xymphony_api.telephony.orchestration import CallOrchestrator
    from xymphony_realtime.telephony import CallObservation

    class SyntheticSIP:
        async def initiate_call(self, target):
            raise AssertionError("Browser fixture must never dial")

        async def get_call_status(self, target):
            return CallObservation(
                "connected", "synthetic-sid", "synthetic-customer-" + attempt_id.hex
            )

        async def terminate_call(self, target):
            return None  # Explicit test-only carrier acknowledgement.

    orchestrator = CallOrchestrator(factory, TelephonySettings(_env_file=None), get_settings())
    sip = SyntheticSIP()
    human, ledger = SyntheticHuman(), JobLedger(factory)

    def run():
        while not stop.wait(1):
            coordinator.heartbeat(worker, runtime_id, generation)
            recover_handoffs(factory)
            job = ledger.claim(uuid4(), kinds=("claim_handoff", "claim_call"), project_id=project)
            if not job:
                continue
            try:
                if job.kind == "claim_call":
                    asyncio.run(orchestrator.execute(job, sip))
                    continue
                with factory.begin() as sql:
                    row = sql.get(HandoffRow, UUID(job.payload["handoff_id"]))
                    if row and row.state == "preparing" and not row.ai_yielded_at:
                        # Synthetic worker teardown evidence; never real microphone/media.
                        acknowledge_yield(sql, runtime_id, worker, generation)
                        sql.get(SessionRow, runtime_id).status = "paused"
                asyncio.run(execute_handoff(factory, job, human, settings))
                ledger.finish(job)
            except Exception:
                ledger.fail(job, category="synthetic_handoff_failed", retryable=False)

    threading.Thread(target=run, daemon=True).start()
