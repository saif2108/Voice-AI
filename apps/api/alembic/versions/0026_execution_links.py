"""Keep one aggregate budget across resumed workflow turns.

Revision ID: 0026_execution_links
Revises: 0025_execution_controls
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0026_execution_links"
down_revision = "0025_execution_controls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_tool_intent", "tool_invocations", ["execution_id", "idempotency_key"]
    )
    op.create_table(
        "execution_turn_links",
        sa.Column(
            "turn_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("turn_receipts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "execution_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("execution_budgets.id", ondelete="CASCADE"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("execution_turn_links")
    op.drop_constraint("uq_tool_intent", "tool_invocations", type_="unique")
