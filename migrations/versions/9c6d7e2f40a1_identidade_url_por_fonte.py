"""Restringe deduplicação por URL à identidade da fonte quando conhecida.

O downgrade só é permitido quando os dados ainda satisfazem a restrição global
anterior de URL. Nenhum registro é removido ou consolidado automaticamente.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9c6d7e2f40a1"
down_revision: Union[str, None] = "f2be7c143a91"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index(
        "uq_job_vacancy_canonical_url_without_identity",
        table_name="job_vacancies",
    )
    op.create_index(
        "uq_job_vacancy_provider_canonical_without_external_id",
        "job_vacancies",
        ["provider_id", "canonical_url"],
        unique=True,
        postgresql_where=sa.text("provider_id IS NOT NULL AND external_id IS NULL"),
        sqlite_where=sa.text("provider_id IS NOT NULL AND external_id IS NULL"),
    )
    op.create_index(
        "uq_job_vacancy_canonical_url_without_provider",
        "job_vacancies",
        ["canonical_url"],
        unique=True,
        postgresql_where=sa.text("provider_id IS NULL"),
        sqlite_where=sa.text("provider_id IS NULL"),
    )


def downgrade() -> None:
    connection = op.get_bind()
    collision = connection.execute(
        sa.text(
            "SELECT canonical_url FROM job_vacancies "
            "WHERE canonical_url IS NOT NULL "
            "AND (provider_id IS NULL OR external_id IS NULL) "
            "GROUP BY canonical_url HAVING COUNT(*) > 1 LIMIT 1"
        )
    ).first()
    if collision is not None:
        raise RuntimeError(
            "Downgrade interrompido: URLs canônicas de vagas sem identidade "
            "externa completa estão duplicadas entre fontes; resolva as colisões "
            "com backup antes de voltar à restrição global anterior."
        )

    op.drop_index(
        "uq_job_vacancy_canonical_url_without_provider",
        table_name="job_vacancies",
    )
    op.drop_index(
        "uq_job_vacancy_provider_canonical_without_external_id",
        table_name="job_vacancies",
    )
    op.create_index(
        "uq_job_vacancy_canonical_url_without_identity",
        "job_vacancies",
        ["canonical_url"],
        unique=True,
        postgresql_where=sa.text("provider_id IS NULL OR external_id IS NULL"),
        sqlite_where=sa.text("provider_id IS NULL OR external_id IS NULL"),
    )
