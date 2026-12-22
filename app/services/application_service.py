"""Regras de negócio para o registro e o histórico de candidaturas."""

from dataclasses import replace
from datetime import date, datetime, timezone
from uuid import UUID, uuid4

from app.models.application import (
    Application,
    ApplicationEventType,
    ApplicationHistoryEvent,
    ApplicationSnapshotItem,
    ApplicationStatus,
    ApplicationValidationError,
)
from app.models.application_draft import ApplicationDraft
from app.models.job_vacancy import JobVacancy


TRANSITIONS: dict[ApplicationStatus, frozenset[ApplicationStatus]] = {
    ApplicationStatus.PREPARING: frozenset(
        {
            ApplicationStatus.READY_TO_SUBMIT,
            ApplicationStatus.CANCELLED,
        }
    ),
    ApplicationStatus.READY_TO_SUBMIT: frozenset(
        {
            ApplicationStatus.SUBMITTED,
            ApplicationStatus.PREPARING,
            ApplicationStatus.CANCELLED,
            ApplicationStatus.SUBMISSION_ERROR,
        }
    ),
    ApplicationStatus.SUBMISSION_ERROR: frozenset(
        {
            ApplicationStatus.READY_TO_SUBMIT,
            ApplicationStatus.CANCELLED,
        }
    ),
    ApplicationStatus.SUBMITTED: frozenset(
        {
            ApplicationStatus.UNDER_REVIEW,
            ApplicationStatus.INTERVIEW,
            ApplicationStatus.REJECTED,
            ApplicationStatus.CANCELLED,
        }
    ),
    ApplicationStatus.UNDER_REVIEW: frozenset(
        {
            ApplicationStatus.INTERVIEW,
            ApplicationStatus.REJECTED,
            ApplicationStatus.CANCELLED,
        }
    ),
    ApplicationStatus.INTERVIEW: frozenset(
        {
            ApplicationStatus.UNDER_REVIEW,
            ApplicationStatus.REJECTED,
            ApplicationStatus.CANCELLED,
        }
    ),
    ApplicationStatus.REJECTED: frozenset(),
    ApplicationStatus.CANCELLED: frozenset(),
}


class ApplicationConflictError(ApplicationValidationError):
    """Conflito de versão, transição ou candidatura ativa duplicada."""


class ApplicationService:
    def create(
        self,
        *,
        user_id: UUID,
        vacancy_id: UUID,
        vacancy: JobVacancy,
        draft: ApplicationDraft | None = None,
        platform: str | None = None,
        notes: str | None = None,
    ) -> Application:
        if draft is not None and (draft.user_id != user_id or draft.vacancy_id != vacancy_id):
            raise ApplicationValidationError("Rascunho não encontrado para esta candidatura.")
        now = datetime.now(timezone.utc)
        snapshot = tuple(
            ApplicationSnapshotItem(item.item_type.value, item.position, item.label, item.content)
            for item in draft.items
        ) if draft else ()
        event = ApplicationHistoryEvent(
            id=uuid4(), occurred_at=now,
            event_type=ApplicationEventType.CREATED, previous_status=None,
            new_status=ApplicationStatus.PREPARING,
        )
        return Application(
            user_id=user_id, vacancy_id=vacancy_id, vacancy_title=vacancy.title,
            company_name=vacancy.company, draft_id=draft.id if draft else None,
            platform=platform, notes=notes, status=ApplicationStatus.PREPARING,
            snapshot=snapshot, history=(event,), created_at=now, updated_at=now,
        )

    def change_status(
        self,
        application: Application,
        *,
        status: ApplicationStatus | str,
        applied_at: date | None,
        expected_version: int,
        today: date | None = None,
    ) -> Application:
        if application.version != expected_version:
            raise ApplicationConflictError(
                "A candidatura foi alterada. Recarregue antes de tentar novamente.")
        try:
            target = ApplicationStatus(status)
        except (ValueError, TypeError):
            raise ApplicationValidationError("Estado da candidatura inválido.") from None
        if target not in TRANSITIONS[application.status]:
            raise ApplicationConflictError("Transição de estado não permitida.")
        if target is ApplicationStatus.SUBMITTED:
            if applied_at is None:
                raise ApplicationValidationError("Informe a data em que a candidatura foi enviada.")
            if isinstance(applied_at, datetime) or not isinstance(applied_at, date):
                raise ApplicationValidationError("A data de envio é inválida.")
            if applied_at > (today or datetime.now(timezone.utc).date()):
                raise ApplicationValidationError("A data de envio não pode estar no futuro.")
        elif applied_at is not None:
            raise ApplicationValidationError(
                "A data de envio só pode ser informada ao marcar como enviada.")

        now = datetime.now(timezone.utc)
        event = ApplicationHistoryEvent(
            id=uuid4(), occurred_at=now,
            event_type=ApplicationEventType.STATUS_CHANGED,
            previous_status=application.status, new_status=target,
            changed_fields=("applied_at",) if target is ApplicationStatus.SUBMITTED else (),
        )
        return replace(
            application, status=target,
            applied_at=(
                applied_at if target is ApplicationStatus.SUBMITTED else application.applied_at
            ),
            version=application.version + 1, updated_at=now,
            history=(*application.history, event),
        )

    def update_fields(
        self,
        application: Application,
        *,
        changes: dict[str, str | None],
        expected_version: int,
    ) -> Application:
        if application.version != expected_version:
            raise ApplicationConflictError(
                "A candidatura foi alterada. Recarregue antes de tentar novamente.")
        allowed = {"notes", "outcome", "platform"}
        if not changes or not set(changes).issubset(allowed):
            raise ApplicationValidationError("Campos de edição inválidos.")
        changed = tuple(
            sorted(
                name for name,
                value in changes.items() if getattr(
                    application,
                    name) != value))
        if not changed:
            return application
        now = datetime.now(timezone.utc)
        event = ApplicationHistoryEvent(
            id=__import__("uuid").uuid4(), occurred_at=now,
            event_type=ApplicationEventType.FIELDS_CHANGED,
            previous_status=application.status, new_status=application.status,
            changed_fields=changed,
        )
        return replace(
            application, **changes, version=application.version + 1,
            updated_at=now, history=(*application.history, event),
        )
