"""Rotas autenticadas de configuração de autonomia do agente (Issue #60)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.approval import ApprovalValidationError
from app.schemas.agent_center import AutonomyConfigResponse, AutonomyConfigUpdateRequest
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.autonomy_config import AutonomyConfigService


router = APIRouter(prefix="/me/autonomy", tags=["autonomia"])


@router.get("", response_model=AutonomyConfigResponse)
def get_autonomy_config(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> AutonomyConfigResponse:
    cfg = AutonomyConfigService().get_or_default(db, principal.user.id)
    return AutonomyConfigResponse(
        auto_job_search=cfg.auto_job_search,
        auto_compatibility_analysis=cfg.auto_compatibility_analysis,
        auto_draft_preparation=cfg.auto_draft_preparation,
        require_approval_for_external_actions=True,
        updated_at=cfg.updated_at,
    )


@router.put("", response_model=AutonomyConfigResponse)
def update_autonomy_config(
    payload: AutonomyConfigUpdateRequest,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> AutonomyConfigResponse:
    try:
        cfg = AutonomyConfigService().update(
            db,
            user_id=principal.user.id,
            auto_job_search=payload.auto_job_search,
            auto_compatibility_analysis=payload.auto_compatibility_analysis,
            auto_draft_preparation=payload.auto_draft_preparation,
            require_approval_for_external_actions=payload.require_approval_for_external_actions,
        )
    except ApprovalValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    return AutonomyConfigResponse(
        auto_job_search=cfg.auto_job_search,
        auto_compatibility_analysis=cfg.auto_compatibility_analysis,
        auto_draft_preparation=cfg.auto_draft_preparation,
        require_approval_for_external_actions=True,
        updated_at=cfg.updated_at,
    )
