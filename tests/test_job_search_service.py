"""Testes unitários da orquestração de busca sem integrações externas."""

import asyncio
from types import MappingProxyType

import pytest

from app.models.job_vacancy import JobVacancy
from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.providers.job_search import (
    JobProviderUnavailable,
    ProviderCapabilities,
    ProviderRestrictions,
)
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.services.job_search_service import JobSearchService, JobSearchStatus


class FakeProvider:
    provider_id = "test-provider"
    capabilities = ProviderCapabilities(supports_search=True, supports_details=True)
    restrictions = ProviderRestrictions(max_results_per_search=5)

    def __init__(self, records=(), *, failure: Exception | None = None) -> None:
        self.records = tuple(records)
        self.failure = failure
        self.received_criteria = None
        self.received_external_id = None

    async def search(self, criteria):
        self.received_criteria = criteria
        if self.failure:
            raise self.failure
        return self.records

    async def get_details(self, external_id):
        self.received_external_id = external_id
        return self.records[0] if self.records else None

    def normalize(self, record):
        return JobVacancy.from_dict(dict(record))


def test_search_uses_only_criteria_and_scores_locally(db_session) -> None:
    provider = FakeProvider(
        [
            {
                "title": "Pessoa desenvolvedora Python",
                "external_id": "job-1",
                "requirements": [{"category": "competencia", "description": "Python"}],
            }
        ]
    )
    criteria = SearchCriteria(desired_title="Pessoa desenvolvedora", location="Campinas")
    profile = ProfessionalProfile(
        name="Perfil privado",
        professional_summary="Resumo que não deve ir ao provedor",
        technical_skills=("Python",),
    )

    result = asyncio.run(JobSearchService((provider,)).search(db_session, criteria, profile))

    assert result.status is JobSearchStatus.COMPLETED
    assert provider.received_criteria is criteria
    assert len(result.items) == 1
    assert result.items[0].vacancy.provider_id == "test-provider"
    assert result.items[0].compatibility.score == 100
    assert result.items[0].compatibility.coverage == 100
    assert result.items[0].compatibility.assessments[0].evidence == ("Python",)


def test_search_accepts_generic_mapping_records(db_session) -> None:
    provider = FakeProvider(
        [MappingProxyType({"title": "Vaga em mapping", "external_id": "job-map"})]
    )
    result = asyncio.run(
        JobSearchService((provider,)).search(
            db_session, SearchCriteria(), ProfessionalProfile()
        )
    )
    assert len(result.items) == 1
    assert result.items[0].vacancy.title == "Vaga em mapping"


@pytest.mark.parametrize("invalid_limit", [True, 0, -1, 1.5, "5"])
def test_provider_result_limits_must_be_positive_integers(invalid_limit) -> None:
    with pytest.raises(ValueError, match="inteiro positivo"):
        ProviderRestrictions(max_results_per_search=invalid_limit)


def test_no_configured_provider_returns_explicit_empty_state(db_session) -> None:
    result = asyncio.run(
        JobSearchService().search(
            db_session,
            SearchCriteria(desired_title="Analista"),
            ProfessionalProfile(),
        )
    )
    assert result.status is JobSearchStatus.NO_PROVIDERS
    assert result.items == ()
    assert result.provider_ids == ()


def test_provider_failure_does_not_discard_successful_provider_results(db_session) -> None:
    good = FakeProvider([{"title": "Analista de dados", "external_id": "data-1"}])
    bad = FakeProvider(failure=JobProviderUnavailable("offline", "indisponivel"))
    bad.provider_id = "offline"

    result = asyncio.run(
        JobSearchService((good, bad)).search(
            db_session,
            SearchCriteria(desired_title="Analista"),
            ProfessionalProfile(),
        )
    )

    assert result.status is JobSearchStatus.PARTIAL_FAILURE
    assert len(result.items) == 1
    assert result.failures[0].provider_id == "offline"
    assert result.failures[0].code == "indisponivel"


def test_ambiguous_vacancy_identity_is_reported_without_aborting_search(db_session) -> None:
    repository = JobVacancyRepository()
    url = "https://jobs.example/shared"
    repository.upsert(
        db_session,
        JobVacancy("Vaga 1", provider_id="test-provider", external_id="one", original_url=url),
    )
    repository.upsert(
        db_session,
        JobVacancy("Vaga 2", provider_id="test-provider", external_id="two", original_url=url),
    )
    db_session.commit()
    provider = FakeProvider(
        [
            {"title": "Atualização sem ID", "original_url": url},
            {"title": "Vaga independente", "external_id": "three"},
        ]
    )

    result = asyncio.run(
        JobSearchService((provider,)).search(
            db_session, SearchCriteria(), ProfessionalProfile()
        )
    )

    assert result.status is JobSearchStatus.PARTIAL_FAILURE
    assert [item.vacancy.title for item in result.items] == ["Vaga independente"]
    assert [(failure.provider_id, failure.code) for failure in result.failures] == [
        ("test-provider", "identidade_de_vaga_ambigua")
    ]
    rows = repository.list_all(db_session)
    assert [(item.provider_id, item.external_id, item.title) for _, item in rows[:2]] == [
        ("test-provider", "one", "Vaga 1"),
        ("test-provider", "two", "Vaga 2"),
    ]


def test_all_provider_failures_are_reported_without_internal_messages(db_session) -> None:
    provider = FakeProvider(failure=RuntimeError("token secreto e corpo pessoal"))
    result = asyncio.run(
        JobSearchService((provider,)).search(
            db_session,
            SearchCriteria(),
            ProfessionalProfile(name="Nome privado"),
        )
    )
    assert result.status is JobSearchStatus.ALL_PROVIDERS_FAILED
    assert result.items == ()
    assert result.failures[0].code == "falha_no_provedor"


def test_details_are_requested_only_from_configured_provider(db_session) -> None:
    provider = FakeProvider([{"title": "Engenheira", "company": "Empresa"}])
    vacancy_id, vacancy = asyncio.run(
        JobSearchService((provider,)).get_details(db_session, "test-provider", "detail-7")
    )
    assert provider.received_external_id == "detail-7"
    assert vacancy_id is not None
    assert vacancy.external_id == "detail-7"


def test_duplicate_provider_ids_are_rejected() -> None:
    first = FakeProvider()
    second = FakeProvider()
    second.provider_id = "TEST-PROVIDER"
    with pytest.raises(ValueError, match="identificadores"):
        JobSearchService((first, second))


def test_catalog_query_uses_current_criteria_and_local_compatibility(db_session) -> None:
    repository = JobVacancyRepository()
    matching_id, _ = repository.upsert(
        db_session,
        JobVacancy(
            "Desenvolvedora Python",
            company="Empresa A",
            location="Campinas, SP",
            requirements=(),
        ),
    )[:2]
    repository.upsert(db_session, JobVacancy("Analista financeiro", location="São Paulo"))

    result = JobSearchService().list_catalog(
        db_session,
        SearchCriteria(desired_title="Desenvolvedora", location="Campinas"),
        ProfessionalProfile(technical_skills=("Python",)),
    )

    assert result.status is JobSearchStatus.CATALOG_ONLY
    assert [item.vacancy_id for item in result.items] == [matching_id]
    assert result.items[0].compatibility.score == 0
    assert result.items[0].compatibility.coverage == 0
