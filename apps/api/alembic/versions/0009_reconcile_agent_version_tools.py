"""Reconcile the agent-version tools column after schema drift."""

from alembic import op

revision = "0009_agent_tools_reconcile"
down_revision = "0008_auth_rbac"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE agent_versions "
        "ADD COLUMN IF NOT EXISTS tools JSONB NOT NULL DEFAULT '[]'::jsonb"
    )


def downgrade() -> None:
    # This may be a no-op on schemas where the original 0004 migration succeeded.
    # Dropping the column on downgrade could destroy valid persisted tool bindings.
    pass
