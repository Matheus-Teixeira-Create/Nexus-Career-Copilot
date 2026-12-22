"""Persistência e conversão de rascunhos pessoais de candidatura."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ApplicationDraftItemORM, ApplicationDraftORM, ApplicationDraftPendingORM
from app.models.application_draft import ApplicationDraft, DraftItem, DraftPending


class ApplicationDraftRepository:
    def get_by_id(self, session: Session, user_id: UUID, draft_id: UUID) -> ApplicationDraft | None:
        row = session.scalar(
            select(ApplicationDraftORM).where(
                ApplicationDraftORM.id == draft_id,
                ApplicationDraftORM.user_id == user_id,
            )
        )
        return self._to_domain(row) if row else None

    def get_by_user_vacancy(
        self, session: Session, user_id: UUID, vacancy_id: UUID
    ) -> ApplicationDraft | None:
        row = session.scalar(
            select(ApplicationDraftORM).where(
                ApplicationDraftORM.user_id == user_id,
                ApplicationDraftORM.vacancy_id == vacancy_id,
            )
        )
        return self._to_domain(row) if row else None

    def list_by_user(self, session: Session, user_id: UUID) -> tuple[ApplicationDraft, ...]:
        rows = session.scalars(
            select(ApplicationDraftORM)
            .where(ApplicationDraftORM.user_id == user_id)
            .order_by(ApplicationDraftORM.updated_at.desc(), ApplicationDraftORM.id)
        )
        return tuple(self._to_domain(row) for row in rows)

    def save(self, session: Session, draft: ApplicationDraft) -> ApplicationDraft:
        row = session.get(ApplicationDraftORM, draft.id)
        now = datetime.now(timezone.utc)
        if row is None:
            row = ApplicationDraftORM(
                id=draft.id,
                user_id=draft.user_id,
                vacancy_id=draft.vacancy_id,
                version=1,
                created_at=draft.created_at or now,
                updated_at=now,
            )
            session.add(row)
        else:
            if row.user_id != draft.user_id:
                raise ValueError("O rascunho não pertence ao usuário informado.")
            row.version += 1
            row.updated_at = now

        existing_items = {item.id: item for item in row.items}
        desired_item_ids = {item.id for item in draft.items}
        row.items[:] = [item for item in row.items if item.id in desired_item_ids]
        for item in draft.items:
            child = existing_items.get(item.id)
            if child is None:
                child = ApplicationDraftItemORM(id=item.id)
                row.items.append(child)
            child.item_type = item.item_type.value
            child.position = item.position
            child.label = item.label
            child.content = item.content
            child.sources = list(item.sources)
            child.user_edited = item.user_edited

        existing_pending = {item.id: item for item in row.pending}
        desired_pending_ids = {item.id for item in draft.pending}
        row.pending[:] = [item for item in row.pending if item.id in desired_pending_ids]
        for item in draft.pending:
            child = existing_pending.get(item.id)
            if child is None:
                child = ApplicationDraftPendingORM(id=item.id)
                row.pending.append(child)
            child.key = item.key
            child.description = item.description
            child.resolved = item.resolved
        session.flush()
        return self._to_domain(row)

    def delete(self, session: Session, user_id: UUID, draft_id: UUID) -> bool:
        row = session.scalar(
            select(ApplicationDraftORM).where(
                ApplicationDraftORM.id == draft_id,
                ApplicationDraftORM.user_id == user_id,
            )
        )
        if row is None:
            return False
        session.delete(row)
        session.flush()
        return True

    @staticmethod
    def _to_domain(row: ApplicationDraftORM) -> ApplicationDraft:
        return ApplicationDraft(
            id=row.id,
            user_id=row.user_id,
            vacancy_id=row.vacancy_id,
            version=row.version,
            created_at=ApplicationDraftRepository._utc(row.created_at),
            updated_at=ApplicationDraftRepository._utc(row.updated_at),
            items=tuple(
                DraftItem(
                    id=item.id,
                    item_type=item.item_type,
                    position=item.position,
                    label=item.label,
                    content=item.content,
                    sources=tuple(item.sources or ()),
                    user_edited=item.user_edited,
                )
                for item in row.items
            ),
            pending=tuple(
                DraftPending(
                    id=item.id,
                    key=item.key,
                    description=item.description,
                    resolved=item.resolved,
                )
                for item in row.pending
            ),
        )

    @staticmethod
    def _utc(value: datetime) -> datetime:
        return value.replace(
            tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
