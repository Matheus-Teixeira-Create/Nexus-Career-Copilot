"""Rotas autenticadas para gerar e editar rascunhos pessoais de candidatura."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.application_draft import ApplicationDraft, DraftValidationError
from app.models.professional_profile import ProfessionalProfile
from app.repositories.application_draft_repository import ApplicationDraftRepository
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from app.schemas.application_drafts import (
    ApplicationDraftCreate,
    ApplicationDraftPatch,
    ApplicationDraftResponse,
)
from app.services.application_draft_service import ApplicationDraftService, DraftFactValidationError
from app.services.authentication_service import AuthenticatedPrincipal


router = APIRouter(prefix="/me/application-drafts", tags=["rascunhos de candidatura"])


def _response(draft: ApplicationDraft) -> ApplicationDraftResponse:
    return ApplicationDraftResponse(
        id=draft.id,
        vacancy_id=draft.vacancy_id,
        version=draft.version,
        created_at=draft.created_at,
        updated_at=draft.updated_at,
        items=[
            {
                "id": item.id,
                "item_type": item.item_type.value,
                "position": item.position,
                "label": item.label,
                "content": item.content,
                "sources": list(item.sources),
                "user_edited": item.user_edited,
            }
            for item in draft.items
        ],
        pending=[
            {
                "id": item.id,
                "key": item.key,
                "description": item.description,
                "resolved": item.resolved,
            }
            for item in draft.pending
        ],
    )


def _not_found() -> HTTPException:
    return HTTPException(status_code=404, detail="Rascunho não encontrado.")


@router.post("", response_model=ApplicationDraftResponse, status_code=status.HTTP_200_OK)
def create_or_regenerate_draft(
    request: Request,
    payload: ApplicationDraftCreate,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> ApplicationDraftResponse:
    limiter = getattr(request.app.state, "usage_rate_limiter", None)
    if limiter is not None:
        try:
            retry_after = limiter.check("draft", principal.user.id)
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Serviço indisponível.",
            )
        if retry_after is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Limite de rascunhos por hora atingido. Tente novamente mais tarde.",
                headers={"Retry-After": str(retry_after)},
            )
    user_id = principal.user.id
    vacancy = JobVacancyRepository().get_by_id(session, payload.vacancy_id)
    if vacancy is None:
        raise HTTPException(status_code=404, detail="Vaga não encontrada.")
    profile = (
        ProfessionalProfileRepository().get_by_user_id(session, user_id)
        or ProfessionalProfile()
    )
    criteria = SearchCriteriaRepository().get_by_user_id(session, user_id)
    repository = ApplicationDraftRepository()
    existing = repository.get_by_user_vacancy(session, user_id, payload.vacancy_id)
    try:
        generated = ApplicationDraftService().generate(
            user_id, payload.vacancy_id, profile, vacancy, criteria, existing
        )
        saved = repository.save(session, generated.draft)
    except DraftFactValidationError:
        session.rollback()
        raise HTTPException(
            status_code=422,
            detail="Não foi possível validar as origens do rascunho.") from None
    except (IntegrityError, StaleDataError):
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail=("O rascunho foi alterado simultaneamente. "
                    "Recarregue e tente novamente.")) from None
    return _response(saved)


@router.get("", response_model=list[ApplicationDraftResponse])
def list_application_drafts(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> list[ApplicationDraftResponse]:
    return [_response(draft) for draft in ApplicationDraftRepository(
    ).list_by_user(session, principal.user.id)]


@router.get("/{draft_id}", response_model=ApplicationDraftResponse)
def get_application_draft(
    draft_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> ApplicationDraftResponse:
    draft = ApplicationDraftRepository().get_by_id(session, principal.user.id, draft_id)
    if draft is None:
        raise _not_found()
    return _response(draft)


@router.patch("/{draft_id}", response_model=ApplicationDraftResponse)
def patch_application_draft(
    draft_id: UUID,
    payload: ApplicationDraftPatch,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> ApplicationDraftResponse:
    repository = ApplicationDraftRepository()
    current = repository.get_by_id(session, principal.user.id, draft_id)
    if current is None:
        raise _not_found()
    try:
        updated = ApplicationDraftService().patch(
            current,
            edits={item.item_id: item.content for item in payload.edits},
            resolve_pending=set(payload.resolve_pending),
            expected_version=payload.expected_version,
        )
        saved = repository.save(session, updated)
    except DraftValidationError:
        session.rollback()
        if current.version != payload.expected_version:
            raise HTTPException(
                status_code=409,
                detail="O rascunho foi alterado. Recarregue antes de editar.") from None
        raise HTTPException(
            status_code=422,
            detail="A edição não corresponde a este rascunho.") from None
    except (IntegrityError, StaleDataError):
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail=("O rascunho foi alterado simultaneamente. "
                    "Recarregue e tente novamente.")) from None
    return _response(saved)


@router.delete("/{draft_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_application_draft(
    draft_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> Response:
    if not ApplicationDraftRepository().delete(session, principal.user.id, draft_id):
        raise _not_found()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
