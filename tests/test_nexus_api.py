"""Testes da camada autenticada de orquestração do Nexus."""

import secrets
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from app.api.dependencies import get_db_session
from app.db.models import NexusActivityORM, ApplicationDraftORM, JobVacancyORM, UserORM
from app.db.session import create_session_factory
from app.main import create_app
from app.models.nexus_activity import NexusActivity
from app.models.application_draft import ApplicationDraft
from app.models.job_vacancy import JobVacancy
from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.repositories.nexus_activity_repository import NexusActivityRepository
from app.repositories.application_draft_repository import ApplicationDraftRepository
from app.repositories.application_repository import ApplicationRepository
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.repositories.saved_job_repository import SavedJobRepository
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from app.services.application_draft_service import ApplicationDraftService, DraftFactValidationError
from app.services.application_service import ApplicationService
from config.settings import Settings


@pytest.fixture
def nexus_client(database_engine):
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
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()


def _login(client: TestClient, email: str, factory) -> dict[str, str]:
    client.cookies.clear()
    password = "senha-forte-do-Nexus-123"
    assert client.post("/auth/register", json={
        "email": email,
        "password": password,
        "full_name": "Usuario Teste",
        "display_name": "Usuario",
    }).status_code == 202
    with factory() as session:
        user = session.scalar(select(UserORM).where(UserORM.email_normalized == email.casefold()))
        if user is not None:
            user.email_verified = True
            session.commit()
    assert client.post(
        "/auth/login",
        json={
            "email": email,
            "password": password}).status_code == 200
    return {key: client.cookies.get(key) for key in ("access_token", "refresh_token", "csrf_token")}


def _use(client: TestClient, credentials: dict[str, str]) -> None:
    client.cookies.clear()
    for key, value in credentials.items():
        client.cookies.set(key, value)


def _csrf(credentials: dict[str, str]) -> dict[str, str]:
    return {"X-CSRF-Token": credentials["csrf_token"]}


def _user_id(factory, email: str) -> UUID:
    with factory() as session:
        return session.scalar(select(UserORM.id).where(UserORM.email_normalized == email))


def _vacancy(factory, title: str = "Analista de dados") -> UUID:
    with factory() as session:
        vacancy_id = JobVacancyRepository().create(
            session, JobVacancy(title, company="Empresa Exemplo")
        )
        session.commit()
        return vacancy_id


def test_status_reports_missing_setup_and_zero_providers_explicitly(nexus_client) -> None:
    client, factory = nexus_client
    assert client.get("/me/nexus/status").status_code == 401
    assert client.post("/me/nexus/search", json={}).status_code == 401
    assert client.get(f"/me/nexus/vacancies/{uuid4()}/compatibility").status_code == 401
    assert client.post(f"/me/nexus/vacancies/{uuid4()}/draft", json={}).status_code == 401
    assert client.get("/me/nexus/activities").status_code == 401
    credentials = _login(client, "status-nexus@example.com", factory)
    _use(client, credentials)
    response = client.get("/me/nexus/status")
    assert response.status_code == 200
    body = response.json()
    assert body["profile_exists"] is False
    assert body["criteria_exists"] is False
    assert body["providers_enabled_count"] == 0
    assert set(body["missing_codes"]) == {
        "profile_missing", "criteria_missing", "no_providers_configured"
    }
    assert (
        body["saved_vacancies_count"]
        == body["drafts_count"]
        == body["active_applications_count"]
        == 0
    )
    assert body["last_activity_at"] is None
    assert client.get("/me/nexus/status", params={"user_id": str(uuid4())}).status_code == 422


def test_status_counts_only_authenticated_users_resources(nexus_client) -> None:
    client, factory = nexus_client
    credentials = _login(client, "counts-nexus@example.com", factory)
    user_id = _user_id(factory, "counts-nexus@example.com")
    vacancy_id = _vacancy(factory)
    with factory() as session:
        ProfessionalProfileRepository().save(session, user_id, ProfessionalProfile(name="Perfil"))
        SearchCriteriaRepository().save(session, user_id, SearchCriteria(desired_title="Analista"))
        SavedJobRepository().save(session, user_id, vacancy_id)
        draft = ApplicationDraftRepository().save(
            session, ApplicationDraft(user_id=user_id, vacancy_id=vacancy_id)
        )
        ApplicationRepository().create(
            session,
            ApplicationService().create(
                user_id=user_id, vacancy_id=vacancy_id,
                vacancy=JobVacancyRepository().get_by_id(session, vacancy_id), draft=draft,
            ),
        )
        session.commit()
    _use(client, credentials)
    body = client.get("/me/nexus/status").json()
    assert body["profile_exists"] is True
    assert body["criteria_exists"] is True
    assert body["saved_vacancies_count"] == 1
    assert body["drafts_count"] == 1
    assert body["active_applications_count"] == 1
    assert body["providers_enabled_count"] == 0
    other = _login(client, "counts-nexus-other@example.com", factory)
    _use(client, other)
    other_status = client.get("/me/nexus/status").json()
    assert other_status["saved_vacancies_count"] == 0
    assert other_status["drafts_count"] == 0
    assert other_status["active_applications_count"] == 0


