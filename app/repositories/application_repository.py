"""Persistência de candidaturas com escopo obrigatório por usuário."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.exc import StaleDataError

from app.db.models import (
    ApplicationHistoryORM,
    ApplicationORM,
    ApplicationSnapshotORM,
)
from app.models.application import (
    Application,
    ApplicationEventType,
    ApplicationHistoryEvent,
    ApplicationSnapshotItem,
    ApplicationStatus,
)


class ApplicationRepository:
    def create(self, session: Session, application: Application) -> Application:
        row = ApplicationORM(
            id=application.id, user_id=application.user_id, vacancy_id=application.vacancy_id,
            draft_id=application.draft_id, vacancy_title=application.vacancy_title,
            company_name=application.company_name, platform=application.platform,
            status=application.status.value, applied_at=application.applied_at,
            notes=application.notes, outcome=application.outcome, version=1,
            created_at=application.created_at, updated_at=application.updated_at,
        )
        row.snapshot = [
            ApplicationSnapshotORM(
                item_type=item.item_type,
                position=item.position,
                label=item.label,
                content=item.content,
            )
            for item in application.snapshot
        ]
        row.history = [self._history_to_orm(event) for event in application.history]
        session.add(row)
        session.flush()
        return self._to_domain(row)

    def get_by_id(self, session: Session, user_id: UUID,
                  application_id: UUID) -> Application | None:
        row = session.scalar(
            select(ApplicationORM)
            .options(selectinload(ApplicationORM.snapshot), selectinload(ApplicationORM.history))
            .execution_options(populate_existing=True)
            .where(ApplicationORM.id == application_id, ApplicationORM.user_id == user_id)
        )
        return self._to_domain(row) if row else None

    def list_by_user(
        self, session: Session, user_id: UUID, *, status: ApplicationStatus | None = None,
        offset: int = 0, limit: int = 50,
    ) -> tuple[Application, ...]:
        statement = (
            select(ApplicationORM)
            .where(ApplicationORM.user_id == user_id)
        )
        if status is not None:
            statement = statement.where(ApplicationORM.status == status.value)
        rows = session.scalars(
            statement.order_by(ApplicationORM.created_at.desc(), ApplicationORM.id)
            .offset(offset).limit(limit)
        ).all()
        return tuple(self._to_domain(row, include_details=False) for row in rows)

    def update(self, session: Session, user_id: UUID,
               application: Application) -> Application | None:
        row = session.scalar(
            select(ApplicationORM)
            .options(selectinload(ApplicationORM.snapshot), selectinload(ApplicationORM.history))
            .where(ApplicationORM.id == application.id, ApplicationORM.user_id == user_id)
        )
        if row is None:
            return None
        if application.version != row.version + 1:
            raise StaleDataError("Application version changed.")
        row.status = application.status.value
        row.applied_at = application.applied_at
        row.notes = application.notes
        row.outcome = application.outcome
        row.platform = application.platform
        row.updated_at = application.updated_at
        known = {event.id for event in row.history}
        row.history.extend(
            self._history_to_orm(event) for event in application.history if event.id not in known
        )
        session.flush()  # version_id_col detecta gravações concorrentes.
        return self._to_domain(row)

    @staticmethod
    def _history_to_orm(event: ApplicationHistoryEvent) -> ApplicationHistoryORM:
        return ApplicationHistoryORM(
            id=event.id, occurred_at=event.occurred_at, event_type=event.event_type.value,
            previous_status=event.previous_status.value if event.previous_status else None,
            new_status=event.new_status.value if event.new_status else None,
            changed_fields=list(event.changed_fields), origin=event.origin,
        )

    @staticmethod
    def _to_domain(row: ApplicationORM, *, include_details: bool = True) -> Application:
        return Application(
            id=row.id, user_id=row.user_id, vacancy_id=row.vacancy_id, draft_id=row.draft_id,
            vacancy_title=row.vacancy_title, company_name=row.company_name, platform=row.platform,
            status=row.status, applied_at=row.applied_at, notes=row.notes, outcome=row.outcome,
            version=row.version, created_at=_utc(row.created_at), updated_at=_utc(row.updated_at),
            snapshot=tuple(
                ApplicationSnapshotItem(x.item_type, x.position, x.label, x.content)
                for x in row.snapshot
            ) if include_details else (),
            history=tuple(
                ApplicationHistoryEvent(
                    id=x.id,
                    occurred_at=_utc(x.occurred_at),
                    event_type=ApplicationEventType(x.event_type),
                    previous_status=ApplicationStatus(
                        x.previous_status) if x.previous_status else None,
                    new_status=ApplicationStatus(x.new_status) if x.new_status else None,
                    changed_fields=tuple(x.changed_fields or ()), origin=x.origin,
                )
                for x in row.history
            ) if include_details else (),
        )


def _utc(value: datetime) -> datetime:
    return value.replace(
        tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
