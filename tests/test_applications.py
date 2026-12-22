"""Testes de domínio, persistência e API do acompanhamento de candidaturas."""

from datetime import date
import secrets
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.dependencies import get_db_session
from app.db.models import ApplicationHistoryORM, ApplicationORM, UserORM
from app.db.session import create_session_factory
from app.main import create_app
from app.models.application import (
    Application,
    ApplicationStatus,
    ApplicationValidationError,
)
from app.models.application_draft import ApplicationDraft, DraftItem
from app.models.job_vacancy import JobVacancy
from app.models.professional_profile import ProfessionalProfile
from app.repositories.application_draft_repository import ApplicationDraftRepository
from app.repositories.application_repository import ApplicationRepository
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.services.application_service import (
    ApplicationConflictError,
    ApplicationService,
    TRANSITIONS,
)
from config.settings import Settings


def _application(status: ApplicationStatus) -> Application:
    return Application(user_id=uuid4(), vacancy_id=uuid4(), vacancy_title="Analista", status=status)


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (source, target)
        for source, targets in TRANSITIONS.items()
        for target in targets
    ],
)
def test_service_accepts_every_documented_transition(current, target) -> None:
    application = _application(current)
    applied_at = date.today() if target is ApplicationStatus.SUBMITTED else None
    updated = ApplicationService().change_status(
        application, status=target, applied_at=applied_at, expected_version=1
    )
    assert updated.status is target
    assert updated.version == 2
    assert updated.history[-1].previous_status is current
    assert updated.history[-1].new_status is target


@pytest.mark.parametrize(
    ("current", "target"),
    [
        (source, target)
        for source, targets in TRANSITIONS.items()
        for target in ApplicationStatus
        if target is not source and target not in targets
    ],
)
def test_service_rejects_every_undocumented_transition(current, target) -> None:
    with pytest.raises(ApplicationConflictError):
        ApplicationService().change_status(
            _application(current), status=target,
            applied_at=date.today() if target is ApplicationStatus.SUBMITTED else None,
            expected_version=1,
        )


def test_submitted_requires_non_future_date_and_stale_version_conflicts() -> None:
    application = _application(ApplicationStatus.READY_TO_SUBMIT)
    service = ApplicationService()
    with pytest.raises(ApplicationValidationError):
        service.change_status(application, status="submitted", applied_at=None, expected_version=1)
    with pytest.raises(ApplicationValidationError):
        service.change_status(
            application,
            status="submitted",
            applied_at=date.max,
            expected_version=1)
    with pytest.raises(ApplicationConflictError):
        service.change_status(
            application,
            status="submitted",
            applied_at=date.today(),
            expected_version=2)


def test_create_copies_draft_snapshot_and_rejects_foreign_or_other_vacancy_draft() -> None:
    user_id, vacancy_id = uuid4(), uuid4()
    vacancy = JobVacancy("Engenheira", company="Empresa")
    draft = ApplicationDraft(
        user_id=user_id, vacancy_id=vacancy_id,
        items=(DraftItem("resume_section", 0, "Resumo", "Texto de snapshot"),),
    )
    service = ApplicationService()
    created = service.create(user_id=user_id, vacancy_id=vacancy_id, vacancy=vacancy, draft=draft)
    assert created.status is ApplicationStatus.PREPARING
    assert created.snapshot[0].content == "Texto de snapshot"
    assert created.history[0].new_status is ApplicationStatus.PREPARING
    with pytest.raises(ApplicationValidationError):
        service.create(user_id=uuid4(), vacancy_id=vacancy_id, vacancy=vacancy, draft=draft)
    with pytest.raises(ApplicationValidationError):
        service.create(user_id=user_id, vacancy_id=uuid4(), vacancy=vacancy, draft=draft)


@pytest.fixture
def application_client(database_engine):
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


def _credentials(client: TestClient, email: str, factory) -> dict[str, str]:
    client.cookies.clear()
    password = "Senha-forte-para-teste-123"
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
    return {name: client.cookies.get(name) for name in (
        "access_token", "refresh_token", "csrf_token")}


def _use(client: TestClient, credentials: dict[str, str]) -> None:
    client.cookies.clear()
    for name, value in credentials.items():
        client.cookies.set(name, value)


def _csrf(credentials: dict[str, str]) -> dict[str, str]:
    return {"X-CSRF-Token": credentials["csrf_token"]}


def _seed_vacancy(factory) -> UUID:
    with factory() as session:
        vacancy_id = JobVacancyRepository().create(
            session, JobVacancy("Desenvolvedora", company="Empresa XPTO")
        )
        session.commit()
    return vacancy_id


