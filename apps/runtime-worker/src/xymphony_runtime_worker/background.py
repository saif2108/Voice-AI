"""Bounded independently supervised PostgreSQL indexing/evaluation consumer."""

import asyncio
import logging
import signal
from uuid import uuid4

from dotenv import load_dotenv

from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory, reset_engine
from xymphony_api.errors import AppError
from xymphony_api.index_jobs import execute_index
from xymphony_api.job_models import JobRow
from xymphony_api.jobs import JobLedger
from xymphony_api.logging import configure_logging
from xymphony_api.worker_coordination import WorkerCoordinator
from xymphony_contracts.provider import ProviderError
from xymphony_rag.embeddings import EmbeddingInitializationError

logger = logging.getLogger(__name__)


async def execute_job(ledger: JobLedger, job: JobRow) -> None:
    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(5)
            await asyncio.to_thread(ledger.heartbeat, job)

    async def handle() -> None:
        if job.kind == "document_index":
            await asyncio.to_thread(execute_index, ledger.factory, job)
        elif job.kind == "evaluation":
            from xymphony_api.evaluation_jobs import execute_evaluation

            async with asyncio.timeout(get_settings().evaluation_deadline_seconds):
                await execute_evaluation(ledger.factory, job)
        elif job.kind == "memory_extract":
            from xymphony_api.memory_extraction import execute_extraction

            await execute_extraction(ledger.factory, job)
        elif job.kind == "claim_call":
            from xymphony_api.telephony.jobs import execute_call

            await execute_call(ledger.factory, job)
        elif job.kind == "claim_notification":
            from xymphony_api.claims.notification_jobs import execute_notification

            await execute_notification(ledger.factory, job)
        elif job.kind == "claim_handoff":
            from xymphony_api.telephony.handoff_jobs import execute_handoff

            await execute_handoff(ledger.factory, job)
        elif job.kind == "claim_call_media":
            from xymphony_api.claims.media_jobs import execute_media

            await asyncio.to_thread(execute_media, ledger.factory, job)
        elif job.kind in {"claim_pdf", "claim_evidence_scan"}:
            from xymphony_api.claims.review_jobs import execute_pdf, execute_scan

            await asyncio.to_thread(
                execute_pdf if job.kind == "claim_pdf" else execute_scan, ledger.factory, job
            )
        else:
            raise ValueError("unsupported job kind")

    work = asyncio.create_task(handle())
    watch = asyncio.create_task(heartbeat())
    try:
        done, _ = await asyncio.wait({work, watch}, return_when=asyncio.FIRST_COMPLETED)
        if work not in done:
            watch.result()
        await work
        if job.kind not in {"claim_call", "claim_notification"}:
            await asyncio.to_thread(ledger.finish, job)
    except asyncio.CancelledError:
        if job.kind in {"evaluation", "memory_extract", "claim_call", "claim_notification"}:
            work.cancel()
        # A CPU thread cannot be cancelled. Keep its capacity occupied until it
        # returns; its fenced publish rejects lost ownership. Supervisor hard
        # termination remains the final bound for a stuck native model.
        await asyncio.gather(work, return_exceptions=True)
        raise
    except Exception as exc:
        if job.kind in {"evaluation", "memory_extract", "claim_call", "claim_notification"}:
            work.cancel()
        await asyncio.gather(work, return_exceptions=True)
        category = (
            str(exc.code)
            if isinstance(exc, (AppError, ProviderError, EmbeddingInitializationError))
            else "job_execution_failed"
        )
        # Do not log exception messages: providers/SQL can embed credentials or
        # document text. Typed embedding failures expose bounded diagnostic data.
        details: dict[str, str | int | None] = {
            "job_id": str(job.id),
            "code": category,
            "stage": job.kind,
            "exception_type": type(exc).__name__,
        }
        if isinstance(exc, EmbeddingInitializationError):
            details.update(cause_type=exc.cause_type, cause_code=exc.cause_code)
        logger.warning("background_job_failed", extra=details)
        try:
            await asyncio.to_thread(
                ledger.fail,
                job,
                category=category,
                retryable=exc.retryable
                if isinstance(exc, (ProviderError, EmbeddingInitializationError))
                else not isinstance(exc, (AppError, ValueError)),
            )
        except Exception:
            # Leave the durable lease for another consumer after database recovery.
            logger.warning(
                "background_job_failure_record_unavailable", extra={"job_id": str(job.id)}
            )
    finally:
        watch.cancel()
        await asyncio.gather(watch, return_exceptions=True)