def test_search_requires_auth_csrf_strict_body_and_never_fabricates_results(
        nexus_client, caplog) -> None:
    client, factory = nexus_client
    _vacancy(factory, "Não deve ser inventada nem retornada sem provedor")
    credentials = _login(client, "search-nexus@example.com", factory)
    _use(client, credentials)
    assert client.post("/me/nexus/search", json={}).status_code == 403
    assert client.post(
        "/me/nexus/search",
        json={},
        headers={
            "X-CSRF-Token": "invalido"}).status_code == 403
    assert client.post(
        "/me/nexus/search", json={"user_id": str(uuid4())}, headers=_csrf(credentials)
    ).status_code == 422
    private_term = "TERMO_PRIVADO_NAO_ECOAR"
    invalid_body = client.post(
        "/me/nexus/search", json={"term": private_term}, headers=_csrf(credentials)
    )
    assert invalid_body.status_code == 422
    assert private_term not in invalid_body.text
    assert private_term not in caplog.text
    missing_criteria = client.post("/me/nexus/search", json={}, headers=_csrf(credentials))
    assert missing_criteria.status_code == 200
    assert missing_criteria.json()["result"] == "blocked"
    assert missing_criteria.json()["reason_code"] == "criteria_missing"
    assert missing_criteria.json()["search"] is None
    with factory() as session:
        activities = session.scalars(select(NexusActivityORM)).all()
        assert len(activities) == 1
        assert activities[0].result == "blocked"
        assert activities[0].reason_code == "criteria_missing"

    user_id = _user_id(factory, "search-nexus@example.com")
    secret_search_phrase = "BUSCA_PRIVADA_NAO_REGISTRAR"
    with factory() as session:
        SearchCriteriaRepository().save(
            session, user_id, SearchCriteria(desired_title=secret_search_phrase)
        )
        session.commit()
    no_providers = client.post("/me/nexus/search", json={}, headers=_csrf(credentials))
    assert no_providers.status_code == 200
    assert no_providers.json()["result"] == "blocked"
    assert no_providers.json()["reason_code"] == "no_providers_configured"
    assert no_providers.json()["search"]["items"] == []
    assert no_providers.json()["search"]["status"] == "nenhum_provedor_configurado"
    assert secret_search_phrase not in caplog.text
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(NexusActivityORM)) == 2
        assert secret_search_phrase not in str(session.scalars(select(NexusActivityORM)).all())
        assert {column.name for column in NexusActivityORM.__table__.columns} == {
            "id", "user_id", "occurred_at", "activity_type", "result", "reason_code",
            "vacancy_id", "draft_id", "items_count",
        }


def test_compatibility_is_read_only_and_uses_only_current_users_profile(nexus_client) -> None:
    client, factory = nexus_client
    vacancy_id = _vacancy(factory)
    alice = _login(client, "compat-a@example.com", factory)
    alice_id = _user_id(factory, "compat-a@example.com")
    _use(client, alice)
    missing = client.get(f"/me/nexus/vacancies/{vacancy_id}/compatibility")
    assert missing.status_code == 200
    assert missing.json() == {
        "result": "blocked",
        "reason_code": "profile_missing",
        "compatibility": None}
    assert client.get(f"/me/nexus/vacancies/{uuid4()}/compatibility").status_code == 404
    assert client.get(
        f"/me/nexus/vacancies/{vacancy_id}/compatibility", params={"user_id": str(alice_id)}
    ).status_code == 422
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(NexusActivityORM)) == 0
        ProfessionalProfileRepository().save(session, alice_id, ProfessionalProfile(name="Alice"))
        session.commit()
    result = client.get(f"/me/nexus/vacancies/{vacancy_id}/compatibility")
    assert result.status_code == 200
    assert result.json()["result"] == "success"
    assert "score" in result.json()["compatibility"]
    assert client.get(f"/me/nexus/vacancies/{uuid4()}/compatibility").status_code == 404

    bob = _login(client, "compat-b@example.com", factory)
    _use(client, bob)
    assert client.get(
        f"/me/nexus/vacancies/{vacancy_id}/compatibility"
    ).json()["reason_code"] == "profile_missing"


