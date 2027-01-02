"""Persistência de conversas e versões de currículo com isolamento por usuário."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.db.models import CurriculumConversationORM, CurriculumVersionORM
from app.models.curriculum import (
    CurriculumConversation,
    CurriculumDraft,
    CurriculumGapQuestion,
    CurriculumVersionRecord,
)
from app.models.user_preference import AssistantMessage


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class CurriculumConversationRepository:
    """CRUD isolado por usuário e com controle otimista de concorrência."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório.")

    @staticmethod
    def _to_domain(row: CurriculumConversationORM) -> CurriculumConversation:
        messages = tuple(AssistantMessage.from_dict(m) for m in (row.messages_json or []))
        questions = tuple(CurriculumGapQuestion.from_dict(q) for q in (row.questions_json or []))
        draft = CurriculumDraft.from_dict(row.draft_json or {})
        return CurriculumConversation(
            id=row.id,
            user_id=row.user_id,
            title=row.title,
            version=row.version,
            messages=messages,
            draft=draft,
            questions=questions,
            summary=row.summary,
            ai_provider_used=row.ai_provider_used,
            ai_model_used=row.ai_model_used,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    def list_for_user(
        self, session: Session, user_id: UUID, *, limit: int = 30
    ) -> list[CurriculumConversation]:
        self._validate_user_id(user_id)
        rows = session.scalars(
            select(CurriculumConversationORM)
            .where(CurriculumConversationORM.user_id == user_id)
            .order_by(CurriculumConversationORM.updated_at.desc(), CurriculumConversationORM.id)
            .limit(limit)
        ).all()
        return [self._to_domain(row) for row in rows]

    def get_by_id_for_user(
        self, session: Session, user_id: UUID, conversation_id: UUID
    ) -> CurriculumConversation | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(CurriculumConversationORM).where(
                CurriculumConversationORM.id == conversation_id,
                CurriculumConversationORM.user_id == user_id,
            )
        )
        return self._to_domain(row) if row else None

    def save(
        self,
        session: Session,
        record: CurriculumConversation,
        *,
        expected_version: int | None = None,
    ) -> CurriculumConversation:
        self._validate_user_id(record.user_id)
        now = _utc_now()
        row = session.scalar(
            select(CurriculumConversationORM).where(
                CurriculumConversationORM.id == record.id,
                CurriculumConversationORM.user_id == record.user_id,
            )
        )
        if row is None:
            if expected_version is not None:
                raise StaleDataError("Conversa não encontrada para a versão esperada.")
            row = CurriculumConversationORM(
                id=record.id,
                user_id=record.user_id,
                title=record.title,
                version=1,
                messages_json=[m.to_dict() for m in record.messages],
                draft_json=record.draft.to_dict(),
                questions_json=[q.to_dict() for q in record.questions],
                summary=record.summary,
                ai_provider_used=record.ai_provider_used,
                ai_model_used=record.ai_model_used,
                created_at=record.created_at or now,
                updated_at=now,
            )
            session.add(row)
        else:
            if expected_version is not None and row.version != expected_version:
                raise StaleDataError("A conversa foi atualizada simultaneamente.")
            row.title = record.title
            row.version = row.version + 1
            row.messages_json = [m.to_dict() for m in record.messages]
            row.draft_json = record.draft.to_dict()
            row.questions_json = [q.to_dict() for q in record.questions]
            row.summary = record.summary
            row.ai_provider_used = record.ai_provider_used
            row.ai_model_used = record.ai_model_used
            row.updated_at = now
        session.flush()
        return self._to_domain(row)

    def delete_for_user(
        self, session: Session, user_id: UUID, conversation_id: UUID
    ) -> bool:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(CurriculumConversationORM).where(
                CurriculumConversationORM.id == conversation_id,
                CurriculumConversationORM.user_id == user_id,
            )
        )
        if row is None:
            return False
        session.delete(row)
        session.flush()
        return True


class CurriculumVersionRepository:
    """Persistência do histórico identificável de versões de currículo."""

    @staticmethod
    def _to_domain(row: CurriculumVersionORM) -> CurriculumVersionRecord:
        return CurriculumVersionRecord(
            id=row.id,
            user_id=row.user_id,
            conversation_id=row.conversation_id,
            document_id=row.document_id,
            version_number=row.version_number,
            filename=row.filename,
            target_role=row.target_role,
            snapshot=CurriculumDraft.from_dict(row.snapshot_json or {}),
            created_at=row.created_at,
        )

    def get_next_version_number(
        self, session: Session, user_id: UUID, *, document_id: UUID | None = None
    ) -> int:
        stmt = select(func.max(CurriculumVersionORM.version_number)).where(
            CurriculumVersionORM.user_id == user_id
        )
        if document_id is not None:
            stmt = stmt.where(CurriculumVersionORM.document_id == document_id)
        current_max = session.scalar(stmt)
        return int(current_max or 0) + 1

    def create(
        self, session: Session, record: CurriculumVersionRecord
    ) -> CurriculumVersionRecord:
        row = CurriculumVersionORM(
            id=record.id,
            user_id=record.user_id,
            conversation_id=record.conversation_id,
            document_id=record.document_id,
            version_number=record.version_number,
            filename=record.filename,
            target_role=record.target_role,
            snapshot_json=record.snapshot.to_dict(),
            created_at=record.created_at or _utc_now(),
        )
        session.add(row)
        session.flush()
        return self._to_domain(row)

    def list_for_user(
        self,
        session: Session,
        user_id: UUID,
        *,
        conversation_id: UUID | None = None,
        limit: int = 50,
    ) -> list[CurriculumVersionRecord]:
        stmt = select(CurriculumVersionORM).where(CurriculumVersionORM.user_id == user_id)
        if conversation_id is not None:
            stmt = stmt.where(CurriculumVersionORM.conversation_id == conversation_id)
        rows = session.scalars(
            stmt.order_by(
                CurriculumVersionORM.created_at.desc(),
                CurriculumVersionORM.version_number.desc(),
            ).limit(limit)
        ).all()
        return [self._to_domain(row) for row in rows]
