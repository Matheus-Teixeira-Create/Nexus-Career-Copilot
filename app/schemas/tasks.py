"""Schemas estritos para tarefas persistentes, histórico e agendamentos."""

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from app.models.task import TaskErrorCode, TaskStatus, TaskType
from app.models.task_activity import TaskActivityType
from app.schemas.personal_data import _StrictPayload


class TaskCreateRequest(_StrictPayload):
    task_type: TaskType
    payload: dict[str, Any] = Field(default_factory=dict)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=160)
    max_attempts: int | None = Field(default=None, ge=1, le=10)
    approved_by_user: bool = False
    requires_ai: bool | None = None


class TaskResponse(_StrictPayload):
    id: UUID
    task_type: TaskType
    status: TaskStatus
    idempotency_key: str | None
    payload: dict[str, Any]
    result_summary: dict[str, Any] | None
    error_code: TaskErrorCode | None
    attempt_count: int = Field(ge=0)
    max_attempts: int = Field(ge=1)
    next_run_at: datetime | None
    lease_expires_at: datetime | None
    approved_by_user: bool
    requires_ai: bool
    ai_calls_count: int = Field(ge=0)
    version: int = Field(ge=1)
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime


class TaskListResponse(_StrictPayload):
    items: tuple[TaskResponse, ...]
    offset: int
    limit: int


class TaskActivityResponse(_StrictPayload):
    id: UUID
    task_id: UUID
    activity_type: TaskActivityType
    previous_status: TaskStatus | None
    new_status: TaskStatus | None
    result_code: str | None
    error_code: TaskErrorCode | None
    attempt_number: int = Field(ge=0)
    metadata: dict[str, Any]
    occurred_at: datetime


class TaskActivityListResponse(_StrictPayload):
    items: tuple[TaskActivityResponse, ...]
    offset: int
    limit: int


class TaskScheduleUpsertRequest(_StrictPayload):
    timezone: str = Field(default="UTC", min_length=1, max_length=64)
    run_hour: int = Field(default=9, ge=0, le=23)
    run_minute: int = Field(default=0, ge=0, le=59)
    enabled: bool = True


class TaskScheduleResponse(_StrictPayload):
    id: UUID
    task_type: TaskType
    timezone: str
    run_hour: int
    run_minute: int
    enabled: bool
    last_window_key: str | None
    last_run_at: datetime | None
    next_run_at: datetime
    created_at: datetime
    updated_at: datetime


class TaskScheduleListResponse(_StrictPayload):
    items: tuple[TaskScheduleResponse, ...]
