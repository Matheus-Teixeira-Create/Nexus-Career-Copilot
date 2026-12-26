"""Modelos de domínio, máquina de estados e validação de tarefas do agente."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4


class TaskValidationError(ValueError):
    """Indica dados ou parâmetros inválidos para uma tarefa do agente."""


class InvalidTaskTransitionError(ValueError):
    """Indica uma transição de estado não permitida."""


class TaskAuthorizationError(PermissionError):
    """Indica tentativa de execução sem aprovação explícita ou permissão."""


class TaskStatus(str, Enum):
    """Estados persistentes suportados pela máquina de estados do agente."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    PAUSED = "paused"
    CANCELLED = "cancelled"


class TaskType(str, Enum):
    """Tipos de tarefas autorizadas para execução pelo Nexus Agent."""

    JOB_SEARCH = "job_search"
    COMPATIBILITY_CHECK = "compatibility_check"
    DRAFT_PREPARATION = "draft_preparation"
    AI_SUMMARY = "ai_summary"
    MAINTENANCE = "maintenance"


class TaskErrorCode(str, Enum):
    """Códigos fixos de erro técnico (sem texto livre nem dados pessoais)."""

    HANDLER_NOT_FOUND = "handler_not_found"
    INVALID_PAYLOAD = "invalid_payload"
    SENSITIVE_ACTION_NOT_APPROVED = "sensitive_action_not_approved"
    PROVIDERS_UNAVAILABLE = "providers_unavailable"
    NO_PROVIDERS_CONFIGURED = "no_providers_configured"
    CRITERIA_MISSING = "criteria_missing"
    PROFILE_MISSING = "profile_missing"
    VACANCY_NOT_FOUND = "vacancy_not_found"
    DRAFT_PREPARATION_FAILED = "draft_preparation_failed"
    DRAFT_CONFLICT = "draft_conflict"
    AI_PROVIDER_NOT_CONFIGURED = "ai_provider_not_configured"
    AI_PROVIDER_UNAVAILABLE = "ai_provider_unavailable"
    AI_CALL_LIMIT_EXCEEDED = "ai_call_limit_exceeded"
    RATE_LIMIT_EXCEEDED = "rate_limit_exceeded"
    MAX_ATTEMPTS_EXCEEDED = "max_attempts_exceeded"
    LEASE_EXPIRED = "lease_expired"
    DATABASE_UNAVAILABLE = "database_unavailable"
    INTERNAL_ERROR = "internal_error"


# Ações externas ou sensíveis exigem aprovação explícita do usuário.
SENSITIVE_TASK_TYPES: frozenset[TaskType] = frozenset({TaskType.AI_SUMMARY})

ALLOWED_TASK_TRANSITIONS: dict[TaskStatus, frozenset[TaskStatus]] = {
    TaskStatus.PENDING: frozenset({
        TaskStatus.RUNNING,
        TaskStatus.PAUSED,
        TaskStatus.CANCELLED,
        TaskStatus.FAILED,
    }),
    TaskStatus.RUNNING: frozenset({
        TaskStatus.COMPLETED,
        TaskStatus.FAILED,
        TaskStatus.PENDING,  # retry ou recuperação após interrupção
        TaskStatus.PAUSED,
        TaskStatus.CANCELLED,
    }),
    TaskStatus.PAUSED: frozenset({
        TaskStatus.PENDING,
        TaskStatus.CANCELLED,
    }),
    TaskStatus.COMPLETED: frozenset(),
    TaskStatus.FAILED: frozenset(),
    TaskStatus.CANCELLED: frozenset(),
}

ALLOWED_PAYLOAD_KEYS: frozenset[str] = frozenset({
    "vacancy_id",
    "schedule_id",
    "window_date",
    "trigger",
    "contents",
})

# Limite máximo de caracteres para o campo "contents" de tarefas AI_SUMMARY.
MAX_CONTENTS_LENGTH = 4000

ALLOWED_RESULT_KEYS: frozenset[str] = frozenset({
    "items_count",
    "status_code",
    "reason_code",
    "draft_id",
    "vacancy_id",
    "ai_used",
    "ai_provider",
    "recovered_count",
    "dispatched_count",
})


def can_transition(current: TaskStatus, target: TaskStatus) -> bool:
    """Retorna True se a transição de estado for permitida."""
    return target in ALLOWED_TASK_TRANSITIONS.get(current, frozenset())


def validate_task_transition(current: TaskStatus, target: TaskStatus) -> None:
    """Valida a transição entre estados e lança erro descritivo se inválida."""
    if not can_transition(current, target):
        raise InvalidTaskTransitionError(
            f"Transição inválida de '{current.value}' para '{target.value}'."
        )


def _is_safe_scalar(value: Any) -> bool:
    if value is None or isinstance(value, (bool, int)):
        return True
    if isinstance(value, str):
        return len(value) <= 120
    return False


