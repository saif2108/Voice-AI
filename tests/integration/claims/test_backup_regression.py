"""Original dump/restore assertions, using only a new retained source database."""

from tests.integration.claims.test_customer_delivery import delivery  # noqa: F401
from tests.integration.m3_regression.conftest import isolated_configuration  # noqa: F401
from tests.integration.test_backup_restore import test_complete_database_backup_restore as backup


def test_complete_database_backup_restore(
    client,
    project_id,
    db_session,
    test_engine,
    monkeypatch,
    tmp_path,
    delivery,  # noqa: F811
):  # noqa: F811
    backup(client, project_id, db_session, test_engine, monkeypatch, tmp_path)
