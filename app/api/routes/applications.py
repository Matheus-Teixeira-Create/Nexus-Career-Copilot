"""Rotas autenticadas para acompanhar candidaturas informadas pelo usuário."""

import logging
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.application import Application, ApplicationStatus, ApplicationValidationError
from app.repositories.application_draft_repository import ApplicationDraftRepository
from app.repositories.application_repository import ApplicationRepository
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.schemas.applications import (
    ApplicationCancel,
    ApplicationCreate,
    ApplicationListResponse,
    ApplicationListItemResponse,
    ApplicationPatch,
    ApplicationResponse,
    ApplicationStatusChange,
)
from app.services.application_service import ApplicationConflictError, ApplicationService
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.notification_service import NotificationService

logger = logging.getLogger(__name__)


router = APIRouter(prefix="/me/applications", tags=["candidaturas"])


def _response(application: Application) -> ApplicationResponse:
    return ApplicationResponse(
        id=application.id, vacancy_id=application.vacancy_id, draft_id=application.draft_id,
        vacancy_title=application.vacancy_title, company_name=application.company_name,
        platform=application.platform, status=application.status, applied_at=application.applied_at,
        notes=application.notes, outcome=application.outcome, version=application.version,
        created_at=application.created_at, updated_at=application.updated_at,
        snapshot=tuple({
            "item_type": item.item_type, "position": item.position,
            "label": item.label, "content": item.content,
        } for item in application.snapshot),
        history=tuple({
            "id": event.id, "occurred_at": event.occurred_at,
            "event_type": event.event_type.value,
            "previous_status": event.previous_status,
            "new_status": event.new_status,
            "changed_fields": event.changed_fields, "origin": event.origin,
        } for event in application.history),
    )


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Candidatura não encontrada.")


def _conflict(
        message: str = ("A candidatura entrou em conflito com uma alteração "
                        "existente.")) -> HTTPException:
    return HTTPException(status_code=409, detail=message)


def _get_notification_service(request: Request) -> NotificationService | None:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        return None
    return NotificationService(factory)


def _notify_application_event(
    request: Request,
    *,
    session: Session,
    user_id: UUID,
    application_id: UUID,
    category: str,
    title: str,
    message: str,
) -> None:
    service = _get_notification_service(request)
    if service is None:
        return
    try:
        with session.begin_nested():
            service.create_notification(
                session=session,
                user_id=user_id,
                category=category,
                title=title,
                message=message,
                link=f"/candidaturas/{application_id}",
                idempotency_key=f"application:{application_id}:{category}",
                send_push=True,
            )
    except Exception:  # noqa: BLE001
        logger.warning(
            "Falha ao notificar evento de candidatura (application_id=%s, categoria=%s).",
            application_id,
            category,
        )


