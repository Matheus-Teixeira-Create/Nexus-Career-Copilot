"""Testes do Agent Scheduler: fuso horário, execução diária e deduplicação."""

from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest

from app.db.models import AgentTaskORM, UserORM
from app.models.task import TaskStatus, TaskType, TaskValidationError
from app.models.task_schedule import compute_next_run_at, validate_timezone_name
from app.services.agent_orchestrator import AgentOrchestrator
from app.services.agent_scheduler import AgentScheduler


def _create_user(session) -> UUID:
    user = UserORM(id=uuid4(), is_active=True, email_verified=True)
    session.add(user)
    session.commit()
    return user.id


class _FakeClock:
    def __init__(self, start: datetime) -> None:
        self.current = start

    def __call__(self) -> datetime:
        return self.current

    def set(self, value: datetime) -> None:
        self.current = value


def test_timezone_validation_and_next_run_calculation() -> None:
    assert validate_timezone_name("America/Sao_Paulo") == "America/Sao_Paulo"
    with pytest.raises(TaskValidationError):
        validate_timezone_name("Mars/Olympus_Mons")

    # 2026-12-24 11:00 UTC == 08:00 America/Sao_Paulo (UTC-3)
    ref = datetime(2026, 12, 24, 11, 0, 0, tzinfo=timezone.utc)
    next_run = compute_next_run_at(ref, "America/Sao_Paulo", 9, 0)
    # 09:00 America/Sao_Paulo == 12:00 UTC no mesmo dia
    assert next_run == datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)

    # Após 09:00 local (12:30 UTC), deve agendar para o dia seguinte
    ref_after = datetime(2026, 12, 24, 12, 30, 0, tzinfo=timezone.utc)
    next_day = compute_next_run_at(ref_after, "America/Sao_Paulo", 9, 0)
    assert next_day == datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)


def test_scheduler_dispatches_once_per_local_day_and_recovers_expired(
    db_session,
) -> None:
    user_id = _create_user(db_session)
    clock = _FakeClock(datetime(2026, 12, 24, 11, 0, 0, tzinfo=timezone.utc))
    orchestrator = AgentOrchestrator(clock=clock)
    scheduler = AgentScheduler(orchestrator, clock=clock)

    schedule = scheduler.configure_schedule(
        db_session,
        user_id=user_id,
        task_type=TaskType.JOB_SEARCH,
        tz_name="America/Sao_Paulo",
        run_hour=9,
        run_minute=0,
        enabled=True,
    )
    assert schedule.next_run_at == datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)

    # Antes do horário: nada disparado.
    tick_before = scheduler.run_due_schedules(db_session)
    assert tick_before.dispatched_count == 0

    # No horário: dispara uma tarefa.
    clock.set(datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc))
    tick_due = scheduler.run_due_schedules(db_session)
    assert tick_due.dispatched_count == 1
    assert tick_due.deduplicated_count == 0

    # Se outra execução rodar na mesma janela local (forçando next_run_at), não duplica.
    tick_dup = scheduler.run_due_schedules(db_session)
    assert tick_dup.dispatched_count == 0

    # Simula tarefa interrompida (lease expirado) -> scheduler recupera no tick.
    tasks = orchestrator.list_tasks(db_session, user_id)
    assert len(tasks) == 1
    row = db_session.get(AgentTaskORM, tasks[0].id)
    row.status = TaskStatus.RUNNING.value
    row.attempt_count = 1
    row.lease_expires_at = clock.current - timedelta(seconds=10)
    db_session.flush()

    tick_recover = scheduler.run_due_schedules(db_session)
    assert tick_recover.recovered_count == 1
    refreshed = orchestrator.get_task(db_session, user_id, tasks[0].id)
    assert refreshed is not None
    assert refreshed.status is TaskStatus.PENDING


def test_scheduler_disabled_schedule_is_not_dispatched(db_session) -> None:
    user_id = _create_user(db_session)
    clock = _FakeClock(datetime(2026, 12, 24, 11, 0, 0, tzinfo=timezone.utc))
    orchestrator = AgentOrchestrator(clock=clock)
    scheduler = AgentScheduler(orchestrator, clock=clock)

    scheduler.configure_schedule(
        db_session,
        user_id=user_id,
        task_type=TaskType.JOB_SEARCH,
        tz_name="UTC",
        run_hour=11,
        run_minute=5,
        enabled=False,
    )
    clock.set(datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc))
    tick = scheduler.run_due_schedules(db_session)
    assert tick.dispatched_count == 0
