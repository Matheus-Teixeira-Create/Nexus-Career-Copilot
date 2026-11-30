"""Cria a associação entre usuários e suas vagas salvas."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d41f7c2a9b60"
down_revision: Union[str, None] = "c23da0be3117"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "saved_job_vacancies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("vacancy_id", sa.Uuid(), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["vacancy_id"], ["job_vacancies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id", "vacancy_id", name="uq_saved_job_user_vacancy"),
    )
    op.create_index(
        "ix_saved_job_user_saved_at",
        "saved_job_vacancies",
        ["user_id", "saved_at"],
        unique=False,
    )
    op.create_index(
        "ix_saved_job_vacancy_id",
        "saved_job_vacancies",
        ["vacancy_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_saved_job_vacancy_id", table_name="saved_job_vacancies")
    op.drop_index("ix_saved_job_user_saved_at", table_name="saved_job_vacancies")
    op.drop_table("saved_job_vacancies")
