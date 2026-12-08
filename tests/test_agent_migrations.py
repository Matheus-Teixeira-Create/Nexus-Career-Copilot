"""Testes da migration aditiva de atividades do agente em SQLite em memória."""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.pool import StaticPool
import pytest

from app.db.session import create_database_engine


@pytest.fixture
def agent_migration_db():
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        yield config, connection
    engine.dispose()


def test_agent_activity_migration_upgrade_downgrade_upgrade(agent_migration_db) -> None:
    config, connection = agent_migration_db
    assert "agent_activities" in inspect(connection).get_table_names()
    command.downgrade(config, "3e84a19c72bf")
    assert "agent_activities" not in inspect(connection).get_table_names()
    command.upgrade(config, "head")
    assert "agent_activities" in inspect(connection).get_table_names()


def test_agent_activity_migration_refuses_to_drop_existing_rows(agent_migration_db) -> None:
    config, connection = agent_migration_db
    user_id, activity_id = str(uuid4()), str(uuid4())
    connection.execute(
        text("INSERT INTO users (id, created_at) VALUES (:id, :created)"),
        {"id": user_id, "created": "2026-01-01 00:00:00"},
    )
    connection.execute(
        text(
            "INSERT INTO agent_activities "
            "(id, user_id, occurred_at, activity_type, result) "
            "VALUES (:id, :user, :occurred, 'job_search', 'blocked')"
        ),
        {"id": activity_id, "user": user_id, "occurred": "2026-01-01 00:00:00"},
    )
    connection.commit()
    with pytest.raises(RuntimeError, match="Downgrade bloqueado"):
        command.downgrade(config, "3e84a19c72bf")
    assert connection.execute(text("SELECT COUNT(*) FROM agent_activities")).scalar_one() == 1
