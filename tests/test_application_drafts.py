"""Testes de domínio, persistência e API dos rascunhos de candidatura."""

import secrets
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func, select

from app.api.dependencies import get_db_session
from app.db.models import ApplicationDraftORM, UserORM
from app.db.session import create_session_factory
from app.main import create_app
from app.models.application_draft import ApplicationDraft, DraftItem, DraftPending
from app.models.job_vacancy import JobRequirement, JobVacancy
from app.models.professional_profile import Experience, Language, ProfessionalProfile
from app.repositories.application_draft_repository import ApplicationDraftRepository
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.repositories.job_vacancy_repository import VacancyHasApplicationDraftsError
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
    generated = ApplicationDraftService().generate(
        UUID(int=1), UUID(int=2), ProfessionalProfile(), _vacancy())
    assert generated.draft.items == ()
    assert {item.key for item in generated.draft.pending} >= {
        "availability", "contact_phone", "location", "work_mode", "salary_expectation", "languages"
    }


def test_fact_validator_rejects_missing_origins_and_unknown_references() -> None:
    validator = FactValidator()
    profile = ProfessionalProfile(name="Ana")
    vacancy = _vacancy()
    with pytest.raises(DraftFactValidationError):
        validator.validate((DraftItem("resume_section", 0, "Nome", "Ana"),),
                           profile=profile, vacancy=vacancy)
    invalid = DraftItem("resume_section", 0, "Nome", "Ana", ("profile.experience[99].role",))
    with pytest.raises(DraftFactValidationError):
        validator.validate((invalid,), profile=profile, vacancy=vacancy)
    invented = DraftItem(
        "cover_letter", 0, "Carta", "Tenho interesse na Empresa Inventada. Ana", ("profile.name",)
    )
    with pytest.raises(DraftFactValidationError):
        validator.validate((invented,), profile=profile, vacancy=vacancy)
    missing_source = DraftItem("resume_section", 0, "Nome", "None", ("profile.name",))
    with pytest.raises(DraftFactValidationError):
        validator.validate((missing_source,), profile=ProfessionalProfile(), vacancy=vacancy)


def test_fact_validator_rejects_adversarial_claims_and_wrong_record_origin() -> None:
    profile = ProfessionalProfile(
        name="Ana Silva",
        professional_summary="Atua com análise de dados.",
        experience=(
            Experience("Empresa Alfa", "Analista", description="Apoio em relatórios."),
            Experience("Empresa Beta", "Coordenadora", description="Organização de projetos."),
        ),
        languages=(Language("Inglês", "básico"),),
    )
    vacancy = _vacancy()
    adversarial = (
        DraftItem("resume_section", 0, "Resumo profissional",
                  "tenho 5 anos de experiência", ("profile.professional_summary",)),
        DraftItem("resume_section", 0, "Experiência", "aumentei as vendas em 30%",
                  ("profile.experience[0].description",)),
        DraftItem(
            "resume_section",
            0,
            "Experiência",
            "formado em engenharia",
            ("profile.professional_summary",
             )),
        DraftItem("resume_section", 0, "Idioma", "Inglês: fluente", ("profile.languages[0].name",)),
        DraftItem(
            "resume_section", 0, "Experiência", "Coordenadora — Empresa Beta",
            ("profile.experience[0].role", "profile.experience[0].organization"),
        ),
    )
    validator = FactValidator()
    for item in adversarial:
        with pytest.raises(DraftFactValidationError):
            validator.validate((item,), profile=profile, vacancy=vacancy)