async def serve() -> None:
    settings = get_settings()
    ledger = JobLedger(get_session_factory(settings))
    coordinator = WorkerCoordinator(ledger.factory)
    worker_id = await asyncio.to_thread(
        coordinator.register_process,
        identity="background-" + uuid4().hex,
        capacity=settings.background_worker_capacity,
    )

    async def process_heartbeat() -> None:
        while True:
            await asyncio.sleep(5)
            if not await asyncio.to_thread(
                coordinator.heartbeat_process, worker_id, draining=stop.is_set()
            ):
                raise RuntimeError("background process lease lost")

    watcher = asyncio.create_task(process_heartbeat())
    from xymphony_runtime_worker.health import record

    record("background", worker_id)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    previous = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            previous[sig] = signal.getsignal(sig)
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(stop.set))
    tasks: set[asyncio.Task[None]] = set()
    last_call_recovery = 0.0
    try:
        while not stop.is_set():
            if loop.time() - last_call_recovery >= 30:
                from xymphony_api.telephony.jobs import recover_jobs

                await asyncio.to_thread(recover_jobs, ledger.factory)
                from xymphony_api.claims.notification_jobs import recover_notifications

                await asyncio.to_thread(recover_notifications, ledger.factory)
                from xymphony_api.claims.media_jobs import recover_media

                await asyncio.to_thread(recover_media, ledger.factory)
                from xymphony_api.telephony.handoff_jobs import recover_handoffs

                await asyncio.to_thread(recover_handoffs, ledger.factory)
                last_call_recovery = loop.time()
            if watcher.done():
                watcher.result()
            for task in list(tasks):
                if task.done():
                    tasks.remove(task)
                    task.result()
            if len(tasks) < settings.background_worker_capacity:
                try:
                    job = await asyncio.to_thread(
                        ledger.claim,
                        worker_id,
                        kinds=(
                            "document_index",
                            "evaluation",
                            "memory_extract",
                            "claim_call",
                            "claim_notification",
                            "claim_pdf",
                            "claim_evidence_scan",
                            "claim_call_media",
                            "claim_handoff",
                        ),
                    )
                except Exception:
                    logger.warning("background_poll_failed")
                    await asyncio.sleep(5)
                    continue
                if job is not None:
                    tasks.add(asyncio.create_task(execute_job(ledger, job)))
                    continue
            try:
                await asyncio.wait_for(stop.wait(), timeout=1)
            except TimeoutError:
                pass
    finally:
        stop.set()
        ownership_lost = watcher.done() and not watcher.cancelled()
        try:
            if ownership_lost:
                await asyncio.to_thread(coordinator.stop_process, worker_id)
            else:
                await asyncio.to_thread(coordinator.heartbeat_process, worker_id, draining=True)
        except Exception:
            logger.warning("background_drain_unavailable")
        if tasks:
            if not ownership_lost:
                await asyncio.wait(tasks, timeout=settings.worker_drain_seconds)
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        watcher.cancel()
        await asyncio.gather(watcher, return_exceptions=True)
        if not ownership_lost:
            try:
                await asyncio.to_thread(coordinator.stop_process, worker_id)
            except Exception:
                logger.warning("background_stop_unavailable")
        for sig in (signal.SIGINT, signal.SIGTERM):
            if sig in previous:
                signal.signal(sig, previous[sig])
            else:
                loop.remove_signal_handler(sig)


def main() -> None:
    load_dotenv()
    configure_logging(get_settings().log_level)
    exit_reason = "drained"
    try:
        asyncio.run(serve())
    except BaseException as exc:
        exit_reason = type(exc).__name__
        if isinstance(exc, Exception):
            logger.error("background_dispatcher_exit", extra={"exception_type": exit_reason})
            raise SystemExit(1) from None
        raise
    finally:
        from xymphony_api.telemetry import shutdown
        from xymphony_runtime_worker.health import record_current_exit

        record_current_exit("background", exit_reason)
        shutdown()
        reset_engine()


if __name__ == "__main__":
    main()
