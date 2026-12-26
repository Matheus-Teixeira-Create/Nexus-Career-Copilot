"""Cria tabelas do núcleo do agente: agent_tasks, task_activities e task_schedules."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a13b2c3d4e5f"
down_revision: Union[str, None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("task_type", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("idempotency_key", sa.String(length=160), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("result_summary", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=60), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default=sa.text("3")),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("worker_id", sa.String(length=80), nullable=True),
        sa.Column(
            "approved_by_user", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("requires_ai", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("ai_calls_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "task_type IN ('job_search', 'compatibility_check', 'draft_preparation', "
            "'ai_summary', 'maintenance')",
            name="ck_agent_tasks_type",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'running', 'completed', 'failed', 'paused', 'cancelled')",
            name="ck_agent_tasks_status",
        ),
        sa.CheckConstraint("attempt_count >= 0", name="ck_agent_tasks_attempt_nonnegative"),
        sa.CheckConstraint(
            "max_attempts >= 1 AND max_attempts <= 10",
            name="ck_agent_tasks_max_attempts_range",
        ),
        sa.CheckConstraint(
            "ai_calls_count >= 0", name="ck_agent_tasks_ai_calls_nonnegative"
        ),
        sa.CheckConstraint("version >= 1", name="ck_agent_tasks_version_positive"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_agent_tasks_user_created", "agent_tasks", ["user_id", "created_at"])
    op.create_index(
        "ix_agent_tasks_status_next_run", "agent_tasks", ["status", "next_run_at"]
    )
    op.create_index(
        "ix_agent_tasks_status_lease", "agent_tasks", ["status", "lease_expires_at"]
    )
    op.create_index(
        "uq_agent_tasks_user_idempotency_key",
        "agent_tasks",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        sqlite_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "task_activities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("activity_type", sa.String(length=40), nullable=False),
        sa.Column("previous_status", sa.String(length=20), nullable=True),
        sa.Column("new_status", sa.String(length=20), nullable=True),
        sa.Column("result_code", sa.String(length=40), nullable=True),
        sa.Column("error_code", sa.String(length=60), nullable=True),
        sa.Column("attempt_number", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "activity_type IN ('created', 'queued', 'started', 'completed', 'failed', "
            "'retry_scheduled', 'paused', 'resumed', 'cancelled', 'recovered', "
            "'ai_skipped', 'ai_called', 'ai_failed', 'rate_limited', 'deduplicated')",
            name="ck_task_activities_type",
        ),
        sa.CheckConstraint(
            "attempt_number >= 0", name="ck_task_activities_attempt_nonnegative"
        ),
        sa.ForeignKeyConstraint(["task_id"], ["agent_tasks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_task_activities_task_occurred", "task_activities", ["task_id", "occurred_at"]
    )
    op.create_index(
        "ix_task_activities_user_occurred", "task_activities", ["user_id", "occurred_at"]
    )

    op.create_table(
        "task_schedules",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("task_type", sa.String(length=40), nullable=False),
        sa.Column("timezone", sa.String(length=64), nullable=False, server_default="UTC"),
        sa.Column("run_hour", sa.Integer(), nullable=False, server_default=sa.text("9")),
        sa.Column("run_minute", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_window_key", sa.String(length=120), nullable=True),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_run_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "task_type IN ('job_search', 'compatibility_check', 'draft_preparation', "
            "'ai_summary', 'maintenance')",
            name="ck_task_schedules_type",
        ),
        sa.CheckConstraint("run_hour >= 0 AND run_hour <= 23", name="ck_task_schedules_hour"),
        sa.CheckConstraint(
            "run_minute >= 0 AND run_minute <= 59", name="ck_task_schedules_minute"
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "task_type", name="uq_task_schedules_user_type"),
    )
    op.create_index(
        "ix_task_schedules_enabled_next_run",
        "task_schedules",
        ["enabled", "next_run_at"],
    )
    op.create_index("ix_task_schedules_user_id", "task_schedules", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_task_schedules_user_id", table_name="task_schedules")
    op.drop_index("ix_task_schedules_enabled_next_run", table_name="task_schedules")
    op.drop_table("task_schedules")

    op.drop_index("ix_task_activities_user_occurred", table_name="task_activities")
    op.drop_index("ix_task_activities_task_occurred", table_name="task_activities")
    op.drop_table("task_activities")

    op.drop_index("uq_agent_tasks_user_idempotency_key", table_name="agent_tasks")
    op.drop_index("ix_agent_tasks_status_lease", table_name="agent_tasks")
    op.drop_index("ix_agent_tasks_status_next_run", table_name="agent_tasks")
    op.drop_index("ix_agent_tasks_user_created", table_name="agent_tasks")
    op.drop_table("agent_tasks")
