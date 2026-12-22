"""Rotas autenticadas de busca e consulta do catálogo de vagas."""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from app.schemas.jobs import (
    CompatibilityResponse,
    JobRequirementResponse,
    JobSearchItemResponse,
    JobSearchResponse,
    JobVacancyResponse,
    ProviderFailureResponse,
    RequirementAssessmentResponse,
)
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.compatibility_service import CompatibilityResult
from app.services.job_search_service import JobSearchResult, JobSearchService, JobSearchStatus


router = APIRouter(prefix="/me/job-search", tags=["busca de vagas"])


def _current_inputs(
    session: Session,
    user_id,
) -> tuple[SearchCriteria, ProfessionalProfile]:
    criteria = SearchCriteriaRepository().get_by_user_id(session, user_id)
    if criteria is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Configure seus critérios de busca antes de pesquisar vagas.",
        )
    profile = ProfessionalProfileRepository().get_by_user_id(session, user_id)
    return criteria, profile or ProfessionalProfile()


def _vacancy_response(vacancy) -> JobVacancyResponse:
    return JobVacancyResponse(
        title=vacancy.title,
        professional_area=vacancy.professional_area,
        requirements=[
            JobRequirementResponse(
                category=item.category,
                description=item.description,
                importance=item.importance,
                minimum_proficiency=item.minimum_proficiency,
                minimum_years=item.minimum_years,
            )
            for item in vacancy.requirements
        ],
        provider_id=vacancy.provider_id,
        external_id=vacancy.external_id,
        company=vacancy.company,
        original_url=vacancy.original_url,
        description=vacancy.description,
        location=vacancy.location,
        work_mode=vacancy.work_mode.value if vacancy.work_mode else None,
        seniority=vacancy.seniority,
        salary_min=vacancy.salary_min,
        salary_max=vacancy.salary_max,
        salary_currency=vacancy.salary_currency,
        published_at=vacancy.published_at,
        expires_at=vacancy.expires_at,
        collected_at=vacancy.collected_at,
        updated_at=vacancy.updated_at,
    )


def _compatibility_response(result: CompatibilityResult) -> CompatibilityResponse:
    return CompatibilityResponse(
        score=result.score,
        coverage=result.coverage,
        assessments=[
            RequirementAssessmentResponse(
                category=item.requirement.category,
                description=item.requirement.description,
                importance=item.requirement.importance,
                status=item.status,
                explanation=item.explanation,
                evidence=item.evidence,
            )
            for item in result.assessments
        ],
    )


def _search_response(result: JobSearchResult) -> JobSearchResponse:
    messages = {
        JobSearchStatus.COMPLETED: "Pesquisa concluída.",
        JobSearchStatus.PARTIAL_FAILURE: "Pesquisa concluída com falhas em alguns provedores.",
        JobSearchStatus.ALL_PROVIDERS_FAILED: "Os provedores configurados estão indisponíveis.",
        JobSearchStatus.NO_PROVIDERS: ("Nenhuma fonte autorizada está configurada; "
                                       "nenhuma vaga foi simulada."),
        JobSearchStatus.CATALOG_ONLY: ("Resultados consultados somente no catálogo local; "
                                       "nenhuma busca externa foi executada."),
    }
    return JobSearchResponse(
        status=result.status.value,
        message=messages[result.status],
        provider_ids=result.provider_ids,
        failures=[
            ProviderFailureResponse(
                provider_id=item.provider_id,
                code=item.code) for item in result.failures],
        items=[
            JobSearchItemResponse(
                vacancy_id=item.vacancy_id,
                vacancy=_vacancy_response(item.vacancy),
                compatibility=_compatibility_response(item.compatibility),
            )
            for item in result.items
        ],
    )


@router.post("", response_model=JobSearchResponse)
async def search_jobs(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> JobSearchResponse:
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
    criteria, profile = _current_inputs(session, principal.user.id)
    providers = request.app.state.job_search_providers
    result = await JobSearchService(providers).search(session, criteria, profile)
    return _search_response(result)


@router.get("/results", response_model=JobSearchResponse)
def get_job_search_results(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> JobSearchResponse:
    criteria, profile = _current_inputs(session, principal.user.id)
    providers = request.app.state.job_search_providers
    result = JobSearchService(providers).list_catalog(session, criteria, profile)
    return _search_response(result)