def test_api_csrf_isolation_snapshot_history_and_strict_payload(application_client, caplog) -> None:
    client, factory = application_client
    vacancy_id = _seed_vacancy(factory)
    assert client.post("/me/applications", json={"vacancy_id": str(vacancy_id)}).status_code == 401
    alice = _credentials(client, "alice-apps@example.com", factory)
    _use(client, alice)
    assert client.post("/me/applications", json={"vacancy_id": str(vacancy_id)}).status_code == 403
    assert client.post(
        "/me/applications",
        json={"vacancy_id": str(vacancy_id), "user_id": str(uuid4())},
        headers=_csrf(alice),
    ).status_code == 422
    assert client.post(
        "/me/applications",
        json={"vacancy_id": str(vacancy_id), "status": "submitted"},
        headers=_csrf(alice),
    ).status_code == 422
    assert client.post(
        "/me/applications",
        json={"vacancy_id": str(vacancy_id)},
        headers={"X-CSRF-Token": "token-invalido"},
    ).status_code == 403
    with factory() as session:
        user = session.scalar(
            select(UserORM).where(
                UserORM.email_normalized == "alice-apps@example.com"))
        draft = ApplicationDraftRepository().save(
            session, ApplicationDraft(
                user_id=user.id, vacancy_id=vacancy_id,
                items=(DraftItem("resume_section", 0, "Resumo", "Snapshot inicial"),),
            )
        )
        draft_id = draft.id
        session.commit()
    created = client.post(
        "/me/applications",
        json={"vacancy_id": str(vacancy_id), "draft_id": str(draft_id), "notes": "NOTA_PRIVADA"},
        headers=_csrf(alice),
    )
    assert created.status_code == 201, created.text
    first = created.json()
    assert first["status"] == "preparing"
    assert first["company_name"] == "Empresa XPTO"
    assert first["snapshot"][0]["content"] == "Snapshot inicial"
    assert first["history"][0]["event_type"] == "created"
    assert first["history"][0]["origin"] == "user"
    assert "NOTA_PRIVADA" not in str(first["history"])

    bob = _credentials(client, "bob-apps@example.com", factory)
    _use(client, bob)
    foreign_draft = client.post(
        "/me/applications",
        json={"vacancy_id": str(vacancy_id), "draft_id": str(draft_id)},
        headers=_csrf(bob),
    )
    assert foreign_draft.status_code == 404
    assert client.get(f"/me/applications/{first['id']}").status_code == 404
    assert client.patch(
        f"/me/applications/{first['id']}",
        json={"version": first["version"], "notes": "INVASAO"},
        headers=_csrf(bob),
    ).status_code == 404
    assert client.post(
        f"/me/applications/{first['id']}/status",
        json={"version": first["version"], "status": "cancelled"}, headers=_csrf(bob),
    ).status_code == 404
    assert client.post(
        f"/me/applications/{first['id']}/cancel",
        json={"version": first["version"]},
        headers=_csrf(bob),
    ).status_code == 404
    assert client.get("/me/applications", params={"user_id": first["id"]}).json()["items"] == []

    _use(client, alice)
    with factory() as session:
        # Regrava o conteúdo do rascunho para comprovar que o snapshot é independente.
        owner = session.scalar(
            select(UserORM).where(
                UserORM.email_normalized == "alice-apps@example.com"))
        previous = ApplicationDraftRepository().get_by_id(session, owner.id, draft_id)
        replacement = ApplicationDraft(
            id=previous.id, user_id=previous.user_id, vacancy_id=previous.vacancy_id,
            version=previous.version, created_at=previous.created_at,
            items=(DraftItem("resume_section", 0, "Resumo", "Rascunho atualizado depois"),),
        )
        ApplicationDraftRepository().save(session, replacement)
        session.commit()
        ApplicationDraftRepository().delete(session, owner.id, draft_id)
        session.commit()
    snapshot_readback = client.get(f"/me/applications/{first['id']}").json()
    assert snapshot_readback["draft_id"] is None
    assert snapshot_readback["snapshot"][0]["content"] == "Snapshot inicial"
    before = len(first["history"])
    edited = client.patch(
        f"/me/applications/{first['id']}",
        json={"version": first["version"], "notes": "NOTA_PRIVADA_ATUALIZADA"},
        headers=_csrf(alice),
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["version"] == first["version"] + 1
    assert len(edited.json()["history"]) == before + 1
    assert edited.json()["history"][-1]["changed_fields"] == ["notes"]
    assert "NOTA_PRIVADA_ATUALIZADA" not in str(edited.json()["history"])
    assert "NOTA_PRIVADA" not in caplog.text


def test_active_unique_filter_pagination_cancel_and_reapply(application_client) -> None:
    client, factory = application_client
    vacancy_id = _seed_vacancy(factory)
    credentials = _credentials(client, "unique-apps@example.com", factory)
    _use(client, credentials)
    headers = _csrf(credentials)
    created = client.post("/me/applications", json={"vacancy_id": str(vacancy_id)}, headers=headers)
    assert created.status_code == 201
    duplicate = client.post(
        "/me/applications",
        json={
            "vacancy_id": str(vacancy_id)},
        headers=headers)
    assert duplicate.status_code == 409
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(ApplicationORM)) == 1
        assert session.scalar(select(func.count()).select_from(ApplicationHistoryORM)) == 1
    item = created.json()
    cancelled = client.post(
        f"/me/applications/{item['id']}/cancel", json={"version": item["version"]}, headers=headers
    )
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    second = client.post("/me/applications", json={"vacancy_id": str(vacancy_id)}, headers=headers)
    assert second.status_code == 201
    assert len(client.get("/me/applications", params={"limit": 1}).json()["items"]) == 1
    assert len(client.get("/me/applications", params={"status": "preparing"}).json()["items"]) == 1
    assert client.get("/me/applications", params={"limit": 101}).status_code == 422
    ready = client.post(
        f"/me/applications/{second.json()['id']}/status",
        json={"version": second.json()["version"], "status": "ready_to_submit"}, headers=headers,
    ).json()
    submitted = client.post(
        f"/me/applications/{second.json()['id']}/status",
        json={
            "version": ready["version"],
            "status": "submitted",
            "applied_at": date.today().isoformat()},
        headers=headers,
    ).json()
    rejected = client.post(
        f"/me/applications/{second.json()['id']}/status",
        json={"version": submitted['version'], "status": "rejected"}, headers=headers,
    )
    assert rejected.status_code == 200
    assert client.post("/me/applications",
                       json={"vacancy_id": str(vacancy_id)},
                       headers=headers).status_code == 201