def test_fact_validator_skips_origin_checks_for_user_edited_items() -> None:
    item = DraftItem(
        "answer",
        0,
        "Resposta editada",
        "tenho 5 anos de experiência",
        user_edited=True)
    FactValidator().validate((item,), profile=ProfessionalProfile(), vacancy=_vacancy())
    assert item.user_edited is True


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
        pending=(
            DraftPending(
                first.pending[0].key,
                first.pending[0].description,
                True,
                first.pending[0].id),
            *first.pending[1:],
        ),
    )
    regenerated = service.generate(UUID(int=1), UUID(int=2), profile,
                                   _vacancy(), existing=existing).draft
    assert regenerated.items[0].content == "Texto revisado pela usuária."
    assert regenerated.items[0].user_edited is True
    assert any(item.content == "Resumo original." for item in regenerated.items)
    assert sum(item.label == "Nome" for item in regenerated.items) == 1
    assert any(item.key.startswith("regeneration_conflict_") for item in regenerated.pending)
    assert regenerated.pending[0].resolved is True
    assert regenerated.pending[0].id == existing.pending[0].id


def test_repeated_regeneration_does_not_duplicate_generated_sections() -> None:
    service = ApplicationDraftService()
    profile = ProfessionalProfile(name="Ana", professional_summary="Resumo atual.")
    first = service.generate(UUID(int=1), UUID(int=2), profile, _vacancy()).draft
    second = service.generate(UUID(int=1), UUID(int=2), profile, _vacancy(), existing=first).draft
    third = service.generate(UUID(int=1), UUID(int=2), profile, _vacancy(), existing=second).draft
    assert [(item.item_type, item.label, item.content) for item in second.items] == [
        (item.item_type, item.label, item.content) for item in third.items
    ]
    assert len({(item.item_type, item.label) for item in third.items}) == len(third.items)


def test_regeneration_replaces_unedited_content_when_profile_changes() -> None:
    service = ApplicationDraftService()
    old_profile = ProfessionalProfile(name="Ana", professional_summary="Resumo antigo do perfil.")
    original = service.generate(UUID(int=1), UUID(int=2), old_profile, _vacancy()).draft
    new_profile = ProfessionalProfile(name="Ana",
                                      professional_summary="Resumo atualizado do perfil.")
    regenerated = service.generate(
        UUID(
            int=1),
        UUID(
            int=2),
        new_profile,
        _vacancy(),
        existing=original).draft
    contents = [item.content for item in regenerated.items]
    assert "Resumo atualizado do perfil." in contents
    assert "Resumo antigo do perfil." not in contents
    assert sum(item.label == "Nome" for item in regenerated.items) == 1
    assert not any(item.key.startswith("regeneration_conflict_") for item in regenerated.pending)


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


def _login(client: TestClient, email: str, factory) -> dict[str, str]:
    assert client.post("/auth/register", json={
        "email": email,
        "password": "Uma-senha-forte-123",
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
            "password": "Uma-senha-forte-123"}).status_code == 200
    return {name: client.cookies.get(name) for name in (
        "access_token", "refresh_token", "csrf_token")}


def _use(client: TestClient, credentials: dict[str, str]) -> None:
    client.cookies.clear()
    for name, value in credentials.items():
        client.cookies.set(name, value)


def _csrf(credentials: dict[str, str]) -> dict[str, str]:
    return {"X-CSRF-Token": credentials["csrf_token"]}


