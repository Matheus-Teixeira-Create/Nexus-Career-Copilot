"""Consultas e gravações de contas de usuário."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import UserORM


class UserRepository:
    """Mantém a persistência de usuários fora do serviço de autenticação."""

    def get_by_normalized_email(self, session: Session, email: str) -> UserORM | None:
        return session.scalar(select(UserORM).where(UserORM.email_normalized == email))

    def get_by_id(self, session: Session, user_id: UUID) -> UserORM | None:
        return session.get(UserORM, user_id)

    def create(
        self,
        session: Session,
        email: str,
        email_normalized: str,
        password_hash: str,
        *,
        email_verified: bool = False,
        full_name: str | None = None,
        display_name: str | None = None,
        phone_e164: str | None = None,
        phone_consent_at: datetime | None = None,
        phone_consent_version: str | None = None,
    ) -> UserORM:
        user = UserORM(
            email=email,
            email_normalized=email_normalized,
            password_hash=password_hash,
            is_active=True,
            email_verified=email_verified,
            full_name=full_name,
            display_name=display_name,
            phone_e164=phone_e164,
            phone_consent_at=phone_consent_at,
            phone_consent_version=phone_consent_version,
        )
        session.add(user)
        session.flush()
        return user

    def update_password_hash(self, user: UserORM, password_hash: str) -> None:
        user.password_hash = password_hash

    def update_profile(
        self,
        session: Session,
        user: UserORM,
        *,
        full_name: str | None = None,
        display_name: str | None = None,
        phone_e164: str | None = None,
        phone_consent_at: datetime | None = None,
        phone_consent_version: str | None = None,
    ) -> None:
        if full_name is not None:
            user.full_name = full_name
        if display_name is not None:
            user.display_name = display_name
        if phone_e164 is not None:
            user.phone_e164 = phone_e164
        if phone_consent_at is not None:
            user.phone_consent_at = phone_consent_at
        if phone_consent_version is not None:
            user.phone_consent_version = phone_consent_version
        session.add(user)
        session.flush()
