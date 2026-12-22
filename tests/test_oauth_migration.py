"""Teste de upgrade e downgrade da migration n5o6p7q8r9s0."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool


def test_social_identity_migration_upgrade_and_downgrade() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    config = Config(str(repo_root / "alembic.ini"))
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            # Sobe até a revisao anterior (usuarios ja existem)
            command.upgrade(config, "b3c4d5e6f7g8")
            tables_before = set(inspect(connection).get_table_names())
            assert "users" in tables_before
            connection.execute(
                text(
                    "INSERT INTO users (id, email, email_normalized, "
                    "password_hash, email_verified, "
                    "full_name, display_name, is_active, created_at) "
                    "VALUES (:id, :email, :email, :ph, 1, :fn, :dn, 1, :now)"
                ),
                {
                    "id": "00000000-0000-0000-0000-000000000001",
                    "email": "usuario@exemplo.com",
                    "ph": "hash",
                    "fn": "Usuario",
                    "dn": "Usuario",
                    "now": "2026-01-01T00:00:00Z",
                },
            )

            # Upgrade para n5o6p7q8r9s0
            command.upgrade(config, "n5o6p7q8r9s0")
            tables_after_upgrade = set(inspect(connection).get_table_names())
            assert "social_identities" in tables_after_upgrade
            assert "account_delete_requests" in tables_after_upgrade
            assert "users" in tables_after_upgrade

            # Dados de users intactos apos upgrade
            user = connection.execute(text("SELECT email FROM users WHERE id = :id"),
                                      {"id": "00000000-0000-0000-0000-000000000001"}).scalar()
            assert user == "usuario@exemplo.com"

            # Downgrade para b3c4d5e6f7g8
            command.downgrade(config, "b3c4d5e6f7g8")
            tables_after_downgrade = set(inspect(connection).get_table_names())
            assert "social_identities" not in tables_after_downgrade
            assert "account_delete_requests" not in tables_after_downgrade
            assert "users" in tables_after_downgrade

            # Dados de users intactos apos downgrade
            user2 = connection.execute(text("SELECT email FROM users WHERE id = :id"),
                                       {"id": "00000000-0000-0000-0000-000000000001"}).scalar()
            assert user2 == "usuario@exemplo.com"
    finally:
        engine.dispose()
