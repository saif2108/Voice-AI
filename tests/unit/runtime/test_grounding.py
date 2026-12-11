from hashlib import sha256
from uuid import uuid4

import pytest

from xymphony_contracts.grounding import GroundingSource
from xymphony_runtime.errors import KnowledgeUnavailableError
from xymphony_runtime.grounding import validate_citations


def test_citations_only_resolve_available_source_identifiers():
    source = GroundingSource(
        document_id=uuid4(),
        chunk_id=uuid4(),
        generation_id=uuid4(),
        content_sha256=sha256(b"fact").hexdigest(),
        end=4,
    )
    answer = f"A fact [source:{source.chunk_id}]"
    manifest = validate_citations(answer, (source,), True)
    assert manifest.citations[0].source_id == source.chunk_id
    assert (
        answer[manifest.citations[0].answer_start : manifest.citations[0].answer_end]
        == f"[source:{source.chunk_id}]"
    )
    for invalid in [
        "No citation",
        f"[source:{uuid4()}]",
        "[source:made-up]",
        f"[source:{source.chunk_id}] [source:broken",
    ]:
        with pytest.raises(KnowledgeUnavailableError):
            validate_citations(invalid, (source,), True)
