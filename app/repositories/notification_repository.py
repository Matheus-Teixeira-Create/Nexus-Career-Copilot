"""Consultas e gravações de notificações, preferências e inscrições push."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.db.models import (
    NotificationORM,
)


class NotificationRepository:
    """Persistência de notificações, preferências, inscrições push e outbox."""

    def get_by_id(self, session: Session, notification_id: UUID) -> NotificationORM | None:
        return session.get(NotificationORM, notification_id)

    def get_for_user(
        self,
        session: Session,
        user_id: UUID,
        *,
        offset: int = 0,
        limit: int = 20,
        category: str | None = None,
        unread_only: bool = False,
    ) -> tuple[list[NotificationORM], int]:
        stmt = select(NotificationORM).where(NotificationORM.user_id == user_id)
        if category:
            stmt = stmt.where(NotificationORM.category == category)
        if unread_only:
            stmt = stmt.where(NotificationORM.is_read == False)  # noqa: E712
        stmt = stmt.order_by(NotificationORM.created_at.desc())

        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = session.execute(count_stmt).scalar_one()

        stmt = stmt.offset(offset).limit(limit)
        items = list(session.execute(stmt).scalars().all())
        return items, total

    def get_unread_count(self, session: Session, user_id: UUID) -> int:
        stmt = select(func.count(NotificationORM.id)).where(
            NotificationORM.user_id == user_id,
            NotificationORM.is_read == False,  # noqa: E712
        )
        return session.execute(stmt).scalar_one()

    def mark_as_read(
        self, session: Session, user_id: UUID, notification_id: UUID
    ) -> bool:
        notification = session.get(NotificationORM, notification_id)
        if not notification or notification.user_id != user_id:
            return False
        if notification.is_read:
            return True
        notification.is_read = True
        notification.read_at = datetime.now(timezone.utc)
        session.add(notification)
        session.flush()
        return True

    def mark_all_as_read(self, session: Session, user_id: UUID) -> int:
        stmt = (
            update(NotificationORM)
            .where(
                NotificationORM.user_id == user_id,
                NotificationORM.is_read == False,  # noqa: E712
            )
            .values(
                is_read=True, read_at=datetime.now(timezone.utc)
            )
        )
        result = session.execute(stmt)
        session.flush()
        return result.rowcount or 0
