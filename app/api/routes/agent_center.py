"""Rotas agregadas do Nexus Agent Center (Issue #60)."""

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_principal, get_db_session
from app.services.agent_center import AgentCenterService
from app.services.ai_usage_service import AIUsageService
from app.services.authentication_service import AuthenticatedPrincipal


router = APIRouter(prefix="/me/agent-center", tags=["agent center"])


@router.get("/overview")
def get_agent_center_overview(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = getattr(request.app.state, "settings", None)
    gateway = getattr(request.app.state, "ai_gateway_service", None)
    return AgentCenterService().build_overview(
        db,
        principal.user.id,
        gateway_service=gateway,
        daily_message_limit=getattr(settings, "ai_daily_message_limit", 20),
        daily_evaluation_limit=getattr(settings, "ai_daily_evaluation_limit", 1),
        global_limit=getattr(settings, "ai_global_limit", 100),
    )


@router.get("/ai-usage")
def get_agent_center_ai_usage(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> dict[str, Any]:
    settings = getattr(request.app.state, "settings", None)
    gateway = getattr(request.app.state, "ai_gateway_service", None)
    return AIUsageService().get_user_usage_summary(
        db,
        principal.user.id,
        daily_message_limit=getattr(settings, "ai_daily_message_limit", 20),
        daily_evaluation_limit=getattr(settings, "ai_daily_evaluation_limit", 1),
        global_limit=getattr(settings, "ai_global_limit", 100),
        gateway_service=gateway,
    )
