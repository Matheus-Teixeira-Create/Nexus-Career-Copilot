"""Persistência de preferências memorizadas e conversas centrais (Issue #58)."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.db.models import AssistantConversationORM, UserPreferenceORM
from app.models.user_preference import (
    AssistantContradiction,
    AssistantConversation,
    AssistantMessage,
    AssistantQuestion,
    PreferencePriority,
    PreferenceSource,
    PreferenceStatus,
    UserPreference,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class UserPreferenceRepository:
    """Persistência das preferências do usuário, sempre isoladas por user_id."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório para persistir preferências.")

    def list_by_user(
        self,
        session: Session,
        user_id: UUID,
        *,
        include_removed: bool = False,
        status: PreferenceStatus | None = None,
    ) -> list[UserPreference]:
        self._validate_user_id(user_id)
        stmt = select(UserPreferenceORM).where(UserPreferenceORM.user_id == user_id)
        if status is not None:
            stmt = stmt.where(UserPreferenceORM.status == status.value)
        elif not include_removed:
            stmt = stmt.where(UserPreferenceORM.status != PreferenceStatus.REMOVED.value)
        stmt = stmt.order_by(UserPreferenceORM.updated_at.desc())
        rows = session.scalars(stmt).all()
        return [self._to_domain(row) for row in rows]

    def get_by_id_for_user(
        self,
        session: Session,
        user_id: UUID,
        preference_id: UUID,
    ) -> UserPreference | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(UserPreferenceORM).where(
                UserPreferenceORM.id == preference_id,
                UserPreferenceORM.user_id == user_id,
            )
        )
        return self._to_domain(row) if row else None

    def get_by_category_for_user(
        self,
        session: Session,
        user_id: UUID,
        category: str,
        *,
        negated: bool = False,
    ) -> UserPreference | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(UserPreferenceORM).where(
                UserPreferenceORM.user_id == user_id,
                UserPreferenceORM.category == category,
                UserPreferenceORM.negated == negated,
            )
        )
        return self._to_domain(row) if row else None

    def upsert(self, session: Session, preference: UserPreference) -> UserPreference:
        self._validate_user_id(preference.user_id)
        row = session.scalar(
            select(UserPreferenceORM).where(
                UserPreferenceORM.user_id == preference.user_id,
                UserPreferenceORM.category == preference.category,
                UserPreferenceORM.negated == preference.negated,
            )
        )
        if row is None:
            row = UserPreferenceORM(
                id=preference.id,
                user_id=preference.user_id,
                category=preference.category,
                value_json=preference.value,
                priority=preference.priority.value,
                source=preference.source.value,
                status=preference.status.value,
                confidence=preference.confidence,
                negated=preference.negated,
                change_history_json=list(preference.change_history),
                created_at=preference.created_at,
                updated_at=preference.updated_at,
            )
            session.add(row)
        else:
            row.value_json = preference.value
            row.priority = preference.priority.value
            row.source = preference.source.value
            row.status = preference.status.value
            row.confidence = preference.confidence
            row.change_history_json = list(preference.change_history[-50:])
            row.updated_at = preference.updated_at
        session.flush()
        return self._to_domain(row)

    def save(
        self,
        session: Session,
        preference: UserPreference,
        *,
        expected_version: int | None = None,
    ) -> UserPreference:
        self._validate_user_id(preference.user_id)
        row = session.scalar(
            select(UserPreferenceORM).where(
                UserPreferenceORM.id == preference.id,
                UserPreferenceORM.user_id == preference.user_id,
            )
        )
        if row is None:
            raise LookupError("Preferência não encontrada para este usuário.")
        if expected_version is not None and row.version != expected_version:
            raise StaleDataError("A preferência foi alterada durante a requisição.")
        row.value_json = preference.value
        row.priority = preference.priority.value
        row.source = preference.source.value
        row.status = preference.status.value
        row.confidence = preference.confidence
        row.negated = preference.negated
        row.change_history_json = list(preference.change_history[-50:])
        row.updated_at = preference.updated_at
        session.flush()
        return self._to_domain(row)

    def soft_delete_for_user(
        self,
        session: Session,
        user_id: UUID,
        preference_id: UUID,
    ) -> bool:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(UserPreferenceORM).where(
                UserPreferenceORM.id == preference_id,
                UserPreferenceORM.user_id == user_id,
            )
        )
        if row is None:
            return False
        now = _utc_now()
        history = list(row.change_history_json or [])
        history.append({"event": "removed", "at": now.isoformat()})
        row.status = PreferenceStatus.REMOVED.value
        row.change_history_json = history[-50:]
        row.updated_at = now
        session.flush()
        return True

    @staticmethod
    def _to_domain(row: UserPreferenceORM) -> UserPreference:
        return UserPreference(
            id=row.id,
            user_id=row.user_id,
            category=row.category,
            value=row.value_json,
            priority=PreferencePriority(row.priority),
            source=PreferenceSource(row.source),
            status=PreferenceStatus(row.status),
            confidence=float(row.confidence),
            negated=bool(row.negated),
            change_history=tuple(dict(item) for item in (row.change_history_json or [])),
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class AssistantConversationRepository:
    """Persistência das conversas do assistente central, isoladas por user_id."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório para conversas do assistente.")

    def create(
        self,
        session: Session,
        record: AssistantConversation,
    ) -> AssistantConversation:
        self._validate_user_id(record.user_id)
        row = AssistantConversationORM(
            id=record.id,
            user_id=record.user_id,
            title=record.title,
            messages_json=[m.to_dict() for m in record.messages],
            summary=record.summary,
            detected_intent=record.detected_intent,
            contradictions_json=[c.to_dict() for c in record.contradictions],
            questions_json=[q.to_dict() for q in record.questions],
            synced_criteria_fields_json=list(record.synced_criteria_fields),
            ai_provider_used=record.ai_provider_used,
            ai_model_used=record.ai_model_used,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
        session.add(row)
        session.flush()
        return self._to_domain(row)

    def get_by_id_for_user(
        self,
        session: Session,
        user_id: UUID,
        conversation_id: UUID,
    ) -> AssistantConversation | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(AssistantConversationORM).where(
                AssistantConversationORM.id == conversation_id,
                AssistantConversationORM.user_id == user_id,
            )
        )
        return self._to_domain(row) if row else None

    def list_by_user(
        self,
        session: Session,
        user_id: UUID,
        *,
        limit: int = 30,
        offset: int = 0,
    ) -> list[AssistantConversation]:
        self._validate_user_id(user_id)
        rows = session.scalars(
            select(AssistantConversationORM)
            .where(AssistantConversationORM.user_id == user_id)
            .order_by(AssistantConversationORM.updated_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return [self._to_domain(row) for row in rows]

    def save(
        self,
        session: Session,
        record: AssistantConversation,
        *,
        expected_version: int | None = None,
    ) -> AssistantConversation:
        self._validate_user_id(record.user_id)
        row = session.scalar(
            select(AssistantConversationORM).where(
                AssistantConversationORM.id == record.id,
                AssistantConversationORM.user_id == record.user_id,
            )
        )
        if row is None:
            raise LookupError("Conversa não encontrada para este usuário.")
        if expected_version is not None and row.version != expected_version:
            raise StaleDataError("A conversa foi alterada durante a requisição.")
        row.title = record.title
        row.messages_json = [m.to_dict() for m in record.messages]
        row.summary = record.summary
        row.detected_intent = record.detected_intent
        row.contradictions_json = [c.to_dict() for c in record.contradictions]
        row.questions_json = [q.to_dict() for q in record.questions]
        row.synced_criteria_fields_json = list(record.synced_criteria_fields)
        row.ai_provider_used = record.ai_provider_used
        row.ai_model_used = record.ai_model_used
        row.updated_at = record.updated_at
        session.flush()
        return self._to_domain(row)

    def delete_for_user(
        self,
        session: Session,
        user_id: UUID,
        conversation_id: UUID,
    ) -> bool:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(AssistantConversationORM).where(
                AssistantConversationORM.id == conversation_id,
                AssistantConversationORM.user_id == user_id,
            )
        )
        if row is None:
            return False
        session.delete(row)
        session.flush()
        return True

    @staticmethod
    def _to_domain(row: AssistantConversationORM) -> AssistantConversation:
        return AssistantConversation(
            id=row.id,
            user_id=row.user_id,
            title=row.title,
            messages=tuple(
                AssistantMessage.from_dict(item) for item in (row.messages_json or [])
            ),
            summary=row.summary,
            detected_intent=row.detected_intent,
            contradictions=tuple(
                AssistantContradiction.from_dict(item)
                for item in (row.contradictions_json or [])
            ),
            questions=tuple(
                AssistantQuestion.from_dict(item) for item in (row.questions_json or [])
            ),
            synced_criteria_fields=tuple(
                str(f) for f in (row.synced_criteria_fields_json or [])
            ),
            ai_provider_used=row.ai_provider_used,
            ai_model_used=row.ai_model_used,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
