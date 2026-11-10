"""Approval clock checks only: no database, providers, browser or microphone."""

import pytest

from tests.manual.approved_voice_fixture import (
    ApprovalWindow,
    hard_stop_due,
    window_open,
    worker_error_closes_window,
)


def test_explicit_continuous_campaign_survives_fifteen_minutes_and_closes(tmp_path, monkeypatch):
    monkeypatch.setenv("XYMPHONY_ACCEPTANCE_UNTIL_STOPPED", "1")
    monkeypatch.setenv("XYMPHONY_ENV", "test")
    state = {
        "status": "running",
        "started_at": 1000,
        "started_monotonic": 1000,
        "until_stopped": True,
        "database": "xymphony_test_claims_4eb5621f8c4746b2",
        "claim_id": "9aa7ea9d-b92d-4d9b-99fd-d965f400fe9c",
    }
    assert window_open(state, 1901)
    assert not hard_stop_due(state, 1901)
    window = ApprovalWindow(tmp_path / "campaign.json", state)
    assert window.close("operator_stop")
    assert not window_open(state, 1902)
    assert not window.reserve()


@pytest.mark.parametrize("change", ["flag", "production", "claim", "database"])
def test_continuous_mode_refuses_wrong_scope(monkeypatch, change):
    monkeypatch.setenv("XYMPHONY_ACCEPTANCE_UNTIL_STOPPED", "1")
    monkeypatch.setenv("XYMPHONY_ENV", "test")
    state = {
        "status": "armed",
        "started_at": None,
        "until_stopped": True,
        "database": "xymphony_test_claims_4eb5621f8c4746b2",
        "claim_id": "9aa7ea9d-b92d-4d9b-99fd-d965f400fe9c",
    }
    if change == "flag":
        monkeypatch.delenv("XYMPHONY_ACCEPTANCE_UNTIL_STOPPED")
    elif change == "production":
        monkeypatch.setenv("XYMPHONY_ENV", "production")
    else:
        state["claim_id" if change == "claim" else "database"] = "wrong"
    with pytest.raises(ValueError):
        window_open(state, 1000)


def test_rejected_start_does_not_consume_and_success_fixes_deadline(tmp_path):
    clock = [1000.0]
    state = {"status": "armed", "started_at": None}
    window = ApprovalWindow(
        tmp_path / "window.json", state, clock=lambda: clock[0], wall=lambda: 5000.0
    )
    assert window.reserve()
    assert window.finish(False)
    assert state["started_at"] is None
    assert window.reserve()
    assert window.finish(True)
    clock[0] += 100
    assert window.reserve() and window.finish(True)
    assert state["started_monotonic"] == 1000.0
    clock[0] = 1270
    assert not window.reserve()
    assert window.close("expired")
    assert not window.close("other")
    assert state["closed_reason"] == "expired"


def test_fatal_events_are_scoped_to_current_session_and_attempt():
    entry = {
        "msg": "voice_worker_failed",
        "session_id": "current",
        "timestamp": "2026-01-01T00:00:00+00:00",
    }
    assert not worker_error_closes_window(entry, session_id="other", started_at=1)
    assert not worker_error_closes_window(entry, session_id="current", started_at=2000000000)
    assert worker_error_closes_window(entry, session_id="current", started_at=1)


def test_local_stt_start_denial_keeps_watchdog_running():
    entry = {
        "msg": "stt_provider_error",
        "failure_category": "session_start_rate",
        "retry_after_seconds": 23,
    }
    assert not worker_error_closes_window(entry)
    assert worker_error_closes_window({**entry, "retry_after_seconds": None})
    assert worker_error_closes_window({**entry, "failure_category": "auth"})
    assert worker_error_closes_window({"msg": "voice_worker_failed"})
    assert worker_error_closes_window(
        {"msg": "llm_provider_error", "failure_category": "tool_use_failed"}
    )


@pytest.mark.parametrize("category", ["rate_limit", "timeout", "provider"])
def test_retryable_llm_rate_limit_does_not_end_the_voice_campaign(category):
    event = {"msg": "llm_provider_error", "failure_category": category, "retryable": True}
    assert not worker_error_closes_window(event)
    assert worker_error_closes_window({**event, "retryable": False})
    assert worker_error_closes_window({**event, "failure_category": "auth"})


