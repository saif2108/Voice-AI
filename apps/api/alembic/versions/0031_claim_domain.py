"""Persistent insurance intake domain; no existing records are backfilled."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql as pg

revision = "0031_claim_domain"
down_revision = "0030_response_feedback"
branch_labels = None
depends_on = None


def _id(name: str = "id", **kwargs: object) -> sa.Column:
    return sa.Column(name, pg.UUID(as_uuid=True), **kwargs)


def _time(name: str, *, default: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=not default,
        server_default=sa.func.now() if default else None,
    )


def upgrade() -> None:
    op.create_table(
        "claim_form_schemas",
        _id(primary_key=True),
        sa.Column(
            "project_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("schema_key", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("definition", pg.JSONB(), nullable=False),
        sa.Column("definition_hash", sa.String(64), nullable=False),
        _time("created_at", default=True),
        sa.UniqueConstraint("project_id", "schema_key", "version", name="uq_claim_schema_version"),
        sa.UniqueConstraint("id", "project_id", name="uq_claim_schema_scope"),
        sa.CheckConstraint("version >= 1", name="ck_claim_schema_version"),
    )
    op.create_table(
        "claim_requests",
        _id(primary_key=True),
        sa.Column(
            "project_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reference", sa.String(40), nullable=False, unique=True),
        _id("schema_id", nullable=False),
        sa.Column("requester_name", sa.String(200), nullable=False),
        sa.Column("contact_phone", sa.String(16), nullable=False),
        sa.Column("claim_type", sa.String(64), nullable=False),
        sa.Column("assistance_mode", sa.String(16), nullable=False),
        _time("scheduled_at"),
        sa.Column("timezone", sa.String(64)),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column(
            "created_by", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        _time("created_at", default=True),
        _time("updated_at", default=True),
        _time("started_at"),
        _time("completed_at"),
        _time("cancelled_at"),
        sa.UniqueConstraint("id", "project_id", name="uq_claim_request_scope"),
        sa.UniqueConstraint("id", "schema_id", "project_id", name="uq_claim_request_form_scope"),
        sa.ForeignKeyConstraint(
            ["schema_id", "project_id"],
            ["claim_form_schemas.id", "claim_form_schemas.project_id"],
            name="fk_claim_schema_scope",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_claim_revision"),
        sa.CheckConstraint(
            "status IN ('registered','scheduled','in_progress',"
            "'awaiting_customer_confirmation','awaiting_documents',"
            "'ready_for_review','completed','cancelled')",
            name="ck_claim_status",
        ),
        sa.CheckConstraint(
            "(assistance_mode='immediate' AND scheduled_at IS NULL AND timezone IS NULL)"
            " OR (assistance_mode='scheduled' AND scheduled_at IS NOT NULL "
            "AND timezone IS NOT NULL)",
            name="ck_claim_scheduling",
        ),
    )
    op.create_index(
        "ix_claim_project_status_created",
        "claim_requests",
        ["project_id", "status", "created_at", "id"],
    )
    op.create_table(
        "claim_forms",
        _id(primary_key=True),
        _id("project_id", nullable=False),
        _id("claim_id", nullable=False, unique=True),
        _id("schema_id", nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("fields", pg.JSONB(), nullable=False),
        _time("created_at", default=True),
        _time("updated_at", default=True),
        sa.ForeignKeyConstraint(
            ["claim_id", "schema_id", "project_id"],
            ["claim_requests.id", "claim_requests.schema_id", "claim_requests.project_id"],
            name="fk_claim_form_scope",
            ondelete="CASCADE",
        ),
        sa.CheckConstraint("revision >= 1", name="ck_claim_form_revision"),
    )
    op.create_table(
        "claim_sessions",
        _id(primary_key=True),
        _id("project_id", nullable=False),
        _id("claim_id", nullable=False),
        sa.Column(
            "runtime_session_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="RESTRICT"),
            unique=True,
        ),
        sa.Column("attempt_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        _time("created_at", default=True),
        _time("started_at"),
        _time("ended_at"),
        sa.ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            name="fk_claim_session_scope",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("claim_id", "attempt_number", name="uq_claim_attempt_number"),
        sa.CheckConstraint(
            "revision >= 1 AND attempt_number >= 1", name="ck_claim_attempt_revision"
        ),
        sa.CheckConstraint(
            "status IN ('pending','in_progress','completed','failed','disconnected','cancelled')",
            name="ck_claim_attempt_status",
        ),
    )
    op.create_index("ix_claim_attempt_project", "claim_sessions", ["project_id", "claim_id"])
    op.create_table(
        "claim_operations",
        _id(primary_key=True),
        _id("project_id", nullable=False),
        _id("claim_id", nullable=False),
        sa.Column("request_key", sa.String(128), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column(
            "actor_id", pg.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("result", pg.JSONB(), nullable=False),
        _time("created_at", default=True),
        sa.ForeignKeyConstraint(
            ["claim_id", "project_id"],
            ["claim_requests.id", "claim_requests.project_id"],
            name="fk_claim_operation_scope",
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("project_id", "request_key", name="uq_claim_operation_key"),
    )
    op.create_index(
        "ix_claim_operation_history",
        "claim_operations",
        ["project_id", "claim_id", "created_at", "id"],
    )
    op.execute("""
        CREATE FUNCTION protect_claim_schema() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_OP = 'UPDATE' OR EXISTS (SELECT 1 FROM claim_requests WHERE schema_id = OLD.id) THEN
            RAISE EXCEPTION 'Referenced claim schema is immutable' USING ERRCODE = '23514';
          END IF;
          IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER claim_schema_immutable BEFORE UPDATE OR DELETE ON claim_form_schemas
        FOR EACH ROW EXECUTE FUNCTION protect_claim_schema();
    """)
    op.execute("""
        CREATE FUNCTION check_claim_runtime_scope() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF NEW.runtime_session_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM sessions WHERE id = NEW.runtime_session_id AND project_id = NEW.project_id
          ) THEN
            RAISE EXCEPTION 'Runtime session scope mismatch' USING ERRCODE = '23503';
          END IF;
          RETURN NEW;
        END $$;
        CREATE TRIGGER claim_runtime_scope BEFORE INSERT OR UPDATE ON claim_sessions
        FOR EACH ROW EXECUTE FUNCTION check_claim_runtime_scope();
    """)


def downgrade() -> None:
    op.drop_table("claim_operations")
    op.drop_table("claim_sessions")
    op.execute("DROP FUNCTION check_claim_runtime_scope()")
    op.drop_table("claim_forms")
    op.drop_table("claim_requests")
    op.drop_table("claim_form_schemas")
    op.execute("DROP FUNCTION protect_claim_schema()")
