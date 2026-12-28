"""Cria tabelas de feedback e histórico de busca inteligente (Issue #59)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "g59a1b2c3d4e"
down_revision: Union[str, None] = "f58a1b2c3d4e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "search_feedback",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("vacancy_id", sa.Uuid(), nullable=False),
        sa.Column("sentiment", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=True),
        sa.Column("company", sa.String(length=200), nullable=True),
        sa.Column("work_mode", sa.String(length=30), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "sentiment IN ('positivo', 'negativo')",
            name="ck_search_feedback_sentiment",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vacancy_id"], ["job_vacancies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "vacancy_id", name="uq_search_feedback_user_vacancy"),
    )
    op.create_index(
        "ix_search_feedback_user_updated",
        "search_feedback",
        ["user_id", "updated_at"],
    )

    op.create_table(
        "intelligent_search_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("trigger", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=40), nullable=False),
        sa.Column("provider_ids_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("failures_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("total_raw", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_unique", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("deduplicated_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("window_key", sa.String(length=120), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "trigger IN ('sob_demanda', 'diaria')",
            name="ck_intelligent_search_runs_trigger",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "window_key", name="uq_intelligent_search_runs_user_window"
        ),
    )
    op.create_index(
        "ix_intelligent_search_runs_user_started",
        "intelligent_search_runs",
        ["user_id", "started_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_intelligent_search_runs_user_started",
        table_name="intelligent_search_runs",
    )
    op.drop_table("intelligent_search_runs")

    op.drop_index(
        "ix_search_feedback_user_updated",
        table_name="search_feedback",
    )
    op.drop_table("search_feedback")
