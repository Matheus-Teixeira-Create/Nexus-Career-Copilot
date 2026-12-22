"""Persistência e deduplicação do catálogo compartilhado de vagas."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import JobRequirementORM, JobVacancyORM
from app.models.job_vacancy import JobRequirement, JobVacancy


class AmbiguousVacancyIdentityError(ValueError):
    """A URL corresponde a mais de uma vaga e não permite uma mesclagem segura."""


class VacancyHasApplicationDraftsError(ValueError):
    """A exclusão foi bloqueada por rascunho ou candidatura vinculada."""


class JobVacancyRepository:
    """Converte vagas entre domínio e ORM e protege a identidade do catálogo."""

    def create(self, session: Session, vacancy: JobVacancy) -> UUID:
        if not isinstance(vacancy, JobVacancy):
            raise TypeError("vacancy deve ser JobVacancy.")
        row = self._from_domain(vacancy)
        session.add(row)
        session.flush()
        return row.id

    def upsert(self, session: Session, vacancy: JobVacancy) -> tuple[UUID, JobVacancy, bool]:
        """Insere ou atualiza uma vaga; retorna id, domínio persistido e indicador de criação.

        A identidade forte é provedor + identificador externo. URLs canônicas
        são fallback apenas quando pelo menos um desses dados não está disponível.
        Duas identidades fortes diferentes não são fundidas só por compartilhar URL.
        """
        if not isinstance(vacancy, JobVacancy):
            raise TypeError("vacancy deve ser JobVacancy.")
        row = self._find_existing(session, vacancy)
        if row is not None:
            self._merge(session, row, vacancy)
            session.flush()
            return row.id, self._to_domain(row), False

        row = self._from_domain(vacancy, record_collection=True)
        try:
            # O savepoint permite recuperar uma corrida de unicidade sem
            # invalidar a transação maior da busca.
            with session.begin_nested():
                session.add(row)
                session.flush()
        except IntegrityError:
            row = self._find_existing(session, vacancy)
            if row is None:
                raise
            self._merge(session, row, vacancy)
            session.flush()
            return row.id, self._to_domain(row), False
        return row.id, self._to_domain(row), True

    def get_by_id(self, session: Session, vacancy_id: UUID) -> JobVacancy | None:
        row = session.get(JobVacancyORM, vacancy_id)
        return self._to_domain(row) if row else None

    def list_all(self, session: Session) -> tuple[tuple[UUID, JobVacancy], ...]:
        rows = session.scalars(select(JobVacancyORM).order_by(JobVacancyORM.title)).all()
        return tuple((row.id, self._to_domain(row)) for row in rows)

    def delete(self, session: Session, vacancy_id: UUID) -> bool:
        row = session.get(JobVacancyORM, vacancy_id)
        if row is None:
            return False
        session.delete(row)
        try:
            session.flush()
        except IntegrityError as error:
            original = getattr(error, "orig", None)
            message = str(original or "").casefold()
            sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
            constraint = str(
                getattr(
                    getattr(
                        original,
                        "diag",
                        None),
                    "constraint_name",
                    "")).casefold()
            is_restricted_reference = (
                "foreign key constraint failed" in message
                or (
                    sqlstate == "23503"
                    and any(name in constraint for name in ("application_drafts", "applications"))
                )
            )
            if not is_restricted_reference:
                raise
            session.rollback()
            raise VacancyHasApplicationDraftsError(
                ("A vaga não pode ser excluída enquanto houver rascunhos de "
                 "candidatura ou candidaturas vinculados.")
            ) from None
        return True

    def _find_existing(self, session: Session, vacancy: JobVacancy) -> JobVacancyORM | None:
        if vacancy.provider_id is not None and vacancy.external_id is not None:
            row = session.scalar(
                select(JobVacancyORM).where(
                    JobVacancyORM.provider_id == vacancy.provider_id,
                    JobVacancyORM.external_id == vacancy.external_id,
                ).limit(1)
            )
            if row is not None:
                return row
        canonical_url = vacancy.canonical_url
        if canonical_url is not None:
            statement = select(JobVacancyORM).where(
                JobVacancyORM.canonical_url == canonical_url
            )
            if vacancy.provider_id is not None:
                # Uma fonte conhecida não se mescla a outra fonte. Para uma
                # identidade forte, só aceitamos fallback para registros sem
                # identidade completa; IDs fortes diferentes permanecem distintos.
                statement = statement.where(
                    or_(
                        JobVacancyORM.provider_id == vacancy.provider_id,
                        JobVacancyORM.provider_id.is_(None),
                    )
                )
                if vacancy.external_id is not None:
                    statement = statement.where(
                        or_(
                            JobVacancyORM.provider_id.is_(None),
                            JobVacancyORM.external_id.is_(None),
                        )
                    )
            candidates = session.scalars(statement.limit(2)).all()
            if len(candidates) > 1:
                raise AmbiguousVacancyIdentityError(
                    "A URL canônica corresponde a mais de uma identidade de vaga."
                )
            return candidates[0] if candidates else None
        return None

    @classmethod
    def _from_domain(
        cls, vacancy: JobVacancy, *, record_collection: bool = False
    ) -> JobVacancyORM:
        now = datetime.now(timezone.utc)
        return JobVacancyORM(
            title=vacancy.title,
            professional_area=vacancy.professional_area,
            provider_id=vacancy.provider_id,
            external_id=vacancy.external_id,
            company=vacancy.company,
            original_url=vacancy.original_url,
            canonical_url=vacancy.canonical_url,
            description=vacancy.description,
            location=vacancy.location,
            work_mode=vacancy.work_mode.value if vacancy.work_mode else None,
            seniority=vacancy.seniority,
            salary_min=vacancy.salary_min,
            salary_max=vacancy.salary_max,
            salary_currency=vacancy.salary_currency,
            published_at=vacancy.published_at,
            expires_at=vacancy.expires_at,
            collected_at=vacancy.collected_at or (now if record_collection else None),
            updated_at=vacancy.updated_at or (now if record_collection else None),
            requirements=cls._requirements(vacancy),
        )

    @classmethod
    def _merge(cls, session: Session, row: JobVacancyORM, vacancy: JobVacancy) -> None:
        # Ausência de um campo na atualização não apaga informação previamente
        # coletada. Datas de coleta/atualização são controladas pelo catálogo.
        for field in (
            "professional_area",
            "company",
            "original_url",
            "description",
            "location",
            "seniority",
            "salary_min",
            "salary_max",
            "salary_currency",
            "published_at",
            "expires_at",
        ):
            value = getattr(vacancy, field)
            if value is not None:
                setattr(row, field, value)
        if vacancy.provider_id is not None and vacancy.external_id is not None:
            row.provider_id = vacancy.provider_id
            row.external_id = vacancy.external_id
        else:
            # Uma atualização parcial nunca pode associar o ID externo de uma
            # fonte ao provider_id de outra identidade já forte.
            if row.provider_id is None and vacancy.provider_id is not None:
                row.provider_id = vacancy.provider_id
            if row.external_id is None and vacancy.external_id is not None:
                row.external_id = vacancy.external_id
        if row.salary_min is not None and row.salary_max is not None:
            if row.salary_min > row.salary_max:
                # Remove o limite antigo que conflita com a nova faixa fornecida.
                if vacancy.salary_min is not None and vacancy.salary_max is None:
                    row.salary_max = None
                elif vacancy.salary_max is not None and vacancy.salary_min is None:
                    row.salary_min = None
        row.title = vacancy.title
        row.work_mode = vacancy.work_mode.value if vacancy.work_mode else row.work_mode
        row.canonical_url = vacancy.canonical_url or row.canonical_url
        row.collected_at = vacancy.collected_at or datetime.now(timezone.utc)
        row.updated_at = datetime.now(timezone.utc)
        if vacancy.requirements:
            row.requirements.clear()
            # Exclui itens antigos antes de gravar a nova versão no mesmo vínculo.
            session.flush()
            row.requirements = cls._requirements(vacancy)

    @staticmethod
    def _requirements(vacancy: JobVacancy) -> list[JobRequirementORM]:
        return [
            JobRequirementORM(
                category=item.category.value,
                description=item.description,
                importance=item.importance.value,
                minimum_proficiency=(
                    item.minimum_proficiency.value if item.minimum_proficiency else None
                ),
                minimum_years=item.minimum_years,
                position=index,
            )
            for index, item in enumerate(vacancy.requirements)
        ]

    @staticmethod
    def _to_domain(row: JobVacancyORM) -> JobVacancy:
        return JobVacancy(
            title=row.title,
            professional_area=row.professional_area,
            requirements=tuple(
                JobRequirement(
                    category=item.category,
                    description=item.description,
                    importance=item.importance,
                    minimum_proficiency=item.minimum_proficiency,
                    minimum_years=item.minimum_years,
                )
                for item in row.requirements
            ),
            provider_id=row.provider_id,
            external_id=row.external_id,
            company=row.company,
            original_url=row.original_url,
            description=row.description,
            location=row.location,
            work_mode=row.work_mode,
            seniority=row.seniority,
            salary_min=row.salary_min,
            salary_max=row.salary_max,
            salary_currency=row.salary_currency,
            published_at=row.published_at,
            expires_at=row.expires_at,
            collected_at=JobVacancyRepository._database_timestamp(row.collected_at),
            updated_at=JobVacancyRepository._database_timestamp(row.updated_at),
        )

    @staticmethod
    def _database_timestamp(value: datetime | None) -> datetime | None:
        # SQLite descarta tzinfo em DateTime(timezone=True); persistimos UTC e
        # restauramos o fuso explicitamente na fronteira do repositório.
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
