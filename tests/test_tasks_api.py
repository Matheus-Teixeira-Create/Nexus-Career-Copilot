"""Testes de integração da API /me/tasks: auth, CSRF, isolamento e controles."""

import base64
import secrets

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import create_database_engine, create_session_factory
from app.main import create_app
from app.security.rate_limiting import InMemoryRateLimitStore
from app.db.models import EmailVerificationTokenORM, UserORM
from config.settings import Settings


def _settings(*, database_url: str | None = None) -> Settings:
    secret = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
    return Settings(
        app_env="test",
        database_url=database_url,
        jwt_secret_key=secret,
        auth_cookie_secure=False,
    )


@pytest.fixture
def client():
    app = create_app(_settings(), rate_limit_store=InMemoryRateLimitStore())
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = create_session_factory(engine)
    with TestClient(app) as test_client:
        app.state.session_factory = factory
        test_client._factory = factory
        yield test_client
    Base.metadata.drop_all(engine)
    engine.dispose()


def _register_and_login(client: TestClient, email: str) -> str:
    password = "StrongPassword1!"
    resp = client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": "Pessoa Teste",
            "display_name": "Pessoa",
        },
    )
    assert resp.status_code == 202
    # Marca e-mail como verificado diretamente no banco de teste.
    with client._factory() as session:
        user = session.query(UserORM).filter_by(email_normalized=email.lower()).one()
        user.email_verified = True
        session.query(EmailVerificationTokenORM).filter_by(user_id=user.id).delete()
        session.commit()
    login_resp = client.post("/auth/login", json={"email": email, "password": password})
    assert login_resp.status_code == 200
    csrf = client.cookies.get("csrf_token")
    assert csrf
    return csrf


def test_tasks_api_requires_authentication(client: TestClient) -> None:
    assert client.get("/me/tasks").status_code == 401
    assert client.post("/me/tasks", json={"task_type": "job_search"}).status_code == 401
    assert client.get("/me/tasks/activities").status_code == 401
    assert client.get("/me/tasks/schedules").status_code == 401


def test_tasks_api_full_lifecycle_and_user_isolation(client: TestClient) -> None:
    csrf_a = _register_and_login(client, "alice@example.com")
    headers_a = {"X-CSRF-Token": csrf_a}

    # Rejeita CSRF inválido.
    assert (
        client.post(
            "/me/tasks",
            json={"task_type": "job_search"},
            headers={"X-CSRF-Token": "invalido"},
        ).status_code
        == 403
    )

    # Rejeita user_id enviado pelo cliente.
    assert (
        client.get("/me/tasks?user_id=00000000-0000-0000-0000-000000000001").status_code
        == 422
    )
    assert (
        client.post(
            "/me/tasks",
            json={
                "task_type": "job_search",
                "user_id": "00000000-0000-0000-0000-000000000001",
            },
            headers=headers_a,
        ).status_code
        == 422
    )

    # Tarefa sensível sem aprovação retorna 403.
    assert (
        client.post(
            "/me/tasks",
            json={"task_type": "ai_summary", "approved_by_user": False},
            headers=headers_a,
        ).status_code
        == 403
    )

    # Cria tarefa com chave de idempotência.
    created = client.post(
        "/me/tasks",
        json={"task_type": "job_search", "idempotency_key": "manual-1"},
        headers=headers_a,
    )
    assert created.status_code == 201
    task_id = created.json()["id"]
    assert created.json()["status"] == "pending"

    # Segunda chamada com mesma chave retorna 200 e o mesmo ID.
    dup = client.post(
        "/me/tasks",
        json={"task_type": "job_search", "idempotency_key": "manual-1"},
        headers=headers_a,
    )
    assert dup.status_code == 200
    assert dup.json()["id"] == task_id

    # Pause -> Resume -> Cancel.
    paused = client.post(f"/me/tasks/{task_id}/pause", headers=headers_a)
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"

    resumed = client.post(f"/me/tasks/{task_id}/resume", headers=headers_a)
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "pending"

    cancelled = client.post(f"/me/tasks/{task_id}/cancel", headers=headers_a)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    # Transição inválida após cancelamento -> 409.
    assert (
        client.post(f"/me/tasks/{task_id}/resume", headers=headers_a).status_code == 409
    )

    # Histórico append-only contém eventos do ciclo de vida.
    hist = client.get(f"/me/tasks/{task_id}/activities")
    assert hist.status_code == 200
    activity_types = [item["activity_type"] for item in hist.json()["items"]]
    assert "created" in activity_types
    assert "deduplicated" in activity_types
    assert "paused" in activity_types
    assert "resumed" in activity_types
    assert "cancelled" in activity_types

    # Configura, lista e remove agendamento.
    sched = client.put(
        "/me/tasks/schedules/job_search",
        json={"timezone": "America/Sao_Paulo", "run_hour": 8, "run_minute": 30},
        headers=headers_a,
    )
    assert sched.status_code == 200
    assert sched.json()["timezone"] == "America/Sao_Paulo"
    assert len(client.get("/me/tasks/schedules").json()["items"]) == 1

    # Usuário B não vê nem controla tarefas ou agendamentos de Alice.
    client.cookies.clear()
    csrf_b = _register_and_login(client, "bob@example.com")
    headers_b = {"X-CSRF-Token": csrf_b}
    assert client.get(f"/me/tasks/{task_id}").status_code == 404
    assert client.get(f"/me/tasks/{task_id}/activities").status_code == 404
    assert (
        client.post(f"/me/tasks/{task_id}/cancel", headers=headers_b).status_code == 404
    )
    assert client.get("/me/tasks").json()["items"] == []
    assert client.get("/me/tasks/schedules").json()["items"] == []


def test_tasks_api_returns_503_when_db_unavailable() -> None:
    app = create_app(_settings(database_url=None), rate_limit_store=InMemoryRateLimitStore())
    with TestClient(app) as unconfigured:
        assert unconfigured.get("/me/tasks").status_code == 503
