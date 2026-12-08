"""Testes de domínio, persistência e API dos rascunhos de candidatura."""

import secrets
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy import select

from app.api.dependencies import get_db_session
from app.api.routes.application_drafts import router
from app.db.models import ApplicationDraftORM, UserORM
from app.db.session import create_session_factory
from app.main import create_app
from app.models.application_draft import ApplicationDraft, DraftItem, DraftItemType
from app.models.job_vacancy import JobRequirement, JobVacancy
from app.models.professional_profile import Experience, ProfessionalProfile
from app.repositories.application_draft_repository import ApplicationDraftRepository
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.services.application_draft_service import (
    ApplicationDraftService,
    DraftFactValidationError,
    FactValidator,
)
from app.models.search_criteria import SearchCriteria
from config.settings import Settings


def _vacancy() -> JobVacancy:
    return JobVacancy(
        "Desenvolvedora Python",
        company="Empresa Exemplo",
        requirements=(JobRequirement("competencia", "Python"),),
    )


def test_generation_uses_profile_facts_and_records_origins() -> None:
    profile = ProfessionalProfile(
        name="Ana Silva",
        professional_summary="Desenvolvedora com experiência em APIs.",
        technical_skills=("Python",),
        experience=(Experience("Empresa Atual", "Desenvolvedora", description="Cria APIs."),),
    )
    generated = ApplicationDraftService().generate(
        UUID(int=1), UUID(int=2), profile, _vacancy(), SearchCriteria(location="Campinas")
    )
    assert any("Ana Silva" in item.content for item in generated.draft.items)
    assert any("Python" in item.content and item.sources for item in generated.draft.items)
    assert any(item.key == "availability" for item in generated.draft.pending)
    assert generated.compatibility_score == 100
    assert all(item.sources for item in generated.draft.items if not item.user_edited)


def test_empty_or_partial_profile_creates_pending_and_no_fake_qualification() -> None:
    generated = ApplicationDraftService().generate(UUID(int=1), UUID(int=2), ProfessionalProfile(), _vacancy())
    assert generated.draft.items == ()
    assert {item.key for item in generated.draft.pending} >= {
        "availability", "contact_phone", "location", "work_mode", "salary_expectation", "languages"
    }


def test_fact_validator_rejects_missing_origins_and_unknown_references() -> None:
    validator = FactValidator()
    profile = ProfessionalProfile(name="Ana")
    vacancy = _vacancy()
    with pytest.raises(DraftFactValidationError):
        validator.validate((DraftItem("resume_section", 0, "Nome", "Ana"),), profile=profile, vacancy=vacancy)
    invalid = DraftItem("resume_section", 0, "Nome", "Ana", ("profile.experience[99].role",))
    with pytest.raises(DraftFactValidationError):
        validator.validate((invalid,), profile=profile, vacancy=vacancy)
    invented = DraftItem(
        "cover_letter", 0, "Carta", "Tenho interesse na Empresa Inventada. Ana", ("profile.name",)
    )
    with pytest.raises(DraftFactValidationError):
        validator.validate((invented,), profile=profile, vacancy=vacancy)


def test_regeneration_preserves_user_edited_items_and_replaces_generated_content() -> None:
    service = ApplicationDraftService()
    profile = ProfessionalProfile(name="Ana", professional_summary="Resumo original.")
    first = service.generate(UUID(int=1), UUID(int=2), profile, _vacancy()).draft
    edited = first.items[0].edited("Texto revisado pela usuária.")
    existing = ApplicationDraft(
        user_id=first.user_id,
        vacancy_id=first.vacancy_id,
        id=first.id,
        version=first.version,
        created_at=first.created_at,
        items=(edited, *first.items[1:]),
        pending=first.pending,
    )
    regenerated = service.generate(UUID(int=1), UUID(int=2), profile, _vacancy(), existing=existing).draft
    assert regenerated.items[0].content == "Texto revisado pela usuária."
    assert regenerated.items[0].user_edited is True
    assert any(item.content == "Resumo original." for item in regenerated.items)


@pytest.fixture
def draft_client(database_engine):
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


def _login(client: TestClient, email: str) -> dict[str, str]:
    assert client.post("/auth/register", json={"email": email, "password": "uma-senha-forte-123"}).status_code == 202
    assert client.post("/auth/login", json={"email": email, "password": "uma-senha-forte-123"}).status_code == 200
    return {name: client.cookies.get(name) for name in ("access_token", "refresh_token", "csrf_token")}


def _use(client: TestClient, credentials: dict[str, str]) -> None:
    client.cookies.clear()
    for name, value in credentials.items():
        client.cookies.set(name, value)


def _csrf(credentials: dict[str, str]) -> dict[str, str]:
    return {"X-CSRF-Token": credentials["csrf_token"]}


