"""Schemas estritos para registro e acompanhamento de candidaturas."""

from datetime import date, datetime
from uuid import UUID

from pydantic import Field

from app.models.application import ApplicationStatus
from app.schemas.personal_data import _StrictPayload


class ApplicationCreate(_StrictPayload):
    vacancy_id: UUID
    draft_id: UUID | None = None
    platform: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=10000)


class ApplicationPatch(_StrictPayload):
    version: int = Field(ge=1)
    notes: str | None = Field(default=None, max_length=10000)
    outcome: str | None = Field(default=None, max_length=2000)
    platform: str | None = Field(default=None, max_length=100)


class ApplicationStatusChange(_StrictPayload):
    version: int = Field(ge=1)
    status: ApplicationStatus
    applied_at: date | None = None


class ApplicationCancel(_StrictPayload):
    version: int = Field(ge=1)


class ApplicationSnapshotResponse(_StrictPayload):
    item_type: str
    position: int
    label: str
    content: str


class ApplicationHistoryResponse(_StrictPayload):
    id: UUID
    occurred_at: datetime
    event_type: str
    previous_status: ApplicationStatus | None
    new_status: ApplicationStatus | None
    changed_fields: tuple[str, ...]
    origin: str


class ApplicationResponse(_StrictPayload):
    id: UUID
    vacancy_id: UUID
    draft_id: UUID | None
    vacancy_title: str
    company_name: str | None
    platform: str | None
    status: ApplicationStatus
    applied_at: date | None
    notes: str | None
    outcome: str | None
    version: int
    created_at: datetime
    updated_at: datetime
    snapshot: tuple[ApplicationSnapshotResponse, ...]
    history: tuple[ApplicationHistoryResponse, ...]


class ApplicationListResponse(_StrictPayload):
    items: tuple["ApplicationListItemResponse", ...]
    offset: int
    limit: int


class ApplicationListItemResponse(_StrictPayload):
    id: UUID
    vacancy_id: UUID
    draft_id: UUID | None
    vacancy_title: str
    company_name: str | None
    platform: str | None
    status: ApplicationStatus
    applied_at: date | None
    notes: str | None
    outcome: str | None
    version: int
    created_at: datetime
    updated_at: datetime
