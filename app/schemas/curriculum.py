"""Schemas Pydantic estritos para criação conversacional de currículo (Issue #38)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CurriculumExperienceItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    organization: str = Field(..., min_length=1, max_length=160)
    role: str = Field(..., min_length=1, max_length=160)
    start_date: str | None = Field(default=None, max_length=32)
    end_date: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=1200)
    is_current: bool = False


class CurriculumEducationItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    institution: str = Field(..., min_length=1, max_length=160)
    degree: str | None = Field(default=None, max_length=120)
    field_of_study: str | None = Field(default=None, max_length=120)
    start_date: str | None = Field(default=None, max_length=32)
    end_date: str | None = Field(default=None, max_length=32)
    description: str | None = Field(default=None, max_length=1200)


class CurriculumLanguageItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=1, max_length=80)
    proficiency: str | None = Field(default=None, max_length=40)


class CurriculumProjectItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=1200)
    url: str | None = Field(default=None, max_length=300)
    start_date: str | None = Field(default=None, max_length=32)
    end_date: str | None = Field(default=None, max_length=32)


class CurriculumCertificationItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(..., min_length=1, max_length=160)
    issuer: str | None = Field(default=None, max_length=160)
    issued_at: str | None = Field(default=None, max_length=32)
    credential_url: str | None = Field(default=None, max_length=300)


class CurriculumLinkItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str | None = Field(default=None, max_length=80)
    url: str = Field(..., min_length=1, max_length=300)


class CurriculumDraftPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    target_role: str | None = Field(default=None, max_length=160)
    name: str | None = Field(default=None, max_length=160)
    location: str | None = Field(default=None, max_length=160)
    professional_summary: str | None = Field(default=None, max_length=2500)
    technical_skills: list[str] = Field(default_factory=list, max_length=40)
    behavioral_skills: list[str] = Field(default_factory=list, max_length=40)
    technologies: list[str] = Field(default_factory=list, max_length=40)
    experiences: list[CurriculumExperienceItem] = Field(default_factory=list, max_length=20)
    education: list[CurriculumEducationItem] = Field(default_factory=list, max_length=20)
    languages: list[CurriculumLanguageItem] = Field(default_factory=list, max_length=20)
    projects: list[CurriculumProjectItem] = Field(default_factory=list, max_length=20)
    certifications: list[CurriculumCertificationItem] = Field(default_factory=list, max_length=20)
    links: list[CurriculumLinkItem] = Field(default_factory=list, max_length=20)
    pending_items: list[str] = Field(default_factory=list, max_length=20)


class CurriculumGapQuestionResponse(BaseModel):
    field: str
    question: str
    reason: str


class CurriculumMessageResponse(BaseModel):
    role: str
    content: str
    created_at: str


class CurriculumConversationResponse(BaseModel):
    id: UUID
    title: str
    version: int
    messages: list[CurriculumMessageResponse]
    draft: CurriculumDraftPayload
    questions: list[CurriculumGapQuestionResponse]
    summary: str | None = None
    ai_status: str | None = None
    ai_available: bool
    ai_provider_used: str | None = None
    ai_model_used: str | None = None
    created_at: datetime
    updated_at: datetime


class CurriculumConversationSummaryResponse(BaseModel):
    id: UUID
    title: str
    version: int
    target_role: str | None = None
    pending_count: int
    messages_count: int
    updated_at: datetime


class CurriculumConversationListResponse(BaseModel):
    items: list[CurriculumConversationSummaryResponse]


class StartCurriculumConversationRequest(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    target_role: str | None = Field(default=None, max_length=160)
    message: str | None = Field(default=None, max_length=2000)


class SendCurriculumMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    expected_version: int | None = Field(default=None, ge=1)


class UpdateCurriculumDraftRequest(BaseModel):
    draft: CurriculumDraftPayload
    expected_version: int | None = Field(default=None, ge=1)


class SaveCurriculumRequest(BaseModel):
    confirm: bool = Field(..., description="Confirmação explícita para gerar nova versão.")
    filename: str | None = Field(default=None, max_length=120)
    target_document_id: UUID | None = None
    expected_version: int | None = Field(default=None, ge=1)


class CurriculumVersionResponse(BaseModel):
    id: UUID
    conversation_id: UUID
    document_id: UUID
    version_number: int
    filename: str
    target_role: str | None = None
    snapshot: dict[str, Any]
    created_at: datetime


class CurriculumVersionListResponse(BaseModel):
    items: list[CurriculumVersionResponse]


class SaveCurriculumResult(BaseModel):
    version: CurriculumVersionResponse
    document_id: UUID
    document_version: int
    filename: str
