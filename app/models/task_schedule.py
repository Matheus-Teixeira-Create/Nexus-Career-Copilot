"""Modelo de domínio e cálculo de janela com fuso horário para agendamentos."""

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.models.task import TaskType, TaskValidationError


def validate_timezone_name(tz_name: str) -> str:
    """Valida um identificador IANA de fuso horário."""
    if not isinstance(tz_name, str) or not tz_name.strip():
        raise TaskValidationError("O fuso horário deve ser informado.")
    cleaned = tz_name.strip()
    if len(cleaned) > 64:
        raise TaskValidationError("O fuso horário excede o limite de 64 caracteres.")
    try:
        ZoneInfo(cleaned)
    except ZoneInfoNotFoundError:
        raise TaskValidationError(f"Fuso horário inválido: '{cleaned}'.") from None
    return cleaned


def compute_next_run_at(
    reference_utc: datetime,
    tz_name: str,
    run_hour: int,
    run_minute: int,
    *,
    strictly_after: bool = True,
) -> datetime:
    """Calcula o próximo instante de execução em UTC respeitando o fuso horário."""
    if reference_utc.tzinfo is None or reference_utc.utcoffset() is None:
        raise TaskValidationError("reference_utc deve conter fuso horário.")
    valid_tz = validate_timezone_name(tz_name)
    if not 0 <= run_hour <= 23:
        raise TaskValidationError("run_hour deve estar entre 0 e 23.")
    if not 0 <= run_minute <= 59:
        raise TaskValidationError("run_minute deve estar entre 0 e 59.")

    zone = ZoneInfo(valid_tz)
    local_now = reference_utc.astimezone(zone)
    candidate_local = datetime.combine(
        local_now.date(), time(hour=run_hour, minute=run_minute), tzinfo=zone
    )
    if (strictly_after and candidate_local <= local_now) or (
        not strictly_after and candidate_local < local_now
    ):
        candidate_local = datetime.combine(
            local_now.date() + timedelta(days=1),
            time(hour=run_hour, minute=run_minute),
            tzinfo=zone,
        )
    return candidate_local.astimezone(timezone.utc)


def build_schedule_window_key(
    schedule_id: UUID, tz_name: str, reference_utc: datetime
) -> tuple[str, str]:
    """Gera chave determinística de idempotência para evitar execuções duplicadas."""
    zone = ZoneInfo(validate_timezone_name(tz_name))
    local_date = reference_utc.astimezone(zone).date().isoformat()
    return f"schedule:{schedule_id}:{local_date}", local_date


@dataclass(frozen=True, slots=True)
class TaskSchedule:
    """Configuração recorrente diária por usuário e tipo de tarefa."""

    user_id: UUID
    task_type: TaskType
    timezone: str = "UTC"
    run_hour: int = 9
    run_minute: int = 0
    enabled: bool = True
    last_window_key: str | None = None
    last_run_at: datetime | None = None
    next_run_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, UUID) or not isinstance(self.id, UUID):
            raise TaskValidationError("IDs de agendamento e usuário devem ser UUID.")
        object.__setattr__(self, "task_type", TaskType(self.task_type))
        object.__setattr__(self, "timezone", validate_timezone_name(self.timezone))
        if isinstance(self.run_hour, bool) or not 0 <= self.run_hour <= 23:
            raise TaskValidationError("run_hour deve estar entre 0 e 23.")
        if isinstance(self.run_minute, bool) or not 0 <= self.run_minute <= 59:
            raise TaskValidationError("run_minute deve estar entre 0 e 59.")
        for field_name in ("next_run_at", "created_at", "updated_at"):
            val = getattr(self, field_name)
            if not isinstance(val, datetime) or val.tzinfo is None or val.utcoffset() is None:
                raise TaskValidationError(f"{field_name} deve conter fuso horário.")
            object.__setattr__(self, field_name, val.astimezone(timezone.utc))
        if self.last_run_at is not None:
            if self.last_run_at.tzinfo is None or self.last_run_at.utcoffset() is None:
                raise TaskValidationError("last_run_at deve conter fuso horário.")
            object.__setattr__(
                self, "last_run_at", self.last_run_at.astimezone(timezone.utc)
            )
