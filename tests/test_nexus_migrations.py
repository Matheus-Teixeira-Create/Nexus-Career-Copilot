"""Testes da migration aditiva de atividades do Nexus em SQLite em memória."""

from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.pool import StaticPool
import pytest

from app.db.session import create_database_engine


@pytest.fixture
def nexus_migration_db():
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


def test_nexus_activity_migration_upgrade_downgrade_upgrade(nexus_migration_db) -> None:
    config, connection = nexus_migration_db
    assert "nexus_activities" in inspect(connection).get_table_names()
    command.downgrade(config, "b75c4d8e1a20")
    tables = set(inspect(connection).get_table_names())
    assert "agent_activities" in tables
    assert "nexus_activities" not in tables
    command.upgrade(config, "head")
    assert "nexus_activities" in inspect(connection).get_table_names()


def test_rename_activity_table_preserves_rows_on_upgrade_and_downgrade(nexus_migration_db) -> None:
    config, connection = nexus_migration_db
    user_id, activity_id = str(uuid4()), str(uuid4())
    connection.execute(
        text("INSERT INTO users (id, created_at) VALUES (:id, :created)"),
        {"id": user_id, "created": "2026-01-01 00:00:00"},
    )
    connection.execute(
        text(
            "INSERT INTO nexus_activities "
            "(id, user_id, occurred_at, activity_type, result, reason_code, items_count) "
            "VALUES (:id, :user, :occurred, 'job_search', 'blocked', 'criteria_missing', 0)"
        ),
        {"id": activity_id, "user": user_id, "occurred": "2026-01-01 00:00:00"},
    )
    connection.commit()

    command.downgrade(config, "b75c4d8e1a20")
    assert connection.execute(
        text(
            "SELECT COUNT(*) FROM agent_activities WHERE id=:id"
        ),
        {"id": activity_id}
    ).scalar_one() == 1
    assert "ix_agent_activities_user_occurred" in {
        index["name"] for index in inspect(connection).get_indexes("agent_activities")
    }

    command.upgrade(config, "head")
    assert connection.execute(
        text(
            "SELECT COUNT(*) FROM nexus_activities WHERE id=:id"
        ),
        {"id": activity_id}
    ).scalar_one() == 1
    assert "ix_nexus_activities_user_occurred" in {
        index["name"] for index in inspect(connection).get_indexes("nexus_activities")
    }
    constraint_names = {item["name"] for item in inspect(
        connection).get_check_constraints("nexus_activities")}
    assert constraint_names == {
        "ck_nexus_activity_items_count_nonnegative",
        "ck_nexus_activity_type",
        "ck_nexus_activity_result",
        "ck_nexus_activity_reason_code",
    }


def test_nexus_activity_migration_refuses_to_drop_existing_rows(nexus_migration_db) -> None:
    config, connection = nexus_migration_db
    user_id, activity_id = str(uuid4()), str(uuid4())
    connection.execute(
        text("INSERT INTO users (id, created_at) VALUES (:id, :created)"),
        {"id": user_id, "created": "2026-01-01 00:00:00"},
    )
    connection.execute(
        text(
            "INSERT INTO nexus_activities "
            "(id, user_id, occurred_at, activity_type, result) "
            "VALUES (:id, :user, :occurred, 'job_search', 'blocked')"
        ),
        {"id": activity_id, "user": user_id, "occurred": "2026-01-01 00:00:00"},
    )
    connection.commit()
    with pytest.raises(RuntimeError, match="Downgrade bloqueado"):
        command.downgrade(config, "3e84a19c72bf")
    assert connection.execute(text("SELECT COUNT(*) FROM agent_activities")).scalar_one() == 1
