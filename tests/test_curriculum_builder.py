"""Testes completos de criação conversacional de currículo (Issue #38)."""

import json
import logging
import secrets
from uuid import UUID

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, select

from app.api.dependencies import get_db_session
from app.db.models import UserORM
from app.db.session import create_database_engine, create_session_factory
from app.main import create_app
from app.models.ai_usage import AIResponse, TaskComplexity
from app.models.professional_profile import Experience, ProfessionalProfile
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.services.ai_gateway import AIGatewayError, QuotaExceededError
from config.settings import Settings


class _FakeGateway:
    def __init__(self, reply_payload: dict | str | Exception) -> None:
        self._reply = reply_payload
        self.calls: list[str] = []

    async def complete(
        self,
        user_id: UUID,
        contents: str,
        *,
        task_complexity: TaskComplexity = TaskComplexity.SIMPLE,
        requires_no_training: bool = False,
        consent_for_external_processing: bool = False,
        max_tokens: int | None = None,
        temperature: float | None = None,
        use_cache: bool = True,
    ) -> AIResponse:
        self.calls.append(contents)
        if isinstance(self._reply, Exception):
            raise self._reply
        text = self._reply if isinstance(self._reply, str) else json.dumps(self._reply, ensure_ascii=False)
        return AIResponse(
            content=text,
            provider_used="openrouter",
            model_used="free/test-model",
            input_tokens=10,
            output_tokens=20,
            latency_ms=5,
        )


def _make_client(database_engine, storage_path: str, gateway=None):
    factory = create_session_factory(database_engine)
    app = create_app(
        Settings(
            app_env="test",
            jwt_secret_key=secrets.token_urlsafe(48),
            document_storage_path=storage_path,
            document_max_upload_size=2 * 1024 * 1024,
        ),
        ai_gateway_service=gateway,
    )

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
    assert reg.status_code == 202, reg.text
    with factory() as session:
        user = session.scalar(select(UserORM).where(UserORM.email_normalized == email.lower()))
        assert user is not None
        user.email_verified = True
        session.commit()
        user_id = user.id
    login = client.post("/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200, login.text
    csrf_token = client.cookies.get("csrf_token")
    assert csrf_token
    return user_id, {"X-CSRF-Token": csrf_token}


def test_curriculum_migration_upgrade_downgrade_clean_db(tmp_path, monkeypatch):
    db_file = tmp_path / "mig_test.sqlite3"
    db_url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("JWT_SECRET_KEY", secrets.token_urlsafe(48))
    monkeypatch.setenv("DATABASE_URL", db_url)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)

    command.upgrade(cfg, "head")
    engine = create_database_engine(db_url)
    tables = set(inspect(engine).get_table_names())
    assert "curriculum_conversations" in tables
    assert "curriculum_versions" in tables

    command.downgrade(cfg, "i7j8k9l0m1n2")
    engine2 = create_database_engine(db_url)
    tables_after = set(inspect(engine2).get_table_names())
    assert "curriculum_conversations" not in tables_after
    assert "curriculum_versions" not in tables_after


