"""Rebuild existing knowledge embeddings after repairing an embedding environment."""

from sqlalchemy import select

from xymphony_api.config import get_settings
from xymphony_api.db import get_session_factory
from xymphony_api.models import DocumentRow
from xymphony_api.services import DocumentIngestionService
from xymphony_api.text_turn import _embedding_provider


def main() -> None:
    # Fail before changing any data if the real model cannot load.
    _embedding_provider()
    factory = get_session_factory(get_settings())
    with factory() as sql:
        ids = list(sql.scalars(select(DocumentRow.id)))
    for document_id in ids:
        with factory.begin() as sql:
            DocumentIngestionService(sql).ingest_document(document_id=document_id)
    print(f"Reindexed {len(ids)} documents using the configured local embedding model.")


if __name__ == "__main__":
    main()
