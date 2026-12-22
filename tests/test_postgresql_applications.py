"""Testes de concorrência real em PostgreSQL, executados com TEST_POSTGRESQL_URL."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import os
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.exc import StaleDataError

from app.db.base import Base
from app.db.models import UserORM
from app.db.session import create_database_engine, create_session_factory
from app.models.job_vacancy import JobVacancy
from app.repositories.application_repository import ApplicationRepository
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.services.application_service import ApplicationService


_POSTGRESQL_URL = os.getenv("TEST_POSTGRESQL_URL")
pytestmark = pytest.mark.skipif(
    not _POSTGRESQL_URL,
    reason="Defina TEST_POSTGRESQL_URL para executar concorrência real em PostgreSQL.",
)


@pytest.fixture
def postgresql_application_factory():
    assert _POSTGRESQL_URL is not None
    engine = create_database_engine(_POSTGRESQL_URL, pool_pre_ping=True)
    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.fail("TEST_POSTGRESQL_URL deve apontar para PostgreSQL.")
    schema = f"issue9_{uuid4().hex}"
    quote = engine.dialect.identifier_preparer.quote
    with engine.begin() as connection:
        connection.exec_driver_sql(f"CREATE SCHEMA {quote(schema)}")
    isolated = engine.execution_options(schema_translate_map={None: schema})
    try:
        Base.metadata.create_all(isolated)
        yield create_session_factory(isolated)
    finally:
        with engine.begin() as connection:
            connection.exec_driver_sql(f"DROP SCHEMA IF EXISTS {quote(schema)} CASCADE")
        engine.dispose()


def test_postgresql_rejects_concurrent_active_duplicate_applications(
        postgresql_application_factory) -> None:
    factory = postgresql_application_factory
    user_id = uuid4()
    with factory.begin() as setup:
        setup.add(UserORM(id=user_id))
        vacancy_id = JobVacancyRepository().create(setup, JobVacancy("Vaga concorrente"))
        vacancy = JobVacancyRepository().get_by_id(setup, vacancy_id)
    barrier = Barrier(2)

    def create() -> str:
        with factory() as session:
            domain = ApplicationService().create(
                user_id=user_id, vacancy_id=vacancy_id, vacancy=vacancy
            )
            barrier.wait(timeout=15)
            try:
                ApplicationRepository().create(session, domain)
                session.commit()
                return "criada"
            except IntegrityError:
                session.rollback()
                return "conflito"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: create(), range(2)))
    assert sorted(results) == ["conflito", "criada"]


def test_postgresql_rejects_stale_concurrent_application_updates(
        postgresql_application_factory) -> None:
    factory = postgresql_application_factory
    user_id = uuid4()
    with factory.begin() as setup:
        setup.add(UserORM(id=user_id))
        vacancy_id = JobVacancyRepository().create(setup, JobVacancy("Vaga versão"))
        vacancy = JobVacancyRepository().get_by_id(setup, vacancy_id)
        initial = ApplicationService().create(
            user_id=user_id, vacancy_id=vacancy_id, vacancy=vacancy
        )
        app = ApplicationRepository().create(setup, initial)
        application_id = app.id
        app_version = app.version
    barrier = Barrier(2)

    def update(notes: str) -> str:
        with factory() as session:
            repository = ApplicationRepository()
            current = repository.get_by_id(session, user_id, application_id)
            assert current is not None
            updated = ApplicationService().update_fields(
                current, changes={"notes": notes}, expected_version=app_version
            )
            barrier.wait(timeout=15)
            try:
                repository.update(session, user_id, updated)
                session.commit()
                return "salva"
            except StaleDataError:
                session.rollback()
                return "conflito"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(update, ("Primeira edição", "Segunda edição")))
    assert sorted(results) == ["conflito", "salva"]