def test_api_auth_csrf_strict_schema_and_multiuser_isolation(draft_client) -> None:
    client, factory = draft_client
    with factory.begin() as session:
        vacancy_id = JobVacancyRepository().create(session, _vacancy())

    assert client.post("/me/application-drafts", json={"vacancy_id": str(vacancy_id)}).status_code == 401
    ana = _login(client, "ana@example.com")
    with factory.begin() as session:
        ana_user = session.scalar(select(UserORM).where(UserORM.email_normalized == "ana@example.com"))
        ProfessionalProfileRepository().save(session, ana_user.id, ProfessionalProfile(name="Ana"))
    extra = client.post(
        "/me/application-drafts", json={"vacancy_id": str(vacancy_id), "user_id": str(ana_user.id)}, headers=_csrf(ana)
    )
    assert extra.status_code == 422
    assert client.post("/me/application-drafts", json={"vacancy_id": str(vacancy_id)}).status_code == 403
    created = client.post("/me/application-drafts", json={"vacancy_id": str(vacancy_id)}, headers=_csrf(ana))
    assert created.status_code == 200
    draft = created.json()
    assert draft["items"] and draft["pending"]
    assert client.get("/me/application-drafts").status_code == 200

    bia = _login(client, "bia@example.com")
    assert client.get(f"/me/application-drafts/{draft['id']}").status_code == 404
    assert client.patch(
        f"/me/application-drafts/{draft['id']}",
        json={"expected_version": draft["version"], "resolve_pending": []},
        headers=_csrf(bia),
    ).status_code == 404
    assert client.delete(f"/me/application-drafts/{draft['id']}", headers=_csrf(bia)).status_code == 404
    assert client.get("/me/application-drafts").json() == []

    _use(client, ana)
    item = draft["items"][0]
    patched = client.patch(
        f"/me/application-drafts/{draft['id']}",
        json={"expected_version": draft["version"], "edits": [{"item_id": item["id"], "content": "Texto revisado."}]},
        headers=_csrf(ana),
    )
    assert patched.status_code == 200
    assert patched.json()["version"] == draft["version"] + 1
    regenerated = client.post("/me/application-drafts", json={"vacancy_id": str(vacancy_id)}, headers=_csrf(ana))
    assert regenerated.status_code == 200
    assert any(item["content"] == "Texto revisado." and item["user_edited"] for item in regenerated.json()["items"])
    pending_id = regenerated.json()["pending"][0]["id"]
    resolved = client.patch(
        f"/me/application-drafts/{draft['id']}",
        json={"expected_version": regenerated.json()["version"], "resolve_pending": [pending_id]},
        headers=_csrf(ana),
    )
    assert resolved.status_code == 200
    assert next(item for item in resolved.json()["pending"] if item["id"] == pending_id)["resolved"] is True
    stale = client.patch(
        f"/me/application-drafts/{draft['id']}",
        json={"expected_version": draft["version"], "edits": []},
        headers=_csrf(ana),
    )
    assert stale.status_code == 409
    assert client.delete(f"/me/application-drafts/{draft['id']}").status_code == 403
    assert client.delete(f"/me/application-drafts/{draft['id']}", headers=_csrf(ana)).status_code == 204


def test_repository_unique_user_vacancy_and_rollback_on_duplicate(database_engine) -> None:
    factory = create_session_factory(database_engine)
    repo = ApplicationDraftRepository()
    user_id = UUID(int=4)
    with factory.begin() as session:
        session.add(UserORM(id=user_id))
        vacancy_id = JobVacancyRepository().create(session, _vacancy())
    draft = ApplicationDraftService().generate(user_id, vacancy_id, ProfessionalProfile(name="Ana"), _vacancy()).draft
    with factory.begin() as session:
        repo.save(session, draft)
    with factory() as session:
        other_id = UUID(int=5)
        session.add(UserORM(id=other_id))
        session.flush()
        duplicate = ApplicationDraftService().generate(other_id, vacancy_id, ProfessionalProfile(name="Bia"), _vacancy()).draft
        duplicate = ApplicationDraft(
            user_id=user_id,
            vacancy_id=duplicate.vacancy_id,
            id=uuid4(),
            items=duplicate.items,
            pending=duplicate.pending,
        )
        with pytest.raises(IntegrityError):
            repo.save(session, duplicate)
        session.rollback()
    with factory() as session:
        stored = repo.get_by_id(session, user_id, draft.id)
        assert stored is not None
        assert len(repo.list_by_user(session, user_id)) == 1


def test_vacancy_delete_is_restricted_while_draft_exists(db_session) -> None:
    from app.db.models import JobVacancyORM

    user_id = UUID(int=6)
    db_session.add(UserORM(id=user_id))
    vacancy_id = JobVacancyRepository().create(db_session, _vacancy())
    draft = ApplicationDraftService().generate(user_id, vacancy_id, ProfessionalProfile(name="Ana"), _vacancy()).draft
    ApplicationDraftRepository().save(db_session, draft)
    db_session.commit()
    vacancy = db_session.get(JobVacancyORM, vacancy_id)
    db_session.delete(vacancy)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()
    assert ApplicationDraftRepository().get_by_id(db_session, user_id, draft.id) is not None


def test_user_delete_cascades_to_personal_drafts(db_session) -> None:
    user = UserORM(id=UUID(int=7))
    db_session.add(user)
    vacancy_id = JobVacancyRepository().create(db_session, _vacancy())
    draft = ApplicationDraftService().generate(user.id, vacancy_id, ProfessionalProfile(name="Ana"), _vacancy()).draft
    ApplicationDraftRepository().save(db_session, draft)
    db_session.commit()
    db_session.delete(db_session.get(UserORM, user.id))
    db_session.commit()
    assert db_session.get(ApplicationDraftORM, draft.id) is None
