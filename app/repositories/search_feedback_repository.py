"""Persistência de feedback e execuções de busca inteligente (Issue #59)."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import IntelligentSearchRunORM, SearchFeedbackORM
from app.models.search_feedback import (
    FeedbackSentiment,
    IntelligentSearchRun,
    SearchFeedback,
    SearchTrigger,
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SearchFeedbackRepository:
    """Persistência de feedback positivo/negativo, sempre isolado por user_id."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório para feedback.")

    def upsert(self, session: Session, feedback: SearchFeedback) -> SearchFeedback:
        self._validate_user_id(feedback.user_id)
        row = session.scalar(
            select(SearchFeedbackORM).where(
                SearchFeedbackORM.user_id == feedback.user_id,
                SearchFeedbackORM.vacancy_id == feedback.vacancy_id,
            )
        )
        now = _utc_now()
        if row is None:
            row = SearchFeedbackORM(
                id=feedback.id,
                user_id=feedback.user_id,
                vacancy_id=feedback.vacancy_id,
                sentiment=feedback.sentiment.value,
                reason=feedback.reason,
                company=feedback.company,
                work_mode=feedback.work_mode,
                created_at=feedback.created_at,
                updated_at=now,
            )
            session.add(row)
        else:
            row.sentiment = feedback.sentiment.value
            row.reason = feedback.reason
            if feedback.company:
                row.company = feedback.company
            if feedback.work_mode:
                row.work_mode = feedback.work_mode
            row.updated_at = now
        session.flush()
        return self._to_domain(row)

    def get_by_user_and_vacancy(
        self, session: Session, user_id: UUID, vacancy_id: UUID
    ) -> SearchFeedback | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(SearchFeedbackORM).where(
                SearchFeedbackORM.user_id == user_id,
                SearchFeedbackORM.vacancy_id == vacancy_id,
            )
        )
        return self._to_domain(row) if row else None

    def list_by_user(
        self, session: Session, user_id: UUID, *, limit: int = 100
    ) -> list[SearchFeedback]:
        self._validate_user_id(user_id)
        rows = session.scalars(
            select(SearchFeedbackORM)
            .where(SearchFeedbackORM.user_id == user_id)
            .order_by(SearchFeedbackORM.updated_at.desc())
            .limit(limit)
        ).all()
        return [self._to_domain(row) for row in rows]

    def delete_for_user(
        self, session: Session, user_id: UUID, vacancy_id: UUID
    ) -> bool:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(SearchFeedbackORM).where(
                SearchFeedbackORM.user_id == user_id,
                SearchFeedbackORM.vacancy_id == vacancy_id,
            )
        )
        if row is None:
            return False
        session.delete(row)
        session.flush()
        return True

    @staticmethod
    def _to_domain(row: SearchFeedbackORM) -> SearchFeedback:
        return SearchFeedback(
            id=row.id,
            user_id=row.user_id,
            vacancy_id=row.vacancy_id,
            sentiment=FeedbackSentiment(row.sentiment),
            reason=row.reason,
            company=row.company,
            work_mode=row.work_mode,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class IntelligentSearchRunRepository:
    """Persistência do histórico de execuções de busca inteligente."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório para execuções de busca.")

    def create(self, session: Session, run: IntelligentSearchRun) -> IntelligentSearchRun:
        self._validate_user_id(run.user_id)
        row = IntelligentSearchRunORM(
            id=run.id,
            user_id=run.user_id,
            trigger=run.trigger.value,
            status=run.status,
            provider_ids_json=list(run.provider_ids),
            failures_json=list(run.failures),
            total_raw=run.total_raw,
            total_unique=run.total_unique,
            deduplicated_count=run.deduplicated_count,
            items_json=list(run.items),
            window_key=run.window_key,
            started_at=run.started_at,
            finished_at=run.finished_at,
        )
        session.add(row)
        session.flush()
        return self._to_domain(row)

    def get_by_id_for_user(
        self, session: Session, user_id: UUID, run_id: UUID
    ) -> IntelligentSearchRun | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(IntelligentSearchRunORM).where(
                IntelligentSearchRunORM.id == run_id,
                IntelligentSearchRunORM.user_id == user_id,
            )
        )
        return self._to_domain(row) if row else None

    def get_by_user_window(
        self, session: Session, user_id: UUID, window_key: str
    ) -> IntelligentSearchRun | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(IntelligentSearchRunORM).where(
                IntelligentSearchRunORM.user_id == user_id,
                IntelligentSearchRunORM.window_key == window_key,
            )
        )
        return self._to_domain(row) if row else None

    def list_by_user(
        self, session: Session, user_id: UUID, *, limit: int = 20, offset: int = 0
    ) -> list[IntelligentSearchRun]:
        self._validate_user_id(user_id)
        rows = session.scalars(
            select(IntelligentSearchRunORM)
            .where(IntelligentSearchRunORM.user_id == user_id)
            .order_by(IntelligentSearchRunORM.started_at.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return [self._to_domain(row) for row in rows]

    @staticmethod
    def _to_domain(row: IntelligentSearchRunORM) -> IntelligentSearchRun:
        return IntelligentSearchRun(
            id=row.id,
            user_id=row.user_id,
            trigger=SearchTrigger(row.trigger),
            status=row.status,
            provider_ids=tuple(str(p) for p in (row.provider_ids_json or [])),
            failures=tuple(dict(f) for f in (row.failures_json or [])),
            total_raw=row.total_raw,
            total_unique=row.total_unique,
            deduplicated_count=row.deduplicated_count,
            items=tuple(dict(i) for i in (row.items_json or [])),
            window_key=row.window_key,
            started_at=row.started_at,
            finished_at=row.finished_at,
        )
