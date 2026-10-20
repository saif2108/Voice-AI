"""Existing platform checks, explicitly using the isolated claims DB fixtures.

Re-export existing tests instead of running their parent's truncating fixtures.
"""

from tests.integration.test_auth import (  # noqa: F401
    test_cross_tenant_project_is_not_disclosed,
    test_dashboard_local_origin_can_call_api,
    test_project_access_requires_membership_and_viewers_are_read_only,
    test_register_and_login_create_owner,
)
from tests.integration.test_health import (  # noqa: F401
    test_health_ok,
    test_ready_requires_database,
)
from tests.integration.test_migrations import (  # noqa: F401
    test_expected_tables_exist,
    test_select_one_against_migrated_db,
    test_unique_agent_version_n,
)
