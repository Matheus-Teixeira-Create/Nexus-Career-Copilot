"""Testes HTTP da lista pessoal e do isolamento das vagas salvas."""

import secrets
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select

from app.api.dependencies import get_db_session
from app.db.models import SavedJobORM, UserORM
from app.db.session import create_session_factory
from app.main import create_app
from app.models.job_vacancy import JobRequirement, JobVacancy
from app.repositories.job_vacancy_repository import JobVacancyRepository
from config.settings import Settings


@pytest.fixture
def saved_jobs_client(database_engine):
    factory = create_session_factory(database_engine)
    app = create_app(Settings(app_env="test", jwt_secret_key=secrets.token_urlsafe(48)))

    def override_database_session():
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_database_session
    with TestClient(app) as client:
        yield client, factory
    app.dependency_overrides.clear()


def _register_and_login(client: TestClient, email: str, factory) -> dict[str, str]:
    registered = client.post(
        "/auth/register",
        json={
            "email": email,
            "password": "Uma-senha-forte-123",
            "full_name": "Usuario Teste",
            "display_name": "Usuario",
        },
    )
    assert registered.status_code == 202
    with factory() as session:
        user = session.scalar(select(UserORM).where(UserORM.email_normalized == email.casefold()))
        if user is not None:
            user.email_verified = True
            session.commit()
    logged_in = client.post(
        "/auth/login",
        json={"email": email, "password": "Uma-senha-forte-123"},
    )
    assert logged_in.status_code == 200
    return {
        name: client.cookies.get(name)
        for name in ("access_token", "refresh_token", "csrf_token")
    }


def _set_user(client: TestClient, credentials: dict[str, str]) -> None:
    client.cookies.clear()
    for name, value in credentials.items():
        client.cookies.set(name, value)


def _csrf(credentials: dict[str, str]) -> dict[str, str]:
    return {"X-CSRF-Token": credentials["csrf_token"]}


def _save_job(
    client: TestClient,
    vacancy_id: UUID,
    credentials: dict[str, str] | None = None,
    *,
    extra: dict[str, str] | None = None,
):
    payload = {"vacancy_id": str(vacancy_id), **(extra or {})}
    headers = _csrf(credentials) if credentials else None
    return client.put("/me/saved-jobs", json=payload, headers=headers)


def _seed_vacancies(factory) -> tuple[UUID, UUID]:
    with factory.begin() as session:
        repository = JobVacancyRepository()
        first = repository.create(
            session,
            JobVacancy(
                "Desenvolvedora Python",
                professional_area="Tecnologia",
                requirements=(JobRequirement("competencia", "Python"),),
            ),
        )
        second = repository.create(session, JobVacancy("Analista de dados"))
    return first, second