def test_draft_action_reuses_existing_service_and_activity_is_private(nexus_client, caplog) -> None:
    client, factory = nexus_client
    vacancy_id = _vacancy(factory, "Vaga do rascunho")
    alice = _login(client, "draft-nexus-a@example.com", factory)
    alice_id = _user_id(factory, "draft-nexus-a@example.com")
    with factory() as session:
        ProfessionalProfileRepository().save(
            session, alice_id, ProfessionalProfile(name="DADO_PESSOAL_NAO_LOGAR")
        )
        session.commit()
    _use(client, alice)
    assert client.post(f"/me/nexus/vacancies/{vacancy_id}/draft", json={}).status_code == 403
    assert client.post(
        f"/me/nexus/vacancies/{vacancy_id}/draft",
        json={"user_id": str(uuid4())},
        headers=_csrf(alice),
    ).status_code == 422
    assert client.post(
        f"/me/nexus/vacancies/{vacancy_id}/draft", json={}, headers={"X-CSRF-Token": "invalido"}
    ).status_code == 403
    prepared = client.post(f"/me/nexus/vacancies/{vacancy_id}/draft", json={}, headers=_csrf(alice))
    assert prepared.status_code == 200, prepared.text
    body = prepared.json()
    assert body["result"] == "success"
    assert body["draft"]["vacancy_id"] == str(vacancy_id)
    assert "DADO_PESSOAL_NAO_LOGAR" in str(body["draft"])
    assert "DADO_PESSOAL_NAO_LOGAR" not in caplog.text
    with factory() as session:
        activity = session.scalar(select(NexusActivityORM).where(
            NexusActivityORM.activity_type == "draft_prepared"))
        assert activity is not None
        assert activity.draft_id == UUID(body["draft"]["id"])
        assert not hasattr(activity, "content")
        assert not hasattr(activity, "notes")

    bob = _login(client, "draft-nexus-b@example.com", factory)
    _use(client, bob)
    assert client.get(f"/me/application-drafts/{body['draft']['id']}").status_code == 404
    assert client.get("/me/nexus/activities").json()["items"] == []


def test_expected_draft_failure_records_only_fixed_code_without_partial_draft(
    nexus_client, monkeypatch, caplog
) -> None:
    client, factory = nexus_client
    vacancy_id = _vacancy(factory, "Falha de validação")
    credentials = _login(client, "draft-nexus-failure@example.com", factory)
    _use(client, credentials)

    def fail_generation(*_args, **_kwargs):
        raise DraftFactValidationError("CONTEUDO_PESSOAL_NAO_REGISTRAR")

    monkeypatch.setattr(ApplicationDraftService, "generate", fail_generation)
    response = client.post(
        f"/me/nexus/vacancies/{vacancy_id}/draft", json={}, headers=_csrf(credentials)
    )
    assert response.status_code == 422
    assert response.json() == {"result": "failed", "reason_code": "draft_preparation_failed"}
    assert "CONTEUDO_PESSOAL_NAO_REGISTRAR" not in response.text
    assert "CONTEUDO_PESSOAL_NAO_REGISTRAR" not in caplog.text
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(NexusActivityORM)) == 1
        assert session.scalar(select(func.count()).select_from(ApplicationDraftORM)) == 0
        user_id = session.scalar(
            select(UserORM.id).where(UserORM.email_normalized == "draft-nexus-failure@example.com")
        )
        assert session.scalar(
            select(NexusActivityORM.reason_code).where(NexusActivityORM.user_id == user_id)
        ) == "draft_preparation_failed"


def test_activity_filters_pagination_and_user_id_rejection(nexus_client) -> None:
    client, factory = nexus_client
    credentials = _login(client, "activity-nexus@example.com", factory)
    _use(client, credentials)
    headers = _csrf(credentials)
    for _ in range(3):
        response = client.post("/me/nexus/search", json={}, headers=headers)
        assert response.status_code == 200
    activities = client.get("/me/nexus/activities", params={"limit": 2})
    assert activities.status_code == 200
    assert len(activities.json()["items"]) == 2
    assert activities.json()["limit"] == 2
    assert activities.json()["items"][0]["occurred_at"] >= activities.json()[
        "items"][1]["occurred_at"]
    filtered = client.get(
        "/me/nexus/activities",
        params={
            "activity_type": "job_search",
            "result": "blocked"})
    assert len(filtered.json()["items"]) == 3
    assert client.get("/me/nexus/activities", params={"limit": 101}).status_code == 422
    assert client.get("/me/nexus/activities", params={"user_id": str(uuid4())}).status_code == 422


def test_activity_foreign_keys_set_null_and_user_cascade(database_engine) -> None:
    assert not hasattr(NexusActivityRepository, "update")
    assert not hasattr(NexusActivityRepository, "delete")
    factory = create_session_factory(database_engine)
    user_id = uuid4()
    with factory() as session:
        session.add(UserORM(id=user_id))
        vacancy_id = JobVacancyRepository().create(session, JobVacancy("Vaga removível"))
        draft_vacancy_id = JobVacancyRepository().create(session, JobVacancy("Vaga do rascunho"))
        draft = ApplicationDraftRepository().save(
            session, ApplicationDraft(user_id=user_id, vacancy_id=draft_vacancy_id)
        )
        activity = NexusActivityRepository().add(
            session,
            NexusActivity(
                user_id=user_id, activity_type="draft_prepared", result="success",
                vacancy_id=vacancy_id, draft_id=draft.id, items_count=0,
            ),
        )
        session.commit()
        session.delete(session.get(JobVacancyORM, vacancy_id))
        ApplicationDraftRepository().delete(session, user_id, draft.id)
        session.commit()
        refreshed = session.scalar(
            select(NexusActivityORM).where(
                NexusActivityORM.id == activity.id).execution_options(
                populate_existing=True)
        )
        assert refreshed.vacancy_id is None
        assert refreshed.draft_id is None
        session.delete(session.get(UserORM, user_id))
        session.commit()
        session.expire_all()
        assert session.get(NexusActivityORM, activity.id) is None
