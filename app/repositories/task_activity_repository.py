"""Persistência append-only do histórico técnico de tarefas do agente."""

from datetime import timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import TaskActivityORM
from app.models.task import TaskErrorCode, TaskStatus
from app.models.task_activity import TaskActivity, TaskActivityType


class TaskActivityRepository:
    """Oferece apenas inserção e consulta; deliberadamente sem update/delete."""

    def add(self, session: Session, activity: TaskActivity) -> TaskActivity:
        row = TaskActivityORM(
            id=activity.id,
            task_id=activity.task_id,
            user_id=activity.user_id,
            activity_type=activity.activity_type.value,
            previous_status=(
                activity.previous_status.value if activity.previous_status else None
            ),
            new_status=activity.new_status.value if activity.new_status else None,
            result_code=activity.result_code,
            error_code=activity.error_code.value if activity.error_code else None,
            attempt_number=activity.attempt_number,
            metadata_json=dict(activity.metadata),
            occurred_at=activity.occurred_at,
        )
        session.add(row)
        session.flush()
        return self._to_domain(row)

    def list_by_task_and_user(
        self,
        session: Session,
        task_id: UUID,
        user_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> tuple[TaskActivity, ...]:
        rows = session.scalars(
            select(TaskActivityORM)
            .where(
                TaskActivityORM.task_id == task_id,
                TaskActivityORM.user_id == user_id,
            )
            .order_by(TaskActivityORM.occurred_at.asc(), TaskActivityORM.id.asc())
            .offset(offset)
            .limit(limit)
        ).all()
        return tuple(self._to_domain(row) for row in rows)

    def list_by_user(
        self,
        session: Session,
        user_id: UUID,
        *,
        activity_type: TaskActivityType | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[TaskActivity, ...]:
        statement = select(TaskActivityORM).where(TaskActivityORM.user_id == user_id)
        if activity_type is not None:
            statement = statement.where(
                TaskActivityORM.activity_type == activity_type.value
            )
        rows = session.scalars(
            statement.order_by(
                TaskActivityORM.occurred_at.desc(), TaskActivityORM.id.desc()
            )
            .offset(offset)
            .limit(limit)
        ).all()
        return tuple(self._to_domain(row) for row in rows)

    @staticmethod
    def _to_domain(row: TaskActivityORM) -> TaskActivity:
        occurred_at = row.occurred_at
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=timezone.utc)
        return TaskActivity(
            id=row.id,
            task_id=row.task_id,
            user_id=row.user_id,
            activity_type=TaskActivityType(row.activity_type),
            previous_status=(
                TaskStatus(row.previous_status) if row.previous_status else None
            ),
            new_status=TaskStatus(row.new_status) if row.new_status else None,
            result_code=row.result_code,
            error_code=TaskErrorCode(row.error_code) if row.error_code else None,
            attempt_number=row.attempt_number,
            metadata=dict(row.metadata_json or {}),
            occurred_at=occurred_at,
        )