@router.post("", response_model=ApplicationResponse, status_code=status.HTTP_201_CREATED)
def create_application(
    request: Request,
    payload: ApplicationCreate,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> ApplicationResponse:
    user_id = principal.user.id
    vacancy = JobVacancyRepository().get_by_id(session, payload.vacancy_id)
    if vacancy is None:
        raise HTTPException(status_code=404, detail="Vaga não encontrada.")
    draft = None
    if payload.draft_id is not None:
        draft = ApplicationDraftRepository().get_by_id(session, user_id, payload.draft_id)
        if draft is None or draft.vacancy_id != payload.vacancy_id:
            raise HTTPException(status_code=404, detail="Rascunho não encontrado para esta vaga.")
    try:
        application = ApplicationService().create(
            user_id=user_id, vacancy_id=payload.vacancy_id, vacancy=vacancy,
            draft=draft, platform=payload.platform, notes=payload.notes,
        )
        created = ApplicationRepository().create(session, application)
        _notify_application_event(
            request,
            session=session,
            user_id=user_id,
            application_id=created.id,
            category="applications",
            title="Candidatura registrada",
            message=f"Sua candidatura para a vaga '{vacancy.title}' foi registrada.",
        )
    except ApplicationValidationError:
        session.rollback()
        raise HTTPException(
            status_code=422,
            detail="Os dados da candidatura são inválidos.") from None
    except IntegrityError:
        session.rollback()
        raise _conflict("Já existe uma candidatura ativa para esta vaga.") from None
    return _response(created)


@router.get("", response_model=ApplicationListResponse)
def list_applications(
    status_filter: ApplicationStatus | None = Query(default=None, alias="status"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> ApplicationListResponse:
    items = ApplicationRepository().list_by_user(
        session, principal.user.id, status=status_filter, offset=offset, limit=limit
    )
    return ApplicationListResponse(
        items=tuple(ApplicationListItemResponse(
            id=item.id, vacancy_id=item.vacancy_id, draft_id=item.draft_id,
            vacancy_title=item.vacancy_title, company_name=item.company_name,
            platform=item.platform, status=item.status, applied_at=item.applied_at,
            notes=item.notes, outcome=item.outcome, version=item.version,
            created_at=item.created_at, updated_at=item.updated_at,
        ) for item in items),
        offset=offset, limit=limit,
    )


@router.get("/{application_id}", response_model=ApplicationResponse)
def get_application(
    application_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> ApplicationResponse:
    application = ApplicationRepository().get_by_id(session, principal.user.id, application_id)
    if application is None:
        raise _not_found()
    return _response(application)


@router.patch("/{application_id}", response_model=ApplicationResponse)
def patch_application(
    application_id: UUID,
    payload: ApplicationPatch,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> ApplicationResponse:
    repository = ApplicationRepository()
    current = repository.get_by_id(session, principal.user.id, application_id)
    if current is None:
        raise _not_found()
    changes = payload.model_dump(exclude={"version"}, exclude_unset=True)
    try:
        updated = ApplicationService().update_fields(
            current, changes=changes, expected_version=payload.version
        )
        saved = repository.update(session, principal.user.id, updated)
        if saved is None:
            raise _not_found()
    except ApplicationConflictError as error:
        session.rollback()
        raise _conflict(str(error)) from None
    except ApplicationValidationError:
        session.rollback()
        raise HTTPException(
            status_code=422,
            detail="Os campos da candidatura são inválidos.") from None
    except StaleDataError:
        session.rollback()
        raise _conflict(
            "A candidatura foi alterada simultaneamente. Recarregue e tente novamente.") from None
    return _response(saved)


def _change_status(
    request: Request,
    application_id: UUID,
    target: ApplicationStatus,
    applied_at: date | None,
    version: int,
    principal: AuthenticatedPrincipal,
    session: Session,
) -> ApplicationResponse:
    repository = ApplicationRepository()
    current = repository.get_by_id(session, principal.user.id, application_id)
    if current is None:
        raise _not_found()
    try:
        updated = ApplicationService().change_status(
            current, status=target, applied_at=applied_at, expected_version=version
        )
        saved = repository.update(session, principal.user.id, updated)
        if saved is None:
            raise _not_found()
        if target is ApplicationStatus.INTERVIEW:
            _notify_application_event(
                request,
                session=session,
                user_id=principal.user.id,
                application_id=saved.id,
                category="interviews",
                title="Entrevista marcada",
                message=f"A candidatura '{saved.vacancy_title}' avançou para entrevista.",
            )
        else:
            titles = {
                ApplicationStatus.SUBMITTED: "Candidatura enviada",
                ApplicationStatus.UNDER_REVIEW: "Candidatura em análise",
                ApplicationStatus.REJECTED: "Candidatura não selecionada",
                ApplicationStatus.CANCELLED: "Candidatura cancelada",
            }
            _notify_application_event(
                request,
                session=session,
                user_id=principal.user.id,
                application_id=saved.id,
                category="applications",
                title=titles.get(target, "Candidatura atualizada"),
                message=(
                    f"O status da candidatura '{saved.vacancy_title}' "
                    f"mudou para {target.value}."
                ),
            )
    except ApplicationConflictError as error:
        session.rollback()
        raise _conflict(str(error)) from None
    except ApplicationValidationError as error:
        session.rollback()
        raise HTTPException(status_code=422, detail=str(error)) from None
    except StaleDataError:
        session.rollback()
        raise _conflict(
            "A candidatura foi alterada simultaneamente. Recarregue e tente novamente.") from None
    return _response(saved)


@router.post("/{application_id}/status", response_model=ApplicationResponse)
def change_application_status(
    request: Request,
    application_id: UUID,
    payload: ApplicationStatusChange,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> ApplicationResponse:
    return _change_status(
        request,
        application_id,
        payload.status,
        payload.applied_at,
        payload.version,
        principal,
        session,
    )


@router.post("/{application_id}/cancel", response_model=ApplicationResponse)
def cancel_application(
    request: Request,
    application_id: UUID,
    payload: ApplicationCancel,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> ApplicationResponse:
    return _change_status(
        request,
        application_id,
        ApplicationStatus.CANCELLED,
        None,
        payload.version,
        principal,
        session,
    )