def test_api_auth_csrf_strict_schema_and_multiuser_isolation(draft_client, caplog) -> None:
    client, factory = draft_client
    with factory.begin() as session:
        vacancy_id = JobVacancyRepository().create(session, _vacancy())

    assert client.post("/me/application-drafts",
                       json={"vacancy_id": str(vacancy_id)}).status_code == 401
    ana = _login(client, "ana@example.com", factory)
    with factory.begin() as session:
        ana_user = session.scalar(select(UserORM).where(
            UserORM.email_normalized == "ana@example.com"))
        ProfessionalProfileRepository().save(session, ana_user.id, ProfessionalProfile(name="Ana"))
    extra = client.post(
        "/me/application-drafts",
        json={"vacancy_id": str(vacancy_id), "user_id": str(ana_user.id)},
        headers=_csrf(ana),
    )
    assert extra.status_code == 422
    assert client.post("/me/application-drafts",
                       json={"vacancy_id": str(vacancy_id)}).status_code == 403
    created = client.post(
        "/me/application-drafts",
        json={
            "vacancy_id": str(vacancy_id)},
        headers=_csrf(ana))
    assert created.status_code == 200
    draft = created.json()
    assert draft["items"] and draft["pending"]
    assert client.get("/me/application-drafts").status_code == 200

    bia = _login(client, "bia@example.com", factory)
    assert client.get(f"/me/application-drafts/{draft['id']}").status_code == 404
    assert client.patch(
        f"/me/application-drafts/{draft['id']}",
        json={"expected_version": draft["version"], "resolve_pending": []},
        headers=_csrf(bia),
    ).status_code == 404
    assert client.delete(
        f"/me/application-drafts/{draft['id']}",
        headers=_csrf(bia)).status_code == 404
    assert client.get("/me/application-drafts", params={"user_id": str(ana_user.id)}).json() == []
    assert client.get(f"/me/application-drafts/{ana_user.id}").status_code == 404
    bia_draft = client.post(
        "/me/application-drafts", json={"vacancy_id": str(vacancy_id)}, headers=_csrf(bia)
    )
    assert bia_draft.status_code == 200
    assert bia_draft.json()["id"] != draft["id"]
    bia_regenerated = client.post(
        "/me/application-drafts", json={"vacancy_id": str(vacancy_id)}, headers=_csrf(bia)
    )
    assert bia_regenerated.status_code == 200
    assert bia_regenerated.json()["id"] == bia_draft.json()["id"]
    assert len(client.get("/me/application-drafts").json()) == 1
    ana_draft_while_bia_regenerates = client.get(f"/me/application-drafts/{draft['id']}")
    assert ana_draft_while_bia_regenerates.status_code == 404

    invalid_csrf = {"X-CSRF-Token": "token-csrf-invalido"}
    assert client.patch(
        f"/me/application-drafts/{bia_draft.json()['id']}",
        json={"expected_version": bia_regenerated.json()["version"], "edits": []},
    ).status_code == 403
    assert client.post(
        "/me/application-drafts", json={"vacancy_id": str(vacancy_id)}, headers=invalid_csrf
    ).status_code == 403
    assert client.patch(
        f"/me/application-drafts/{bia_draft.json()['id']}",
        json={"expected_version": bia_regenerated.json()["version"], "edits": []},
        headers=invalid_csrf,
    ).status_code == 403
    assert client.delete(
        f"/me/application-drafts/{bia_draft.json()['id']}",
        headers=invalid_csrf).status_code == 403

    invalid_payload = client.patch(
        f"/me/application-drafts/{bia_draft.json()['id']}",
        json={"expected_version": 1, "edits": [], "user_id": "texto secreto de teste"},
        headers=_csrf(bia),
    )
    assert invalid_payload.status_code == 422
    assert "texto secreto de teste" not in invalid_payload.text
    assert "texto secreto de teste" not in caplog.text

    assert client.get("/me/application-drafts").status_code == 200

    _use(client, ana)
    assert len(
        client.get(
            "/me/application-drafts",
            params={
                "user_id": "00000000-0000-0000-0000-000000000000"}).json()) == 1
    ana_draft_after_bia_regeneration = client.get(f"/me/application-drafts/{draft['id']}")
    assert ana_draft_after_bia_regeneration.status_code == 200
    assert ana_draft_after_bia_regeneration.json()["version"] == draft["version"]
    assert ana_draft_after_bia_regeneration.json()["items"] == draft["items"]
    item = draft["items"][0]
    patched = client.patch(
        f"/me/application-drafts/{draft['id']}",
        json={"expected_version": draft["version"], "edits": [
            {"item_id": item["id"], "content": "Texto revisado."}]},
        headers=_csrf(ana),
    )
    assert patched.status_code == 200
    assert patched.json()["version"] == draft["version"] + 1
    regenerated = client.post(
        "/me/application-drafts",
        json={
            "vacancy_id": str(vacancy_id)},
        headers=_csrf(ana))
    assert regenerated.status_code == 200
    assert any(item["content"] == "Texto revisado." and item["user_edited"]
               for item in regenerated.json()["items"])
    pending_id = regenerated.json()["pending"][0]["id"]
    resolved = client.patch(
        f"/me/application-drafts/{draft['id']}",
        json={"expected_version": regenerated.json()["version"], "resolve_pending": [pending_id]},
        headers=_csrf(ana),
    )
    assert resolved.status_code == 200
    assert next(item for item in resolved.json()["pending"]
                if item["id"] == pending_id)["resolved"] is True
    stale = client.patch(
        f"/me/application-drafts/{draft['id']}",
        json={"expected_version": draft["version"], "edits": []},
        headers=_csrf(ana),
    )
    assert stale.status_code == 409
    assert client.delete(f"/me/application-drafts/{draft['id']}").status_code == 403
    assert client.delete(
        f"/me/application-drafts/{draft['id']}",
        headers=_csrf(ana)).status_code == 204


