"""Cria tabelas de aprovações de ações e autonomia do agente (Issue #60)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "h60a1b2c3d4e"
down_revision: Union[str, None] = "g59a1b2c3d4e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_action_approvals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("action_type", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("summary", sa.String(length=240), nullable=False),
        sa.Column("idempotency_key", sa.String(length=160), nullable=True),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("decision_note", sa.String(length=300), nullable=True),
        sa.Column("decided_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'executed')",
            name="ck_agent_action_approvals_status",
        ),
        sa.CheckConstraint(
            "action_type IN ('application_submission', 'document_sharing', "
            "'external_message', 'ai_external_processing')",
            name="ck_agent_action_approvals_action_type",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "idempotency_key", name="uq_agent_action_approvals_user_idempotency"
        ),
    )
    op.create_index(
        "ix_agent_action_approvals_user_status",
        "agent_action_approvals",
        ["user_id", "status", "created_at"],
    )

    op.create_table(
        "agent_autonomy_configs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("auto_job_search", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "auto_compatibility_analysis",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column(
            "auto_draft_preparation",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
        sa.Column(
            "require_approval_for_external_actions",
            sa.Boolean(),
            nullable=False,
            server_default=sa.true(),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", name="uq_agent_autonomy_configs_user"),
    )


def downgrade() -> None:
    op.drop_table("agent_autonomy_configs")
    op.drop_index(
        "ix_agent_action_approvals_user_status",
        table_name="agent_action_approvals",
    )
    op.drop_table("agent_action_approvals")
