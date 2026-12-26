"""Registro append-only das atividades técnicas de execução de tarefas."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from app.models.task import TaskErrorCode, TaskStatus, TaskValidationError


class TaskActivityType(str, Enum):
    """Tipos fixos de eventos no histórico de uma tarefa."""

    CREATED = "created"
    QUEUED = "queued"
    STARTED = "started"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRY_SCHEDULED = "retry_scheduled"
    PAUSED = "paused"
    RESUMED = "resumed"
    CANCELLED = "cancelled"
    RECOVERED = "recovered"
    AI_SKIPPED = "ai_skipped"
    AI_CALLED = "ai_called"
    AI_FAILED = "ai_failed"
    RATE_LIMITED = "rate_limited"
    DEDUPLICATED = "deduplicated"


ALLOWED_ACTIVITY_METADATA_KEYS: frozenset[str] = frozenset({
    "items_count",
    "backoff_seconds",
    "worker_id",
    "schedule_id",
    "window_date",
    "ai_provider",
    "reason_code",
})


def sanitize_activity_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Permite apenas metadados técnicos escalares, nunca conteúdo pessoal."""
    if not metadata:
        return {}
    if not isinstance(metadata, dict):
        return {}
    clean: dict[str, Any] = {}
    for key, value in metadata.items():
        if key not in ALLOWED_ACTIVITY_METADATA_KEYS:
            continue
        if value is None or isinstance(value, (bool, int)):
            clean[key] = value
        elif isinstance(value, str) and len(value) <= 120:
            clean[key] = value
    return clean


@dataclass(frozen=True, slots=True)
class TaskActivity:
    """Evento imutável de auditoria vinculado a uma tarefa e a um usuário."""

    task_id: UUID
    user_id: UUID
    activity_type: TaskActivityType
    previous_status: TaskStatus | None = None
    new_status: TaskStatus | None = None
    result_code: str | None = None
    error_code: TaskErrorCode | None = None
    attempt_number: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if (
            not isinstance(self.task_id, UUID)
            or not isinstance(self.user_id, UUID)
            or not isinstance(self.id, UUID)
        ):
            raise TaskValidationError("IDs da atividade da tarefa devem ser UUID.")
        object.__setattr__(self, "activity_type", TaskActivityType(self.activity_type))
        if self.previous_status is not None:
            object.__setattr__(self, "previous_status", TaskStatus(self.previous_status))
        if self.new_status is not None:
            object.__setattr__(self, "new_status", TaskStatus(self.new_status))
        if self.error_code is not None:
            object.__setattr__(self, "error_code", TaskErrorCode(self.error_code))
        if self.result_code is not None and len(self.result_code) > 40:
            raise TaskValidationError("result_code excede o limite de 40 caracteres.")
        if (
            isinstance(self.attempt_number, bool)
            or not isinstance(self.attempt_number, int)
            or self.attempt_number < 0
        ):
            raise TaskValidationError("attempt_number deve ser um inteiro não negativo.")
        if (
            not isinstance(self.occurred_at, datetime)
            or self.occurred_at.tzinfo is None
            or self.occurred_at.utcoffset() is None
        ):
            raise TaskValidationError("occurred_at deve conter fuso horário.")
        object.__setattr__(self, "occurred_at", self.occurred_at.astimezone(timezone.utc))
        object.__setattr__(self, "metadata", sanitize_activity_metadata(self.metadata))
