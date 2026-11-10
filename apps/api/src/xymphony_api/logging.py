from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        sdk = record.name.split(".", 1)[0] in {
            "httpx",
            "httpcore",
            "openai",
            "groq",
            "assemblyai",
            "elevenlabs",
            "livekit",
        }
        payload: dict[str, Any] = {
            "timestamp": datetime.now(tz=UTC).isoformat(),
            "level": record.levelname,
            "msg": (
                "provider_sdk_diagnostic"
                if sdk
                else "http_access"
                if record.name == "uvicorn.access"
                else record.getMessage()
            ),
            "logger": record.name,
        }
        if record.name == "uvicorn.access":
            # Customer links and credentials can occur in paths/query strings.
            # Request middleware already supplies safe correlation IDs separately.
            payload["msg"] = "http_access"
            if isinstance(record.args, tuple) and len(record.args) == 5:
                method, code = record.args[1], record.args[4]
                if method in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}:
                    payload["method"] = method
                if isinstance(code, int):
                    payload["status"] = code
        for key in (
            "request_id",
            "route_template",
            "method",
            "customer_cookie_present",
            "trace_id",
            "code",
            "status",
            "agent_id",
            "project_id",
            "session_id",
            "turn_id",
            "job_id",
            "worker_id",
            "process_id",
            "generation",
            "agent_version_id",
            "provider_call_id",
            "tool_call_id",
            "workflow_run_id",
            "organization_id",
            "deployment_id",
            "provider",
            "stage",
            "error_category",
            "exception_type",
            "cause_type",
            "cause_code",
            "error_code",
            "provider_key",
            "failure_category",
            "stream_finish_reason",
            "content_chars",
            "reasoning_chars",
            "completion_tokens",
            "max_completion_tokens",
            "reasoning_effort",
            "runtime_dispatch_began",
            "tool_diagnostics",
            "validation_paths",
            "duration_ms",
            "state",
            "room",
            "connection_id",
            "model",
            "retry_after_seconds",
            "provider_session_hash",
            "assignment_generation",
            "output_generation",
            "retryable",
            "event_type",
            "chunk_index",
            "voice_enabled",
            "livekit_configured",
            "sarvam_key_present",
            "telephony_enabled",
            "messaging_enabled",
            "claim_media_enabled",
            "claim_audio_stt_enabled",
            "claim_audio_stt_upload_authorized",
            "handoff_enabled",
            "llm_provider_key",
            "stt_provider_key",
            "tts_provider_key",
        ):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level.upper())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        server_logger = logging.getLogger(name)
        server_logger.handlers.clear()
        server_logger.propagate = True
    for name in ("httpx", "httpcore", "openai", "assemblyai", "elevenlabs"):
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
