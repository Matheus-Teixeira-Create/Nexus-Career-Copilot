"""Testes HTTP da busca autenticada e da compatibilidade por usuário."""

from dataclasses import dataclass
import secrets
from uuid import UUID

from sqlalchemy import select

from fastapi.testclient import TestClient

from app.api.dependencies import get_db_session
from app.db.session import create_session_factory
from app.main import create_app
from app.models.job_vacancy import JobVacancy
from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.providers.job_search import ProviderCapabilities, ProviderRestrictions
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from config.settings import Settings


@dataclass
class ApiFakeProvider:
    received: list[SearchCriteria]
    provider_id: str = "authorized-test-source"
    capabilities: ProviderCapabilities = ProviderCapabilities(supports_search=True)
    restrictions: ProviderRestrictions = ProviderRestrictions(max_results_per_search=10)

    async def search(self, criteria: SearchCriteria):
        self.received.append(criteria)
        if criteria.desired_title == "Desenvolvedora":
            return [
                {
                    "title": "Desenvolvedora Python",
                    "external_id": "dev-1",
                    "requirements": [{"category": "competencia", "description": "Python"}],
                }
            ]
        return [
            {
                "title": "Analista SQL",
                "external_id": "sql-1",
                "requirements": [{"category": "competencia", "description": "SQL"}],
            }
        ]

    async def get_details(self, external_id: str):
        return None

    def normalize(self, record):
        return JobVacancy.from_dict(dict(record))


def _client(database_engine, providers=()):
    factory = create_session_factory(database_engine)
    app = create_app(
        Settings(app_env="test", jwt_secret_key=secrets.token_urlsafe(48)),
        job_search_providers=providers,
    )

    def override_database_session():
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_database_session
    client = TestClient(app)
    return client, factory


def _register_login(client: TestClient, email: str, factory) -> dict[str, str]:
    assert client.post(
        "/auth/register",
        json={
            "email": email,
            "password": "Uma-senha-forte-123",
            "full_name": "Usuario Teste",
            "display_name": "Usuario",
        },
    ).status_code == 202
    with factory() as session:
        from app.db.models import UserORM
        user = session.scalar(select(UserORM).where(UserORM.email_normalized == email.casefold()))
        if user is not None:
            user.email_verified = True
            session.commit()
    assert client.post(
        "/auth/login", json={"email": email, "password": "Uma-senha-forte-123"}
    ).status_code == 200
    return {name: client.cookies.get(name) for name in (
        "access_token", "refresh_token", "csrf_token")}


def _set_user(client: TestClient, credentials: dict[str, str]) -> None:
    client.cookies.clear()
    for name, value in credentials.items():
        client.cookies.set(name, value)


def _csrf(credentials: dict[str, str]) -> dict[str, str]:
    return {"X-CSRF-Token": credentials["csrf_token"]}


def _save_personal_inputs(factory, user_id: UUID, criteria: SearchCriteria,
                          profile: ProfessionalProfile) -> None:
    with factory.begin() as session:
        SearchCriteriaRepository().save(session, user_id, criteria)
        ProfessionalProfileRepository().save(session, user_id, profile)


def test_search_uses_authenticated_user_criteria_and_profile_only_locally(database_engine) -> None:
    provider = ApiFakeProvider(received=[])
    client, factory = _client(database_engine, (provider,))
    ana = _register_login(client, "ana@example.com", factory)
    bia = _register_login(client, "bia@example.com", factory)
    _set_user(client, ana)
    ana_id = UUID(client.get("/auth/me").json()["id"])
    _save_personal_inputs(
        factory,
        ana_id,
        SearchCriteria(desired_title="Desenvolvedora", skills=("Python",)),
        ProfessionalProfile(name="Perfil privado de Ana", technical_skills=("Python",)),
    )
    _set_user(client, bia)
    bia_id = UUID(client.get("/auth/me").json()["id"])
    _save_personal_inputs(
        factory,
        bia_id,
        SearchCriteria(desired_title="Analista", skills=("SQL",)),
        ProfessionalProfile(name="Perfil privado de Bia", technical_skills=("SQL",)),
    )

    _set_user(client, ana)
    ana_result = client.post("/me/job-search?user_id=" + str(bia_id), headers=_csrf(ana))
    assert ana_result.status_code == 200
    assert ana_result.json()["items"][0]["vacancy"]["title"] == "Desenvolvedora Python"
    assert ana_result.json()["items"][0]["compatibility"]["score"] == 100
    assert ana_result.json()["items"][0]["compatibility"]["coverage"] == 100

    _set_user(client, bia)
    bia_result = client.post("/me/job-search?user_id=" + str(ana_id), headers=_csrf(bia))
    assert bia_result.status_code == 200
    assert bia_result.json()["items"][0]["vacancy"]["title"] == "Analista SQL"
    assert bia_result.json()["items"][0]["compatibility"]["score"] == 100
    assert provider.received == [
        SearchCriteria(desired_title="Desenvolvedora", skills=("Python",)),
        SearchCriteria(desired_title="Analista", skills=("SQL",)),
    ]
    assert all(not hasattr(criteria, "name") for criteria in provider.received)
    client.close()


def test_no_source_is_explicit_and_never_fabricates_results(database_engine) -> None:
    client, factory = _client(database_engine)
    credentials = _register_login(client, "ana@example.com", factory)
    _set_user(client, credentials)
    user_id = UUID(client.get("/auth/me").json()["id"])
    _save_personal_inputs(
        factory,
        user_id,
        SearchCriteria(
            desired_title="Analista"),
        ProfessionalProfile())

    response = client.post("/me/job-search", headers=_csrf(credentials))

    assert response.status_code == 200
    assert response.json()["status"] == "nenhum_provedor_configurado"
    assert "nenhuma vaga foi simulada" in response.json()["message"]
    assert response.json()["items"] == []
    client.close()


def test_search_requires_authentication_csrf_and_existing_criteria(database_engine) -> None:
    provider = ApiFakeProvider(received=[])
    client, factory = _client(database_engine, (provider,))
    assert client.post("/me/job-search").status_code == 401
    credentials = _register_login(client, "ana@example.com", factory)
    _set_user(client, credentials)
    assert client.post("/me/job-search").status_code == 403
    no_criteria = client.post("/me/job-search", headers=_csrf(credentials))
    assert no_criteria.status_code == 404
    assert provider.received == []
    client.close()


def test_catalog_results_are_filtered_with_current_users_data(database_engine) -> None:
    client, factory = _client(database_engine)
    credentials = _register_login(client, "ana@example.com", factory)
    _set_user(client, credentials)
    user_id = UUID(client.get("/auth/me").json()["id"])
    _save_personal_inputs(
        factory,
        user_id,
        SearchCriteria(desired_title="Desenvolvedora", location="Campinas"),
        ProfessionalProfile(technical_skills=("Python",)),
    )
    with factory.begin() as session:
        repository = JobVacancyRepository()
        repository.upsert(
            session,
            JobVacancy("Desenvolvedora Python", location="Campinas, SP", company="A"),
        )
        repository.upsert(
            session,
            JobVacancy("Analista financeiro", location="São Paulo", company="B"),
        )

    response = client.get("/me/job-search/results")
    assert response.status_code == 200
    assert response.json()["status"] == "catalogo_local"
    assert [item["vacancy"]["company"] for item in response.json()["items"]] == ["A"]
    assert response.json()["items"][0]["compatibility"]["coverage"] == 0
    client.close()
