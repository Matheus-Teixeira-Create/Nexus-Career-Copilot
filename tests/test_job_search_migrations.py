"""Verifica que a migration de metadados preserve vagas preexistentes."""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy.exc import IntegrityError
from sqlalchemy import inspect, text
from sqlalchemy.pool import StaticPool
import pytest

from app.db.session import create_database_engine


def test_vacancy_metadata_migration_is_additive_and_downgrade_preserves_legacy_rows() -> None:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    vacancy_id = uuid4()
    try:
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "d41f7c2a9b60")
            connection.execute(
                text("INSERT INTO job_vacancies (id, title, professional_area) "
                     "VALUES (:id, :title, :area)"),
                {"id": vacancy_id.hex, "title": "Vaga antiga", "area": "Tecnologia"},
            )
            connection.commit()

            command.upgrade(config, "head")
            updated = connection.execute(
                text("SELECT id, title, professional_area, company, provider_id "
                     "FROM job_vacancies WHERE id = :id"),
                {"id": vacancy_id.hex},
            ).one()
            assert updated.id == vacancy_id.hex
            assert updated.title == "Vaga antiga"
            assert updated.professional_area == "Tecnologia"
            assert updated.company is None and updated.provider_id is None

            command.downgrade(config, "d41f7c2a9b60")
            legacy = connection.execute(
                text("SELECT id, title, professional_area FROM job_vacancies WHERE id = :id"),
                {"id": vacancy_id.hex},
            ).one()
            assert legacy.id == vacancy_id.hex
            assert legacy.title == "Vaga antiga"
            assert "company" not in {item["name"]
                                     for item in inspect(connection).get_columns("job_vacancies")}
    finally:
        engine.dispose()


def test_source_scoped_url_indexes_allow_distinct_providers_and_block_same_source_duplicates() -> None:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    url = "https://jobs.example/shared"

    def insert(connection, vacancy_id: str, provider_id: str |
               None, external_id: str | None) -> None:
        connection.execute(
            text(
                "INSERT INTO job_vacancies "
                "(id, title, provider_id, external_id, canonical_url) "
                "VALUES (:id, :title, :provider, :external, :url)"
            ),
            {
                "id": vacancy_id,
                "title": f"Vaga {vacancy_id}",
                "provider": provider_id,
                "external": external_id,
                "url": url,
            },
        )

    try:
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            connection.commit()
            insert(connection, uuid4().hex, "provider-a", None)
            insert(connection, uuid4().hex, "provider-b", None)
            insert(connection, uuid4().hex, "provider-a", "strong-a")
            insert(connection, uuid4().hex, "provider-b", "strong-b")
            with pytest.raises(IntegrityError):
                insert(connection, uuid4().hex, "provider-a", None)
            insert(connection, uuid4().hex, None, None)
            with pytest.raises(IntegrityError):
                insert(connection, uuid4().hex, None, None)
            with pytest.raises(RuntimeError, match="Downgrade interrompido"):
                command.downgrade(config, "f2be7c143a91")
            assert "uq_job_vacancy_provider_canonical_without_external_id" in {
                index["name"] for index in inspect(connection).get_indexes("job_vacancies")
            }
            connection.rollback()

            command.downgrade(config, "f2be7c143a91")
            command.upgrade(config, "head")
    finally:
        engine.dispose()