def test_saved_jobs_are_private_idempotent_and_removable(saved_jobs_client) -> None:
    client, factory = saved_jobs_client
    first_vacancy, second_vacancy = _seed_vacancies(factory)
    ana = _register_and_login(client, "ana@example.com", factory)
    bia = _register_and_login(client, "bia@example.com", factory)

    _set_user(client, ana)
    saved_ana = _save_job(client, first_vacancy, ana)
    assert saved_ana.status_code == 200
    assert saved_ana.json()["vacancy_id"] == str(first_vacancy)
    assert saved_ana.json()["vacancy"]["title"] == "Desenvolvedora Python"
    assert "user_id" not in saved_ana.json()

    # Repetir o salvamento mantém uma única associação.
    repeated = _save_job(client, first_vacancy, ana)
    assert repeated.status_code == 200
    assert client.get("/me/saved-jobs").json() == [saved_ana.json()]

    _set_user(client, bia)
    # A mesma vaga compartilhada pode estar nas listas independentes de ambos.
    saved_shared_for_bia = _save_job(client, first_vacancy, bia)
    saved_bia = _save_job(client, second_vacancy, bia)
    assert saved_shared_for_bia.status_code == saved_bia.status_code == 200
    assert {item["vacancy_id"] for item in client.get("/me/saved-jobs").json()} == {
        str(first_vacancy),
        str(second_vacancy),
    }

    # Um user_id forjado na query não muda a identidade nem a lista retornada.
    _set_user(client, ana)
    ana_list = client.get(
        "/me/saved-jobs",
        params={
            "user_id": "00000000-0000-0000-0000-000000000000"})
    assert [item["vacancy_id"] for item in ana_list.json()] == [str(first_vacancy)]
    forged_owner = _save_job(
        client,
        second_vacancy,
        ana,
        extra={"user_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert forged_owner.status_code == 422

    # A tentativa de remover a vaga de B remove somente a associação de A (inexistente).
    removed_other = client.delete(
        f"/me/saved-jobs/{second_vacancy}", headers=_csrf(ana)
    )
    assert removed_other.status_code == 204
    _set_user(client, bia)
    assert {item["vacancy_id"] for item in client.get("/me/saved-jobs").json()} == {
        str(first_vacancy),
        str(second_vacancy),
    }

    _set_user(client, ana)
    removed = client.delete(f"/me/saved-jobs/{first_vacancy}", headers=_csrf(ana))
    assert removed.status_code == 204
    assert client.get("/me/saved-jobs").json() == []
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(SavedJobORM)) == 2
        assert session.scalar(
            select(SavedJobORM).where(
                SavedJobORM.user_id == UUID(
                    client.get("/auth/me").json()["id"]))
        ) is None


def test_saved_jobs_require_authentication_and_csrf(saved_jobs_client) -> None:
    client, factory = saved_jobs_client
    vacancy_id, _ = _seed_vacancies(factory)

    assert client.get("/me/saved-jobs").status_code == 401
    assert client.put("/me/saved-jobs", json={"vacancy_id": str(vacancy_id)}).status_code == 401
    assert client.delete(f"/me/saved-jobs/{vacancy_id}").status_code == 401

    credentials = _register_and_login(client, "ana@example.com", factory)
    client.cookies.clear()
    client.cookies.set("access_token", credentials["access_token"])
    assert client.put(
        "/me/saved-jobs", json={"vacancy_id": str(vacancy_id)}
    ).status_code == 403
    assert client.delete(f"/me/saved-jobs/{vacancy_id}").status_code == 403


def test_saved_jobs_preserve_catalog_metadata_and_legacy_vacancies(saved_jobs_client) -> None:
    client, factory = saved_jobs_client
    collected_at = datetime(2026, 11, 1, 12, 30, tzinfo=timezone.utc)
    with factory.begin() as session:
        repository = JobVacancyRepository()
        detailed_id = repository.create(
            session,
            JobVacancy(
                "Desenvolvedora Python",
                professional_area="Tecnologia",
                provider_id="greenhouse",
                external_id="job-22",
                company="Empresa Exemplo",
                original_url="https://jobs.example/roles/22?utm_source=feed",
                description="Desenvolvimento de serviços Python.",
                location="Campinas, SP",
                work_mode="híbrido",
                seniority="Pleno",
                salary_min=Decimal("5000.00"),
                salary_max=Decimal("8000.00"),
                salary_currency="BRL",
                published_at=date(2026, 10, 20),
                expires_at=date(2026, 12, 20),
                collected_at=collected_at,
                updated_at=collected_at,
            ),
        )
        legacy_id = repository.create(session, JobVacancy("Vaga legada"))

    credentials = _register_and_login(client, "ana@example.com", factory)
    _set_user(client, credentials)
    detailed = _save_job(client, detailed_id, credentials)
    legacy = _save_job(client, legacy_id, credentials)
    assert detailed.status_code == legacy.status_code == 200

    details = detailed.json()["vacancy"]
    assert details["provider_id"] == "greenhouse"
    assert details["external_id"] == "job-22"
    assert details["company"] == "Empresa Exemplo"
    assert details["original_url"] == "https://jobs.example/roles/22?utm_source=feed"
    assert details["description"] == "Desenvolvimento de serviços Python."
    assert details["location"] == "Campinas, SP"
    assert details["work_mode"] == "híbrido"
    assert details["seniority"] == "Pleno"
    assert details["salary_min"] == "5000.00"
    assert details["salary_max"] == "8000.00"
    assert details["salary_currency"] == "BRL"
    assert details["published_at"] == "2026-10-20"
    assert details["expires_at"] == "2026-12-20"
    assert details["collected_at"] == "2026-11-01T12:30:00Z"
    assert details["updated_at"] == "2026-11-01T12:30:00Z"

    saved = {item["vacancy_id"]: item["vacancy"] for item in client.get("/me/saved-jobs").json()}
    assert saved[str(detailed_id)] == details
    assert saved[str(legacy_id)]["title"] == "Vaga legada"
    assert saved[str(legacy_id)]["company"] is None


def test_unknown_or_malformed_vacancy_id_is_rejected(saved_jobs_client) -> None:
    client, factory = saved_jobs_client
    credentials = _register_and_login(client, "ana@example.com", factory)
    _set_user(client, credentials)

    missing = _save_job(
        client, UUID("00000000-0000-0000-0000-000000000000"), credentials
    )
    assert missing.status_code == 404
    malformed = client.put(
        "/me/saved-jobs",
        json={
            "vacancy_id": "nao-e-uuid"},
        headers=_csrf(credentials))
    assert malformed.status_code == 422


def test_list_does_not_accept_client_supplied_user_id(saved_jobs_client) -> None:
    client, factory = saved_jobs_client
    vacancy_id, _ = _seed_vacancies(factory)
    credentials = _register_and_login(client, "ana@example.com", factory)
    _set_user(client, credentials)
    assert _save_job(client, vacancy_id, credentials).status_code == 200

    # O ID enviado pelo cliente é ignorado; a consulta continua filtrada pelo principal.
    response = client.get(
        "/me/saved-jobs?user_id=00000000-0000-0000-0000-000000000000"
    )
    assert response.status_code == 200
    assert [item["vacancy_id"] for item in response.json()] == [str(vacancy_id)]
