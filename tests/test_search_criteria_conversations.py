"""Testes da busca inteligente por conversa natural (Issue #40)."""

import json
import secrets
from uuid import UUID

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from app.api.dependencies import get_db_session
from app.db.models import UserORM
from app.db.session import create_database_engine, create_session_factory
from app.main import create_app
from app.models.ai_usage import AIResponse, TaskComplexity
from app.models.job_vacancy import JobVacancy
from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.providers.job_search import ProviderCapabilities, ProviderRestrictions
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from app.services.ai_gateway import AIGatewayError, QuotaExceededError
from config.settings import Settings


class FakeTextGateway:
    """Fake do AIGateway (#34) para testar interpretação sem chamadas externas."""

    def __init__(self, responses=None, error=None) -> None:
        self.responses = list(responses or [])
        self.error = error
        self.calls: list[dict] = []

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
        self.calls.append({"user_id": user_id, "contents": contents})
        if self.error is not None:
            raise self.error
        payload = self.responses.pop(0) if self.responses else {}
        content = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        return AIResponse(
            content=content,
            model_used="fake/model:free",
            provider_used="openrouter-fake",
            input_tokens=50,
            output_tokens=80,
        )


class FakeJobProvider:
    provider_id = "fake-jobs"
    capabilities = ProviderCapabilities(supports_search=True)
    restrictions = ProviderRestrictions(max_results_per_search=10)

    def __init__(self) -> None:
        self.received: list[SearchCriteria] = []

    async def search(self, criteria: SearchCriteria):
        self.received.append(criteria)
        return [
            {
                "title": "Dev Python Sênior",
                "external_id": "v1",
                "company": "Outras Tech",
                "work_mode": "remoto",
                "requirements": [{"category": "competencia", "description": "Python"}],
            },
            {
                "title": "Dev Python Sênior",
                "external_id": "v2",
                "company": "Nubank",
                "work_mode": "remoto",
                "requirements": [{"category": "competencia", "description": "Python"}],
            },
        ]

    async def get_details(self, external_id: str):
        return None

    def normalize(self, record):
        return JobVacancy.from_dict(dict(record))


