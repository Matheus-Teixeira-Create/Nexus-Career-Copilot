"""Valida a migration de candidaturas isoladamente em SQLite em memória."""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.pool import StaticPool
import pytest

from app.db.session import create_database_engine


@pytest.fixture
def migration_db():
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        yield config, connection
    engine.dispose()


def test_application_migration_upgrade_downgrade_upgrade(migration_db) -> None:
    config, connection = migration_db
    expected = {"applications", "application_snapshots", "application_history"}
    assert expected.issubset(set(inspect(connection).get_table_names()))
    command.downgrade(config, "74be219a55cd")
    assert not expected.intersection(inspect(connection).get_table_names())
    command.upgrade(config, "head")
    assert expected.issubset(set(inspect(connection).get_table_names()))


def test_application_migration_downgrade_refuses_existing_data(migration_db) -> None:
    config, connection = migration_db
    user_id, vacancy_id, application_id = (str(uuid4()) for _ in range(3))
    connection.execute(
        text("INSERT INTO users (id, created_at) VALUES (:id, :created)"),
        {"id": user_id, "created": "2026-01-01 00:00:00"},
    )
    connection.execute(
        text("INSERT INTO job_vacancies (id, title) VALUES (:id, :title)"),
        {"id": vacancy_id, "title": "Vaga preservada"},
    )
    connection.execute(
        text(
            "INSERT INTO applications "
            "(id, user_id, vacancy_id, vacancy_title, status, version, created_at, updated_at) "
            "VALUES (:id, :user, :vacancy, 'Vaga preservada', 'preparing', 1, :created, :updated)"
        ),
        {
            "id": application_id, "user": user_id, "vacancy": vacancy_id,
            "created": "2026-01-01 00:00:00", "updated": "2026-01-01 00:00:00",
        },
    )
    connection.commit()
    with pytest.raises(RuntimeError, match="Downgrade bloqueado"):
        command.downgrade(config, "74be219a55cd")
    assert connection.execute(text("SELECT COUNT(*) FROM applications")).scalar_one() == 1
    assert "applications" in inspect(connection).get_table_names()
