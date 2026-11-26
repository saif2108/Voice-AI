"""Draft and resumable publication for synthetic local acceptance."""

import hashlib
import json
import os
import time
from pathlib import Path

from xymphony_api.schemas import AgentCreateRequest, AgentVersionCreateRequest
from xymphony_api.services import AgentService


def prepare_voice_draft(sql, project_id):
    service = AgentService(sql)
    agent = service.create_agent(
        project_id,
        AgentCreateRequest(
            name="Synthetic acceptance voice draft",
            description="Local draft only; provider availability and live voice are unverified.",
        ),
    )
    version = service.create_version(
        project_id,
        agent.id,
        AgentVersionCreateRequest.model_validate(
            {
                "instructions": "Collect only fictional claim details, one question at a time. "
                "Use propose_claim_fields for extracted values, never mark them confirmed. "
                "Convert clear exact incident dates, including ordinal dates, to canonical "
                "YYYY-MM-DD; ask about approximate or ambiguous dates instead of guessing. "
                "The server validates dates independently. "
                "Respect canonical saved answers and customer corrections. Ask only for "
                "missing applicable information. Never submit or promise insurer coverage.",
                "llm": {
                    "provider_key": "groq",
                    "model": "openai/gpt-oss-20b",
                    # GPT-OSS budgets include hidden reasoning as well as the answer/tools.
                    # Keep voice answers concise in instructions, not with a tiny total budget.
                    "params": {"max_completion_tokens": 4096, "reasoning_effort": "low"},
                },
                "stt": {"provider_key": "assemblyai", "model": "universal-streaming", "params": {}},
                "tts": {
                    "provider_key": "sarvam",
                    "voice_ref": "simran_en_customer",
                    "params": {
                        "model_id": "bulbul:v4-flash",
                        "language_code": "en-IN",
                        "output_format": "pcm_16000",
                        "streaming": True,
                    },
                },
                "tools": [{"tool_name": "propose_claim_fields", "enabled": True}],
                "intelligence": {
                    "context": {
                        "context_window_tokens": 32768,
                        "max_input_tokens": 24576,
                        "output_reserve_tokens": 4096,
                    },
                    "execution": {
                        "tools": [
                            {"tool_name": "propose_claim_fields", "risk": "write"}
                        ]
                    }
                },
            }
        ),
    )
    return agent, version


def publish_voice_draft(
    session_factory, project_id, agent_id, version_id, *, receipt: Path, allow_probe=False
):
    """Publish through the normal service, which commits before provider validation."""
    # Own the session here. A session_factory.begin() context would prohibit
    # the service from opening a new transaction after its validation commit.
    with session_factory() as sql:
        url = sql.get_bind().url
        if (
            url.host not in {"localhost", "127.0.0.1"}
            or url.port != 5433
            or not (url.database or "").startswith("xymphony_test_claims_")
        ):
            raise ValueError("Publication receipts are restricted to isolated acceptance databases")

        class ResumablePublication(AgentService):
            def _validate_groq_model(self, *, model, api_key, version):
                scope = hashlib.sha256(
                    json.dumps(
                        [
                            url.host,
                            url.port,
                            url.database,
                            str(project_id),
                            str(agent_id),
                            str(version_id),
                            version.config_hash,
                            model,
                            api_key,
                        ]
                    ).encode()
                ).hexdigest()
                try:
                    with receipt.open("r", encoding="utf-8") as record:
                        lines = record.read().splitlines()
                except FileNotFoundError:
                    if not allow_probe:
                        raise ValueError(
                            "No saved Groq verification; provider request disabled"
                        ) from None
                    # Exclusive creation reserves the single attempt before network I/O.
                    with receipt.open("x", encoding="utf-8") as record:
                        record.write(scope + "\n")
                        record.flush()
                        os.fsync(record.fileno())
                        if not super()._validate_groq_model(
                            model=model, api_key=api_key, version=version
                        ):
                            return False
                        record.write(json.dumps({"verified_at": time.time()}) + "\n")
                        record.flush()
                        os.fsync(record.fileno())
                    return True

                if len(lines) == 2 and lines[0] == scope:
                    try:
                        age = time.time() - json.loads(lines[1])["verified_at"]
                    except (ValueError, KeyError, TypeError):
                        age = -1
                    if 0 <= age <= 900:
                        return True
                raise ValueError("Groq attempt exists without valid verification for this draft")

        published = ResumablePublication(sql).publish_version(project_id, agent_id, version_id)
        sql.commit()
        return published