def test_start_reuses_profile_and_asks_only_gaps(database_engine, tmp_path):
    client, factory = _make_client(database_engine, str(tmp_path / "docs"))
    user_id, headers = _register_and_login(client, factory, "perfil@example.com")

    with factory() as session:
        profile = ProfessionalProfile(
            name="Ana Souza",
            location="São Paulo",
            technical_skills=("Python", "FastAPI"),
            experience=(Experience(organization="Acme", role="Backend Dev"),),
        )
        ProfessionalProfileRepository().save(session, user_id, profile)
        session.commit()

    resp = client.post(
        "/me/curriculum-builder/conversations",
        json={"target_role": "Engenheira Backend"},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["draft"]["name"] == "Ana Souza"
    assert data["draft"]["target_role"] == "Engenheira Backend"
    assert data["draft"]["technical_skills"] == ["Python", "FastAPI"]
    assert len(data["draft"]["experiences"]) == 1
    # Lacunas objetivas (resumo, descrição da experiência e formação)
    assert any("Resumo profissional" in gap for gap in data["draft"]["pending_items"])
    assert any("Formação acadêmica" in gap for gap in data["draft"]["pending_items"])
    assert not any(q["field"] == "target_role" for q in data["questions"])


def test_ai_gateway_validates_output_and_never_logs_curriculum_content(
    database_engine, tmp_path, caplog
):
    gateway = _FakeGateway(
        {
            "assistant_reply": "Adicionei o resumo informado por você.",
            "summary": "Resumo atualizado",
            "draft_updates": {
                "target_role": "Arquiteta Python",
                "professional_summary": "Especialista em APIs REST com 5 anos de experiência.",
                "add_technical_skills": ["Docker"],
                "invented_experiences": [{"organization": "FakeCorp"}],
            },
            "questions": [
                {
                    "field": "education",
                    "question": "Qual foi sua instituição de ensino?",
                    "reason": "Formação não informada.",
                }
            ],
        }
    )
    client, factory = _make_client(database_engine, str(tmp_path / "docs"), gateway=gateway)
    _, headers = _register_and_login(client, factory, "ai@example.com")

    start = client.post("/me/curriculum-builder/conversations", json={}, headers=headers)
    conv_id = start.json()["id"]

    with caplog.at_level(logging.INFO):
        msg_resp = client.post(
            f"/me/curriculum-builder/conversations/{conv_id}/messages",
            json={"message": "SegredoPessoalXYZ: trabalhei com Docker e APIs REST"},
            headers=headers,
        )
    assert msg_resp.status_code == 200, msg_resp.text
    body = msg_resp.json()
    assert body["ai_status"] == "ok"
    assert body["draft"]["target_role"] == "Arquiteta Python"
    assert body["draft"]["technical_skills"] == ["Docker"]
    # Campo inventado fora do schema foi descartado
    assert body["draft"]["experiences"] == []
    assert "SegredoPessoalXYZ" not in caplog.text
    assert "Especialista em APIs REST" not in caplog.text


@pytest.mark.parametrize(
    "gateway_error,expected_status",
    [
        (QuotaExceededError("limit"), "cota_excedida"),
        (AIGatewayError("down"), "indisponivel"),
    ],
)
def test_ai_unavailable_preserves_user_message(
    database_engine, tmp_path, gateway_error, expected_status
):
    gateway = _FakeGateway(gateway_error)
    client, factory = _make_client(database_engine, str(tmp_path / "docs"), gateway=gateway)
    _, headers = _register_and_login(client, factory, f"{expected_status}@example.com")

    conv = client.post("/me/curriculum-builder/conversations", json={}, headers=headers).json()
    resp = client.post(
        f"/me/curriculum-builder/conversations/{conv['id']}/messages",
        json={"message": "Objetivo: Desenvolvedora Python"},
        headers=headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ai_status"] == expected_status
    assert any(m["role"] == "user" and "Desenvolvedora Python" in m["content"] for m in data["messages"])


def test_editable_preview_explicit_confirmation_version_history_and_doc_center(
    database_engine, tmp_path
):
    client, factory = _make_client(database_engine, str(tmp_path / "docs"))
    _, headers = _register_and_login(client, factory, "save@example.com")

    conv = client.post("/me/curriculum-builder/conversations", json={}, headers=headers).json()
    conv_id = conv["id"]

    # Editar prévia
    draft = conv["draft"]
    draft["name"] = "Carlos Silva"
    draft["target_role"] = "Tech Lead"
    draft["technical_skills"] = ["Python", "PostgreSQL"]
    patch_resp = client.patch(
        f"/me/curriculum-builder/conversations/{conv_id}/draft",
        json={"draft": draft, "expected_version": conv["version"]},
        headers=headers,
    )
    assert patch_resp.status_code == 200
    updated_conv = patch_resp.json()
    assert updated_conv["version"] == 2

    # Sem confirmação explícita -> 409
    unconfirmed = client.post(
        f"/me/curriculum-builder/conversations/{conv_id}/save",
        json={"confirm": False, "expected_version": updated_conv["version"]},
        headers=headers,
    )
    assert unconfirmed.status_code == 409

    # Com confirmação explícita -> cria v1 no Document Center
    saved_v1 = client.post(
        f"/me/curriculum-builder/conversations/{conv_id}/save",
        json={"confirm": True, "filename": "cv-carlos.docx", "expected_version": updated_conv["version"]},
        headers=headers,
    )
    assert saved_v1.status_code == 201, saved_v1.text
    v1_data = saved_v1.json()
    assert v1_data["version"]["version_number"] == 1
    assert v1_data["document_version"] == 1
    doc_id = v1_data["document_id"]

    # Tentativa de salvamento duplicado com a mesma expected_version -> 409
    dup = client.post(
        f"/me/curriculum-builder/conversations/{conv_id}/save",
        json={"confirm": True, "expected_version": updated_conv["version"]},
        headers=headers,
    )
    assert dup.status_code == 409

    # Documento aparece no Document Center e texto pode ser extraído
    docs = client.get("/me/documents").json()
    assert docs["total"] == 1
    extracted = client.get(f"/me/documents/{doc_id}/text").json()
    assert "Carlos Silva" in extracted["extracted_text"]
    assert "Tech Lead" in extracted["extracted_text"]

    # Nova versão vinculada ao mesmo documento -> v2 preservando histórico
    reloaded = client.get(f"/me/curriculum-builder/conversations/{conv_id}").json()
    saved_v2 = client.post(
        f"/me/curriculum-builder/conversations/{conv_id}/save",
        json={
            "confirm": True,
            "target_document_id": doc_id,
            "expected_version": reloaded["version"],
        },
        headers=headers,
    )
    assert saved_v2.status_code == 201
    assert saved_v2.json()["document_version"] == 2

    versions = client.get("/me/curriculum-builder/versions").json()["items"]
    assert len(versions) == 2


def test_cross_user_isolation_and_csrf_protection(database_engine, tmp_path):
    client, factory = _make_client(database_engine, str(tmp_path / "docs"))
    _, headers_a = _register_and_login(client, factory, "usera@example.com")
    conv_a = client.post("/me/curriculum-builder/conversations", json={}, headers=headers_a).json()

    # Sem CSRF -> 403
    no_csrf = client.post(
        f"/me/curriculum-builder/conversations/{conv_a['id']}/messages",
        json={"message": "Oi"},
    )
    assert no_csrf.status_code == 403

    # Outro usuário -> 404
    _, headers_b = _register_and_login(client, factory, "userb@example.com")
    assert client.get(f"/me/curriculum-builder/conversations/{conv_a['id']}").status_code == 404
    assert (
        client.post(
            f"/me/curriculum-builder/conversations/{conv_a['id']}/save",
            json={"confirm": True},
            headers=headers_b,
        ).status_code
        == 404
    )


def test_conversation_extracts_structured_items_and_deduplicates(database_engine, tmp_path):
    ai_payload = {
        "assistant_reply": "Registrei sua experiência, formação, projeto e certificado.",
        "summary": "Dados estruturados atualizados",
        "draft_updates": {
            "add_experiences": [
                {
                    "organization": "Nexus Labs",
                    "role": "Engenheira Python",
                    "start_date": "2023-01-01",
                    "is_current": True,
                    "description": "APIs FastAPI",
                }
            ],
            "add_education": [
                {
                    "institution": "USP",
                    "degree": "Bacharelado",
                    "field_of_study": "Ciência da Computação",
                }
            ],
            "add_projects": [
                {"name": "Copilot CLI", "description": "Ferramenta open source"}
            ],
            "add_certifications": [
                {"name": "AWS Cloud Practitioner", "issuer": "AWS", "issued_at": "2025-05-01"}
            ],
        },
        "questions": [],
    }
    gateway = _FakeGateway(ai_payload)
    client, factory = _make_client(database_engine, str(tmp_path / "docs"), gateway=gateway)
    _, headers = _register_and_login(client, factory, "structured@example.com")

    conv = client.post("/me/curriculum-builder/conversations", json={}, headers=headers).json()
    conv_id = conv["id"]

    # Turno 1: adiciona itens estruturados
    r1 = client.post(
        f"/me/curriculum-builder/conversations/{conv_id}/messages",
        json={"message": "Trabalhei na Nexus Labs, estudei na USP, fiz Copilot CLI e AWS."},
        headers=headers,
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()["draft"]
    assert len(d1["experiences"]) == 1
    assert d1["experiences"][0]["organization"] == "Nexus Labs"
    assert len(d1["education"]) == 1
    assert d1["education"][0]["institution"] == "USP"
    assert len(d1["projects"]) == 1
    assert d1["projects"][0]["name"] == "Copilot CLI"
    assert len(d1["certifications"]) == 1
    assert d1["certifications"][0]["name"] == "AWS Cloud Practitioner"

    # Turno 2: reenviar os mesmos itens (com variações de caixa/espaço) não duplica
    gateway._reply = json.dumps(
        {
            "assistant_reply": "Itens confirmados.",
            "draft_updates": {
                "add_experiences": [{"organization": " nexus labs ", "role": "engenheira python"}],
                "add_education": [{"institution": "usp", "field_of_study": "ciência da computação"}],
                "add_projects": [{"name": "copilot cli"}],
                "add_certifications": [{"name": "aws cloud practitioner"}],
            },
            "questions": [],
        }
    )
    r2 = client.post(
        f"/me/curriculum-builder/conversations/{conv_id}/messages",
        json={"message": "Confirmando os mesmos dados"},
        headers=headers,
    )
    assert r2.status_code == 200
    d2 = r2.json()["draft"]
    assert len(d2["experiences"]) == 1
    assert len(d2["education"]) == 1
    assert len(d2["projects"]) == 1
    assert len(d2["certifications"]) == 1


def test_ai_invalid_types_or_extra_fields_do_not_break_turn(database_engine, tmp_path):
    # Tipo inválido em add_experiences (string em vez de lista de objetos) -> fallback seguro
    gateway = _FakeGateway(
        {
            "assistant_reply": "Resposta",
            "draft_updates": {"add_experiences": "invalido"},
        }
    )
    client, factory = _make_client(database_engine, str(tmp_path / "docs"), gateway=gateway)
    _, headers = _register_and_login(client, factory, "invalidai@example.com")

    conv = client.post("/me/curriculum-builder/conversations", json={}, headers=headers).json()
    resp = client.post(
        f"/me/curriculum-builder/conversations/{conv['id']}/messages",
        json={"message": "Minha mensagem importante"},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ai_status"] == "erro_resposta"
    assert any(m["role"] == "user" and m["content"] == "Minha mensagem importante" for m in body["messages"])
    assert body["draft"]["experiences"] == []


def test_no_ai_configured_preserves_user_message(database_engine, tmp_path):
    client, factory = _make_client(database_engine, str(tmp_path / "docs"), gateway=None)
    _, headers = _register_and_login(client, factory, "noai@example.com")

    conv = client.post("/me/curriculum-builder/conversations", json={}, headers=headers).json()
    resp = client.post(
        f"/me/curriculum-builder/conversations/{conv['id']}/messages",
        json={"message": "Cargo: Cientista de Dados"},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ai_status"] == "indisponivel"
    assert body["draft"]["target_role"] == "Cientista de Dados"
    assert any(m["role"] == "user" and m["content"] == "Cargo: Cientista de Dados" for m in body["messages"])
