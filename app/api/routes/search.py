"""Rotas autenticadas da busca inteligente de vagas (Issue #59)."""

from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.search_feedback import FeedbackSentiment, IntelligentSearchRun, SearchFeedback
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.repositories.search_feedback_repository import (
    IntelligentSearchRunRepository,
    SearchFeedbackRepository,
)
from app.schemas.intelligent_search import (
    DailyScheduleRequest,
    DailyScheduleResponse,
    FeedbackListResponse,
    FeedbackRequest,
    FeedbackResponse,
    IntelligentSearchRunListResponse,
    IntelligentSearchRunResponse,
    IntelligentSearchRunSummaryResponse,
    RunIntelligentSearchRequest,
)
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.intelligent_search import IntelligentSearchService


router = APIRouter(prefix="/me/intelligent-search", tags=["busca inteligente"])


def _get_service(request: Request) -> IntelligentSearchService:
    return IntelligentSearchService(
        providers=request.app.state.job_search_providers,
        ai_gateway=getattr(request.app.state, "ai_gateway_service", None),
        scheduler=getattr(request.app.state, "agent_scheduler", None),
    )


def _run_response(
    run: IntelligentSearchRun, *, deduplicated_run: bool = False
) -> IntelligentSearchRunResponse:
    return IntelligentSearchRunResponse(
        id=run.id,
        trigger=run.trigger.value,
        status=run.status,
        provider_ids=list(run.provider_ids),
        failures=list(run.failures),
        total_raw=run.total_raw,
        total_unique=run.total_unique,
        deduplicated_count=run.deduplicated_count,
        items=list(run.items),
        window_key=run.window_key,
        started_at=run.started_at,
        finished_at=run.finished_at,
        deduplicated_run=deduplicated_run,
    )


def _feedback_response(item: SearchFeedback) -> FeedbackResponse:
    return FeedbackResponse(
        id=item.id,
        vacancy_id=item.vacancy_id,
        sentiment=item.sentiment.value,
        reason=item.reason,
        company=item.company,
        work_mode=item.work_mode,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


@router.post("/run", response_model=IntelligentSearchRunResponse)
async def run_intelligent_search(
    request: Request,
    payload: RunIntelligentSearchRequest | None = None,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> IntelligentSearchRunResponse:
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
                detail="Limite de buscas atingido. Tente novamente mais tarde.",
                headers={"Retry-After": str(retry_after)},
            )
    service = _get_service(request)
    outcome = await service.execute(
        db,
        user_id=principal.user.id,
        use_ai_explanations=True if payload is None else payload.use_ai_explanations,
    )
    return _run_response(outcome.run, deduplicated_run=outcome.deduplicated)


@router.get("/runs", response_model=IntelligentSearchRunListResponse)
def list_search_runs(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> IntelligentSearchRunListResponse:
    rows = IntelligentSearchRunRepository().list_by_user(
        db, principal.user.id, limit=limit, offset=offset
    )
    return IntelligentSearchRunListResponse(
        items=[
            IntelligentSearchRunSummaryResponse(
                id=row.id,
                trigger=row.trigger.value,
                status=row.status,
                total_raw=row.total_raw,
                total_unique=row.total_unique,
                deduplicated_count=row.deduplicated_count,
                started_at=row.started_at,
                finished_at=row.finished_at,
            )
            for row in rows
        ]
    )


@router.get("/runs/{run_id}", response_model=IntelligentSearchRunResponse)
def get_search_run(
    run_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> IntelligentSearchRunResponse:
    row = IntelligentSearchRunRepository().get_by_id_for_user(db, principal.user.id, run_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Execução de busca não encontrada.",
        )
    return _run_response(row)


@router.get("/feedback", response_model=FeedbackListResponse)
def list_feedback(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> FeedbackListResponse:
    items = SearchFeedbackRepository().list_by_user(db, principal.user.id)
    return FeedbackListResponse(items=[_feedback_response(item) for item in items])


@router.put("/feedback/{vacancy_id}", response_model=FeedbackResponse)
def upsert_feedback(
    vacancy_id: UUID,
    payload: FeedbackRequest,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> FeedbackResponse:
    try:
        sentiment = FeedbackSentiment(payload.sentiment.strip().casefold())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="sentiment deve ser 'positivo' ou 'negativo'.",
        ) from None

    vacancy = JobVacancyRepository().get_by_id(db, vacancy_id)
    if vacancy is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Vaga não encontrada.",
        )

    fb = SearchFeedback(
        id=uuid4(),
        user_id=principal.user.id,
        vacancy_id=vacancy_id,
        sentiment=sentiment,
        reason=payload.reason,
        company=vacancy.company,
        work_mode=vacancy.work_mode.value if vacancy.work_mode else None,
    )
    saved = SearchFeedbackRepository().upsert(db, fb)
    return _feedback_response(saved)


@router.delete("/feedback/{vacancy_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_feedback(
    vacancy_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> Response:
    deleted = SearchFeedbackRepository().delete_for_user(db, principal.user.id, vacancy_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Feedback não encontrado.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/schedule", response_model=DailyScheduleResponse | None)
def get_daily_schedule(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> DailyScheduleResponse | None:
    schedule = _get_service(request).get_daily_schedule(db, principal.user.id)
    if schedule is None:
        return None
    return DailyScheduleResponse(
        id=schedule.id,
        timezone=schedule.timezone,
        run_hour=schedule.run_hour,
        run_minute=schedule.run_minute,
        enabled=schedule.enabled,
        next_run_at=schedule.next_run_at,
        last_run_at=schedule.last_run_at,
    )


@router.put("/schedule", response_model=DailyScheduleResponse)
def configure_daily_schedule(
    payload: DailyScheduleRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> DailyScheduleResponse:
    service = _get_service(request)
    try:
        schedule = service.configure_daily_schedule(
            db,
            user_id=principal.user.id,
            tz_name=payload.timezone,
            run_hour=payload.run_hour,
            run_minute=payload.run_minute,
            enabled=payload.enabled,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    except RuntimeError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None
    return DailyScheduleResponse(
        id=schedule.id,
        timezone=schedule.timezone,
        run_hour=schedule.run_hour,
        run_minute=schedule.run_minute,
        enabled=schedule.enabled,
        next_run_at=schedule.next_run_at,
        last_run_at=schedule.last_run_at,
    )


@router.delete("/schedule", status_code=status.HTTP_204_NO_CONTENT)
def delete_daily_schedule(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> Response:
    _get_service(request).delete_daily_schedule(db, principal.user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
