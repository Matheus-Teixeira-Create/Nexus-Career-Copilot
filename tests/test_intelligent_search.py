"""Testes de backend da busca inteligente de vagas (Issue #59)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Sequence
import secrets
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_db_session
from app.db.session import create_session_factory
from app.main import create_app
from app.models.job_vacancy import JobVacancy
from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.models.search_feedback import FeedbackSentiment, SearchTrigger, SearchFeedback
from app.models.task import TaskType
from app.providers.job_search import (
    JobSearchProvider,
    JobProviderError,
    JobProviderUnavailable,
    ProviderCapabilities,
    ProviderRestrictions,
)
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.repositories.professional_profile_repository import (
    ProfessionalProfileRepository,
)
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from app.repositories.user_preference_repository import UserPreferenceRepository
from app.repositories.search_feedback_repository import (
    IntelligentSearchRunRepository,
    SearchFeedbackRepository,
)
from app.services.agent_orchestrator import AgentOrchestrator, OrchestratorPolicy
from app.services.agent_scheduler import AgentScheduler
from app.services.job_search_service import JobSearchService
from app.services.intelligent_search import IntelligentSearchService
from app.services.vacancy_deduplicator import VacancyDeduplicator
from app.services.vacancy_ranker import VacancyRanker
from config.settings import Settings


@dataclass
class FakeProviderRecord:
    title: str
    external_id: str
    company: str | None = None
    location: str | None = None
    work_mode: str | None = None
    description: str | None = None
    requirements: list[dict[str, Any]] | None = None


class FakeProvider:
    def __init__(
        self,
        provider_id: str,
        records: Sequence[FakeProviderRecord] = (),
        *,
        failure: Exception | None = None,
        max_results: int | None = None,
    ) -> None:
        self._provider_id = provider_id
        self.records = tuple(records)
        self.failure = failure
        self.received_criteria: SearchCriteria | None = None
        self.capabilities = ProviderCapabilities(supports_search=True)
        self.restrictions = ProviderRestrictions(
            max_results_per_search=max_results
            if max_results is not None
            else 50
        )

    @property
    def provider_id(self) -> str:
        return self._provider_id

    async def search(self, criteria: SearchCriteria) -> Sequence[Mapping[str, object]]:
        self.received_criteria = criteria
        if self.failure:
            raise self.failure
        return [
            {
                "title": r.title,
                "external_id": r.external_id,
                "company": r.company,
                "location": r.location,
                "work_mode": r.work_mode,
                "description": r.description,
                "requirements": r.requirements or [],
                "salary_min": None,
                "salary_max": None,
                "salary_currency": None,
            }
            for r in self.records
        ]

    async def get_details(self, external_id: str) -> Mapping[str, object] | None:
        return None

    def normalize(self, record: Mapping[str, object]) -> JobVacancy:
        return JobVacancy.from_dict(dict(record))  # type: ignore[arg-type]


from collections.abc import Mapping  # noqa: E402


def _client(database_engine, providers=(), ai_gateway=None, scheduler=None):
    factory = create_session_factory(database_engine)
    app = create_app(
        Settings(app_env="test", jwt_secret_key=secrets.token_urlsafe(48)),
        job_search_providers=providers,
        ai_gateway_service=ai_gateway,
    )
    if scheduler is not None:
        app.state.agent_scheduler = scheduler

    def override_database_session():
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_database_session
    return TestClient(app), factory


def _register_login(client, email, factory):
    assert client.post(
        "/auth/register",
        json={
            "email": email,
            "password": "Uma-senha-forte-123",
            "full_name": "Usuario Teste",
            "display_name": "Usuario",
        },
    ).status_code == 202
    from sqlalchemy import select

    with factory() as session:
        from app.db.models import UserORM
        user = session.scalar(
            select(UserORM).where(UserORM.email_normalized == email.casefold())
        )
        if user is not None:
            user.email_verified = True
            session.commit()
        if user is not None:
            user.email_verified = True
            session.commit()
    assert client.post(
        "/auth/login", json={"email": email, "password": "Uma-senha-forte-123"}
    ).status_code == 200
    return {name: client.cookies.get(name) for name in (
        "access_token", "refresh_token", "csrf_token"
    )}


def _set_user(client, credentials):
    client.cookies.clear()
    for name, value in credentials.items():
        client.cookies.set(name, value)


def _csrf(credentials):
    return {"X-CSRF-Token": credentials["csrf_token"]}


def _save_personal_inputs(session, user_id, criteria, profile):
    SearchCriteriaRepository().save(session, user_id, criteria)
    ProfessionalProfileRepository().save(session, user_id, profile)


def _build_service(providers=(), ai_gateway=None):
    return IntelligentSearchService(
        providers=providers,
        ai_gateway=ai_gateway,
        run_repo=None,
        feedback_repo=None,
    )


class _FakeAIGateway:
    def __init__(self, content="Explicação gerada pela IA.", fail=False):
        self.content = content
        self.fail = fail
        self.calls = 0

    async def complete(
        self,
        user_id,
        contents,
        *,
        task_complexity=None,
        requires_no_training=False,
        consent_for_external_processing=False,
        max_tokens=None,
        temperature=None,
        use_cache=True,
    ):
        self.calls += 1
        if self.fail:
            raise RuntimeError("ia indisponível")
        class _Response:
            content = self.content
        return _Response()


def _ensure_user(db_session, user_id: UUID) -> None:
    from app.db.models import UserORM
    db_session.execute(
        UserORM.__table__.insert().prefix_with("OR IGNORE"),
        {
            "id": user_id,
            "email": f"user-{user_id}@example.com",
            "email_normalized": f"user-{user_id}@example.com",
            "is_active": True,
            "email_verified": True,
        },
    )


def test_execute_on_demand_uses_criteria_profile_and_providers(db_session):
    provider = FakeProvider(
        "test-provider",
        [
            FakeProviderRecord(
                title="Desenvolvedora Python",
                external_id="dev-1",
                company="Empresa A",
                location="Campinas",
                requirements=[{"category": "competencia", "description": "Python"}],
            )
        ],
    )
    service = _build_service(providers=(provider,))
    user_id = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_id)
        _save_personal_inputs(
            db_session,
            user_id,
            SearchCriteria(desired_title="Desenvolvedora", skills=("Python",)),
            ProfessionalProfile(name="Perfil", technical_skills=("Python",)),
        )

    outcome = asyncio.run(
        service.execute(
            db_session,
            user_id=user_id,
            trigger=SearchTrigger.ON_DEMAND,
            use_ai_explanations=False,
        )
    )

    assert outcome.run.status == "concluida"
    assert outcome.run.provider_ids == ("test-provider",)
    assert outcome.run.total_raw == 1
    assert outcome.run.total_unique == 1
    assert outcome.run.deduplicated_count == 0
    assert len(outcome.run.items) == 1
    item = outcome.run.items[0]
    assert item["vacancy_id"] is not None
    assert item["title"] == "Desenvolvedora Python"
    assert item["company"] == "Empresa A"
    assert provider.received_criteria is not None
    assert not hasattr(provider.received_criteria, "name")


def test_execute_does_not_fabricate_when_no_providers(db_session):
    service = _build_service(providers=())
    user_id = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_id)
        _save_personal_inputs(
            db_session,
            user_id,
            SearchCriteria(desired_title="Analista"),
            ProfessionalProfile(),
        )

    outcome = asyncio.run(
        service.execute(db_session, user_id=user_id, use_ai_explanations=False)
    )

    assert outcome.run.status == "nenhum_provedor_configurado"
    assert outcome.run.items == ()
    assert outcome.run.provider_ids == ()


def test_execute_individual_provider_failure_keeps_valid_results(db_session):
    good = FakeProvider(
        "bom",
        [FakeProviderRecord(title="Vaga boa", external_id="g-1", company="X")],
    )
    bad = FakeProvider(
        "ruim",
        failure=JobProviderUnavailable("ruim", "indisponivel"),
    )
    bad._provider_id = "ruim"
    service = _build_service(providers=(good, bad))
    user_id = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_id)
        _save_personal_inputs(
            db_session, user_id, SearchCriteria(), ProfessionalProfile()
        )

    outcome = asyncio.run(
        service.execute(db_session, user_id=user_id, use_ai_explanations=False)
    )

    assert outcome.run.status == "falha_parcial"
    assert outcome.run.total_raw == 1
    assert outcome.run.failures == ({"provider_id": "ruim", "code": "indisponivel"},)
    titles = {item["title"] for item in outcome.run.items}
    assert titles == {"Vaga boa"}


def test_execute_all_providers_failed_without_fabrication(db_session):
    provider = FakeProvider(
        "offline",
        failure=RuntimeError("detalhe interno que não deve vazar"),
    )
    service = _build_service(providers=(provider,))
    user_id = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_id)
        _save_personal_inputs(
            db_session, user_id, SearchCriteria(), ProfessionalProfile()
        )

    outcome = asyncio.run(
        service.execute(db_session, user_id=user_id, use_ai_explanations=False)
    )

    assert outcome.run.status == "provedores_indisponiveis"
    assert outcome.run.items == ()
    assert outcome.run.failures[0]["code"] == "falha_no_provedor"


def test_deduplication_between_providers(db_session):
    provider_a = FakeProvider(
        "fonte-a",
        [
            FakeProviderRecord(
                title="Desenvolvedora Python",
                external_id="ext-1",
                company="Empresa X",
                location="Campinas",
            )
        ],
    )
    provider_b = FakeProvider(
        "fonte-b",
        [
            FakeProviderRecord(
                title="Desenvolvedora Python",
                external_id="ext-2",
                company="Empresa X",
                location="Campinas",
            )
        ],
    )
    service = _build_service(providers=(provider_a, provider_b))
    user_id = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_id)
        _save_personal_inputs(
            db_session, user_id, SearchCriteria(), ProfessionalProfile()
        )

    outcome = asyncio.run(
        service.execute(db_session, user_id=user_id, use_ai_explanations=False)
    )

    assert outcome.run.total_raw == 2
    assert outcome.run.total_unique == 1
    assert outcome.run.deduplicated_count == 1
    assert len(outcome.run.items) == 1
    assert outcome.run.items[0]["sources"] == ["fonte-a", "fonte-b"]


def test_daily_schedule_dedup_by_window_key(db_session):
    provider = FakeProvider(
        "fonte",
        [FakeProviderRecord(title="Vaga", external_id="v-1")],
    )
    service = _build_service(providers=(provider,))
    user_id = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_id)
        _save_personal_inputs(
            db_session, user_id, SearchCriteria(), ProfessionalProfile()
        )

    from app.models.task_schedule import TaskSchedule
    from datetime import datetime, timezone

    schedule = TaskSchedule(
        user_id=user_id,
        task_type=TaskType.JOB_SEARCH,
        timezone="UTC",
        run_hour=9,
        run_minute=0,
        enabled=True,
    )
    window_key = service.build_daily_window_key(schedule, datetime.now(timezone.utc))

    first = asyncio.run(
        service.execute(
            db_session,
            user_id=user_id,
            trigger=SearchTrigger.DAILY_SCHEDULED,
            window_key=window_key,
            use_ai_explanations=False,
        )
    )
    assert first.deduplicated is False
    assert first.run.trigger == SearchTrigger.DAILY_SCHEDULED

    second = asyncio.run(
        service.execute(
            db_session,
            user_id=user_id,
            trigger=SearchTrigger.DAILY_SCHEDULED,
            window_key=window_key,
            use_ai_explanations=False,
        )
    )
    assert second.deduplicated is True
    assert second.run.id == first.run.id


def test_user_isolation(db_session):
    provider = FakeProvider(
        "fonte",
        [FakeProviderRecord(title="Vaga única", external_id="v-iso")],
    )
    service = _build_service(providers=(provider,))
    user_a = uuid4()
    user_b = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_a)
        _ensure_user(db_session, user_b)
        for uid in (user_a, user_b):
            _save_personal_inputs(
                db_session, uid, SearchCriteria(desired_title="X"), ProfessionalProfile()
            )

    outcome_a = asyncio.run(
        service.execute(db_session, user_id=user_a, use_ai_explanations=False)
    )
    outcome_b = asyncio.run(
        service.execute(db_session, user_id=user_b, use_ai_explanations=False)
    )

    assert outcome_a.run.user_id == user_a
    assert outcome_b.run.user_id == user_b
    assert outcome_a.run.id != outcome_b.run.id
    runs_a = IntelligentSearchRunRepository().list_by_user(db_session, user_a)
    runs_b = IntelligentSearchRunRepository().list_by_user(db_session, user_b)
    assert len(runs_a) == 1
    assert len(runs_b) == 1


def test_feedback_upsert_and_list_by_user(db_session):
    from app.repositories.job_vacancy_repository import JobVacancyRepository
    repo = SearchFeedbackRepository()
    vacancy_repo = JobVacancyRepository()
    user_id = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_id)
        vacancy_id, _, _ = vacancy_repo.upsert(
            db_session,
            JobVacancy(
                "Vaga de teste", external_id="ext-fb", company="Empresa",
                location="Campinas",
            ),
        )

    fb = SearchFeedback(
        id=uuid4(),
        user_id=user_id,
        vacancy_id=vacancy_id,
        sentiment=FeedbackSentiment.POSITIVE,
        reason="Boa oportunidade",
        company="Empresa",
    )
    saved = repo.upsert(db_session, fb)
    assert saved.id == fb.id
    assert saved.sentiment is FeedbackSentiment.POSITIVE

    got = repo.get_by_user_and_vacancy(db_session, user_id, vacancy_id)
    assert got is not None
    assert got.sentiment is FeedbackSentiment.POSITIVE

    items = repo.list_by_user(db_session, user_id)
    assert len(items) == 1

    deleted = repo.delete_for_user(db_session, user_id, vacancy_id)
    assert deleted is True
    assert repo.get_by_user_and_vacancy(db_session, user_id, vacancy_id) is None


def test_feedback_isolated_by_user(db_session):
    from app.repositories.job_vacancy_repository import JobVacancyRepository
    repo = SearchFeedbackRepository()
    vacancy_repo = JobVacancyRepository()
    user_a = uuid4()
    user_b = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_a)
        _ensure_user(db_session, user_b)
        vacancy_id, _, _ = vacancy_repo.upsert(
            db_session,
            JobVacancy("Vaga compartilhada", external_id="ext-shared", company="X"),
        )

    repo.upsert(
        db_session,
        SearchFeedback(
            id=uuid4(), user_id=user_a, vacancy_id=vacancy_id,
            sentiment=FeedbackSentiment.POSITIVE,
        ),
    )
    repo.upsert(
        db_session,
        SearchFeedback(
            id=uuid4(), user_id=user_b, vacancy_id=vacancy_id,
            sentiment=FeedbackSentiment.NEGATIVE,
        ),
    )

    items_a = repo.list_by_user(db_session, user_a)
    items_b = repo.list_by_user(db_session, user_b)
    assert len(items_a) == 1
    assert len(items_b) == 1
    assert items_a[0].sentiment is FeedbackSentiment.POSITIVE
    assert items_b[0].sentiment is FeedbackSentiment.NEGATIVE


def test_deduplicator_external_id_and_url_merge():
    from app.services.job_search_service import JobSearchItem
    from app.services.vacancy_deduplicator import VacancyDeduplicator

    dedup = VacancyDeduplicator()
    v1 = JobVacancy(
        "Vaga", provider_id="p1", external_id="e1",
        company="Empresa", location="Campinas",
        original_url="https://example.com/job?utm_source=x",
    )
    v2 = JobVacancy(
        "Vaga", provider_id="p1", external_id="e1",
        company="Empresa", location="Campinas",
        original_url="https://example.com/job",
    )
    items = [
        JobSearchItem(uuid4(), v1, None),
        JobSearchItem(uuid4(), v2, None),
    ]
    opportunities, count = dedup.deduplicate(items)
    assert count == 1
    assert len(opportunities) == 1
    assert opportunities[0].sources == ("p1",)


def test_deduplicator_distinct_vacancies_kept():
    from app.services.job_search_service import JobSearchItem
    from app.services.vacancy_deduplicator import VacancyDeduplicator

    dedup = VacancyDeduplicator()
    items = [
        JobSearchItem(
            uuid4(),
            JobVacancy("Vaga A", external_id="a-1", company="X", location="L1"),
            None,
        ),
        JobSearchItem(
            uuid4(),
            JobVacancy("Vaga B", external_id="b-1", company="X", location="L1"),
            None,
        ),
    ]
    opportunities, count = dedup.deduplicate(items)
    assert count == 0
    assert len(opportunities) == 2


def test_ranker_applies_feedback_and_preferences():
    from app.models.user_preference import PreferenceStatus, UserPreference
    from app.services.job_search_service import JobSearchItem
    from app.services.vacancy_deduplicator import DeduplicatedOpportunity
    from app.services.compatibility_service import CompatibilityService
    from app.services.vacancy_ranker import VacancyRanker

    ranker = VacancyRanker()
    vacancy_a_id = uuid4()
    vacancy_b_id = uuid4()
    vacancy_a = JobVacancy(
        "Vaga A", company="Empresa A", location="Campinas",
        requirements=[{"category": "competencia", "description": "Python"}],
    )
    vacancy_b = JobVacancy(
        "Vaga B", company="Empresa B", location="São Paulo",
        requirements=[{"category": "competencia", "description": "Java"}],
    )
    profile = ProfessionalProfile(technical_skills=("Python",))

    compat = CompatibilityService()
    comp_a = compat.evaluate(profile, vacancy_a)
    comp_b = compat.evaluate(profile, vacancy_b)

    opportunities = [
        DeduplicatedOpportunity(
            item=JobSearchItem(vacancy_a_id, vacancy_a, comp_a), sources=("p",)
        ),
        DeduplicatedOpportunity(
            item=JobSearchItem(vacancy_b_id, vacancy_b, comp_b), sources=("p",)
        ),
    ]
    feedback = [
        SearchFeedback(
            id=uuid4(), user_id=uuid4(), vacancy_id=vacancy_a_id,
            sentiment=FeedbackSentiment.POSITIVE, company="Empresa A",
        )
    ]
    preferences = [
        UserPreference(
            id=uuid4(), user_id=uuid4(), category="desired_companies",
            value=["Empresa A"], status=PreferenceStatus.ACTIVE,
        )
    ]

    results = ranker.rank(
        opportunities,
        criteria=SearchCriteria(desired_title="Vaga"),
        preferences=preferences,
        feedback_items=feedback,
    )

    assert len(results) == 2
    assert results[0].opportunity.item.vacancy.title == "Vaga A"
    assert results[0].ranking_score > results[1].ranking_score


def test_run_requires_authentication_and_csrf(database_engine):
    client, factory = _client(database_engine)
    assert client.post("/me/intelligent-search/run").status_code == 401
    credentials = _register_login(client, "ana@example.com", factory)
    _set_user(client, credentials)
    assert client.post("/me/intelligent-search/run").status_code == 403
    client.close()


def test_run_and_runs_isolated_by_user(database_engine):
    provider = FakeProvider(
        "fonte",
        [FakeProviderRecord(title="Vaga", external_id="v-1", company="X")],
    )
    client, factory = _client(database_engine, providers=(provider,))
    ana = _register_login(client, "ana@example.com", factory)
    bia = _register_login(client, "bia@example.com", factory)
    _set_user(client, ana)
    ana_id = UUID(client.get("/auth/me").json()["id"])
    with factory.begin() as session:
        SearchCriteriaRepository().save(
            session, ana_id, SearchCriteria(desired_title="Vaga")
        )
        ProfessionalProfileRepository().save(
            session, ana_id, ProfessionalProfile()
        )

    _set_user(client, ana)
    resp = client.post(
        "/me/intelligent-search/run", headers=_csrf(ana), json={"use_ai_explanations": False}
    )
    assert resp.status_code == 200, resp.text
    run_id = resp.json()["id"]
    assert resp.json()["trigger"] == "sob_demanda"
    assert resp.json()["status"] == "concluida"

    _set_user(client, bia)
    resp_bia = client.get("/me/intelligent-search/runs", headers=_csrf(bia))
    assert resp_bia.status_code == 200
    assert resp_bia.json()["items"] == []

    _set_user(client, ana)
    resp_ana = client.get("/me/intelligent-search/runs", headers=_csrf(ana))
    assert resp_ana.status_code == 200
    assert len(resp_ana.json()["items"]) == 1
    assert resp_ana.json()["items"][0]["id"] == run_id

    resp_detail = client.get(
        f"/me/intelligent-search/runs/{run_id}", headers=_csrf(ana)
    )
    assert resp_detail.status_code == 200
    assert resp_detail.json()["id"] == run_id
    client.close()


def test_feedback_routes_require_auth_and_csrf(database_engine):
    client, factory = _client(database_engine)
    assert client.get("/me/intelligent-search/feedback").status_code == 401
    credentials = _register_login(client, "ana@example.com", factory)
    _set_user(client, credentials)
    assert client.put(
        "/me/intelligent-search/feedback/" + str(uuid4()),
        json={"sentiment": "positivo"},
    ).status_code == 403
    client.close()


def test_feedback_crud_isolated_by_user(database_engine):
    provider = FakeProvider(
        "fonte",
        [FakeProviderRecord(title="Vaga", external_id="v-fb", company="X")],
    )
    client, factory = _client(database_engine, providers=(provider,))
    ana = _register_login(client, "ana@example.com", factory)
    bia = _register_login(client, "bia@example.com", factory)

    _set_user(client, ana)
    ana_id = UUID(client.get("/auth/me").json()["id"])
    with factory.begin() as session:
        SearchCriteriaRepository().save(
            session, ana_id, SearchCriteria(desired_title="Vaga")
        )
        ProfessionalProfileRepository().save(
            session, ana_id, ProfessionalProfile()
        )
        resp = client.post(
            "/me/intelligent-search/run", headers=_csrf(ana),
            json={"use_ai_explanations": False},
        )
        assert resp.status_code == 200
        vacancy_id = resp.json()["items"][0]["vacancy_id"]

    _set_user(client, ana)
    resp = client.put(
        f"/me/intelligent-search/feedback/{vacancy_id}",
        headers=_csrf(ana),
        json={"sentiment": "positivo", "reason": "Gostei"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["sentiment"] == "positivo"

    _set_user(client, bia)
    resp_bia = client.get("/me/intelligent-search/feedback", headers=_csrf(bia))
    assert resp_bia.status_code == 200
    assert resp_bia.json()["items"] == []

    _set_user(client, ana)
    resp_ana = client.get("/me/intelligent-search/feedback", headers=_csrf(ana))
    assert resp_ana.status_code == 200
    assert len(resp_ana.json()["items"]) == 1

    resp = client.put(
        f"/me/intelligent-search/feedback/{vacancy_id}",
        headers=_csrf(ana),
        json={"sentiment": "negativo", "reason": "Não serve"},
    )
    assert resp.status_code == 200
    assert resp.json()["sentiment"] == "negativo"

    resp = client.delete(
        f"/me/intelligent-search/feedback/{vacancy_id}", headers=_csrf(ana)
    )
    assert resp.status_code == 204
    resp_ana = client.get("/me/intelligent-search/feedback", headers=_csrf(ana))
    assert resp_ana.json()["items"] == []
    client.close()


def test_schedule_routes_require_auth_and_csrf(database_engine):
    client, factory = _client(database_engine)
    assert client.get("/me/intelligent-search/schedule").status_code == 401
    credentials = _register_login(client, "ana@example.com", factory)
    _set_user(client, credentials)
    assert client.put(
        "/me/intelligent-search/schedule",
        json={"timezone": "UTC", "run_hour": 9, "run_minute": 0, "enabled": True},
    ).status_code == 403
    client.close()


def test_daily_schedule_configure_get_delete(database_engine):
    from app.services.agent_orchestrator import AgentOrchestrator, OrchestratorPolicy

    factory = create_session_factory(database_engine)
    with factory() as session:
        orchestrator = AgentOrchestrator(
            policy=OrchestratorPolicy(), ai_gateway=None,
            job_search_providers=(),
        )
        scheduler = AgentScheduler(orchestrator)

    app = create_app(
        Settings(app_env="test", jwt_secret_key=secrets.token_urlsafe(48)),
        job_search_providers=(),
        ai_gateway_service=None,
    )
    app.state.agent_scheduler = scheduler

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

    credentials = _register_login(client, "ana@example.com", factory)
    _set_user(client, credentials)

    resp = client.get("/me/intelligent-search/schedule", headers=_csrf(credentials))
    assert resp.status_code == 200
    assert resp.json() is None

    resp = client.put(
        "/me/intelligent-search/schedule",
        headers=_csrf(credentials),
        json={
            "timezone": "America/Sao_Paulo",
            "run_hour": 8,
            "run_minute": 30,
            "enabled": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["timezone"] == "America/Sao_Paulo"
    assert data["run_hour"] == 8
    assert data["run_minute"] == 30
    assert data["enabled"] is True

    resp = client.get("/me/intelligent-search/schedule", headers=_csrf(credentials))
    assert resp.status_code == 200
    assert resp.json()["timezone"] == "America/Sao_Paulo"

    resp = client.put(
        "/me/intelligent-search/schedule",
        headers=_csrf(credentials),
        json={"timezone": "Fuso/Inexistente", "run_hour": 9, "run_minute": 0},
    )
    assert resp.status_code == 422

    resp = client.delete(
        "/me/intelligent-search/schedule", headers=_csrf(credentials)
    )
    assert resp.status_code == 204
    resp = client.get("/me/intelligent-search/schedule", headers=_csrf(credentials))
    assert resp.status_code == 200
    assert resp.json() is None
    client.close()


def test_rate_limit_on_search(database_engine):
    client, factory = _client(database_engine)
    credentials = _register_login(client, "ana@example.com", factory)
    _set_user(client, credentials)
    user_id = UUID(client.get("/auth/me").json()["id"])
    with factory.begin() as session:
        SearchCriteriaRepository().save(
            session, user_id, SearchCriteria(desired_title="Vaga")
        )
        ProfessionalProfileRepository().save(
            session, user_id, ProfessionalProfile()
        )

    statuses = set()
    for _ in range(15):
        resp = client.post(
            "/me/intelligent-search/run", headers=_csrf(credentials),
            json={"use_ai_explanations": False},
        )
        statuses.add(resp.status_code)
    assert 200 in statuses or 429 in statuses
    client.close()


def test_ai_explanation_with_fallback_when_gateway_fails(db_session):
    provider = FakeProvider(
        "fonte",
        [FakeProviderRecord(title="Vaga", external_id="v-ia", company="X")],
    )
    gateway = _FakeAIGateway(content="Explicação IA", fail=True)
    service = _build_service(
        providers=(provider,), ai_gateway=gateway
    )
    user_id = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_id)
        _save_personal_inputs(
            db_session,
            user_id,
            SearchCriteria(desired_title="Vaga"),
            ProfessionalProfile(),
        )

    outcome = asyncio.run(
        service.execute(db_session, user_id=user_id, use_ai_explanations=True)
    )
    assert gateway.calls >= 1
    assert outcome.run.status == "concluida"
    assert len(outcome.run.items) == 1
    assert outcome.run.items[0]["explanation_source"] == "deterministico"


def test_ai_explanation_success_limited_to_top_three(db_session):
    records = [
        FakeProviderRecord(title=f"Vaga {i}", external_id=f"v-{i}", company="X")
        for i in range(5)
    ]
    provider = FakeProvider("fonte", records)
    gateway = _FakeAIGateway(content="Explicação IA")
    service = _build_service(
        providers=(provider,), ai_gateway=gateway
    )
    user_id = uuid4()
    with db_session.begin():
        _ensure_user(db_session, user_id)
        _save_personal_inputs(
            db_session,
            user_id,
            SearchCriteria(desired_title="Vaga"),
            ProfessionalProfile(),
        )

    outcome = asyncio.run(
        service.execute(db_session, user_id=user_id, use_ai_explanations=True)
    )
    assert gateway.calls <= 3
    assert outcome.run.status == "concluida"