"""Consultas e gravações de vínculos de identidade social."""

from datetime import datetime
from typing import Sequence
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import SocialIdentityORM, UserORM


class SocialIdentityRepository:
    """Mantém o vínculo entre uma conta Nexus e um provedor social externo."""

    def get_by_provider_subject(
        self, session: Session, provider: str, subject: str
    ) -> SocialIdentityORM | None:
        return session.scalar(
            select(SocialIdentityORM).where(
                SocialIdentityORM.provider == provider,
                SocialIdentityORM.subject == subject,
            )
        )

    def get_by_user_provider(
        self, session: Session, user_id: UUID, provider: str
    ) -> SocialIdentityORM | None:
        return session.scalar(
            select(SocialIdentityORM).where(
                SocialIdentityORM.user_id == user_id,
                SocialIdentityORM.provider == provider,
            )
        )

    def list_providers_by_user(self, session: Session, user_id: UUID) -> Sequence[str]:
        rows = session.scalars(
            select(SocialIdentityORM.provider).where(
                SocialIdentityORM.user_id == user_id
            )
        ).all()
        return list(rows)

    def create(
        self, session: Session, user_id: UUID, provider: str, subject: str
    ) -> SocialIdentityORM:
        identity = SocialIdentityORM(
            user_id=user_id, provider=provider, subject=subject
        )
        session.add(identity)
        session.flush()
        return identity

    def delete(self, session: Session, user_id: UUID, provider: str) -> bool:
        identity = self.get_by_user_provider(session, user_id, provider)
        if identity is None:
            return False
        session.delete(identity)
        session.flush()
        return True

    def delete_all_for_user(self, session: Session, user_id: UUID) -> None:
        session.execute(
            delete(SocialIdentityORM).where(SocialIdentityORM.user_id == user_id)
        )
        session.flush()
