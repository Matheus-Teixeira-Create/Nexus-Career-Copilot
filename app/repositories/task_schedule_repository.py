"""Repositório de persistência dos agendamentos recorrentes por usuário."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import TaskScheduleORM
from app.models.task import TaskType
from app.models.task_schedule import TaskSchedule


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class TaskScheduleRepository:
    """Persistência de ``task_schedules`` isolada por ``user_id``."""

    def upsert(self, session: Session, schedule: TaskSchedule) -> TaskSchedule:
        existing = session.scalar(
            select(TaskScheduleORM).where(
                TaskScheduleORM.user_id == schedule.user_id,
                TaskScheduleORM.task_type == schedule.task_type.value,
            )
        )
        if existing is None:
            row = TaskScheduleORM(
                id=schedule.id,
                user_id=schedule.user_id,
                task_type=schedule.task_type.value,
                timezone=schedule.timezone,
                run_hour=schedule.run_hour,
                run_minute=schedule.run_minute,
                enabled=schedule.enabled,
                last_window_key=schedule.last_window_key,
                last_run_at=schedule.last_run_at,
                next_run_at=schedule.next_run_at,
                created_at=schedule.created_at,
                updated_at=schedule.updated_at,
            )
            session.add(row)
            session.flush()
            return self._to_domain(row)

        existing.timezone = schedule.timezone
        existing.run_hour = schedule.run_hour
        existing.run_minute = schedule.run_minute
        existing.enabled = schedule.enabled
        existing.next_run_at = schedule.next_run_at
        existing.updated_at = schedule.updated_at
        session.flush()
        return self._to_domain(existing)

    def get_by_user_and_type(
        self, session: Session, user_id: UUID, task_type: TaskType
    ) -> TaskSchedule | None:
        row = session.scalar(
            select(TaskScheduleORM).where(
                TaskScheduleORM.user_id == user_id,
                TaskScheduleORM.task_type == task_type.value,
            )
        )
        return self._to_domain(row) if row is not None else None

    def list_by_user(
        self, session: Session, user_id: UUID
    ) -> tuple[TaskSchedule, ...]:
        rows = session.scalars(
            select(TaskScheduleORM)
            .where(TaskScheduleORM.user_id == user_id)
            .order_by(TaskScheduleORM.task_type.asc())
        ).all()
        return tuple(self._to_domain(row) for row in rows)

    def list_due(
        self, session: Session, now_utc: datetime, *, limit: int = 50
    ) -> tuple[TaskSchedule, ...]:
        rows = session.scalars(
            select(TaskScheduleORM)
            .where(
                TaskScheduleORM.enabled.is_(True),
                TaskScheduleORM.next_run_at <= now_utc,
            )
            .order_by(TaskScheduleORM.next_run_at.asc())
            .limit(limit)
        ).all()
        return tuple(self._to_domain(row) for row in rows)

    def mark_dispatched(
        self,
        session: Session,
        *,
        schedule_id: UUID,
        user_id: UUID,
        window_key: str,
        last_run_at: datetime,
        next_run_at: datetime,
    ) -> TaskSchedule | None:
        row = session.scalar(
            select(TaskScheduleORM).where(
                TaskScheduleORM.id == schedule_id,
                TaskScheduleORM.user_id == user_id,
            )
        )
        if row is None:
            return None
        row.last_window_key = window_key
        row.last_run_at = last_run_at
        row.next_run_at = next_run_at
        row.updated_at = last_run_at
        session.flush()
        return self._to_domain(row)

    def delete_by_user_and_type(
        self, session: Session, user_id: UUID, task_type: TaskType
    ) -> bool:
        row = session.scalar(
            select(TaskScheduleORM).where(
                TaskScheduleORM.user_id == user_id,
                TaskScheduleORM.task_type == task_type.value,
            )
        )
        if row is None:
            return False
        session.delete(row)
        session.flush()
        return True

    @staticmethod
    def _to_domain(row: TaskScheduleORM) -> TaskSchedule:
        return TaskSchedule(
            id=row.id,
            user_id=row.user_id,
            task_type=TaskType(row.task_type),
            timezone=row.timezone,
            run_hour=row.run_hour,
            run_minute=row.run_minute,
            enabled=bool(row.enabled),
            last_window_key=row.last_window_key,
            last_run_at=_as_utc(row.last_run_at),
            next_run_at=_as_utc(row.next_run_at) or datetime.now(timezone.utc),
            created_at=_as_utc(row.created_at) or datetime.now(timezone.utc),
            updated_at=_as_utc(row.updated_at) or datetime.now(timezone.utc),
        )
