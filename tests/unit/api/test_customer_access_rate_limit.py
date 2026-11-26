from datetime import UTC, datetime
from unittest.mock import Mock

import pytest

from xymphony_api.claims.customer_access import admit
from xymphony_api.errors import AppError


def test_customer_rate_limit_reports_window_and_safe_scope(caplog):
    window = datetime(2026, 11, 25, 22, 20, tzinfo=UTC)
    now = datetime(2026, 11, 25, 22, 20, 31, tzinfo=UTC)
    result = Mock()
    result.one.return_value = (window, now)
    sql = Mock()
    sql.execute.return_value = result
    sql.scalar.return_value = 31

    with pytest.raises(AppError) as failure:
        admit(sql, "customer-read-principal", "opaque-subject", 30)

    assert failure.value.code == "customer_rate_limited"
    assert failure.value.status_code == 429
    assert failure.value.message == "Too many requests; wait up to 29 seconds before retrying."
    event = next(
        record for record in caplog.records if record.message == "customer_rate_limit_rejected"
    )
    assert event.purpose == "customer-read-principal"
    assert event.count == 31 and event.limit == 30 and event.retry_after_seconds == 29
    assert not hasattr(event, "subject")
