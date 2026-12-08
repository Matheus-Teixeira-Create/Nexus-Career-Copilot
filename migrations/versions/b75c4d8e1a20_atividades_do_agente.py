"""Adiciona registro privado e append-only das atividades do agente."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b75c4d8e1a20"
down_revision: Union[str, None] = "3e84a19c72bf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_activities",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("activity_type", sa.String(length=40), nullable=False),
        sa.Column("result", sa.String(length=20), nullable=False),
        sa.Column("reason_code", sa.String(length=50), nullable=True),
        sa.Column("vacancy_id", sa.Uuid(), nullable=True),
        sa.Column("draft_id", sa.Uuid(), nullable=True),
        sa.Column("items_count", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "activity_type IN ('job_search', 'compatibility_analysis', 'draft_prepared')",
            name="ck_agent_activity_type",
        ),
        sa.CheckConstraint("result IN ('success', 'failed', 'blocked')", name="ck_agent_activity_result"),
        sa.CheckConstraint(
            "reason_code IS NULL OR reason_code IN "
            "('no_providers_configured', 'profile_missing', 'criteria_missing', 'vacancy_not_found', "
            "'providers_unavailable', 'partial_provider_failure', 'draft_preparation_failed', 'draft_conflict')",
            name="ck_agent_activity_reason_code",
        ),
        sa.CheckConstraint(
            "items_count IS NULL OR items_count >= 0",
            name="ck_agent_activity_items_count_nonnegative",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vacancy_id"], ["job_vacancies.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["draft_id"], ["application_drafts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_activities_user_occurred", "agent_activities", ["user_id", "occurred_at"]
    )


def downgrade() -> None:
    connection = op.get_bind()
    existing = connection.execute(sa.text("SELECT COUNT(*) FROM agent_activities")).scalar_one()
    if existing:
        raise RuntimeError(
            "Downgrade bloqueado: existem atividades pessoais do agente. "
            "Faça e valide um backup recuperável antes de uma remoção deliberada."
        )
    op.drop_index("ix_agent_activities_user_occurred", table_name="agent_activities")
    op.drop_table("agent_activities")
