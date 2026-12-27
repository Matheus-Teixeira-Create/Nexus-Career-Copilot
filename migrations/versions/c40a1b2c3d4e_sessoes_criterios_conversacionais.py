"""Cria tabela de sessões conversacionais de critérios de busca (Issue #40)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c40a1b2c3d4e"
down_revision: Union[str, None] = "n7o8p9q0r1s2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "search_criteria_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="rascunho"),
        sa.Column("messages_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("draft_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("confirmed_snapshot_json", sa.JSON(), nullable=True),
        sa.Column("change_history_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("ai_provider_used", sa.String(length=80), nullable=True),
        sa.Column("ai_model_used", sa.String(length=160), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('rascunho', 'aguardando_esclarecimento', "
            "'pronto_para_confirmar', 'confirmado')",
            name="ck_search_criteria_sessions_status",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_search_criteria_sessions_user_updated",
        "search_criteria_sessions",
        ["user_id", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_search_criteria_sessions_user_updated",
        table_name="search_criteria_sessions",
    )
    op.drop_table("search_criteria_sessions")
