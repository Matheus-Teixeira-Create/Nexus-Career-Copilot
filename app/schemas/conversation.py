"""Schemas Pydantic do assistente conversacional e memória de preferências (Issue #58)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.search_criteria import MAX_MESSAGE_LENGTH


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class StartAssistantConversationRequest(_StrictModel):
    message: str | None = Field(default=None, max_length=MAX_MESSAGE_LENGTH)
    title: str | None = Field(default=None, max_length=200)


class SendAssistantMessageRequest(_StrictModel):
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class CreatePreferenceRequest(_StrictModel):
    category: str = Field(min_length=1, max_length=60)
    value: Any = None
    priority: str = Field(default="flexivel", max_length=20)
    negated: bool = False


class UpdatePreferenceRequest(_StrictModel):
    value: Any = None
    priority: str | None = Field(default=None, max_length=20)
    status: str | None = Field(default=None, max_length=30)


class AssistantMessageResponse(BaseModel):
    id: str
    role: str
    content: str
    intent: str | None = None
    created_at: str


class AssistantContradictionResponse(BaseModel):
    category: str
    previous_value: str
    new_value: str
    message: str


class AssistantQuestionResponse(BaseModel):
    category: str
    question: str
    reason: str


class UserPreferenceResponse(BaseModel):
    id: UUID
    category: str
    value: Any
    priority: str
    source: str
    status: str
    confidence: float
    negated: bool
    version: int
    created_at: datetime
    updated_at: datetime


class UnderstandingSummaryResponse(BaseModel):
    mandatory: list[dict[str, Any]]
    flexible: list[dict[str, Any]]
    pending_confirmation: list[dict[str, Any]]
    profile_reused_categories: list[str]
    total_active: int
    total_pending: int


class PreferenceListResponse(BaseModel):
    items: list[UserPreferenceResponse]
    summary: UnderstandingSummaryResponse


class AssistantConversationResponse(BaseModel):
    id: UUID
    title: str
    version: int
    messages: list[AssistantMessageResponse]
    summary: str | None = None
    detected_intent: str | None = None
    contradictions: list[AssistantContradictionResponse]
    questions: list[AssistantQuestionResponse]
    synced_criteria_fields: list[str]
    ai_status: str | None = None
    ai_available: bool = False
    ai_provider_used: str | None = None
    ai_model_used: str | None = None
    created_at: datetime
    updated_at: datetime


class AssistantConversationSummaryResponse(BaseModel):
    id: UUID
    title: str
    version: int
    messages_count: int
    detected_intent: str | None = None
    updated_at: datetime


class AssistantConversationListResponse(BaseModel):
    items: list[AssistantConversationSummaryResponse]


class AssistantSummaryEndpointResponse(BaseModel):
    conversation_id: UUID
    detected_intent: str | None = None
    conversation_summary: str | None = None
    contradictions: list[AssistantContradictionResponse]
    questions: list[AssistantQuestionResponse]
    memory: UnderstandingSummaryResponse


class SyncCriteriaResponse(BaseModel):
    synced_fields: list[str]
    saved_criteria: dict[str, Any]
