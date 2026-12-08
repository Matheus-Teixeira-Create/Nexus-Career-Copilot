"""Adiciona rascunhos pessoais de candidatura e suas origens."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "74be219a55cd"
down_revision: Union[str, None] = "9c6d7e2f40a1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "application_drafts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("vacancy_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vacancy_id"], ["job_vacancies.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "vacancy_id", name="uq_application_draft_user_vacancy"),
    )
    op.create_index(
        "ix_application_drafts_user_updated", "application_drafts", ["user_id", "updated_at"]
    )
    op.create_table(
        "application_draft_items",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("item_type", sa.String(length=30), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("user_edited", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(["draft_id"], ["application_drafts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_application_draft_items_draft_id", "application_draft_items", ["draft_id"])
    op.create_table(
        "application_draft_pending",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("resolved", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(["draft_id"], ["application_drafts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("draft_id", "key", name="uq_application_draft_pending_key"),
    )
    op.create_index("ix_application_draft_pending_draft_id", "application_draft_pending", ["draft_id"])


def downgrade() -> None:
    # Nunca descarte rascunhos automaticamente durante um downgrade.
    connection = op.get_bind()
    existing = connection.execute(sa.text("SELECT COUNT(*) FROM application_drafts")).scalar_one()
    if existing:
        raise RuntimeError(
            "Downgrade bloqueado: existem rascunhos pessoais. Faça e valide um backup, "
            "exporte ou remova os dados de forma deliberada e tente novamente."
        )
    op.drop_index("ix_application_draft_pending_draft_id", table_name="application_draft_pending")
    op.drop_table("application_draft_pending")
    op.drop_index("ix_application_draft_items_draft_id", table_name="application_draft_items")
    op.drop_table("application_draft_items")
    op.drop_index("ix_application_drafts_user_updated", table_name="application_drafts")
    op.drop_table("application_drafts")
