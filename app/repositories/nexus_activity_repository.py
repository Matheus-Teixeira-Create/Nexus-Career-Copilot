"""Persistência append-only de atividades e consultas de prontidão do Nexus."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    NexusActivityORM,
    ApplicationDraftORM,
    ApplicationORM,
    ProfessionalProfileORM,
    SavedJobORM,
    SearchCriteriaORM,
)
from app.models.nexus_activity import (
    NexusActivity,
    NexusActivityReason,
    NexusActivityResult,
    NexusActivityType,
)


class NexusActivityRepository:
    """Oferece inserção e leitura; deliberadamente não implementa update/delete."""

    def add(self, session: Session, activity: NexusActivity) -> NexusActivity:
        row = NexusActivityORM(
            id=activity.id, user_id=activity.user_id, occurred_at=activity.occurred_at,
            activity_type=activity.activity_type.value, result=activity.result.value,
            reason_code=activity.reason_code.value if activity.reason_code else None,
            vacancy_id=activity.vacancy_id, draft_id=activity.draft_id,
            items_count=activity.items_count,
        )
        session.add(row)
        session.flush()
        return self._to_domain(row)

    def list_by_user(
        self,
        session: Session,
        user_id: UUID,
        *,
        activity_type: NexusActivityType | None = None,
        result: NexusActivityResult | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[NexusActivity, ...]:
        statement = select(NexusActivityORM).where(NexusActivityORM.user_id == user_id)
        if activity_type is not None:
            statement = statement.where(NexusActivityORM.activity_type == activity_type.value)
        if result is not None:
            statement = statement.where(NexusActivityORM.result == result.value)
        rows = session.scalars(
            statement.order_by(NexusActivityORM.occurred_at.desc(), NexusActivityORM.id.desc())
            .offset(offset).limit(limit)
        ).all()
        return tuple(self._to_domain(row) for row in rows)

    def latest_at(self, session: Session, user_id: UUID) -> datetime | None:
        value = session.scalar(
            select(NexusActivityORM.occurred_at)
            .where(NexusActivityORM.user_id == user_id)
            .order_by(NexusActivityORM.occurred_at.desc(), NexusActivityORM.id.desc())
            .limit(1)
        )
        if value is None:
            return None
        return value.replace(
            tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

    @staticmethod
    def readiness_counts(session: Session, user_id: UUID) -> dict[str, int | bool]:
        profile_exists = session.scalar(
            select(
                ProfessionalProfileORM.id).where(
                ProfessionalProfileORM.user_id == user_id).limit(1)
        ) is not None
        criteria_exists = session.scalar(
            select(SearchCriteriaORM.id).where(SearchCriteriaORM.user_id == user_id).limit(1)
        ) is not None

        def count(statement) -> int:
            return int(session.scalar(statement) or 0)

        return {
            "profile_exists": profile_exists,
            "criteria_exists": criteria_exists,
            "saved_vacancies_count": count(
                select(func.count()).select_from(SavedJobORM).where(SavedJobORM.user_id == user_id)
            ),
            "drafts_count": count(
                select(
                    func.count()).select_from(ApplicationDraftORM).where(
                    ApplicationDraftORM.user_id == user_id)
            ),
            "active_applications_count": count(
                select(func.count()).select_from(ApplicationORM)
                .where(
                    ApplicationORM.user_id == user_id,
                    ApplicationORM.status.notin_(("rejected", "cancelled")),
                )
            ),
        }

    @staticmethod
    def _to_domain(row: NexusActivityORM) -> NexusActivity:
        occurred_at = row.occurred_at
        if occurred_at.tzinfo is None:
            occurred_at = occurred_at.replace(tzinfo=timezone.utc)
        return NexusActivity(
            id=row.id, user_id=row.user_id, occurred_at=occurred_at,
            activity_type=NexusActivityType(row.activity_type),
            result=NexusActivityResult(row.result),
            reason_code=NexusActivityReason(row.reason_code) if row.reason_code else None,
            vacancy_id=row.vacancy_id, draft_id=row.draft_id, items_count=row.items_count,
        )
