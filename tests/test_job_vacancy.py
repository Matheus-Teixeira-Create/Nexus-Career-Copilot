from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.models.job_vacancy import (
    JobRequirement,
    JobVacancy,
    RequirementCategory,
    RequirementImportance,
    VacancyValidationError,
    canonicalize_job_url,
)


def test_vacancy_accepts_typed_requirements_and_normalizes_duplicates() -> None:
    vacancy = JobVacancy(
        "Desenvolvedor Python",
        professional_area=" Tecnologia ",
        requirements=(
            JobRequirement("competencia", "Python"),
            JobRequirement("competencia", "Python"),
        ),
    )

    assert vacancy.professional_area == "Tecnologia"
    assert vacancy.requirements == (
        JobRequirement(RequirementCategory.SKILL, "Python", RequirementImportance.REQUIRED),
    )


def test_vacancy_from_dict_validates_nested_requirements_and_serializes() -> None:
    vacancy = JobVacancy.from_dict(
        {
            "title": "Analista",
            "requirements": [
                {
                    "category": "idioma",
                    "description": "Inglês",
                    "importance": "desejavel",
                    "minimum_proficiency": "avançado",
                },
                {
                    "category": "experiencia",
                    "description": "Python",
                    "minimum_years": 2,
                },
            ],
        }
    )

    result = vacancy.to_dict()
    assert result["requirements"][0]["minimum_proficiency"] == "avançado"
    assert result["requirements"][1]["minimum_years"] == "2"
    assert result["requirements"][0]["importance"] == "desejavel"


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"title": " "},
        {"title": "Dev", "unknown": True},
        {"title": "Dev", "requirements": "Python"},
        {"title": "Dev", "requirements": [{"category": "invalid", "description": "x"}]},
        {"title": "Dev", "requirements": [{"category": "competencia", "description": " "}]},
        {
            "title": "Dev",
            "requirements": [
                {"category": "competencia", "description": "Python", "minimum_years": 2}
            ],
        },
        {
            "title": "Dev",
            "requirements": [
                {"category": "idioma", "description": "Inglês", "minimum_proficiency": "excelente"}
            ],
        },
        {
            "title": "Dev",
            "requirements": [
                {"category": "experiencia", "description": "Python", "minimum_years": -1}
            ],
        },
    ],
)
def test_vacancy_rejects_invalid_data(values: dict[str, object]) -> None:
    with pytest.raises(VacancyValidationError):
        JobVacancy.from_dict(values)


def test_experience_years_are_decimal_and_finite() -> None:
    requirement = JobRequirement("experiencia", "Python", minimum_years="2.5")
    assert requirement.minimum_years == Decimal("2.5")


def test_vacancy_without_requirements_is_valid() -> None:
    assert JobVacancy("Vaga sem requisitos estruturados").requirements == ()


def test_vacancy_normalizes_optional_provider_metadata_and_serializes() -> None:
    vacancy = JobVacancy.from_dict(
        {
            "title": "Engenheira de software",
            "provider_id": "Greenhouse",
            "external_id": "job-123",
            "company": " Empresa Exemplo ",
            "original_url": "HTTPS://Jobs.Example:443/opening/123/?utm_source=feed#details",
            "description": "  Trabalho com Python.  ",
            "location": "Campinas, SP",
            "work_mode": "híbrido",
            "seniority": "Pleno",
            "salary_min": "5000.00",
            "salary_max": 8000,
            "salary_currency": "brl",
            "published_at": "2026-10-12",
            "expires_at": date(2026, 12, 1),
            "collected_at": "2026-10-13T12:30:00-03:00",
            "updated_at": datetime(2026, 10, 13, 15, 30, tzinfo=timezone.utc),
        }
    )

    assert vacancy.provider_id == "greenhouse"
    assert vacancy.company == "Empresa Exemplo"
    assert vacancy.work_mode.value == "híbrido"
    assert vacancy.salary_min == Decimal("5000.00")
    assert vacancy.salary_currency == "BRL"
    assert vacancy.published_at == date(2026, 10, 12)
    assert vacancy.collected_at == datetime(2026, 10, 13, 15, 30, tzinfo=timezone.utc)
    assert vacancy.canonical_url == "https://jobs.example/opening/123"
    result = vacancy.to_dict()
    assert result["provider_id"] == "greenhouse"
    assert result["salary_min"] == "5000.00"
    assert result["published_at"] == "2026-10-12"


def test_legacy_vacancy_keeps_all_new_metadata_optional() -> None:
    vacancy = JobVacancy("Vaga antiga", "Tecnologia")
    assert vacancy.provider_id is None
    assert vacancy.external_id is None
    assert vacancy.company is None
    assert vacancy.original_url is None
    assert vacancy.salary_min is None
    assert vacancy.published_at is None
    assert vacancy.collected_at is None


@pytest.mark.parametrize(
    "values",
    [
        {"title": "Dev", "provider_id": "not a provider"},
        {"title": "Dev", "original_url": "javascript:alert(1)"},
        {"title": "Dev", "original_url": "https://user:pass@example.com/job"},
        {"title": "Dev", "work_mode": "flexível"},
        {"title": "Dev", "salary_min": -1},
        {"title": "Dev", "salary_max": "NaN"},
        {"title": "Dev", "salary_min": 9000, "salary_max": 8000},
        {"title": "Dev", "salary_currency": "REAIS"},
        {"title": "Dev", "published_at": "12/10/2026"},
        {"title": "Dev", "published_at": "2026-12-01", "expires_at": "2026-11-01"},
        {"title": "Dev", "collected_at": "2026-10-13T12:30:00"},
    ],
)
def test_vacancy_rejects_invalid_provider_metadata(values: dict[str, object]) -> None:
    with pytest.raises(VacancyValidationError):
        JobVacancy.from_dict(values)


def test_canonical_url_removes_only_known_tracking_data() -> None:
    assert canonicalize_job_url(
        "https://Example.com/jobs/1/?utm_campaign=mail&source=feed&lang=pt#apply"
    ) == "https://example.com/jobs/1?lang=pt"
