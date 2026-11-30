"""Persistência da lista pessoal de vagas salvas, sempre filtrada por usuário."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload

from app.db.models import JobVacancyORM, SavedJobORM
from app.models.job_vacancy import JobRequirement, JobVacancy
from app.models.saved_job import SavedJob


class VacancyNotFoundError(LookupError):
    """Indica que a vaga solicitada não existe no catálogo compartilhado."""


class SavedJobRepository:
    """Cria, consulta e remove associações pessoais usuário-vaga."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório para acessar a lista pessoal.")

    def save(self, session: Session, user_id: UUID, vacancy_id: UUID) -> SavedJob:
        self._validate_user_id(user_id)
        vacancy_row = session.get(JobVacancyORM, vacancy_id)
        if vacancy_row is None:
            raise VacancyNotFoundError

        association = session.scalar(
            select(SavedJobORM).where(
                SavedJobORM.user_id == user_id,
                SavedJobORM.vacancy_id == vacancy_id,
            )
        )
        if association is None:
            association = SavedJobORM(user_id=user_id, vacancy_id=vacancy_id)
            session.add(association)
            session.flush()
        return SavedJob(
            vacancy_id=vacancy_id,
            saved_at=self._as_utc(association.saved_at),
            vacancy=self._to_domain(vacancy_row),
        )

    def list_by_user_id(self, session: Session, user_id: UUID) -> tuple[SavedJob, ...]:
        self._validate_user_id(user_id)
        rows = session.scalars(
            select(SavedJobORM)
            .options(joinedload(SavedJobORM.vacancy).joinedload(JobVacancyORM.requirements))
            .where(SavedJobORM.user_id == user_id)
            .order_by(SavedJobORM.saved_at.desc(), SavedJobORM.id.desc())
        ).unique().all()
        return tuple(
            SavedJob(
                vacancy_id=row.vacancy_id,
                saved_at=SavedJobRepository._as_utc(row.saved_at),
                vacancy=self._to_domain(row.vacancy),
            )
            for row in rows
        )

    def remove(self, session: Session, user_id: UUID, vacancy_id: UUID) -> bool:
        self._validate_user_id(user_id)
        result = session.execute(
            delete(SavedJobORM).where(
                SavedJobORM.user_id == user_id,
                SavedJobORM.vacancy_id == vacancy_id,
            )
        )
        return bool(result.rowcount)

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
            collected_at=SavedJobRepository._optional_as_utc(row.collected_at),
            updated_at=SavedJobRepository._optional_as_utc(row.updated_at),
        )

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        """Normaliza timestamps retornados por SQLite e PostgreSQL para UTC."""
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _optional_as_utc(value: datetime | None) -> datetime | None:
        return SavedJobRepository._as_utc(value) if value is not None else None
