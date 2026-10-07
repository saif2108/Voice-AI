"""Faults target isolated xymphony_test connections, never the development DB."""

from time import perf_counter

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, OperationalError, TimeoutError


def test_pool_exhaustion_is_bounded(test_engine):
    engine = create_engine(test_engine.url, pool_size=1, max_overflow=0, pool_timeout=0.15)
    try:
        with engine.connect():
            started = perf_counter()
            with pytest.raises(TimeoutError):
                engine.connect()
            assert 0.1 <= perf_counter() - started < 2
        with engine.connect() as recovered:
            assert recovered.scalar(text("SELECT 1")) == 1
    finally:
        engine.dispose()


def test_statement_and_lock_timeouts_rollback(test_engine):
    with test_engine.connect() as first, test_engine.connect() as second:
        first.execute(text("SELECT pg_advisory_xact_lock(982144)"))
        second.execute(text("SET LOCAL lock_timeout = '100ms'"))
        started = perf_counter()
        with pytest.raises(DBAPIError):
            second.execute(text("SELECT pg_advisory_xact_lock(982144)"))
        assert perf_counter() - started < 2
        second.rollback()
        second.execute(text("SET LOCAL statement_timeout = '100ms'"))
        with pytest.raises(DBAPIError):
            second.execute(text("SELECT pg_sleep(1)"))
        second.rollback()
        assert second.scalar(text("SELECT 1")) == 1
        first.rollback()


def test_connection_unavailable_has_deadline(test_engine):
    # Loopback port deliberately has no server. No firewall/PG service changes.
    engine = create_engine(test_engine.url.set(port=65431), connect_args={"connect_timeout": 1})
    try:
        started = perf_counter()
        with pytest.raises(OperationalError):
            engine.connect()
        assert perf_counter() - started < 5
    finally:
        engine.dispose()


def test_backend_loss_during_commit_recovers_pool(test_engine):
    engine = create_engine(test_engine.url, pool_size=1, max_overflow=0, pool_pre_ping=True)
    try:
        with engine.connect() as victim:
            pid = victim.scalar(text("SELECT pg_backend_pid()"))
            with test_engine.begin() as controller:
                assert controller.scalar(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
            with pytest.raises(DBAPIError):
                victim.commit()
        with engine.begin() as recovered:
            assert recovered.scalar(text("SELECT 1")) == 1
    finally:
        engine.dispose()
