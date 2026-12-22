"""Registro mínimo e privado das ações executadas pelo Nexus."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4


class NexusActivityType(str, Enum):
    JOB_SEARCH = "job_search"
    COMPATIBILITY_ANALYSIS = "compatibility_analysis"
    DRAFT_PREPARED = "draft_prepared"


class NexusActivityResult(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    BLOCKED = "blocked"


class NexusActivityReason(str, Enum):
    NO_PROVIDERS_CONFIGURED = "no_providers_configured"
    PROFILE_MISSING = "profile_missing"
    CRITERIA_MISSING = "criteria_missing"
    VACANCY_NOT_FOUND = "vacancy_not_found"
    PROVIDERS_UNAVAILABLE = "providers_unavailable"
    PARTIAL_PROVIDER_FAILURE = "partial_provider_failure"
    DRAFT_PREPARATION_FAILED = "draft_preparation_failed"
    DRAFT_CONFLICT = "draft_conflict"


@dataclass(frozen=True, slots=True)
class NexusActivity:
    user_id: UUID
    activity_type: NexusActivityType
    result: NexusActivityResult
    reason_code: NexusActivityReason | None = None
    vacancy_id: UUID | None = None
    draft_id: UUID | None = None
    items_count: int | None = None
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, UUID) or not isinstance(self.id, UUID):
            raise ValueError("IDs da atividade devem ser UUID.")
        if self.vacancy_id is not None and not isinstance(self.vacancy_id, UUID):
            raise ValueError("vacancy_id deve ser UUID ou None.")
        if self.draft_id is not None and not isinstance(self.draft_id, UUID):
            raise ValueError("draft_id deve ser UUID ou None.")
        object.__setattr__(self, "activity_type", NexusActivityType(self.activity_type))
        object.__setattr__(self, "result", NexusActivityResult(self.result))
        if self.reason_code is not None:
            object.__setattr__(self, "reason_code", NexusActivityReason(self.reason_code))
        if self.items_count is not None and (
            isinstance(
                self.items_count,
                bool) or not isinstance(
                self.items_count,
                int) or self.items_count < 0
        ):
            raise ValueError("items_count deve ser um inteiro não negativo ou None.")
        if not isinstance(self.occurred_at, datetime) or self.occurred_at.tzinfo is None:
            raise ValueError("occurred_at deve conter fuso horário.")
        object.__setattr__(self, "occurred_at", self.occurred_at.astimezone(timezone.utc))
