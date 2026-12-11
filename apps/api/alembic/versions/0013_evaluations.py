"""Pinned evaluation datasets, cases, runs, and results."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0013_evaluations"
down_revision = "0012_deployments_workers"
branch_labels = None
depends_on = None

U = postgresql.UUID(as_uuid=True)
T = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "evaluation_datasets",
        sa.Column("id", U, primary_key=True),
        sa.Column("organization_id", U, nullable=False),
        sa.Column("project_id", U, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("created_by", U, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", T, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_evaluation_datasets_project_id", "evaluation_datasets", ["project_id"])
    op.create_table(
        "evaluation_cases",
        sa.Column("id", U, primary_key=True),
        sa.Column("dataset_id", U, sa.ForeignKey("evaluation_datasets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("project_id", U, nullable=False),
        sa.Column("input_text", sa.Text(), nullable=False),
        sa.Column("grader", sa.String(32), nullable=False),
        sa.Column("expected", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", T, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_evaluation_cases_dataset_id", "evaluation_cases", ["dataset_id"])
    op.create_table(
        "evaluation_runs",
        sa.Column("id", U, primary_key=True),
        sa.Column("dataset_id", U, sa.ForeignKey("evaluation_datasets.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("organization_id", U, nullable=False),
        sa.Column("project_id", U, nullable=False),
        sa.Column("agent_id", U, sa.ForeignKey("agents.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("agent_version_id", U, sa.ForeignKey("agent_versions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("deployment_id", U, sa.ForeignKey("deployments.id", ondelete="RESTRICT")),
        sa.Column("workflow_version_id", U, sa.ForeignKey("workflow_versions.id", ondelete="RESTRICT")),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("passed", sa.Integer(), nullable=False),
        sa.Column("failed", sa.Integer(), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("started_at", T, server_default=sa.func.now(), nullable=False),
        sa.Column("ended_at", T),
    )
    op.create_index("ix_evaluation_runs_project_id", "evaluation_runs", ["project_id"])
    op.create_table(
        "evaluation_results",
        sa.Column("id", U, primary_key=True),
        sa.Column("run_id", U, sa.ForeignKey("evaluation_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("case_id", U, sa.ForeignKey("evaluation_cases.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("project_id", U, nullable=False),
        sa.Column("session_id", U, sa.ForeignKey("sessions.id", ondelete="SET NULL")),
        sa.Column("trace_id", sa.String(64)),
        sa.Column("actual_text", sa.Text()),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("grader", sa.String(32), nullable=False),
        sa.Column("expected", postgresql.JSONB(), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column("error_code", sa.String(128)),
        sa.Column("created_at", T, server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("run_id", "case_id", name="uq_evaluation_result_case"),
    )
    op.create_index("ix_evaluation_results_run_id", "evaluation_results", ["run_id"])
    op.create_index("ix_evaluation_results_project_id", "evaluation_results", ["project_id"])


def downgrade() -> None:
    op.drop_table("evaluation_results")
    op.drop_table("evaluation_runs")
    op.drop_table("evaluation_cases")
    op.drop_table("evaluation_datasets")
