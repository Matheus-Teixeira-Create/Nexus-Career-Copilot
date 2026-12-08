"""Schemas estritos para rascunhos de candidatura."""

from uuid import UUID
from datetime import datetime

from pydantic import Field

from app.schemas.personal_data import _StrictPayload


class ApplicationDraftCreate(_StrictPayload):
    vacancy_id: UUID


class DraftItemEdit(_StrictPayload):
    item_id: UUID
    content: str = Field(min_length=1, max_length=30000)


class ApplicationDraftPatch(_StrictPayload):
    expected_version: int = Field(ge=1)
    edits: list[DraftItemEdit] = Field(default_factory=list, max_length=100)
    resolve_pending: list[UUID] = Field(default_factory=list, max_length=100)


class DraftItemResponse(_StrictPayload):
    id: UUID
    item_type: str
    position: int
    label: str
    content: str
    sources: list[str]
    user_edited: bool


class DraftPendingResponse(_StrictPayload):
    id: UUID
    key: str
    description: str
    resolved: bool


class ApplicationDraftResponse(_StrictPayload):
    id: UUID
    vacancy_id: UUID
    version: int
    created_at: datetime
    updated_at: datetime
    items: list[DraftItemResponse]
    pending: list[DraftPendingResponse]
