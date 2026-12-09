"""Fixtures de persistência em SQLite em memória, sem servidor externo."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import create_database_engine, create_session_factory
import app.db.models  # noqa: F401 - registra todos os modelos antes do create_all


@pytest.fixture(autouse=True)
def fake_verification_email_delivery(monkeypatch):
    """Mantém os tokens de teste em memória e não abre conexões SMTP."""
    outbox: dict[str, list[str]] = {}

    def capture_verification_email(settings, recipient: str, token: str) -> None:
        outbox.setdefault(recipient.strip().casefold(), []).append(token)

    def confirm_registered_email(client: TestClient, email: str) -> None:
        recipient = email.strip().casefold()
        tokens = outbox.get(recipient, [])
        assert tokens, f"Nenhum token de confirmação em memória para {recipient}."
        token = tokens.pop(0)
        response = client.post("/auth/verify-email", json={"token": token})
        assert response.status_code == 200, response.text

    monkeypatch.setattr(
        "app.api.routes.auth.send_verification_email", capture_verification_email
    )
    monkeypatch.setattr(
        TestClient, "confirm_registered_email", confirm_registered_email, raising=False
    )


@pytest.fixture
def database_engine():
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db_session(database_engine):
    factory = create_session_factory(database_engine)
    with factory() as session:
        yield session
        if session.in_transaction():
            session.rollback()
