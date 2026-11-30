"""Schemas de vagas públicas, lista pessoal e resultados da busca."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.job_vacancy import RequirementCategory, RequirementImportance
from app.services.compatibility_service import AssessmentStatus


class JobRequirementResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: RequirementCategory
    description: str
    importance: RequirementImportance
    minimum_proficiency: str | None = None
    minimum_years: Decimal | None = None


class JobVacancyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    professional_area: str | None = None
    requirements: list[JobRequirementResponse]
    provider_id: str | None = None
    external_id: str | None = None
    company: str | None = None
    original_url: str | None = None
    description: str | None = None
    location: str | None = None
    work_mode: str | None = None
    seniority: str | None = None
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    published_at: date | None = None
    expires_at: date | None = None
    collected_at: datetime | None = None
    updated_at: datetime | None = None


class SavedVacancyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vacancy_id: UUID
    saved_at: datetime
    vacancy: JobVacancyResponse


class RequirementAssessmentResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: RequirementCategory
    description: str
    importance: RequirementImportance
    status: AssessmentStatus
    explanation: str
    evidence: tuple[str, ...]


class CompatibilityResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: float = Field(ge=0, le=100)
    coverage: float = Field(ge=0, le=100)
    assessments: tuple[RequirementAssessmentResponse, ...]


class JobSearchItemResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vacancy_id: UUID
    vacancy: JobVacancyResponse
    compatibility: CompatibilityResponse


class ProviderFailureResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str
    code: str


class JobSearchResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    message: str
    provider_ids: tuple[str, ...]
    failures: tuple[ProviderFailureResponse, ...]
    items: tuple[JobSearchItemResponse, ...]
