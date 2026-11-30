"""Representação de uma vaga salva na lista pessoal do usuário."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.models.job_vacancy import JobVacancy


@dataclass(frozen=True, slots=True)
class SavedJob:
    """Uma vaga pública associada à lista privada de um usuário."""

    vacancy_id: UUID
    saved_at: datetime
    vacancy: JobVacancy
