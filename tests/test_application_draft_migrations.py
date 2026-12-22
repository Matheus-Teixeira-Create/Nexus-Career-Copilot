"""Testes isolados de upgrade/downgrade da migration de rascunhos."""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.pool import StaticPool
import pytest

from app.db.session import create_database_engine


def test_application_draft_migration_upgrade_downgrade_upgrade_sqlite_memory() -> None:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            assert {
                "application_drafts", "application_draft_items", "application_draft_pending"
            }.issubset(set(inspect(connection).get_table_names()))
            command.downgrade(config, "9c6d7e2f40a1")
            tables = set(inspect(connection).get_table_names())
            assert not {
                "application_drafts",
                "application_draft_items",
                "application_draft_pending"} & tables
            command.upgrade(config, "head")
            assert {
                "application_drafts", "application_draft_items", "application_draft_pending"
            }.issubset(set(inspect(connection).get_table_names()))
    finally:
        engine.dispose()


def test_downgrade_refuses_to_drop_existing_personal_drafts() -> None:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    user_id, vacancy_id, draft_id = (uuid4().hex for _ in range(3))
    try:
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
            connection.execute(
                text("INSERT INTO users (id, created_at) VALUES (:id, :created)"),
                {"id": user_id, "created": "2026-01-01 00:00:00"},
            )
            connection.execute(
                text("INSERT INTO job_vacancies (id, title) VALUES (:id, :title)"),
                {"id": vacancy_id, "title": "Vaga registrada"},
            )
            connection.execute(
                text(
                    "INSERT INTO application_drafts "
                    "(id, user_id, vacancy_id, version, created_at, updated_at) "
                    "VALUES (:id, :user_id, :vacancy_id, 1, :created, :updated)"
                ),
                {
                    "id": draft_id,
                    "user_id": user_id,
                    "vacancy_id": vacancy_id,
                    "created": "2026-01-01 00:00:00",
                    "updated": "2026-01-01 00:00:00",
                },
            )
            connection.commit()
            with pytest.raises(RuntimeError, match="Downgrade bloqueado"):
                command.downgrade(config, "9c6d7e2f40a1")
            assert connection.execute(
                text("SELECT COUNT(*) FROM application_drafts")).scalar_one() == 1
            assert "application_drafts" in inspect(connection).get_table_names()
    finally:
        engine.dispose()
