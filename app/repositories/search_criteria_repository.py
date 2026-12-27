"""Persistência de critérios de busca, sempre delimitados por usuário."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.db.models import SearchCriteriaORM, SearchCriteriaSessionORM, SearchCriteriaSkillORM
from app.models.search_criteria import (
    ConversationMessage,
    CriteriaSessionStatus,
    SearchCriteria,
    SearchCriteriaSession,
    StructuredCriteriaDraft,
)


class SearchCriteriaRepository:
    """Converte critérios de domínio para registros relacionais e vice-versa."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório para persistir critérios.")

    def get_by_user_id(self, session: Session, user_id: UUID) -> SearchCriteria | None:
        self._validate_user_id(user_id)
        row = session.scalar(select(SearchCriteriaORM).where(SearchCriteriaORM.user_id == user_id))
        versions = session.info.setdefault("personal_data_versions", {})
        versions[(SearchCriteriaORM, user_id)] = row.version if row else None
        return self._to_domain(row) if row else None

    def save(self, session: Session, user_id: UUID, criteria: SearchCriteria) -> SearchCriteria:
        self._validate_user_id(user_id)
        if not isinstance(criteria, SearchCriteria):
            raise TypeError("criteria deve ser SearchCriteria.")
        row = session.scalar(select(SearchCriteriaORM).where(SearchCriteriaORM.user_id == user_id))
        versions = session.info.get("personal_data_versions", {})
        version_key = (SearchCriteriaORM, user_id)
        if version_key in versions:
            expected_version = versions.pop(version_key)
            if (row is None) != (expected_version is None) or (
                row is not None and row.version != expected_version
            ):
                raise StaleDataError("Os critérios foram alterados durante a requisição.")
        if row is None:
            row = SearchCriteriaORM(user_id=user_id)
            session.add(row)
        else:
            # Força uma escrita versionada mesmo quando só as listas mudaram.
            row.version += 1
        row.skills.clear()
        row.professional_area = criteria.professional_area
        row.desired_title = criteria.desired_title
        row.work_mode = criteria.work_mode.value if criteria.work_mode else None
        row.location = criteria.location
        row.seniority = criteria.seniority
        row.salary_min = criteria.salary_min
        row.salary_max = criteria.salary_max
        # Exclui os órfãos antes de inserir os novos itens que podem ter os
        # mesmos nomes. O flush continua dentro da transação do chamador.
        session.flush()
        row.skills = [
            SearchCriteriaSkillORM(name=name, position=index)
            for index, name in enumerate(criteria.skills)
        ]
        session.flush()
        return self._to_domain(row)

    def delete_by_user_id(self, session: Session, user_id: UUID) -> bool:
        self._validate_user_id(user_id)
        row = session.scalar(select(SearchCriteriaORM).where(SearchCriteriaORM.user_id == user_id))
        if row is None:
            return False
        session.delete(row)
        session.flush()
        return True

    @staticmethod
    def _to_domain(row: SearchCriteriaORM) -> SearchCriteria:
        return SearchCriteria(
            professional_area=row.professional_area,
            desired_title=row.desired_title,
            work_mode=row.work_mode,
            location=row.location,
            seniority=row.seniority,
            salary_min=row.salary_min,
            salary_max=row.salary_max,
            skills=tuple(skill.name for skill in row.skills),
        )


class SearchCriteriaSessionRepository:
    """Persistência das sessões conversacionais de critérios, isoladas por usuário."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório para sessões de critérios.")

    def create(
        self,
        session: Session,
        record: SearchCriteriaSession,
    ) -> SearchCriteriaSession:
        self._validate_user_id(record.user_id)
        row = SearchCriteriaSessionORM(
            id=record.id,
            user_id=record.user_id,
            title=record.title,
            status=record.status.value,
            messages_json=[m.to_dict() for m in record.messages],
            draft_json=record.draft.to_dict(),
            confirmed_snapshot_json=record.confirmed_snapshot,
            change_history_json=list(record.change_history),
            ai_provider_used=record.ai_provider_used,
            ai_model_used=record.ai_model_used,
            created_at=record.created_at,
            updated_at=record.updated_at,
            confirmed_at=record.confirmed_at,
        )
        session.add(row)
        session.flush()
        return self._to_domain(row)

    def get_by_id_for_user(
        self,
        session: Session,
        user_id: UUID,
        session_id: UUID,
    ) -> SearchCriteriaSession | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(SearchCriteriaSessionORM).where(
                SearchCriteriaSessionORM.id == session_id,
                SearchCriteriaSessionORM.user_id == user_id,
            )
        )
        return self._to_domain(row) if row else None

    def list_by_user(
        self,
        session: Session,
        user_id: UUID,
        *,
        limit: int = 50,
        offset: int = 0,
    ) -> list[SearchCriteriaSession]:
        self._validate_user_id(user_id)
        rows = session.scalars(
            select(SearchCriteriaSessionORM)
            .where(SearchCriteriaSessionORM.user_id == user_id)
            .order_by(SearchCriteriaSessionORM.updated_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return [self._to_domain(row) for row in rows]

    def save(
        self,
        session: Session,
        record: SearchCriteriaSession,
        *,
        expected_version: int | None = None,
    ) -> SearchCriteriaSession:
        self._validate_user_id(record.user_id)
        row = session.scalar(
            select(SearchCriteriaSessionORM).where(
                SearchCriteriaSessionORM.id == record.id,
                SearchCriteriaSessionORM.user_id == record.user_id,
            )
        )
        if row is None:
            raise LookupError("Sessão de critérios não encontrada para este usuário.")
        if expected_version is not None and row.version != expected_version:
            raise StaleDataError("A sessão foi alterada durante a requisição.")
        row.title = record.title
        row.status = record.status.value
        row.messages_json = [m.to_dict() for m in record.messages]
        row.draft_json = record.draft.to_dict()
        row.confirmed_snapshot_json = record.confirmed_snapshot
        row.change_history_json = list(record.change_history)
        row.ai_provider_used = record.ai_provider_used
        row.ai_model_used = record.ai_model_used
        row.updated_at = record.updated_at
        row.confirmed_at = record.confirmed_at
        session.flush()
        return self._to_domain(row)

    def delete_for_user(
        self,
        session: Session,
        user_id: UUID,
        session_id: UUID,
    ) -> bool:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(SearchCriteriaSessionORM).where(
                SearchCriteriaSessionORM.id == session_id,
                SearchCriteriaSessionORM.user_id == user_id,
            )
        )
        if row is None:
            return False
        session.delete(row)
        session.flush()
        return True

    @staticmethod
    def _to_domain(row: SearchCriteriaSessionORM) -> SearchCriteriaSession:
        return SearchCriteriaSession(
            id=row.id,
            user_id=row.user_id,
            title=row.title,
            status=CriteriaSessionStatus(row.status),
            messages=tuple(
                ConversationMessage.from_dict(item) for item in (row.messages_json or [])
            ),
            draft=StructuredCriteriaDraft.from_dict(row.draft_json or {}),
            confirmed_snapshot=dict(row.confirmed_snapshot_json)
            if row.confirmed_snapshot_json is not None
            else None,
            change_history=tuple(dict(item) for item in (row.change_history_json or [])),
            ai_provider_used=row.ai_provider_used,
            ai_model_used=row.ai_model_used,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
            confirmed_at=row.confirmed_at,
        )
