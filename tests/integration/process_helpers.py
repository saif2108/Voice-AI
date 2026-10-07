"""Spawn-safe independent claimant used by the Windows process-kill test."""

from time import sleep
from uuid import UUID

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from xymphony_api.jobs import JobLedger


def claim_and_wait(url: str, worker_id: str, connection) -> None:
    engine = create_engine(url, hide_parameters=True)
    ledger = JobLedger(sessionmaker(bind=engine, expire_on_commit=False))
    job = ledger.claim(UUID(worker_id))
    connection.send((str(job.id), job.generation) if job else None)
    connection.close()
    while True:
        sleep(1)