def test_invalid_generated_draft_returns_sanitized_error_without_partial_save(
        draft_client, monkeypatch) -> None:
    client, factory = draft_client
    with factory.begin() as session:
        vacancy_id = JobVacancyRepository().create(session, _vacancy())
    credentials = _login(client, "validation@example.com", factory)

    def reject_generation(*_args, **_kwargs):
        raise DraftFactValidationError("conteúdo pessoal que não deve vazar")

    monkeypatch.setattr(ApplicationDraftService, "generate", reject_generation)
    response = client.post(
        "/me/application-drafts", json={"vacancy_id": str(vacancy_id)}, headers=_csrf(credentials)
    )
    assert response.status_code == 422
    assert "conteúdo pessoal" not in response.text
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(ApplicationDraftORM)) == 0


def test_repository_unique_user_vacancy_and_rollback_on_duplicate(database_engine) -> None:
    factory = create_session_factory(database_engine)
    repo = ApplicationDraftRepository()
    user_id = UUID(int=4)
    with factory.begin() as session:
        session.add(UserORM(id=user_id))
        vacancy_id = JobVacancyRepository().create(session, _vacancy())
    draft = ApplicationDraftService().generate(
        user_id, vacancy_id, ProfessionalProfile(
            name="Ana"), _vacancy()).draft
    with factory.begin() as session:
        repo.save(session, draft)
    with factory() as session:
        other_id = UUID(int=5)
        session.add(UserORM(id=other_id))
        session.flush()
        duplicate = ApplicationDraftService().generate(
            other_id, vacancy_id, ProfessionalProfile(
                name="Bia"), _vacancy()).draft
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
    user_id = UUID(int=6)
    db_session.add(UserORM(id=user_id))
    vacancy_id = JobVacancyRepository().create(db_session, _vacancy())
    draft = ApplicationDraftService().generate(
        user_id, vacancy_id, ProfessionalProfile(
            name="Ana"), _vacancy()).draft
    ApplicationDraftRepository().save(db_session, draft)
    db_session.commit()
    with pytest.raises(VacancyHasApplicationDraftsError, match="rascunhos de candidatura"):
        JobVacancyRepository().delete(db_session, vacancy_id)
    assert ApplicationDraftRepository().get_by_id(db_session, user_id, draft.id) is not None


def test_user_delete_cascades_to_personal_drafts(db_session) -> None:
    user = UserORM(id=UUID(int=7))
    db_session.add(user)
    vacancy_id = JobVacancyRepository().create(db_session, _vacancy())
    draft = ApplicationDraftService().generate(
        user.id, vacancy_id, ProfessionalProfile(
            name="Ana"), _vacancy()).draft
    ApplicationDraftRepository().save(db_session, draft)
    db_session.commit()
    db_session.delete(db_session.get(UserORM, user.id))
    db_session.commit()
    assert db_session.get(ApplicationDraftORM, draft.id) is None
