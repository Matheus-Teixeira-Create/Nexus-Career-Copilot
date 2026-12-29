"""Testes do Nexus Agent Center, aprovações, autonomia e consumo de IA (Issue #60)."""

from datetime import datetime, timezone
import secrets
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

from app.api.dependencies import get_db_session
from app.db.models import UserORM
from app.db.session import create_database_engine, create_session_factory
from app.main import create_app
from config.settings import Settings


def _make_client(database_engine):
    factory = create_session_factory(database_engine)
    app = create_app(Settings(app_env="test", jwt_secret_key=secrets.token_urlsafe(48)))

    def override_session():
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_session
    return TestClient(app), factory


def _register_and_login(client: TestClient, factory, email: str) -> tuple[UUID, dict]:
    password = "StrongPassword123!"
    reg = client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": "Pessoa Teste",
            "display_name": "Teste",
        },
    )
    assert reg.status_code == 202
    with factory() as session:
        user = session.scalar(select(UserORM).where(UserORM.email == email))
        user.email_verified = True
        session.commit()
        user_id = user.id
    login = client.post("/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    csrf = client.cookies.get("csrf_token")
    return user_id, {"X-CSRF-Token": csrf}


def test_approval_lifecycle_blocks_unapproved_and_prevents_duplicates(database_engine):
    client, factory = _make_client(database_engine)
    user_id, headers = _register_and_login(client, factory, "aprov@example.com")

    # Cria solicitação idempotente.
    payload = {
        "action_type": "application_submission",
        "summary": "Enviar candidatura para Dev Python na Empresa X",
        "idempotency_key": "apply-vacancy-123",
        "metadata": {"platform": "linkedin", "vacancy_id": "v-123"},
    }
    r1 = client.post("/me/approvals", json=payload, headers=headers)
    assert r1.status_code == 201
    approval_id = r1.json()["id"]
    assert r1.json()["status"] == "pending"

    r_dup = client.post("/me/approvals", json=payload, headers=headers)
    assert r_dup.status_code == 200
    assert r_dup.json()["id"] == approval_id

    # Bloqueia execução enquanto pendente -> 403.
    blocked = client.post(f"/me/approvals/{approval_id}/execute", headers=headers)
    assert blocked.status_code == 403

    # Aprova explicitamente.
    approved = client.post(
        f"/me/approvals/{approval_id}/approve",
        json={"note": "Pode prosseguir"},
        headers=headers,
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"
    assert approved.json()["decided_by_user_id"] == str(user_id)
    assert approved.json()["decided_at"] is not None

    # Não pode rejeitar após aprovada -> 409.
    invalid_reject = client.post(f"/me/approvals/{approval_id}/reject", headers=headers)
    assert invalid_reject.status_code == 409

    # Executa uma única vez.
    executed = client.post(f"/me/approvals/{approval_id}/execute", headers=headers)
    assert executed.status_code == 200
    assert executed.json()["status"] == "executed"
    assert executed.json()["executed_at"] is not None

    # Segunda execução bloqueada -> 409.
    double_exec = client.post(f"/me/approvals/{approval_id}/execute", headers=headers)
    assert double_exec.status_code == 409


def test_approval_rejection_blocks_execution(database_engine):
    client, factory = _make_client(database_engine)
    _uid, headers = _register_and_login(client, factory, "rej@example.com")

    created = client.post(
        "/me/approvals",
        json={
            "action_type": "document_sharing",
            "summary": "Compartilhar currículo com recrutador",
        },
        headers=headers,
    ).json()
    aid = created["id"]

    rejected = client.post(f"/me/approvals/{aid}/reject", headers=headers)
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    blocked = client.post(f"/me/approvals/{aid}/execute", headers=headers)
    assert blocked.status_code == 403


def test_autonomy_config_enforces_external_approval_invariant(database_engine):
    client, factory = _make_client(database_engine)
    _uid, headers = _register_and_login(client, factory, "auto@example.com")

    initial = client.get("/me/autonomy")
    assert initial.status_code == 200
    assert initial.json()["require_approval_for_external_actions"] is True

    # Tentar desativar aprovação obrigatória para ações externas -> 422.
    forbidden = client.put(
        "/me/autonomy",
        json={"require_approval_for_external_actions": False},
        headers=headers,
    )
    assert forbidden.status_code == 422

    updated = client.put(
        "/me/autonomy",
        json={"auto_job_search": True, "auto_draft_preparation": True},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["auto_job_search"] is True
    assert updated.json()["auto_draft_preparation"] is True
    assert updated.json()["require_approval_for_external_actions"] is True


def test_agent_center_overview_and_ai_usage_aggregation(database_engine):
    client, factory = _make_client(database_engine)
    user_id, headers = _register_and_login(client, factory, "center@example.com")

    with factory() as session:
        session.execute(
            text(
                "CREATE TABLE IF NOT EXISTS ai_usage ("
                "id TEXT PRIMARY KEY, user_id TEXT NOT NULL, provider TEXT NOT NULL, "
                "model TEXT NOT NULL, task_complexity TEXT NOT NULL, "
                "request_count INTEGER NOT NULL DEFAULT 1, "
                "input_tokens INTEGER, output_tokens INTEGER, "
                "status TEXT NOT NULL, created_at TEXT NOT NULL, metadata TEXT)"
            )
        )
        session.execute(
            text(
                "INSERT INTO ai_usage (id, user_id, provider, model, task_complexity, "
                "request_count, input_tokens, output_tokens, status, created_at, metadata) "
                "VALUES (:id, :user_id, 'openrouter', 'meta-llama/llama-3.2-3b-instruct:free', "
                "'simples', 1, 120, 80, 'sucesso', :created_at, '{}')"
            ),
            {
                "id": uuid4().hex,
                "user_id": user_id.hex,
                "created_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        session.commit()

    client.post(
        "/me/approvals",
        json={"action_type": "external_message", "summary": "Responder recrutador"},
        headers=headers,
    )

    overview = client.get("/me/agent-center/overview")
    assert overview.status_code == 200
    body = overview.json()
    assert body["counts"]["pending_approvals"] == 1
    assert body["ai_usage"]["total_requests"] == 1
    assert body["ai_usage"]["total_tokens"] == 200
    assert body["ai_usage"]["by_provider"][0]["provider"] == "openrouter"

    usage = client.get("/me/agent-center/ai-usage")
    assert usage.status_code == 200
    assert usage.json()["total_tokens"] == 200


def test_agent_center_multiuser_isolation_and_auth(database_engine):
    client, factory = _make_client(database_engine)

    # Sem autenticação -> 401.
    assert client.get("/me/agent-center/overview").status_code == 401
    assert client.get("/me/approvals").status_code == 401
    assert client.get("/me/autonomy").status_code == 401

    _ua, headers_a = _register_and_login(client, factory, "iso60a@example.com")
    # Sem CSRF -> 403.
    assert client.post(
        "/me/approvals",
        json={"action_type": "document_sharing", "summary": "Teste"},
    ).status_code == 403

    ap_a = client.post(
        "/me/approvals",
        json={"action_type": "document_sharing", "summary": "Currículo A"},
        headers=headers_a,
    ).json()

    client.cookies.clear()
    _ub, headers_b = _register_and_login(client, factory, "iso60b@example.com")

    assert client.get(f"/me/approvals/{ap_a['id']}").status_code == 404
    assert client.post(
        f"/me/approvals/{ap_a['id']}/approve", headers=headers_b
    ).status_code == 404
    assert client.post(
        f"/me/approvals/{ap_a['id']}/execute", headers=headers_b
    ).status_code == 403
    assert client.get("/me/approvals").json()["items"] == []
    assert client.get("/me/agent-center/ai-usage").json()["total_tokens"] == 0


def test_issue_60_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_file = tmp_path / "mig60.sqlite3"
    url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "h60a1b2c3d4e")
    engine = create_database_engine(url)
    tables = inspect(engine).get_table_names()
    assert "agent_action_approvals" in tables
    assert "agent_autonomy_configs" in tables
    engine.dispose()

    command.downgrade(cfg, "g59a1b2c3d4e")
    engine = create_database_engine(url)
    tables = inspect(engine).get_table_names()
    assert "agent_action_approvals" not in tables
    assert "agent_autonomy_configs" not in tables
    engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_database_engine(url)
    tables = inspect(engine).get_table_names()
    assert "agent_action_approvals" in tables
    assert "agent_autonomy_configs" in tables
    engine.dispose()
