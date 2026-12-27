"""Cria tabelas de memória de preferências e assistente central (Issue #58)."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f58a1b2c3d4e"
down_revision: Union[str, None] = "c40a1b2c3d4e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_preferences",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(length=60), nullable=False),
        sa.Column("value_json", sa.JSON(), nullable=True),
        sa.Column("priority", sa.String(length=20), nullable=False, server_default="flexivel"),
        sa.Column("source", sa.String(length=30), nullable=False, server_default="usuario"),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="ativo"),
        sa.Column("confidence", sa.Numeric(4, 2), nullable=False, server_default=sa.text("1.00")),
        sa.Column("negated", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("change_history_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "priority IN ('obrigatorio', 'flexivel')",
            name="ck_user_preferences_priority",
        ),
        sa.CheckConstraint(
            "source IN ('usuario', 'perfil', 'ia_sugerida', 'criterios', 'edicao_manual')",
            name="ck_user_preferences_source",
        ),
        sa.CheckConstraint(
            "status IN ('ativo', 'pendente_confirmacao', 'removido')",
            name="ck_user_preferences_status",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id", "category", "negated",
            name="uq_user_preferences_user_category_negated",
        ),
    )
    op.create_index(
        "ix_user_preferences_user_status_updated",
        "user_preferences",
        ["user_id", "status", "updated_at"],
    )

    op.create_table(
        "assistant_conversations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False, server_default="Nova conversa"),
        sa.Column("messages_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("detected_intent", sa.String(length=120), nullable=True),
        sa.Column("contradictions_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("questions_json", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column(
            "synced_criteria_fields_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
        sa.Column("ai_provider_used", sa.String(length=80), nullable=True),
        sa.Column("ai_model_used", sa.String(length=160), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_assistant_conversations_user_updated",
        "assistant_conversations",
        ["user_id", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_assistant_conversations_user_updated",
        table_name="assistant_conversations",
    )
    op.drop_table("assistant_conversations")

    op.drop_index(
        "ix_user_preferences_user_status_updated",
        table_name="user_preferences",
    )
    op.drop_table("user_preferences")