def test_submitted_date_is_required_future_rejected_and_immutable(application_client) -> None:
    client, factory = application_client
    vacancy_id = _seed_vacancy(factory)
    credentials = _credentials(client, "submitted-date@example.com", factory)
    _use(client, credentials)
    headers = _csrf(credentials)
    created = client.post(
        "/me/applications",
        json={
            "vacancy_id": str(vacancy_id)},
        headers=headers).json()
    ready = client.post(
        f"/me/applications/{created['id']}/status",
        json={"version": created["version"], "status": "ready_to_submit"}, headers=headers,
    )
    assert ready.status_code == 200
    missing = client.post(
        f"/me/applications/{created['id']}/status",
        json={"version": ready.json()["version"], "status": "submitted"}, headers=headers,
    )
    assert missing.status_code == 422
    future = client.post(
        f"/me/applications/{created['id']}/status",
        json={
            "version": ready.json()["version"],
            "status": "submitted",
            "applied_at": "2999-01-01",
        },
        headers=headers,
    )
    assert future.status_code == 422
    submitted = client.post(
        f"/me/applications/{created['id']}/status",
        json={
            "version": ready.json()["version"],
            "status": "submitted",
            "applied_at": date.today().isoformat()},
        headers=headers,
    )
    assert submitted.status_code == 200
    assert submitted.json()["applied_at"] == date.today().isoformat()
    assert submitted.json()["history"][-1]["changed_fields"] == ["applied_at"]
    under_review = client.post(
        f"/me/applications/{created['id']}/status",
        json={"version": submitted.json()["version"], "status": "under_review"}, headers=headers,
    )
    assert under_review.status_code == 200
    assert under_review.json()["applied_at"] == date.today().isoformat()
    attempted_change = client.post(
        f"/me/applications/{created['id']}/status",
        json={
            "version": under_review.json()["version"],
            "status": "interview",
            "applied_at": "2000-01-01"},
        headers=headers,
    )
    assert attempted_change.status_code == 422


def test_csrf_is_required_on_all_mutations_and_stale_version_returns_409(
        application_client) -> None:
    client, factory = application_client
    vacancy_id = _seed_vacancy(factory)
    credentials = _credentials(client, "csrf-apps@example.com", factory)
    _use(client, credentials)
    created = client.post("/me/applications",
                          json={"vacancy_id": str(vacancy_id)},
                          headers=_csrf(credentials)).json()
    assert client.patch(
        f"/me/applications/{created['id']}",
        json={
            "version": 1,
            "notes": "x"}).status_code == 403
    assert client.patch(
        f"/me/applications/{created['id']}", json={"version": 1, "notes": "x"},
        headers={"X-CSRF-Token": "token-invalido"},
    ).status_code == 403
    assert client.post(
        f"/me/applications/{created['id']}/status", json={"version": 1, "status": "cancelled"}
    ).status_code == 403
    assert client.post(
        f"/me/applications/{created['id']}/status", json={"version": 1, "status": "cancelled"},
        headers={"X-CSRF-Token": "token-invalido"},
    ).status_code == 403
    assert client.post(
        f"/me/applications/{created['id']}/cancel",
        json={
            "version": 1}).status_code == 403
    assert client.post(
        f"/me/applications/{created['id']}/cancel", json={"version": 1},
        headers={"X-CSRF-Token": "token-invalido"},
    ).status_code == 403
    stale = client.patch(
        f"/me/applications/{created['id']}",
        json={"version": 2, "notes": "x"},
        headers=_csrf(credentials),
    )
    assert stale.status_code == 409


