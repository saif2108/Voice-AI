"""Content-free context recording port, implemented by the control plane."""

from typing import Protocol
from uuid import UUID

from xymphony_contracts.intelligence import ContextManifest
from xymphony_runtime.context import RuntimeContext


class ContextManifestRecorder(Protocol):
    def record(self, context: RuntimeContext, turn_id: UUID, manifest: ContextManifest) -> UUID: ...


    def fork(
        self, context: RuntimeContext, turn_id: UUID, previous_request_id: UUID,
        provider_key: str, model: str, reason: str,
    ) -> UUID: ...
