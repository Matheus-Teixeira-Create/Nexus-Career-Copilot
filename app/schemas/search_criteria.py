"""Schemas Pydantic para a API conversacional de critérios de busca (Issue #40)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.search_criteria import MAX_MESSAGE_LENGTH
from app.schemas.jobs import JobSearchResponse


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartConversationRequest(_StrictModel):
    message: str | None = Field(default=None, max_length=MAX_MESSAGE_LENGTH)
    title: str | None = Field(default=None, max_length=200)


class SendConversationMessageRequest(_StrictModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class EditCriterionRequest(_StrictModel):
    key: str = Field(min_length=1, max_length=60)
    value: Any = None
    priority: str = Field(default="flexivel", max_length=20)
    negated: bool = False
    remove: bool = False


class ConversationMessageResponse(BaseModel):
    id: str
    role: str
    content: str
    created_at: str


class CriterionItemResponse(BaseModel):
    key: str
    value: Any
    priority: str
    source: str
    negated: bool = False
    original_text: str | None = None


class ContradictionResponse(BaseModel):
    field: str
    previous_value: str
    new_value: str
    message: str


class ClarificationQuestionResponse(BaseModel):
    field: str
    question: str
    reason: str


class StructuredCriteriaDraftResponse(BaseModel):
    mandatory: dict[str, Any]
    flexible: dict[str, Any]
    company_preferences: list[str]
    negations: dict[str, list[str]]
    profile_reused_fields: list[str]
    contradictions: list[ContradictionResponse]
    clarification_questions: list[ClarificationQuestionResponse]
    items: list[CriterionItemResponse]


class SearchCriteriaSessionResponse(BaseModel):
    id: UUID
    title: str | None
    status: str
    version: int
    messages: list[ConversationMessageResponse]
    draft: StructuredCriteriaDraftResponse
    confirmed_snapshot: dict[str, Any] | None
    ai_status: str | None = None
    ai_available: bool = False
    ai_provider_used: str | None = None
    ai_model_used: str | None = None
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None


class SearchCriteriaSessionSummaryResponse(BaseModel):
    id: UUID
    title: str | None
    status: str
    version: int
    messages_count: int
    mandatory_count: int
    flexible_count: int
    updated_at: datetime
    confirmed_at: datetime | None


class SessionListResponse(BaseModel):
    items: list[SearchCriteriaSessionSummaryResponse]


class ConfirmCriteriaResponse(BaseModel):
    session: SearchCriteriaSessionResponse
    saved_criteria: dict[str, Any]


class SessionSearchResponse(BaseModel):
    session_id: UUID
    used_confirmed_criteria: bool
    search: JobSearchResponse
