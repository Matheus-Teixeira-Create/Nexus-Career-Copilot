"""Schemas estritos de status, ações e atividades do Nexus."""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.models.nexus_activity import NexusActivityReason, NexusActivityResult, NexusActivityType
from app.schemas.application_drafts import ApplicationDraftResponse
from app.schemas.jobs import CompatibilityResponse, JobSearchResponse
from app.schemas.personal_data import _StrictPayload


class NexusEmptyRequest(_StrictPayload):
    """Corpo vazio estrito para impedir campos não previstos, como user_id."""


class NexusStatusResponse(_StrictPayload):
    profile_exists: bool
    criteria_exists: bool
    providers_enabled_count: int = Field(ge=0)
    saved_vacancies_count: int = Field(ge=0)
    drafts_count: int = Field(ge=0)
    active_applications_count: int = Field(ge=0)
    last_activity_at: datetime | None
    missing_codes: tuple[NexusActivityReason, ...]


class NexusSearchResponse(_StrictPayload):
    result: NexusActivityResult
    reason_code: NexusActivityReason | None
    search: JobSearchResponse | None


class NexusCompatibilityResponse(_StrictPayload):
    result: NexusActivityResult
    reason_code: NexusActivityReason | None
    compatibility: CompatibilityResponse | None


class NexusDraftResponse(_StrictPayload):
    result: NexusActivityResult
    reason_code: NexusActivityReason | None
    draft: ApplicationDraftResponse | None


class NexusActivityResponse(_StrictPayload):
    id: UUID
    occurred_at: datetime
    activity_type: NexusActivityType
    result: NexusActivityResult
    reason_code: NexusActivityReason | None
    vacancy_id: UUID | None
    draft_id: UUID | None
    items_count: int | None


class NexusActivityListResponse(_StrictPayload):
    items: tuple[NexusActivityResponse, ...]
    offset: int
    limit: int
