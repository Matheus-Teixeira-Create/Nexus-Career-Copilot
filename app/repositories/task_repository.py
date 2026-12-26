"""Repositório de persistência e concorrência de tarefas do agente."""

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import AgentTaskORM
from app.models.task import (
    AgentTask,
    TaskErrorCode,
    TaskStatus,
    TaskType,
    sanitize_result_summary,
    validate_task_transition,
)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class TaskRepository:
    """Operações CRUD/fila isoladas por usuário para ``agent_tasks``."""

    def create(self, session: Session, task: AgentTask) -> AgentTask:
        row = AgentTaskORM(
            id=task.id,
            user_id=task.user_id,
            task_type=task.task_type.value,
            status=task.status.value,
            idempotency_key=task.idempotency_key,
            payload=dict(task.payload),
            result_summary=dict(task.result_summary) if task.result_summary else None,
            error_code=task.error_code.value if task.error_code else None,
            attempt_count=task.attempt_count,
            max_attempts=task.max_attempts,
            next_run_at=task.next_run_at,
            lease_expires_at=task.lease_expires_at,
            worker_id=task.worker_id,
            approved_by_user=task.approved_by_user,
            requires_ai=task.requires_ai,
            ai_calls_count=task.ai_calls_count,
            created_at=task.created_at,
            started_at=task.started_at,
            completed_at=task.completed_at,
            updated_at=task.updated_at,
        )
        session.add(row)
        session.flush()
        return self._to_domain(row)

    def get_by_id_and_user(
        self, session: Session, task_id: UUID, user_id: UUID
    ) -> AgentTask | None:
        row = session.scalar(
            select(AgentTaskORM).where(
                AgentTaskORM.id == task_id,
                AgentTaskORM.user_id == user_id,
            )
        )
        return self._to_domain(row) if row is not None else None

    def get_by_idempotency_key(
        self, session: Session, user_id: UUID, idempotency_key: str
    ) -> AgentTask | None:
        row = session.scalar(
            select(AgentTaskORM).where(
                AgentTaskORM.user_id == user_id,
                AgentTaskORM.idempotency_key == idempotency_key,
            )
        )
        return self._to_domain(row) if row is not None else None

    def list_by_user(
        self,
        session: Session,
        user_id: UUID,
        *,
        status: TaskStatus | None = None,
        task_type: TaskType | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[AgentTask, ...]:
        statement = select(AgentTaskORM).where(AgentTaskORM.user_id == user_id)
        if status is not None:
            statement = statement.where(AgentTaskORM.status == status.value)
        if task_type is not None:
            statement = statement.where(AgentTaskORM.task_type == task_type.value)
        rows = session.scalars(
            statement.order_by(AgentTaskORM.created_at.desc(), AgentTaskORM.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return tuple(self._to_domain(row) for row in rows)

    def count_running(self, session: Session) -> int:
        return int(
            session.scalar(
                select(func.count())
                .select_from(AgentTaskORM)
                .where(AgentTaskORM.status == TaskStatus.RUNNING.value)
            )
            or 0
        )

    def count_user_tasks_since(
        self, session: Session, user_id: UUID, since_utc: datetime
    ) -> int:
        return int(
            session.scalar(
                select(func.count())
                .select_from(AgentTaskORM)
                .where(
                    AgentTaskORM.user_id == user_id,
                    AgentTaskORM.created_at >= since_utc,
                )
            )
            or 0
        )

    def count_user_ai_calls_since(
        self, session: Session, user_id: UUID, since_utc: datetime
    ) -> int:
        return int(
            session.scalar(
                select(func.coalesce(func.sum(AgentTaskORM.ai_calls_count), 0)).where(
                    AgentTaskORM.user_id == user_id,
                    AgentTaskORM.updated_at >= since_utc,
                )
            )
            or 0
        )

    def claim_next_pending(
        self,
        session: Session,
        *,
        worker_id: str,
        now_utc: datetime,
        lease_seconds: int,
        user_id: UUID | None = None,
    ) -> AgentTask | None:
        statement = select(AgentTaskORM).where(
            AgentTaskORM.status == TaskStatus.PENDING.value,
            or_(
                AgentTaskORM.next_run_at.is_(None),
                AgentTaskORM.next_run_at <= now_utc,
            ),
        )
        if user_id is not None:
            statement = statement.where(AgentTaskORM.user_id == user_id)
        statement = statement.order_by(
            AgentTaskORM.created_at.asc(), AgentTaskORM.id.asc()
        ).limit(1)
        if session.bind is not None and session.bind.dialect.name == "postgresql":
            statement = statement.with_for_update(skip_locked=True)

        row = session.scalar(statement)
        if row is None:
            return None

        validate_task_transition(TaskStatus(row.status), TaskStatus.RUNNING)
        row.status = TaskStatus.RUNNING.value
        row.worker_id = worker_id[:80]
        row.attempt_count = row.attempt_count + 1
        row.started_at = row.started_at or now_utc
        row.lease_expires_at = now_utc + timedelta(seconds=lease_seconds)
        row.next_run_at = None
        row.updated_at = now_utc
        session.flush()
        return self._to_domain(row)

    def claim_by_id_and_user(
        self,
        session: Session,
        *,
        task_id: UUID,
        user_id: UUID,
        worker_id: str,
        now_utc: datetime,
        lease_seconds: int,
    ) -> AgentTask | None:
        row = session.scalar(
            select(AgentTaskORM).where(
                AgentTaskORM.id == task_id,
                AgentTaskORM.user_id == user_id,
            )
        )
        if row is None:
            return None
        current = TaskStatus(row.status)
        if current is not TaskStatus.PENDING:
            return None
        next_run = _as_utc(row.next_run_at)
        if next_run is not None and next_run > now_utc:
            return None
        validate_task_transition(current, TaskStatus.RUNNING)
        row.status = TaskStatus.RUNNING.value
        row.worker_id = worker_id[:80]
        row.attempt_count = row.attempt_count + 1
        row.started_at = row.started_at or now_utc
        row.lease_expires_at = now_utc + timedelta(seconds=lease_seconds)
        row.next_run_at = None
        row.updated_at = now_utc
        session.flush()
        return self._to_domain(row)

    def list_expired_running(
        self, session: Session, now_utc: datetime, *, limit: int = 50
    ) -> tuple[AgentTask, ...]:
        rows = session.scalars(
            select(AgentTaskORM)
            .where(
                AgentTaskORM.status == TaskStatus.RUNNING.value,
                AgentTaskORM.lease_expires_at.is_not(None),
                AgentTaskORM.lease_expires_at <= now_utc,
            )
            .order_by(AgentTaskORM.lease_expires_at.asc())
            .limit(limit)
        ).all()
        return tuple(self._to_domain(row) for row in rows)

    def transition(
        self,
        session: Session,
        *,
        task_id: UUID,
        user_id: UUID,
        target_status: TaskStatus,
        now_utc: datetime,
        error_code: TaskErrorCode | None = None,
        result_summary: dict[str, Any] | None = None,
        next_run_at: datetime | None = None,
        clear_lease: bool = False,
        set_completed_at: bool = False,
        increment_ai_calls: int = 0,
    ) -> AgentTask | None:
        row = session.scalar(
            select(AgentTaskORM).where(
                AgentTaskORM.id == task_id,
                AgentTaskORM.user_id == user_id,
            )
        )
        if row is None:
            return None
        current_status = TaskStatus(row.status)
        validate_task_transition(current_status, target_status)
        row.status = target_status.value
        row.updated_at = now_utc
        if error_code is not None:
            row.error_code = error_code.value
        elif target_status is TaskStatus.COMPLETED:
            row.error_code = None
        if result_summary is not None:
            row.result_summary = sanitize_result_summary(result_summary)
        if next_run_at is not None:
            row.next_run_at = next_run_at
        elif target_status in {
            TaskStatus.COMPLETED,
            TaskStatus.FAILED,
            TaskStatus.CANCELLED,
            TaskStatus.PAUSED,
        }:
            row.next_run_at = None
        if clear_lease:
            row.lease_expires_at = None
            row.worker_id = None
        if set_completed_at:
            row.completed_at = now_utc
        if increment_ai_calls > 0:
            row.ai_calls_count = row.ai_calls_count + increment_ai_calls
        session.flush()
        return self._to_domain(row)

    @staticmethod
    def _to_domain(row: AgentTaskORM) -> AgentTask:
        return AgentTask(
            id=row.id,
            user_id=row.user_id,
            task_type=TaskType(row.task_type),
            status=TaskStatus(row.status),
            idempotency_key=row.idempotency_key,
            payload=dict(row.payload or {}),
            result_summary=dict(row.result_summary) if row.result_summary else None,
            error_code=TaskErrorCode(row.error_code) if row.error_code else None,
            attempt_count=row.attempt_count,
            max_attempts=row.max_attempts,
            next_run_at=_as_utc(row.next_run_at),
            lease_expires_at=_as_utc(row.lease_expires_at),
            worker_id=row.worker_id,
            approved_by_user=bool(row.approved_by_user),
            requires_ai=bool(row.requires_ai),
            ai_calls_count=row.ai_calls_count,
            version=row.version,
            created_at=_as_utc(row.created_at) or datetime.now(timezone.utc),
            started_at=_as_utc(row.started_at),
            completed_at=_as_utc(row.completed_at),
            updated_at=_as_utc(row.updated_at) or datetime.now(timezone.utc),
        )
