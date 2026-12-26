"""Testes da migration do núcleo do agente (upgrade e downgrade)."""

from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import inspect
from sqlalchemy.pool import StaticPool

from app.db.session import create_database_engine


@pytest.fixture
def task_migration_db():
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


def test_agent_task_migration_upgrade_downgrade_upgrade(task_migration_db) -> None:
    config, connection = task_migration_db
    tables = set(inspect(connection).get_table_names())
    assert {"agent_tasks", "task_activities", "task_schedules"}.issubset(tables)

    command.downgrade(config, "n5o6p7q8r9s0")
    tables_after_down = set(inspect(connection).get_table_names())
    assert "agent_tasks" not in tables_after_down
    assert "task_activities" not in tables_after_down
    assert "task_schedules" not in tables_after_down

    command.upgrade(config, "head")
    tables_after_up = set(inspect(connection).get_table_names())
    assert {"agent_tasks", "task_activities", "task_schedules"}.issubset(tables_after_up)
