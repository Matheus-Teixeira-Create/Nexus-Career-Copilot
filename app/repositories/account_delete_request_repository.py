"""Consultas e gravações de pedidos de exclusão de conta por link de e-mail."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import AccountDeleteRequestORM


class AccountDeleteRequestRepository:
    """Mantém links de uso único para exclusão de contas sem senha."""

    def create(
        self,
        session: Session,
        user_id: UUID,
        token_hash: str,
        expires_at: datetime,
    ) -> AccountDeleteRequestORM:
        request = AccountDeleteRequestORM(
            user_id=user_id,
            token_hash=token_hash,
            expires_at=expires_at,
        )
        session.add(request)
        session.flush()
        return request

    def get_by_token_hash(
        self, session: Session, token_hash: str
    ) -> AccountDeleteRequestORM | None:
        return session.scalar(
            select(AccountDeleteRequestORM).where(
                AccountDeleteRequestORM.token_hash == token_hash
            )
        )

    def mark_used(self, session: Session, token_hash: str) -> bool:
        request = self.get_by_token_hash(session, token_hash)
        if request is None or request.used_at is not None:
            return False
        request.used_at = datetime.now(timezone.utc)
        session.add(request)
        session.flush()
        return True

    def delete_all_for_user(self, session: Session, user_id: UUID) -> None:
        session.execute(
            delete(AccountDeleteRequestORM).where(
                AccountDeleteRequestORM.user_id == user_id
            )
        )
        session.flush()
