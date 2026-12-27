"""Consultas e gravações de notificações, preferências e inscrições push."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    NotificationDeliveryAttemptORM,
    NotificationORM,
    NotificationOutboxORM,
    NotificationPreferenceORM,
    PushSubscriptionORM,
)

NOTIFICATION_CATEGORIES = (
    "jobs",
    "applications",
    "interviews",
    "agent",
    "automations",
    "system",
)


class NotificationRepository:
    """Persistência de notificações, preferências, inscrições push e outbox."""

    def get_by_id(self, session: Session, notification_id: UUID) -> NotificationORM | None:
        return session.get(NotificationORM, notification_id)

    def get_by_idempotency_key(
        self, session: Session, user_id: UUID, idempotency_key: str
    ) -> NotificationORM | None:
        stmt = select(NotificationORM).where(
            NotificationORM.user_id == user_id,
            NotificationORM.idempotency_key == idempotency_key,
        )
        return session.execute(stmt).scalars().first()

    def create(
        self,
        session: Session,
        user_id: UUID,
        category: str,
        title: str,
        message: str,
        link: str | None = None,
        metadata: dict | None = None,
        idempotency_key: str | None = None,
        status: str = "delivered",
    ) -> NotificationORM:
        if idempotency_key is not None:
            existing = self.get_by_idempotency_key(session, user_id, idempotency_key)
            if existing is not None:
                return existing
        now = datetime.now(timezone.utc)
        notification = NotificationORM(
            user_id=user_id,
            category=category,
            title=title,
            message=message,
            link=link,
            metadata_json=metadata or {},
            idempotency_key=idempotency_key,
            is_read=False,
            read_at=None,
            status=status,
            created_at=now,
            updated_at=now,
        )
        session.add(notification)
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            existing = self.get_by_idempotency_key(session, user_id, idempotency_key)
            if existing is not None:
                return existing
            raise
        return notification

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

    # --- Outbox de entrega push -------------------------------------------

    def create_outbox_entry(
        self, session: Session, *, notification_id: UUID, user_id: UUID
    ) -> NotificationOutboxORM:
        existing = self.get_outbox_by_notification(session, notification_id)
        if existing is not None:
            return existing
        now = datetime.now(timezone.utc)
        entry = NotificationOutboxORM(
            notification_id=notification_id,
            user_id=user_id,
            status="pending",
            attempt_count=0,
            max_attempts=5,
            next_attempt_at=now,
            created_at=now,
            updated_at=now,
        )
        session.add(entry)
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            existing = self.get_outbox_by_notification(session, notification_id)
            if existing is not None:
                return existing
            raise
        return entry

    def get_outbox_by_notification(
        self, session: Session, notification_id: UUID
    ) -> NotificationOutboxORM | None:
        stmt = select(NotificationOutboxORM).where(
            NotificationOutboxORM.notification_id == notification_id
        )
        return session.execute(stmt).scalars().first()

    def get_pending_outbox(
        self, session: Session, *, limit: int = 50
    ) -> list[NotificationOutboxORM]:
        now = datetime.now(timezone.utc)
        stmt = (
            select(NotificationOutboxORM)
            .where(
                NotificationOutboxORM.status == "pending",
                NotificationOutboxORM.next_attempt_at <= now,
            )
            .order_by(NotificationOutboxORM.next_attempt_at.asc())
            .limit(limit)
        )
        return list(session.execute(stmt).scalars().all())

    def record_delivery_attempt(
        self,
        session: Session,
        *,
        outbox_id: UUID,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
        http_status: int | None = None,
    ) -> NotificationDeliveryAttemptORM:
        now = datetime.now(timezone.utc)
        attempt = NotificationDeliveryAttemptORM(
            outbox_id=outbox_id,
            status=status,
            http_status=http_status,
            error_code=error_code,
            error_message=error_message,
            attempted_at=now,
        )
        session.add(attempt)
        session.flush()
        return attempt

    def update_outbox_after_attempt(
        self,
        session: Session,
        *,
        outbox_id: UUID,
        status: str,
        attempt_count: int,
        next_attempt_at: datetime | None = None,
        last_error_code: str | None = None,
        last_error_message: str | None = None,
    ) -> None:
        entry = session.get(NotificationOutboxORM, outbox_id)
        if entry is None:
            return
        entry.status = status
        entry.attempt_count = attempt_count
        entry.updated_at = datetime.now(timezone.utc)
        if next_attempt_at is not None:
            entry.next_attempt_at = next_attempt_at
        if last_error_code is not None:
            entry.last_error_code = last_error_code
        if last_error_message is not None:
            entry.last_error_message = last_error_message
        session.add(entry)
        session.flush()

    # --- Preferências por categoria ---------------------------------------

    def ensure_defaults(self, session: Session, user_id: UUID) -> None:
        existing = self.get_preferences(session, user_id)
        missing = [category for category in NOTIFICATION_CATEGORIES if category not in existing]
        if not missing:
            return
        now = datetime.now(timezone.utc)
        for category in missing:
            session.add(
                NotificationPreferenceORM(
                    user_id=user_id,
                    category=category,
                    enabled=True,
                    created_at=now,
                    updated_at=now,
                )
            )
        session.flush()

    def get_preferences(self, session: Session, user_id: UUID) -> dict[str, bool]:
        stmt = select(NotificationPreferenceORM).where(
            NotificationPreferenceORM.user_id == user_id
        )
        rows = list(session.execute(stmt).scalars().all())
        return {row.category: row.enabled for row in rows}

    def get_preference(self, session: Session, user_id: UUID, category: str) -> bool:
        stmt = select(NotificationPreferenceORM.enabled).where(
            NotificationPreferenceORM.user_id == user_id,
            NotificationPreferenceORM.category == category,
        )
        value = session.execute(stmt).scalar_one_or_none()
        return bool(value) if value is not None else True

    def set_preference(
        self,
        session: Session,
        user_id: UUID,
        category: str,
        enabled: bool,
    ) -> NotificationPreferenceORM:
        stmt = select(NotificationPreferenceORM).where(
            NotificationPreferenceORM.user_id == user_id,
            NotificationPreferenceORM.category == category,
        )
        pref = session.execute(stmt).scalars().first()
        now = datetime.now(timezone.utc)
        if pref is None:
            pref = NotificationPreferenceORM(
                user_id=user_id,
                category=category,
                enabled=enabled,
                created_at=now,
                updated_at=now,
            )
            session.add(pref)
        else:
            pref.enabled = enabled
            pref.updated_at = now
            session.add(pref)
        session.flush()
        return pref

    # --- Inscrições push (dispositivos) -----------------------------------

    def get_subscription_by_endpoint(
        self, session: Session, user_id: UUID, endpoint: str
    ) -> PushSubscriptionORM | None:
        stmt = select(PushSubscriptionORM).where(
            PushSubscriptionORM.user_id == user_id,
            PushSubscriptionORM.endpoint == endpoint,
        )
        return session.execute(stmt).scalars().first()

    def create_subscription(
        self,
        session: Session,
        user_id: UUID,
        endpoint: str,
        p256dh_key: str,
        auth_key: str,
        device_name: str | None = None,
        user_agent: str | None = None,
    ) -> PushSubscriptionORM:
        existing = self.get_subscription_by_endpoint(session, user_id, endpoint)
        if existing is not None:
            existing.device_name = device_name
            existing.user_agent = user_agent
            existing.updated_at = datetime.now(timezone.utc)
            session.add(existing)
            session.flush()
            return existing
        now = datetime.now(timezone.utc)
        sub = PushSubscriptionORM(
            user_id=user_id,
            endpoint=endpoint,
            p256dh_key=p256dh_key,
            auth_key=auth_key,
            device_name=device_name,
            user_agent=user_agent,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        session.add(sub)
        session.flush()
        return sub

    def get_subscriptions(self, session: Session, user_id: UUID) -> list[PushSubscriptionORM]:
        stmt = (
            select(PushSubscriptionORM)
            .where(PushSubscriptionORM.user_id == user_id)
            .order_by(PushSubscriptionORM.created_at.desc())
        )
        return list(session.execute(stmt).scalars().all())

    def mark_subscription_last_used(self, session: Session, subscription_id: UUID) -> None:
        """Atualiza last_used_at apos uma entrega push bem-sucedida."""
        sub = session.get(PushSubscriptionORM, subscription_id)
        if sub is None:
            return
        sub.last_used_at = datetime.now(timezone.utc)
        session.add(sub)
        session.flush()

    def deactivate_subscription(
        self, session: Session, user_id: UUID, subscription_id: UUID
    ) -> bool:
        sub = session.get(PushSubscriptionORM, subscription_id)
        if not sub or sub.user_id != user_id:
            return False
        sub.is_active = False
        sub.updated_at = datetime.now(timezone.utc)
        session.add(sub)
        session.flush()
        return True

    def remove_subscription(
        self, session: Session, user_id: UUID, subscription_id: UUID
    ) -> bool:
        sub = session.get(PushSubscriptionORM, subscription_id)
        if not sub or sub.user_id != user_id:
            return False
        session.delete(sub)
        session.flush()
        return True
