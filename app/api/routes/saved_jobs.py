"""Rotas da lista pessoal de vagas do usuário autenticado."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import get_db_session, get_current_principal, require_csrf
from app.models.saved_job import SavedJob
from app.repositories.saved_job_repository import SavedJobRepository, VacancyNotFoundError
from app.schemas.jobs import (
    JobRequirementResponse,
    JobVacancyResponse,
    SavedVacancyResponse,
)
from app.schemas.personal_data import SavedVacancyRequest
from app.services.authentication_service import AuthenticatedPrincipal


router = APIRouter(prefix="/me/saved-jobs", tags=["vagas salvas"])


def _response(saved_job: SavedJob) -> SavedVacancyResponse:
    vacancy = saved_job.vacancy
    return SavedVacancyResponse(
        vacancy_id=saved_job.vacancy_id,
        saved_at=saved_job.saved_at,
        vacancy=JobVacancyResponse(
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
        ),
    )


@router.get("", response_model=list[SavedVacancyResponse])
def list_saved_jobs(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> list[SavedVacancyResponse]:
    saved_jobs = SavedJobRepository().list_by_user_id(session, principal.user.id)
    return [_response(saved_job) for saved_job in saved_jobs]


@router.put("", response_model=SavedVacancyResponse)
def save_job(
    payload: SavedVacancyRequest,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> SavedVacancyResponse:
    repository = SavedJobRepository()
    try:
        saved_job = repository.save(session, principal.user.id, payload.vacancy_id)
    except VacancyNotFoundError:
        raise HTTPException(status_code=404, detail="Vaga não encontrada.") from None
    except IntegrityError:
        session.rollback()
        # Se outra requisição acabou de salvar a mesma vaga, a constraint
        # garante unicidade e a repetição do PUT devolve a associação existente.
        try:
            saved_job = repository.save(session, principal.user.id, payload.vacancy_id)
        except VacancyNotFoundError:
            raise HTTPException(status_code=404, detail="Vaga não encontrada.") from None
        except IntegrityError:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Não foi possível salvar a vaga. Atualize a lista e tente novamente.",
            ) from None
    return _response(saved_job)


@router.delete("/{vacancy_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_saved_job(
    vacancy_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> Response:
    SavedJobRepository().remove(session, principal.user.id, vacancy_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
