"""Adiciona metadados de origem e deduplicação ao catálogo de vagas."""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f2be7c143a91"
down_revision: Union[str, None] = "d41f7c2a9b60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    columns = (
        sa.Column("provider_id", sa.String(length=80), nullable=True),
        sa.Column("external_id", sa.String(length=300), nullable=True),
        sa.Column("company", sa.String(length=200), nullable=True),
        sa.Column("original_url", sa.String(length=2048), nullable=True),
        sa.Column("canonical_url", sa.String(length=2048), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("location", sa.String(length=300), nullable=True),
        sa.Column("work_mode", sa.String(length=30), nullable=True),
        sa.Column("seniority", sa.String(length=100), nullable=True),
        sa.Column("salary_min", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("salary_max", sa.Numeric(precision=14, scale=2), nullable=True),
        sa.Column("salary_currency", sa.String(length=3), nullable=True),
        sa.Column("published_at", sa.Date(), nullable=True),
        sa.Column("expires_at", sa.Date(), nullable=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
    )
    for column in columns:
        op.add_column("job_vacancies", column)

    op.create_index(
        "uq_job_vacancy_provider_external_id",
        "job_vacancies",
        ["provider_id", "external_id"],
        unique=True,
    )
    op.create_index(
        "uq_job_vacancy_canonical_url_without_identity",
        "job_vacancies",
        ["canonical_url"],
        unique=True,
        postgresql_where=sa.text("provider_id IS NULL OR external_id IS NULL"),
        sqlite_where=sa.text("provider_id IS NULL OR external_id IS NULL"),
    )
    op.create_index("ix_job_vacancies_company", "job_vacancies", ["company"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_job_vacancies_company", table_name="job_vacancies")
    op.drop_index(
        "uq_job_vacancy_canonical_url_without_identity", table_name="job_vacancies"
    )
    op.drop_index("uq_job_vacancy_provider_external_id", table_name="job_vacancies")
    for column_name in (
        "updated_at",
        "collected_at",
        "expires_at",
        "published_at",
        "salary_currency",
        "salary_max",
        "salary_min",
        "seniority",
        "work_mode",
        "location",
        "description",
        "canonical_url",
        "original_url",
        "company",
        "external_id",
        "provider_id",
    ):
        op.drop_column("job_vacancies", column_name)
