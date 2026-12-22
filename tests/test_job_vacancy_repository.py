"""Testes de metadados, atualização e deduplicação do catálogo compartilhado."""

from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db.models import JobVacancyORM
from app.models.job_vacancy import JobRequirement, JobVacancy
from app.repositories.job_vacancy_repository import (
    AmbiguousVacancyIdentityError,
    JobVacancyRepository,
)


def test_upsert_uses_provider_and_external_id_and_preserves_absent_fields(db_session) -> None:
    repository = JobVacancyRepository()
    original = JobVacancy(
        "Engenheira Python",
        "Tecnologia",
        (JobRequirement("competencia", "Python"),),
        provider_id="ashby",
        external_id="role-10",
        company="Empresa Exemplo",
        original_url="https://jobs.example/role-10?utm_source=board",
        description="Descrição informada pela fonte.",
        salary_min=Decimal("5000"),
        salary_currency="BRL",
    )
    vacancy_id, stored, created = repository.upsert(db_session, original)
    db_session.commit()
    assert created is True
    assert stored.company == "Empresa Exemplo"

    updated = JobVacancy(
        "Engenheira Python Sênior",
        provider_id="ashby",
        external_id="role-10",
        location="Campinas, SP",
    )
    same_id, merged, created_again = repository.upsert(db_session, updated)
    db_session.commit()

    assert same_id == vacancy_id
    assert created_again is False
    assert merged.title == "Engenheira Python Sênior"
    assert merged.company == "Empresa Exemplo"
    assert merged.description == "Descrição informada pela fonte."
    assert merged.location == "Campinas, SP"
    assert merged.salary_min == Decimal("5000.00")
    assert merged.requirements == original.requirements
    assert db_session.scalar(select(func.count()).select_from(JobVacancyORM)) == 1


def test_upsert_deduplicates_canonical_url_and_adds_strong_identity(db_session) -> None:
    repository = JobVacancyRepository()
    url_only = JobVacancy(
        "Vaga importada",
        original_url="https://jobs.example/careers/42/?utm_source=a")
    vacancy_id, _, created = repository.upsert(db_session, url_only)
    db_session.commit()
    assert created is True

    identified = JobVacancy(
        "Vaga importada atualizada",
        provider_id="greenhouse",
        external_id="42",
        original_url="https://jobs.example/careers/42#apply",
        company="Empresa",
    )
    same_id, merged, created_again = repository.upsert(db_session, identified)
    db_session.commit()

    assert same_id == vacancy_id
    assert created_again is False
    assert merged.provider_id == "greenhouse"
    assert merged.external_id == "42"
    assert db_session.scalar(select(func.count()).select_from(JobVacancyORM)) == 1


def test_distinct_strong_provider_identities_are_not_merged_by_shared_url(db_session) -> None:
    repository = JobVacancyRepository()
    url = "https://company.example/jobs/software-engineer"
    first_id, _, first_created = repository.upsert(
        db_session,
        JobVacancy(
            "Software Engineer",
            provider_id="greenhouse",
            external_id="gh-1",
            original_url=url),
    )
    second_id, _, second_created = repository.upsert(
        db_session,
        JobVacancy("Software Engineer", provider_id="lever", external_id="lv-1", original_url=url),
    )
    db_session.commit()

    assert first_created is True and second_created is True
    assert first_id != second_id
    assert db_session.scalar(select(func.count()).select_from(JobVacancyORM)) == 2


def test_incomplete_identity_does_not_merge_into_another_known_provider(db_session) -> None:
    repository = JobVacancyRepository()
    url = "https://company.example/jobs/software-engineer"
    first_id, _, _ = repository.upsert(
        db_session,
        JobVacancy(
            "Software Engineer",
            provider_id="greenhouse",
            external_id="gh-1",
            original_url=url),
    )
    second_id, second, created = repository.upsert(
        db_session,
        JobVacancy("Software Engineer (Lever)", provider_id="lever", original_url=url),
    )
    db_session.commit()

    assert created is True
    assert second_id != first_id
    assert second.provider_id == "lever"
    assert second.external_id is None
    assert db_session.scalar(select(func.count()).select_from(JobVacancyORM)) == 2


