"""Modelos de domínio para registro e acompanhamento de candidaturas."""

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from uuid import UUID, uuid4


class ApplicationValidationError(ValueError):
    """Indica dados ou transições inválidas de uma candidatura."""


class ApplicationStatus(str, Enum):
    PREPARING = "preparing"
    READY_TO_SUBMIT = "ready_to_submit"
    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    INTERVIEW = "interview"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    SUBMISSION_ERROR = "submission_error"


class ApplicationEventType(str, Enum):
    CREATED = "created"
    STATUS_CHANGED = "status_changed"
    FIELDS_CHANGED = "fields_changed"


@dataclass(frozen=True, slots=True)
class ApplicationSnapshotItem:
    item_type: str
    position: int
    label: str
    content: str


@dataclass(frozen=True, slots=True)
class ApplicationHistoryEvent:
    id: UUID
    occurred_at: datetime
    event_type: ApplicationEventType
    previous_status: ApplicationStatus | None
    new_status: ApplicationStatus | None
    changed_fields: tuple[str, ...] = ()
    origin: str = "user"

    def __post_init__(self) -> None:
        if not isinstance(self.id, UUID):
            raise ApplicationValidationError("ID do evento inválido.")
        if self.origin != "user":
            raise ApplicationValidationError("A origem do evento deve ser o usuário.")
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None:
            raise ApplicationValidationError("A data do evento deve conter fuso horário.")
        object.__setattr__(self, "occurred_at", self.occurred_at.astimezone(timezone.utc))
        object.__setattr__(self, "event_type", ApplicationEventType(self.event_type))
        if self.previous_status is not None:
            object.__setattr__(self, "previous_status", ApplicationStatus(self.previous_status))
        if self.new_status is not None:
            object.__setattr__(self, "new_status", ApplicationStatus(self.new_status))
        if any(field not in {"notes", "outcome", "platform", "applied_at"}
               for field in self.changed_fields):
            raise ApplicationValidationError("Campo registrado no histórico é inválido.")


@dataclass(frozen=True, slots=True)
class Application:
    user_id: UUID
    vacancy_id: UUID
    vacancy_title: str
    company_name: str | None = None
    draft_id: UUID | None = None
    platform: str | None = None
    status: ApplicationStatus = ApplicationStatus.PREPARING
    applied_at: date | None = None
    notes: str | None = None
    outcome: str | None = None
    version: int = 1
    snapshot: tuple[ApplicationSnapshotItem, ...] = ()
    history: tuple[ApplicationHistoryEvent, ...] = ()
    id: UUID = field(default_factory=uuid4)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, UUID) or not isinstance(self.vacancy_id, UUID):
            raise ApplicationValidationError("IDs de usuário e vaga devem ser UUID.")
        if not isinstance(self.id, UUID) or (
                self.draft_id is not None and not isinstance(self.draft_id, UUID)):
            raise ApplicationValidationError("IDs da candidatura ou do rascunho são inválidos.")
        try:
            object.__setattr__(self, "status", ApplicationStatus(self.status))
        except (ValueError, TypeError):
            raise ApplicationValidationError("Estado da candidatura inválido.") from None
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ApplicationValidationError("A versão deve ser um inteiro positivo.")
        if not isinstance(self.vacancy_title, str) or not self.vacancy_title.strip():
            raise ApplicationValidationError("O título da vaga é obrigatório.")
        object.__setattr__(self, "vacancy_title", self.vacancy_title.strip())
        object.__setattr__(
            self,
            "company_name",
            _optional_text(
                self.company_name,
                "company_name",
                200))
        object.__setattr__(self, "platform", _optional_text(self.platform, "platform", 100))
        object.__setattr__(self, "notes", _optional_text(self.notes, "notes", 10000))
        object.__setattr__(self, "outcome", _optional_text(self.outcome, "outcome", 2000))
        if self.applied_at is not None and (not isinstance(
                self.applied_at, date) or isinstance(self.applied_at, datetime)):
            raise ApplicationValidationError("applied_at deve conter somente uma data.")
        for name in ("created_at", "updated_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ApplicationValidationError(f"{name} deve conter fuso horário.")
            object.__setattr__(self, name, value.astimezone(timezone.utc))
        if any(not isinstance(item, ApplicationSnapshotItem) for item in self.snapshot):
            raise ApplicationValidationError("Snapshot inválido.")
        if any(not isinstance(event, ApplicationHistoryEvent) for event in self.history):
            raise ApplicationValidationError("Histórico inválido.")


def _optional_text(value: str | None, field_name: str, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ApplicationValidationError(f"{field_name} deve ser texto.")
    value = value.strip()
    if not value:
        return None
    if len(value) > limit:
        raise ApplicationValidationError(f"{field_name} excede o limite de {limit} caracteres.")
    return value
