from __future__ import annotations

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(tz=UTC).isoformat(),
            "level": record.levelname,
            "msg": record.getMessage(),
            "logger": record.name,
        }
        for key in (
            "request_id",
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
    for name in ("httpx", "httpcore", "openai", "assemblyai", "elevenlabs"):
        logging.getLogger(name).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
