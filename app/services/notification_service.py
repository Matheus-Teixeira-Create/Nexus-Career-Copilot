"""Serviço central de notificações do Nexus Career Copilot."""

from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID

from app.db.session import session_scope
from app.repositories.notification_repository import NotificationRepository

logger = logging.getLogger(__name__)

NOTIFICATION_CATEGORIES = frozenset({
    "jobs", "applications", "interviews", "agent", "automations", "system",
})


class NotificationService:
    """Orquestra criação, leitura, preferências e entrega de notificações."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory
        self._repo = NotificationRepository()

    def create_notification(
        self,
        *,
        session=None,
        user_id: UUID,
        category: str,
        title: str,
        message: str,
        link: str | None = None,
        metadata: dict | None = None,
        idempotency_key: str | None = None,
        send_push: bool = True,
    ) -> UUID:
        """Cria uma notificação e, quando aplicável, agenda seu push.

        Quando ``session`` é fornecido pelo chamador, a notificação e a entrada
        da outbox são criadas nessa mesma sessão/transação, sem commit prévio,
        permitindo rollback conjunto com a ação principal. Caso contrário, abre
        uma transação própria.

        A preferência de push da categoria é verificada antes de agendar:
        notificações internas são sempre criadas, mas o push só é agendado para
        categorias habilitadas.
        """
        if category not in NOTIFICATION_CATEGORIES:
            raise ValueError(f"Categoria inválida: {category}")

        def _create_in_transaction(s) -> UUID:
            should_push = send_push and self._repo.get_preference(s, user_id, category)
            notification = self._repo.create(
                s,
                user_id=user_id,
                category=category,
                title=title,
                message=message,
                link=link,
                metadata=metadata,
                idempotency_key=idempotency_key,
            )
            if should_push:
                self._schedule_push(s, notification.id, user_id)
            return notification.id

        if session is not None:
            return _create_in_transaction(session)
        with session_scope(self._session_factory) as session:
            result = _create_in_transaction(session)
            session.commit()
            return result

    def _schedule_push(
        self, session, notification_id: UUID, user_id: UUID
    ) -> None:
        self._repo.create_outbox_entry(session, notification_id=notification_id, user_id=user_id)

    def get_notifications(
        self,
        *,
        user_id: UUID,
        offset: int = 0,
        limit: int = 20,
        category: str | None = None,
        unread_only: bool = False,
    ) -> tuple[list[dict], int]:
        with session_scope(self._session_factory) as session:
            items, total = self._repo.get_for_user(
                session, user_id, offset=offset, limit=limit,
                category=category, unread_only=unread_only,
            )
            return [
                {
                    "id": str(n.id),
                    "category": n.category,
                    "title": n.title,
                    "message": n.message,
                    "link": n.link,
                    "metadata": n.metadata_json or {},
                    "idempotency_key": n.idempotency_key,
                    "is_read": n.is_read,
                    "read_at": n.read_at.isoformat() if n.read_at else None,
                    "status": n.status,
                    "created_at": n.created_at.isoformat(),
                    "updated_at": n.updated_at.isoformat(),
                }
                for n in items
            ], total

    def get_unread_count(self, *, user_id: UUID) -> int:
        with session_scope(self._session_factory) as session:
            return self._repo.get_unread_count(session, user_id)

    def mark_as_read(self, *, user_id: UUID, notification_id: UUID) -> bool:
        with session_scope(self._session_factory) as session:
            result = self._repo.mark_as_read(session, user_id, notification_id)
            session.commit()
            return result

    def mark_all_as_read(self, *, user_id: UUID) -> int:
        with session_scope(self._session_factory) as session:
            result = self._repo.mark_all_as_read(session, user_id)
            session.commit()
            return result

    def get_preferences(self, *, user_id: UUID) -> dict[str, bool]:
        with session_scope(self._session_factory) as session:
            self._repo.ensure_defaults(session, user_id)
            session.commit()
            return self._repo.get_preferences(session, user_id)

    def get_preference(self, *, user_id: UUID, category: str) -> bool:
        with session_scope(self._session_factory) as session:
            return self._repo.get_preference(session, user_id, category)

    def set_preference(self, *, user_id: UUID, category: str, enabled: bool) -> None:
        if category not in NOTIFICATION_CATEGORIES:
            raise ValueError(f"Categoria inválida: {category}")
        with session_scope(self._session_factory) as session:
            self._repo.set_preference(session, user_id, category, enabled)
            session.commit()

    def register_subscription(
        self,
        *,
        user_id: UUID,
        endpoint: str,
        p256dh_key: str,
        auth_key: str,
        device_name: str | None = None,
        user_agent: str | None = None,
    ) -> UUID:
        with session_scope(self._session_factory) as session:
            sub = self._repo.create_subscription(
                session,
                user_id=user_id,
                endpoint=endpoint,
                p256dh_key=p256dh_key,
                auth_key=auth_key,
                device_name=device_name,
                user_agent=user_agent,
            )
            session.commit()
            return sub.id

    def list_subscriptions(self, *, user_id: UUID) -> list[dict]:
        with session_scope(self._session_factory) as session:
            subs = self._repo.get_subscriptions(session, user_id)
            return [
                {
                    "id": str(s.id),
                    "endpoint": s.endpoint,
                    "device_name": s.device_name,
                    "user_agent": s.user_agent,
                    "is_active": s.is_active,
                    "created_at": s.created_at.isoformat(),
                    "updated_at": s.updated_at.isoformat(),
                    "last_used_at": s.last_used_at.isoformat() if s.last_used_at else None,
                }
                for s in subs
            ]

    def deactivate_subscription(self, *, user_id: UUID, subscription_id: UUID) -> bool:
        with session_scope(self._session_factory) as session:
            result = self._repo.deactivate_subscription(session, user_id, subscription_id)
            session.commit()
            return result

    def remove_subscription(self, *, user_id: UUID, subscription_id: UUID) -> bool:
        with session_scope(self._session_factory) as session:
            result = self._repo.remove_subscription(session, user_id, subscription_id)
            session.commit()
            return result

    def process_outbox(self, *, batch_size: int = 50) -> dict[str, int]:
        stats = {"processed": 0, "sent": 0, "failed": 0, "superseded": 0}

        with session_scope(self._session_factory) as session:
            pending = self._repo.get_pending_outbox(session, limit=batch_size)
            for entry in pending:
                stats["processed"] += 1
                success = self._deliver_push(session, entry)
                if entry.status == "superseded":
                    stats["superseded"] += 1
                elif success:
                    stats["sent"] += 1
                else:
                    stats["failed"] += 1
            session.commit()

        return stats

    def _deliver_push(self, session, entry) -> bool:
        from app.services.push_delivery import PushDeliveryService

        delivery = PushDeliveryService()
        notification = self._repo.get_by_id(session, entry.notification_id)
        category = notification.category if notification else "system"

        if not delivery.is_configured():
            # VAPID ainda não configurado: bloqueio temporário e recuperável.
            # Nunca marca como "superseded" para não trancar notificações que
            # poderão ser entregues depois que as chaves forem configuradas.
            self._schedule_retry(session, entry, "vapid_not_configured")
            return False

        # Respeita a preferência mesmo que o outbox já exista (ex.: o usuário
        # desabilitou a categoria depois de agendar a entrega).
        if not self._repo.get_preference(session, entry.user_id, category):
            self._repo.update_outbox_after_attempt(
                session, outbox_id=entry.id, status="superseded",
                attempt_count=entry.attempt_count + 1,
            )
            return True

        subs = self._repo.get_subscriptions(session, entry.user_id)
        if not subs:
            self._repo.update_outbox_after_attempt(
                session, outbox_id=entry.id, status="superseded",
                attempt_count=entry.attempt_count + 1,
            )
            return True

        payload = {
            "id": str(notification.id) if notification else str(entry.id),
            "title": notification.title if notification else "Notificacao",
            "body": notification.message if notification else "",
            "category": notification.category if notification else "system",
            "link": notification.link if notification else None,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        any_sent = False
        any_failed_permanent = False

        for sub in subs:
            try:
                result = delivery.deliver(
                    endpoint=sub.endpoint,
                    p256dh_key=sub.p256dh_key,
                    auth_key=sub.auth_key,
                    payload=payload,
                )
                if result.status == "sent":
                    self._repo.record_delivery_attempt(
                        session, outbox_id=entry.id, status="sent",
                    )
                    self._repo.mark_subscription_last_used(session, sub.id)
                    any_sent = True
                elif result.error_code == "subscription_invalid":
                    self._repo.deactivate_subscription(
                        session, entry.user_id, sub.id
                    )
                    self._repo.record_delivery_attempt(
                        session, outbox_id=entry.id, status="failed",
                        error_code=result.error_code,
                        error_message=result.error_message,
                        http_status=result.http_status,
                    )
                    any_failed_permanent = True
                else:
                    self._repo.record_delivery_attempt(
                        session, outbox_id=entry.id, status="failed",
                        error_code=result.error_code,
                        error_message=result.error_message,
                        http_status=result.http_status,
                    )
            except Exception as exc:
                logger.error("Falha ao entregar push: %s", type(exc).__name__)
                self._repo.record_delivery_attempt(
                    session, outbox_id=entry.id, status="failed",
                    error_code="unexpected", error_message="Falha inesperada na entrega push.",
                )

        if any_sent:
            self._repo.update_outbox_after_attempt(
                session, outbox_id=entry.id, status="sent",
                attempt_count=entry.attempt_count + 1,
            )
            return True

        if any_failed_permanent and not any_sent:
            self._repo.update_outbox_after_attempt(
                session, outbox_id=entry.id, status="failed",
                attempt_count=entry.attempt_count + 1,
            )
            return False

        self._schedule_retry(session, entry, "push_failed")
        return False

    def _schedule_retry(self, session, entry, error_code: str | None) -> None:
        attempt_count = entry.attempt_count + 1
        if attempt_count >= entry.max_attempts:
            self._repo.update_outbox_after_attempt(
                session, outbox_id=entry.id, status="failed",
                attempt_count=attempt_count,
                last_error_code=error_code,
                last_error_message="Limite de tentativas atingido",
            )
            return

        backoff_minutes = [1, 5, 30, 120, 720]
        delay_index = min(attempt_count - 1, len(backoff_minutes) - 1)
        next_attempt = datetime.now(timezone.utc) + timedelta(
            minutes=backoff_minutes[delay_index]
        )
        self._repo.update_outbox_after_attempt(
            session, outbox_id=entry.id, status="pending",
            attempt_count=attempt_count,
            next_attempt_at=next_attempt,
            last_error_code=error_code,
        )