@pytest.mark.parametrize("category", ["timeout", "provider", "rate_limit"])
def test_explicitly_retryable_stt_turn_failure_keeps_campaign_running(category, tmp_path):
    state = {"status": "running", "started_at": 1000, "started_monotonic": 1000}
    window = ApprovalWindow(tmp_path / "window.json", state, clock=lambda: 1241)
    # Redacted sequence from the latest attempt: completed turn, recoverable
    # Groq rejection, barge-in cancellation, then STT finalize timeout.
    entries = [
        {"msg": "turn_completed"},
        {"msg": "llm_provider_error", "failure_category": "rate_limit", "retryable": True},
        {"msg": "bridge_barge_in"},
        {"msg": "turn_cancelled"},
        {
            "msg": "voice_turn_failed", "stage": "stt",
            "failure_category": category, "retryable": True,
        },
        {"msg": "turn_started"},
    ]
    for entry in entries:
        if worker_error_closes_window(entry):
            window.close("provider_or_worker_error")
    assert state["status"] == "running"
    assert window_open(state, 1241)
    assert window.reserve()  # Existing campaign, no fresh authorization or replay.
    assert state["started_monotonic"] == 1000


@pytest.mark.parametrize("change", [
    {"retryable": False}, {"retryable": None}, {"retryable": 1}, {"retryable": "true"},
    {"failure_category": "auth"}, {"failure_category": "ownership"},
    {"failure_category": "unexpected_error"}, {"failure_category": "invalid_request"},
    {"failure_category": "unknown"}, {"failure_category": None},
    {"stage": "tts"}, {"stage": "llm"}, {"stage": None},
    {"msg": "voice_worker_failed"},
])
def test_stt_turn_failure_exemption_preserves_fatal_boundaries(change):
    entry = {
        "msg": "voice_turn_failed", "stage": "stt",
        "failure_category": "timeout", "retryable": True,
    }
    assert worker_error_closes_window({**entry, **change})


@pytest.mark.parametrize("missing", ["retryable", "stage", "failure_category"])
def test_stt_turn_failure_without_explicit_metadata_remains_fatal(missing):
    entry = {
        "msg": "voice_turn_failed", "stage": "stt",
        "failure_category": "timeout", "retryable": True,
    }
    del entry[missing]
    assert worker_error_closes_window(entry)


@pytest.mark.parametrize("status", ["prepared", "ready", "closed"])
def test_unarmed_or_closed_campaign_never_permits_voice(status):
    assert not window_open({"status": status, "started_at": None}, 1000)


def test_arming_does_not_start_or_consume_the_clock():
    state = {"status": "armed", "started_at": None}
    assert window_open(state, 1_000_000)
    assert not hard_stop_due(state, 1_000_000)
    assert state["started_at"] is None


def test_audio_cutoff_leaves_cleanup_margin_and_cannot_reopen():
    state = {"status": "running", "started_at": 1000}
    assert window_open(state, 1269.99)
    assert not window_open(state, 1270)
    assert not window_open(state, 1300)
    assert not hard_stop_due(state, 1294.99)
    assert hard_stop_due(state, 1295)
    state["status"] = "closed"
    assert not window_open(state, 1001)


def test_real_campaign_uses_monotonic_clock_despite_wall_clock_changes():
    state = {"status": "running", "started_at": 9_000_000, "started_monotonic": 1000}
    assert window_open(state, 1269)
    state["started_at"] = 99_000_000
    assert not window_open(state, 1270)
    assert hard_stop_due(state, 1295)


def test_atomic_state_write_retries_a_transient_windows_reader_lock(tmp_path, monkeypatch):
    from pathlib import Path

    from tests.manual.approved_voice_fixture import save

    original = Path.replace
    attempts = []

    def temporarily_locked(source, target):
        attempts.append(1)
        if len(attempts) == 1:
            raise PermissionError("synthetic Windows sharing violation")
        return original(source, target)

    monkeypatch.setattr(Path, "replace", temporarily_locked)
    target = tmp_path / "campaign.json"
    save(target, {"status": "ready"})
    assert len(attempts) == 2
    assert '"ready"' in target.read_text()
