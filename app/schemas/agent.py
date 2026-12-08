"""Schemas estritos de status, ações e atividades do agente."""

from datetime import datetime
from uuid import UUID

from pydantic import Field

from app.models.agent_activity import AgentActivityReason, AgentActivityResult, AgentActivityType
from app.schemas.application_drafts import ApplicationDraftResponse
from app.schemas.jobs import CompatibilityResponse, JobSearchResponse
from app.schemas.personal_data import _StrictPayload


class AgentEmptyRequest(_StrictPayload):
    """Corpo vazio estrito para impedir campos não previstos, como user_id."""


class AgentStatusResponse(_StrictPayload):
    profile_exists: bool
    criteria_exists: bool
    providers_enabled_count: int = Field(ge=0)
    saved_vacancies_count: int = Field(ge=0)
    drafts_count: int = Field(ge=0)
    active_applications_count: int = Field(ge=0)
    last_activity_at: datetime | None
    missing_codes: tuple[AgentActivityReason, ...]


class AgentSearchResponse(_StrictPayload):
    result: AgentActivityResult
    reason_code: AgentActivityReason | None
    search: JobSearchResponse | None


class AgentCompatibilityResponse(_StrictPayload):
    result: AgentActivityResult
    reason_code: AgentActivityReason | None
    compatibility: CompatibilityResponse | None


class AgentDraftResponse(_StrictPayload):
    result: AgentActivityResult
    reason_code: AgentActivityReason | None
    draft: ApplicationDraftResponse | None


class AgentActivityResponse(_StrictPayload):
    id: UUID
    occurred_at: datetime
    activity_type: AgentActivityType
    result: AgentActivityResult
    reason_code: AgentActivityReason | None
    vacancy_id: UUID | None
    draft_id: UUID | None
    items_count: int | None


class AgentActivityListResponse(_StrictPayload):
    items: tuple[AgentActivityResponse, ...]
    offset: int
    limit: int
