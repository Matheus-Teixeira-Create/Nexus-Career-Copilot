"""API de orquestração do Nexus, sempre no escopo do usuário autenticado."""

from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.api.routes.application_drafts import _response as draft_response
from app.api.routes.job_search import _compatibility_response, _search_response
from app.models.nexus_activity import NexusActivityResult, NexusActivityType
from app.repositories.nexus_activity_repository import NexusActivityRepository
from app.schemas.nexus import (
    NexusActivityListResponse,
    NexusActivityResponse,
    NexusCompatibilityResponse,
    NexusDraftResponse,
    NexusEmptyRequest,
    NexusSearchResponse,
    NexusStatusResponse,
)
from app.services.nexus_service import NexusService
from app.services.authentication_service import AuthenticatedPrincipal


router = APIRouter(prefix="/me/nexus", tags=["nexus"])


def _reject_user_id(request: Request) -> None:
    if "user_id" in request.query_params:
        raise HTTPException(status_code=422, detail="O parâmetro user_id não é aceito.")


@router.get("/status", response_model=NexusStatusResponse, dependencies=[Depends(_reject_user_id)])
def get_nexus_status(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> NexusStatusResponse:
    providers = tuple(request.app.state.job_search_providers)
    search_providers_count = sum(
        1 for provider in providers if provider.capabilities.supports_search)
    readiness = NexusService().readiness(session, principal.user.id, search_providers_count)
    return NexusStatusResponse(
        profile_exists=readiness.profile_exists,
        criteria_exists=readiness.criteria_exists,
        providers_enabled_count=readiness.providers_enabled_count,
        saved_vacancies_count=readiness.saved_vacancies_count,
        drafts_count=readiness.drafts_count,
        active_applications_count=readiness.active_applications_count,
        last_activity_at=readiness.last_activity_at,
        missing_codes=readiness.missing_codes,
    )


@router.post("/search", response_model=NexusSearchResponse, dependencies=[Depends(_reject_user_id)])
async def run_nexus_search(
    request: Request,
    _payload: NexusEmptyRequest = Body(default=NexusEmptyRequest()),
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> NexusSearchResponse:
    limiter = getattr(request.app.state, "usage_rate_limiter", None)
    if limiter is not None:
        try:
            retry_after = limiter.check("search", principal.user.id)
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Serviço indisponível.",
            )
        if retry_after is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Limite de buscas por hora atingido. Tente novamente mais tarde.",
                headers={"Retry-After": str(retry_after)},
            )
    outcome = await NexusService().search(
        session, principal.user.id, tuple(request.app.state.job_search_providers)
    )
    return NexusSearchResponse(
        result=outcome.state,
        reason_code=outcome.reason_code,
        search=_search_response(outcome.result) if outcome.result is not None else None,
    )


@router.get(
    "/vacancies/{vacancy_id}/compatibility",
    response_model=NexusCompatibilityResponse,
    dependencies=[Depends(_reject_user_id)],
)
def get_nexus_compatibility(
    vacancy_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> NexusCompatibilityResponse:
    outcome = NexusService().compatibility(session, principal.user.id, vacancy_id)
    if not outcome.vacancy_found:
        raise HTTPException(status_code=404, detail="Vaga não encontrada.")
    if outcome.result is None:
        return NexusCompatibilityResponse(
            result=NexusActivityResult.BLOCKED,
            reason_code=outcome.reason_code,
            compatibility=None,
        )
    # GET permanece somente leitura; o histórico append-only é reservado a POSTs.
    return NexusCompatibilityResponse(
        result=NexusActivityResult.SUCCESS,
        reason_code=None,
        compatibility=_compatibility_response(outcome.result),
    )


@router.post(
    "/vacancies/{vacancy_id}/draft",
    response_model=NexusDraftResponse,
    dependencies=[Depends(_reject_user_id)],
)
def prepare_nexus_draft(
    request: Request,
    vacancy_id: UUID,
    _payload: NexusEmptyRequest = Body(default=NexusEmptyRequest()),
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> NexusDraftResponse | JSONResponse:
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
    outcome = NexusService().prepare_draft(session, principal.user.id, vacancy_id)
    if not outcome.vacancy_found:
        raise HTTPException(status_code=404, detail="Vaga não encontrada.")
    if outcome.draft is None:
        status_code = 409 if outcome.reason_code.value == "draft_conflict" else 422
        return JSONResponse(
            status_code=status_code,
            content={"result": outcome.state.value, "reason_code": outcome.reason_code.value},
        )
    return NexusDraftResponse(
        result=outcome.state,
        reason_code=outcome.reason_code,
        draft=draft_response(outcome.draft),
    )


@router.get(
    "/activities",
    response_model=NexusActivityListResponse,
    dependencies=[Depends(_reject_user_id)],
)
def list_nexus_activities(
    activity_type: NexusActivityType | None = None,
    result: NexusActivityResult | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> NexusActivityListResponse:
    activities = NexusActivityRepository().list_by_user(
        session, principal.user.id, activity_type=activity_type,
        result=result, offset=offset, limit=limit,
    )
    return NexusActivityListResponse(
        items=tuple(NexusActivityResponse(
            id=item.id, occurred_at=item.occurred_at, activity_type=item.activity_type,
            result=item.result, reason_code=item.reason_code, vacancy_id=item.vacancy_id,
            draft_id=item.draft_id, items_count=item.items_count,
        ) for item in activities),
        offset=offset,
        limit=limit,
    )