def _make_client(database_engine, *, ai_gateway_service=None, providers=()):
    factory = create_session_factory(database_engine)
    app = create_app(
        Settings(app_env="test", jwt_secret_key=secrets.token_urlsafe(48)),
        job_search_providers=providers,
        ai_gateway_service=ai_gateway_service,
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
            "full_name": "Usuário Teste",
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


def test_interpret_separates_mandatory_and_flexible_and_reuses_profile(database_engine):
    gateway = FakeTextGateway(
        responses=[
            {
                "assistant_reply": "Entendi! Organizei seus critérios obrigatórios e flexíveis.",
                "suggested_title": "Backend Python Remoto",
                "items": [
                    {
                        "key": "desired_title",
                        "value": "Backend Python",
                        "priority": "obrigatorio",
                    },
                    {
                        "key": "work_mode",
                        "value": "remoto",
                        "priority": "obrigatorio",
                    },
                    {
                        "key": "salary_min",
                        "value": "15000",
                        "priority": "obrigatorio",
                    },
                    {
                        "key": "desired_companies",
                        "value": ["Nubank", "Stone"],
                        "priority": "flexivel",
                    },
                ],
                "clarification_questions": [
                    {
                        "field": "location",
                        "question": "Qual sua localização?",
                        "reason": "ausente",
                    },
                    {
                        "field": "contract_type",
                        "question": "Prefere CLT ou PJ?",
                        "reason": "esclarecimento",
                    },
                ],
                "contradictions": [],
            }
        ]
    )
    client, factory = _make_client(database_engine, ai_gateway_service=gateway)
    user_id, headers = _register_and_login(client, factory, "user-a@example.com")

    with factory() as session:
        ProfessionalProfileRepository().save(
            session,
            user_id,
            ProfessionalProfile(
                name="Ana",
                location="São Paulo, SP",
                technical_skills=("Python", "FastAPI"),
            ),
        )
        session.commit()

    resp = client.post(
        "/me/search-criteria/conversations",
        json={
            "message": (
                "Quero Backend Python, somente remoto, salário mínimo de R$ 15.000, "
                "preferencialmente Nubank ou Stone."
            )
        },
        headers=headers,
    )
    assert resp.status_code == 201
    data = resp.json()
    assert data["ai_available"] is True
    assert data["ai_status"] == "ok"
    assert data["title"] == "Backend Python Remoto"
    assert data["draft"]["mandatory"]["work_mode"] == "remoto"
    assert data["draft"]["mandatory"]["salary_min"] == "15000"
    assert data["draft"]["company_preferences"] == ["Nubank", "Stone"]
    # Perfil reaproveitado: não repete pergunta de localização.
    assert "location" in data["draft"]["profile_reused_fields"]
    question_fields = [q["field"] for q in data["draft"]["clarification_questions"]]
    assert "location" not in question_fields
    assert "contract_type" in question_fields
    assert data["status"] == "aguardando_esclarecimento"


def test_edit_confirm_and_search_without_provider_never_simulates(database_engine):
    gateway = FakeTextGateway(
        responses=[
            {
                "assistant_reply": "Critérios capturados.",
                "items": [
                    {"key": "desired_title", "value": "Dev Python", "priority": "obrigatorio"},
                    {"key": "work_mode", "value": "remoto", "priority": "obrigatorio"},
                ],
                "clarification_questions": [],
                "contradictions": [],
            }
        ]
    )
    client, factory = _make_client(database_engine, ai_gateway_service=gateway, providers=())
    user_id, headers = _register_and_login(client, factory, "user-b@example.com")

    created = client.post(
        "/me/search-criteria/conversations",
        json={"message": "Somente remoto como Dev Python"},
        headers=headers,
    ).json()
    session_id = created["id"]

    # Não permite busca antes da confirmação explícita.
    unconfirmed = client.post(
        f"/me/search-criteria/conversations/{session_id}/search",
        headers=headers,
    )
    assert unconfirmed.status_code == 409

    # Edita critério individualmente (torna modalidade flexível).
    edited = client.patch(
        f"/me/search-criteria/conversations/{session_id}/criteria",
        json={"key": "work_mode", "value": "híbrido", "priority": "flexivel"},
        headers=headers,
    )
    assert edited.status_code == 200
    assert edited.json()["draft"]["flexible"]["work_mode"] == "híbrido"
    assert "work_mode" not in edited.json()["draft"]["mandatory"]

    # Confirma e salva no repositório principal de critérios (#1).
    confirmed = client.post(
        f"/me/search-criteria/conversations/{session_id}/confirm",
        headers=headers,
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["session"]["status"] == "confirmado"
    with factory() as session:
        stored = SearchCriteriaRepository().get_by_user_id(session, user_id)
        assert stored is not None
        assert stored.desired_title == "Dev Python"
        assert stored.work_mode.value == "híbrido"

    # Sem provedor configurado, informa claramente e não simula resultados.
    searched = client.post(
        f"/me/search-criteria/conversations/{session_id}/search",
        headers=headers,
    )
    assert searched.status_code == 200
    assert searched.json()["search"]["status"] == "nenhum_provedor_configurado"
    assert searched.json()["search"]["items"] == []


def test_contradiction_detected_and_preserves_confirmed_criteria(database_engine):
    gateway = FakeTextGateway(
        responses=[
            {
                "assistant_reply": "Certo, somente remoto.",
                "items": [
                    {"key": "work_mode", "value": "remoto", "priority": "obrigatorio"},
                ],
                "clarification_questions": [],
                "contradictions": [],
            },
            {
                "assistant_reply": "Vi uma diferença na modalidade.",
                "items": [
                    {"key": "work_mode", "value": "presencial", "priority": "obrigatorio"},
                ],
                "clarification_questions": [],
                "contradictions": [],
            },
        ]
    )
    client, factory = _make_client(database_engine, ai_gateway_service=gateway)
    _user_id, headers = _register_and_login(client, factory, "user-c@example.com")

    created = client.post(
        "/me/search-criteria/conversations",
        json={"message": "Somente remoto"},
        headers=headers,
    ).json()
    session_id = created["id"]

    client.post(f"/me/search-criteria/conversations/{session_id}/confirm", headers=headers)

    updated = client.post(
        f"/me/search-criteria/conversations/{session_id}/messages",
        json={"message": "Agora só aceito presencial"},
        headers=headers,
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["status"] == "aguardando_esclarecimento"
    assert len(body["draft"]["contradictions"]) >= 1
    # Não sobrescreve silenciosamente o critério confirmado.
    assert body["confirmed_snapshot"]["work_mode"] == "remoto"
    assert body["draft"]["mandatory"]["work_mode"] == "remoto"


def test_multiuser_isolation_and_auth_required(database_engine):
    gateway = FakeTextGateway(
        responses=[
            {
                "assistant_reply": "Ok.",
                "items": [{"key": "desired_title", "value": "QA", "priority": "flexivel"}],
                "clarification_questions": [],
                "contradictions": [],
            }
        ]
    )
    client, factory = _make_client(database_engine, ai_gateway_service=gateway)

    # Sem autenticação -> 401
    assert client.get("/me/search-criteria/conversations").status_code == 401

    _user_a, headers_a = _register_and_login(client, factory, "iso-a@example.com")
    session_a = client.post(
        "/me/search-criteria/conversations",
        json={"message": "Quero QA"},
        headers=headers_a,
    ).json()
    session_id = session_a["id"]

    # Troca para usuário B no mesmo TestClient (limpa cookies)
    client.cookies.clear()
    _user_b, headers_b = _register_and_login(client, factory, "iso-b@example.com")

    assert client.get(f"/me/search-criteria/conversations/{session_id}").status_code == 404
    assert client.patch(
        f"/me/search-criteria/conversations/{session_id}/criteria",
        json={"key": "desired_title", "value": "Hack", "priority": "obrigatorio"},
        headers=headers_b,
    ).status_code == 404
    assert client.post(
        f"/me/search-criteria/conversations/{session_id}/confirm",
        headers=headers_b,
    ).status_code == 404
    assert client.delete(
        f"/me/search-criteria/conversations/{session_id}",
        headers=headers_b,
    ).status_code == 404
    assert client.get("/me/search-criteria/conversations").json()["items"] == []


def test_ai_unavailable_and_quota_exceeded_preserve_message(database_engine):
    # 1. AI Gateway ausente (None)
    client, factory = _make_client(database_engine, ai_gateway_service=None)
    _u, headers = _register_and_login(client, factory, "ai-down@example.com")
    res = client.post(
        "/me/search-criteria/conversations",
        json={"message": "Busco dados pleno remoto"},
        headers=headers,
    )
    assert res.status_code == 201
    body = res.json()
    assert body["ai_available"] is False
    assert body["ai_status"] == "indisponivel"
    assert body["messages"][0]["content"] == "Busco dados pleno remoto"

    # 2. Quota excedida
    quota_gw = FakeTextGateway(error=QuotaExceededError("limite"))
    client2, factory2 = _make_client(database_engine, ai_gateway_service=quota_gw)
    _u2, headers2 = _register_and_login(client2, factory2, "ai-quota@example.com")
    res2 = client2.post(
        "/me/search-criteria/conversations",
        json={"message": "Quero vaga SRE"},
        headers=headers2,
    )
    assert res2.status_code == 201
    assert res2.json()["ai_status"] == "cota_excedida"
    assert res2.json()["messages"][0]["content"] == "Quero vaga SRE"

    # 3. Erro genérico do gateway
    err_gw = FakeTextGateway(error=AIGatewayError("falha"))
    client3, factory3 = _make_client(database_engine, ai_gateway_service=err_gw)
    _u3, headers3 = _register_and_login(client3, factory3, "ai-err@example.com")
    res3 = client3.post(
        "/me/search-criteria/conversations",
        json={"message": "Quero vaga frontend"},
        headers=headers3,
    )
    assert res3.status_code == 201
    assert res3.json()["ai_status"] == "indisponivel"
    assert res3.json()["messages"][0]["content"] == "Quero vaga frontend"


def test_flexible_preferences_prioritize_without_eliminating(database_engine):
    gateway = FakeTextGateway(
        responses=[
            {
                "assistant_reply": "Pronto!",
                "items": [
                    {"key": "desired_title", "value": "Dev Python", "priority": "obrigatorio"},
                    {"key": "desired_companies", "value": ["Nubank"], "priority": "flexivel"},
                ],
                "clarification_questions": [],
                "contradictions": [],
            }
        ]
    )
    provider = FakeJobProvider()
    client, factory = _make_client(
        database_engine,
        ai_gateway_service=gateway,
        providers=(provider,),
    )
    _u, headers = _register_and_login(client, factory, "rank@example.com")
    created = client.post(
        "/me/search-criteria/conversations",
        json={"message": "Dev Python, de preferência no Nubank"},
        headers=headers,
    ).json()
    session_id = created["id"]
    client.post(f"/me/search-criteria/conversations/{session_id}/confirm", headers=headers)

    res = client.post(
        f"/me/search-criteria/conversations/{session_id}/search",
        headers=headers,
    )
    assert res.status_code == 200
    items = res.json()["search"]["items"]
    assert len(items) == 2
    # Nubank priorizada sem eliminar Outras Tech.
    assert items[0]["vacancy"]["company"] == "Nubank"
    assert items[1]["vacancy"]["company"] == "Outras Tech"


def test_migration_upgrade_and_downgrade(tmp_path, monkeypatch):
    db_file = tmp_path / "mig_test.sqlite3"
    url = f"sqlite:///{db_file.as_posix()}"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "c40a1b2c3d4e")
    engine = create_database_engine(url)
    assert "search_criteria_sessions" in inspect(engine).get_table_names()
    engine.dispose()

    command.downgrade(cfg, "n7o8p9q0r1s2")
    engine = create_database_engine(url)
    assert "search_criteria_sessions" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(cfg, "head")
    engine = create_database_engine(url)
    assert "search_criteria_sessions" in inspect(engine).get_table_names()
    engine.dispose()
