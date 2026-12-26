"""Agendador persistente para automações diárias por usuário e fuso horário."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.task import TaskType
from app.models.task_schedule import (
    TaskSchedule,
    build_schedule_window_key,
    compute_next_run_at,
    validate_timezone_name,
)
from app.repositories.task_schedule_repository import TaskScheduleRepository
from app.services.agent_orchestrator import AgentOrchestrator, TaskRateLimitError


_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SchedulerTickResult:
    """Resumo técnico de um ciclo do agendador."""

    dispatched_count: int
    deduplicated_count: int
    recovered_count: int
    rate_limited_count: int


class AgentScheduler:
    """Gerencia agendamentos recorrentes sem duplicar execuções na mesma janela."""

    def __init__(
        self,
        orchestrator: AgentOrchestrator,
        *,
        schedule_repository: TaskScheduleRepository | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.orchestrator = orchestrator
        self.schedules = schedule_repository or TaskScheduleRepository()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def _now(self) -> datetime:
        current = self._clock()
        if current.tzinfo is None:
            return current.replace(tzinfo=timezone.utc)
        return current.astimezone(timezone.utc)

    def configure_schedule(
        self,
        session: Session,
        *,
        user_id: UUID,
        task_type: TaskType,
        tz_name: str = "UTC",
        run_hour: int = 9,
        run_minute: int = 0,
        enabled: bool = True,
    ) -> TaskSchedule:
        """Cria ou atualiza um agendamento diário respeitando o fuso horário."""
        valid_tz = validate_timezone_name(tz_name)
        now = self._now()
        next_run = compute_next_run_at(now, valid_tz, run_hour, run_minute)
        schedule = TaskSchedule(
            user_id=user_id,
            task_type=TaskType(task_type),
            timezone=valid_tz,
            run_hour=run_hour,
            run_minute=run_minute,
            enabled=enabled,
            next_run_at=next_run,
            created_at=now,
            updated_at=now,
        )
        return self.schedules.upsert(session, schedule)

    def list_user_schedules(
        self, session: Session, user_id: UUID
    ) -> tuple[TaskSchedule, ...]:
        return self.schedules.list_by_user(session, user_id)

    def delete_user_schedule(
        self, session: Session, user_id: UUID, task_type: TaskType
    ) -> bool:
        return self.schedules.delete_by_user_and_type(session, user_id, task_type)

    def run_due_schedules(
        self, session: Session, *, limit: int = 50
    ) -> SchedulerTickResult:
        """Recupera tarefas interrompidas e enfileira agendamentos vencidos."""
        recovered = self.orchestrator.recover_interrupted_tasks(session)
        now = self._now()
        due = self.schedules.list_due(session, now, limit=limit)
        dispatched = 0
        deduplicated = 0
        rate_limited = 0

        for schedule in due:
            window_key, window_date = build_schedule_window_key(
                schedule.id, schedule.timezone, now
            )
            next_run = compute_next_run_at(
                now + timedelta(minutes=1),
                schedule.timezone,
                schedule.run_hour,
                schedule.run_minute,
                strictly_after=True,
            )
            if schedule.last_window_key == window_key:
                deduplicated += 1
                self.schedules.mark_dispatched(
                    session,
                    schedule_id=schedule.id,
                    user_id=schedule.user_id,
                    window_key=window_key,
                    last_run_at=now,
                    next_run_at=next_run,
                )
                continue

            try:
                result = self.orchestrator.enqueue_task(
                    session,
                    user_id=schedule.user_id,
                    task_type=schedule.task_type,
                    payload={
                        "schedule_id": str(schedule.id),
                        "window_date": window_date,
                        "trigger": "scheduler",
                    },
                    idempotency_key=window_key,
                    approved_by_user=True,
                )
            except TaskRateLimitError:
                rate_limited += 1
                _logger.warning(
                    "Agendamento adiado por limite de uso (schedule_id=%s).",
                    schedule.id,
                )
                continue

            if result.created:
                dispatched += 1
            else:
                deduplicated += 1

            self.schedules.mark_dispatched(
                session,
                schedule_id=schedule.id,
                user_id=schedule.user_id,
                window_key=window_key,
                last_run_at=now,
                next_run_at=next_run,
            )

        return SchedulerTickResult(
            dispatched_count=dispatched,
            deduplicated_count=deduplicated,
            recovered_count=len(recovered),
            rate_limited_count=rate_limited,
        )