def _validate_contents(value: Any) -> None:
    """Valida o campo ``contents``: string não vazia dentro do limite de tamanho."""
    if value is None:
        return
    if not isinstance(value, str):
        raise TaskValidationError("contents deve ser uma string.")
    stripped = value.strip()
    if not stripped:
        raise TaskValidationError("contents não pode ficar vazio.")
    if len(stripped) > MAX_CONTENTS_LENGTH:
        raise TaskValidationError(
            f"contents excede o limite de {MAX_CONTENTS_LENGTH} caracteres."
        )


def sanitize_task_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Permite apenas referências técnicas seguras; rejeita dados pessoais/prompts."""
    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise TaskValidationError("O payload da tarefa deve ser um objeto JSON.")
    unknown = set(payload.keys()) - ALLOWED_PAYLOAD_KEYS
    if unknown:
        keys = ", ".join(sorted(unknown))
        raise TaskValidationError(f"Chaves não permitidas no payload da tarefa: {keys}.")
    sanitized: dict[str, Any] = {}
    for key, value in payload.items():
        if key == "contents":
            _validate_contents(value)
            if value is not None:
                sanitized[key] = value
            continue
        if not _is_safe_scalar(value):
            raise TaskValidationError(f"Valor inválido para a chave '{key}' no payload.")
        if value is not None:
            sanitized[key] = value
    return sanitized


def sanitize_result_summary(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    """Filtra o resumo técnico do resultado para nunca persistir conteúdo sensível."""
    if summary is None:
        return None
    if not isinstance(summary, dict):
        return None
    return {
        key: value
        for key, value in summary.items()
        if key in ALLOWED_RESULT_KEYS and _is_safe_scalar(value)
    }


def _ensure_utc(value: datetime | None, field_name: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise TaskValidationError(f"{field_name} deve conter fuso horário.")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class AgentTask:
    """Representação de domínio de uma tarefa persistente do Nexus Agent."""

    user_id: UUID
    task_type: TaskType
    status: TaskStatus = TaskStatus.PENDING
    idempotency_key: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)
    result_summary: dict[str, Any] | None = None
    error_code: TaskErrorCode | None = None
    attempt_count: int = 0
    max_attempts: int = 3
    next_run_at: datetime | None = None
    lease_expires_at: datetime | None = None
    worker_id: str | None = None
    approved_by_user: bool = False
    requires_ai: bool = False
    ai_calls_count: int = 0
    version: int = 1
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: datetime | None = None
    completed_at: datetime | None = None
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, UUID) or not isinstance(self.id, UUID):
            raise TaskValidationError("IDs de tarefa e usuário devem ser UUID.")
        object.__setattr__(self, "task_type", TaskType(self.task_type))
        object.__setattr__(self, "status", TaskStatus(self.status))
        if self.error_code is not None:
            object.__setattr__(self, "error_code", TaskErrorCode(self.error_code))
        if self.idempotency_key is not None:
            cleaned = self.idempotency_key.strip()
            if not cleaned or len(cleaned) > 160:
                raise TaskValidationError(
                    "idempotency_key deve ter entre 1 e 160 caracteres."
                )
            object.__setattr__(self, "idempotency_key", cleaned)
        object.__setattr__(self, "payload", sanitize_task_payload(self.payload))
        object.__setattr__(
            self, "result_summary", sanitize_result_summary(self.result_summary)
        )
        if (
            isinstance(self.attempt_count, bool)
            or not isinstance(self.attempt_count, int)
            or self.attempt_count < 0
        ):
            raise TaskValidationError("attempt_count deve ser um inteiro não negativo.")
        if (
            isinstance(self.max_attempts, bool)
            or not isinstance(self.max_attempts, int)
            or not 1 <= self.max_attempts <= 10
        ):
            raise TaskValidationError("max_attempts deve estar entre 1 e 10.")
        if (
            isinstance(self.ai_calls_count, bool)
            or not isinstance(self.ai_calls_count, int)
            or self.ai_calls_count < 0
        ):
            raise TaskValidationError("ai_calls_count deve ser um inteiro não negativo.")
        if (
            isinstance(self.version, bool)
            or not isinstance(self.version, int)
            or self.version < 1
        ):
            raise TaskValidationError("version deve ser um inteiro positivo.")
        if self.worker_id is not None and len(self.worker_id) > 80:
            raise TaskValidationError("worker_id excede o limite de 80 caracteres.")
        object.__setattr__(self, "created_at", _ensure_utc(self.created_at, "created_at"))
        object.__setattr__(self, "updated_at", _ensure_utc(self.updated_at, "updated_at"))
        object.__setattr__(self, "started_at", _ensure_utc(self.started_at, "started_at"))
        object.__setattr__(
            self, "completed_at", _ensure_utc(self.completed_at, "completed_at")
        )
        object.__setattr__(
            self, "next_run_at", _ensure_utc(self.next_run_at, "next_run_at")
        )
        object.__setattr__(
            self,
            "lease_expires_at",
            _ensure_utc(self.lease_expires_at, "lease_expires_at"),
        )
