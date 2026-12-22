"""Testes optativos de concorrência PostgreSQL para rascunhos."""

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
from app.models.application_draft import ApplicationDraft, DraftItem
from app.models.job_vacancy import JobVacancy
from app.repositories.application_draft_repository import ApplicationDraftRepository
from app.repositories.job_vacancy_repository import JobVacancyRepository


_POSTGRESQL_URL = os.getenv("TEST_POSTGRESQL_URL")
pytestmark = pytest.mark.skipif(
    not _POSTGRESQL_URL,
    reason="Defina TEST_POSTGRESQL_URL para executar este teste real em PostgreSQL.",
)


@pytest.fixture
def postgresql_draft_factory():
    assert _POSTGRESQL_URL is not None
    engine = create_database_engine(_POSTGRESQL_URL, pool_pre_ping=True)
    if engine.dialect.name != "postgresql":
        engine.dispose()
        pytest.fail("TEST_POSTGRESQL_URL deve apontar para PostgreSQL.")
    schema = f"issue24_{uuid4().hex}"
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


def test_postgresql_rejects_stale_simultaneous_draft_updates(postgresql_draft_factory) -> None:
    factory = postgresql_draft_factory
    user_id = uuid4()
    with factory.begin() as setup:
        setup.add(UserORM(id=user_id))
        vacancy_id = JobVacancyRepository().create(setup, JobVacancy("Vaga de teste"))
        initial = ApplicationDraft(
            user_id=user_id,
            vacancy_id=vacancy_id,
            items=(DraftItem("answer", 0, "Localização", "Campinas", ("profile.location",)),),
        )
        ApplicationDraftRepository().save(setup, initial)
        draft_id = initial.id

    barrier = Barrier(2)

    def update(content: str) -> str:
        with factory() as session:
            repository = ApplicationDraftRepository()
            current = repository.get_by_id(session, user_id, draft_id)
            assert current is not None
            barrier.wait(timeout=15)
            edited = current.items[0].edited(content)
            replacement = ApplicationDraft(
                id=current.id,
                user_id=current.user_id,
                vacancy_id=current.vacancy_id,
                version=current.version,
                created_at=current.created_at,
                items=(edited,),
                pending=current.pending,
            )
            try:
                repository.save(session, replacement)
                session.commit()
                return "salvo"
            except StaleDataError:
                session.rollback()
                return "conflito"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(update, ("Campinas", "São Paulo")))
    assert sorted(outcomes) == ["conflito", "salvo"]


def test_postgresql_unique_user_vacancy_rejects_concurrent_draft_creation(
        postgresql_draft_factory) -> None:
    factory = postgresql_draft_factory
    user_id = uuid4()
    with factory.begin() as setup:
        setup.add(UserORM(id=user_id))
        vacancy_id = JobVacancyRepository().create(setup, JobVacancy("Vaga de teste"))

    barrier = Barrier(2)

    def create() -> str:
        with factory() as session:
            assert (
                ApplicationDraftRepository().get_by_user_vacancy(session, user_id, vacancy_id)
                is None
            )
            barrier.wait(timeout=15)
            try:
                ApplicationDraftRepository().save(
                    session,
                    ApplicationDraft(
                        user_id=user_id,
                        vacancy_id=vacancy_id,
                        items=(DraftItem("answer", 0, "Localização",
                               "Campinas", ("profile.location",)),),
                    ),
                )
                session.commit()
                return "criado"
            except IntegrityError:
                session.rollback()
                return "conflito"

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _: create(), range(2)))
    assert sorted(outcomes) == ["conflito", "criado"]