def test_database_partial_unique_index_and_draft_delete_preserve_snapshot(
        database_engine, db_session) -> None:
    user = UserORM()
    db_session.add(user)
    vacancy_id = JobVacancyRepository().create(
        db_session, JobVacancy("Vaga snapshot", company="Companhia")
    )
    draft = ApplicationDraft(
        user_id=user.id, vacancy_id=vacancy_id,
        items=(DraftItem("resume_section", 0, "Experiência", "Conteúdo congelado"),),
    )
    draft = ApplicationDraftRepository().save(db_session, draft)
    domain_vacancy = JobVacancyRepository().get_by_id(db_session, vacancy_id)
    application = ApplicationService().create(
        user_id=user.id,
        vacancy_id=vacancy_id,
        vacancy=domain_vacancy,
        draft=draft)
    repository = ApplicationRepository()
    saved = repository.create(db_session, application)
    assert saved.snapshot[0].content == "Conteúdo congelado"

    duplicate = ApplicationService().create(
        user_id=user.id,
        vacancy_id=vacancy_id,
        vacancy=domain_vacancy,
    )
    with pytest.raises(IntegrityError):
        repository.create(db_session, duplicate)
    db_session.rollback()


def test_draft_deletion_keeps_application_snapshot_and_nulls_reference(database_engine) -> None:
    factory = create_session_factory(database_engine)
    with factory() as session:
        user = UserORM()
        session.add(user)
        vacancy_id = JobVacancyRepository().create(session, JobVacancy("Persistência"))
        draft = ApplicationDraftRepository().save(
            session,
            ApplicationDraft(user_id=user.id, vacancy_id=vacancy_id,
                             items=(DraftItem("answer", 0, "Resposta", "Snapshot preservado"),)),
        )
        app_domain = ApplicationService().create(
            user_id=user.id, vacancy_id=vacancy_id,
            vacancy=JobVacancyRepository().get_by_id(session, vacancy_id), draft=draft,
        )
        app_domain = ApplicationRepository().create(session, app_domain)
        ProfessionalProfileRepository().save(
            session, user.id, ProfessionalProfile(name="Pessoa no perfil")
        )
        session.commit()
        changed_draft = ApplicationDraft(
            id=draft.id, user_id=draft.user_id, vacancy_id=draft.vacancy_id,
            version=draft.version, created_at=draft.created_at,
            items=(DraftItem("answer", 0, "Resposta", "Conteúdo regenerado/editado"),),
        )
        ApplicationDraftRepository().save(session, changed_draft)
        session.commit()
        ApplicationDraftRepository().delete(session, user.id, draft.id)
        ProfessionalProfileRepository().save(
            session, user.id, ProfessionalProfile(
                name="Perfil atualizado depois"))
        session.commit()
        restored = ApplicationRepository().get_by_id(session, user.id, app_domain.id)
        assert restored.draft_id is None
        assert restored.snapshot[0].content == "Snapshot preservado"


def test_history_does_not_store_notes_text_or_expose_client_validation_body(
        application_client, caplog) -> None:
    client, factory = application_client
    vacancy_id = _seed_vacancy(factory)
    credentials = _credentials(client, "privacy-apps@example.com", factory)
    _use(client, credentials)
    response = client.post(
        "/me/applications", json={"vacancy_id": str(vacancy_id), "sensitive_marker": "NAO_LOGAR"},
        headers=_csrf(credentials),
    )
    assert response.status_code == 422
    assert "NAO_LOGAR" not in response.text
    assert "NAO_LOGAR" not in caplog.text


def test_restrict_prevents_deleting_vacancy_with_application(database_engine, db_session) -> None:
    from app.repositories.job_vacancy_repository import VacancyHasApplicationDraftsError

    user = UserORM()
    db_session.add(user)
    vacancy_id = JobVacancyRepository().create(db_session, JobVacancy("Vaga protegida"))
    domain = JobVacancyRepository().get_by_id(db_session, vacancy_id)
    ApplicationRepository().create(
        db_session,
        ApplicationService().create(user_id=user.id, vacancy_id=vacancy_id, vacancy=domain),
    )
    with pytest.raises(VacancyHasApplicationDraftsError, match="candidaturas"):
        JobVacancyRepository().delete(db_session, vacancy_id)
