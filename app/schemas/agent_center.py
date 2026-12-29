"""Schemas Pydantic para Agent Center, aprovações e autonomia (Issue #60)."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateApprovalRequest(_StrictModel):
    action_type: str = Field(min_length=1, max_length=50)
    summary: str = Field(min_length=1, max_length=240)
    metadata: dict[str, Any] | None = None
    idempotency_key: str | None = Field(default=None, max_length=160)


class ApprovalDecisionRequest(_StrictModel):
    note: str | None = Field(default=None, max_length=300)


class ApprovalResponse(BaseModel):
    id: UUID
    action_type: str
    status: str
    summary: str
    metadata: dict[str, Any]
    decision_note: str | None = None
    decided_by_user_id: UUID | None = None
    decided_at: datetime | None = None
    executed_at: datetime | None = None
    version: int
    created_at: datetime
    updated_at: datetime


class ApprovalListResponse(BaseModel):
    items: list[ApprovalResponse]


class AutonomyConfigUpdateRequest(_StrictModel):
    auto_job_search: bool | None = None
    auto_compatibility_analysis: bool | None = None
    auto_draft_preparation: bool | None = None
    require_approval_for_external_actions: bool | None = None


class AutonomyConfigResponse(BaseModel):
    auto_job_search: bool
    auto_compatibility_analysis: bool
    auto_draft_preparation: bool
    require_approval_for_external_actions: bool
    updated_at: datetime