def test_different_providers_without_external_ids_can_share_canonical_url(db_session) -> None:
    repository = JobVacancyRepository()
    url = "https://company.example/jobs/shared?utm_source=feed"
    first_id, _, first_created = repository.upsert(
        db_session,
        JobVacancy("Vaga da fonte A", provider_id="provider-a", original_url=url),
    )
    second_id, second, second_created = repository.upsert(
        db_session,
        JobVacancy("Vaga da fonte B", provider_id="provider-b", original_url=url),
    )
    db_session.commit()

    assert first_created is second_created is True
    assert first_id != second_id
    assert second.provider_id == "provider-b"
    assert db_session.scalar(select(func.count()).select_from(JobVacancyORM)) == 2


def test_same_provider_without_external_id_is_idempotent_by_canonical_url(db_session) -> None:
    repository = JobVacancyRepository()
    first_id, _, created = repository.upsert(
        db_session,
        JobVacancy(
            "Vaga original",
            provider_id="provider-a",
            original_url="https://jobs.example/role/1?utm_source=first",
            company="Empresa",
        ),
    )
    second_id, updated, created_again = repository.upsert(
        db_session,
        JobVacancy(
            "Vaga atualizada",
            provider_id="provider-a",
            original_url="https://jobs.example/role/1#apply",
        ),
    )
    db_session.commit()

    assert created is True
    assert created_again is False
    assert second_id == first_id
    assert updated.title == "Vaga atualizada"
    assert updated.company == "Empresa"
    assert db_session.scalar(select(func.count()).select_from(JobVacancyORM)) == 1


def test_unattributed_url_updates_only_one_unambiguous_candidate(db_session) -> None:
    repository = JobVacancyRepository()
    url = "https://company.example/jobs/one"
    known_id, _, _ = repository.upsert(
        db_session,
        JobVacancy(
            "Título conhecido",
            provider_id="provider-a",
            external_id="job-1",
            original_url=url),
    )
    db_session.commit()

    same_id, updated, created = repository.upsert(
        db_session,
        JobVacancy("Título atualizado sem fonte", original_url=url),
    )
    db_session.commit()

    assert created is False
    assert same_id == known_id
    assert updated.provider_id == "provider-a"
    assert updated.external_id == "job-1"
    assert updated.title == "Título atualizado sem fonte"


def test_unattributed_url_with_multiple_candidates_is_rejected_without_overwrite(
        db_session) -> None:
    repository = JobVacancyRepository()
    url = "https://company.example/jobs/shared"
    repository.upsert(
        db_session,
        JobVacancy(
            "Título Greenhouse",
            provider_id="greenhouse",
            external_id="gh-1",
            original_url=url),
    )
    repository.upsert(
        db_session,
        JobVacancy("Título Lever", provider_id="lever", external_id="lv-1", original_url=url),
    )
    db_session.commit()

    with pytest.raises(AmbiguousVacancyIdentityError):
        repository.upsert(
            db_session,
            JobVacancy("Título sem fonte que não deve sobrescrever", original_url=url),
        )
    db_session.rollback()

    rows = db_session.scalars(select(JobVacancyORM).order_by(JobVacancyORM.provider_id)).all()
    assert [(row.provider_id, row.external_id, row.title) for row in rows] == [
        ("greenhouse", "gh-1", "Título Greenhouse"),
        ("lever", "lv-1", "Título Lever"),
    ]


def test_provider_and_external_id_unique_index_rejects_duplicate_catalog_rows(db_session) -> None:
    repository = JobVacancyRepository()
    repository.create(
        db_session,
        JobVacancy("Analista", provider_id="provider-x", external_id="job-1"),
    )
    db_session.flush()
    db_session.add(
        repository._from_domain(
            JobVacancy("Outra descrição", provider_id="provider-x", external_id="job-1")
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_upsert_preserves_vacancies_without_new_metadata(db_session) -> None:
    repository = JobVacancyRepository()
    legacy_id = repository.create(db_session, JobVacancy("Vaga legada", "Tecnologia"))
    db_session.commit()
    db_session.expire_all()

    legacy = repository.get_by_id(db_session, legacy_id)
    assert legacy is not None
    assert legacy.title == "Vaga legada"
    assert legacy.professional_area == "Tecnologia"
    assert legacy.provider_id is None
    assert legacy.published_at is None
