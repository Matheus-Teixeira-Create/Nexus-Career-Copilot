"""Testes de concorrência real do catálogo quando TEST_POSTGRESQL_URL existir."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import os
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from app.db.base import Base
from app.db.models import JobVacancyORM
from app.db.session import create_database_engine, create_session_factory
from app.models.job_vacancy import JobVacancy
from app.repositories.job_vacancy_repository import JobVacancyRepository


_POSTGRESQL_URL = os.getenv("TEST_POSTGRESQL_URL")
pytestmark = pytest.mark.skipif(
    not _POSTGRESQL_URL,
    reason="Defina TEST_POSTGRESQL_URL para executar estes testes reais em PostgreSQL.",
)


@pytest.fixture
def postgresql_catalog_factory():
    assert _POSTGRESQL_URL is not None
    engine = create_database_engine(_POSTGRESQL_URL, pool_pre_ping=True)
    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.fail("TEST_POSTGRESQL_URL deve apontar para PostgreSQL.")
    schema = f"issue7_{uuid4().hex}"
    quote = engine.dialect.identifier_preparer.quote
    with engine.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {quote(schema)}")
    isolated_engine = engine.execution_options(schema_translate_map={None: schema})
    try:
        Base.metadata.create_all(isolated_engine)
        yield create_session_factory(isolated_engine)
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA IF EXISTS {quote(schema)} CASCADE")
        engine.dispose()


@pytest.mark.parametrize(
    "vacancy_factory",
    [
        lambda: JobVacancy("Vaga", provider_id="provider-a", external_id="job-1"),
        lambda: JobVacancy("Vaga", original_url="https://jobs.example/opening/1?utm_source=a"),
    ],
    ids=("identity-externa", "url-canonica"),
)
def test_postgresql_concurrent_upserts_create_only_one_catalog_entry(
    postgresql_catalog_factory, vacancy_factory
) -> None:
    factory = postgresql_catalog_factory
    barrier = Barrier(2)

    def ingest(title: str):
        with factory() as session:
            vacancy = vacancy_factory()
            vacancy = JobVacancy(
                title=title,
                provider_id=vacancy.provider_id,
                external_id=vacancy.external_id,
                original_url=vacancy.original_url,
            )
            barrier.wait(timeout=15)
            result = JobVacancyRepository().upsert(session, vacancy)
            session.commit()
            return result[0]

    with ThreadPoolExecutor(max_workers=2) as executor:
        ids = list(executor.map(ingest, ("Primeira origem", "Segunda origem")))

    assert ids[0] == ids[1]
    with factory() as verification:
        assert verification.scalar(select(func.count()).select_from(JobVacancyORM)) == 1


def test_postgresql_concurrent_distinct_providers_keep_shared_url_identities_separate(
    postgresql_catalog_factory,
) -> None:
    factory = postgresql_catalog_factory
    barrier = Barrier(2)
    shared_url = "https://jobs.example/shared-role"

    def ingest(provider_id: str):
        with factory() as session:
            vacancy = JobVacancy(
                f"Vaga {provider_id}",
                provider_id=provider_id,
                original_url=shared_url,
            )
            barrier.wait(timeout=15)
            result = JobVacancyRepository().upsert(session, vacancy)
            session.commit()
            return result[0]

    with ThreadPoolExecutor(max_workers=2) as executor:
        ids = list(executor.map(ingest, ("provider-a", "provider-b")))

    assert ids[0] != ids[1]
    with factory() as verification:
        rows = verification.scalars(select(JobVacancyORM)).all()
        assert len(rows) == 2
        assert {row.provider_id for row in rows} == {"provider-a", "provider-b"}
