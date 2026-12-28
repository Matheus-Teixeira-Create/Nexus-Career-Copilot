"""Schemas Pydantic da busca inteligente de vagas (Issue #59)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RunIntelligentSearchRequest(_StrictModel):
    use_ai_explanations: bool = True


class FeedbackRequest(_StrictModel):
    sentiment: str = Field(min_length=1, max_length=20)
    reason: str | None = Field(default=None, max_length=300)


class DailyScheduleRequest(_StrictModel):
    timezone: str = Field(default="UTC", min_length=1, max_length=80)
    run_hour: int = Field(default=9, ge=0, le=23)
    run_minute: int = Field(default=0, ge=0, le=59)
    enabled: bool = True


class FeedbackResponse(BaseModel):
    id: UUID
    vacancy_id: UUID
    sentiment: str
    reason: str | None = None
    company: str | None = None
    work_mode: str | None = None
    created_at: datetime
    updated_at: datetime


class FeedbackListResponse(BaseModel):
    items: list[FeedbackResponse]


class IntelligentSearchRunResponse(BaseModel):
    id: UUID
    trigger: str
    status: str
    provider_ids: list[str]
    failures: list[dict[str, str]]
    total_raw: int
    total_unique: int
    deduplicated_count: int
    items: list[dict[str, Any]]
    window_key: str | None = None
    started_at: datetime
    finished_at: datetime
    deduplicated_run: bool = False


class IntelligentSearchRunSummaryResponse(BaseModel):
    id: UUID
    trigger: str
    status: str
    total_raw: int
    total_unique: int
    deduplicated_count: int
    started_at: datetime
    finished_at: datetime


class IntelligentSearchRunListResponse(BaseModel):
    items: list[IntelligentSearchRunSummaryResponse]


class DailyScheduleResponse(BaseModel):
    id: UUID
    timezone: str
    run_hour: int
    run_minute: int
    enabled: bool
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
