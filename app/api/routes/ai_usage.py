"""Rotas de monitoramento de uso do AI Gateway.

Expõe endpoints para consulta de cota, métricas e status dos provedores.
Todos os endpoints exigem autenticação e isolamento por usuário.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.api.dependencies import (
    get_current_principal,
    get_db_session,
    require_csrf,
)
from app.models.ai_usage import TaskComplexity
from app.schemas.ai_usage import (
    AICompletionRequest,
    AICompletionResponse,
    QuotaStatusResponse,
)
from app.services.authentication_service import AuthenticatedPrincipal

router = APIRouter(prefix="/me/ai", tags=["ai-usage"])


def _get_gateway(request: Request):
    gateway = getattr(request.app.state, "ai_gateway", None)
    if gateway is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI Gateway não configurado.",
        )
    return gateway


@router.post("/complete", response_model=AICompletionResponse)
async def ai_complete(
    request: Request,
    payload: AICompletionRequest,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session=Depends(get_db_session),
) -> AICompletionResponse:
    """Executa uma conclusão de IA através do gateway.

    Este é o único ponto de entrada para chamadas de IA no Nexus.
    Todas as chamadas passam por controle de cota, cache e bloqueio de modelos pagos.
    Protegida por CSRF (usa autenticação baseada em cookies).
    """
    gateway = _get_gateway(request)

    complexity = TaskComplexity(payload.task_complexity)

    try:
        response = await gateway.complete(
            user_id=principal.user.id,
            contents=payload.contents,
            task_complexity=complexity,
            requires_no_training=payload.requires_no_training,
            consent_for_external_processing=payload.consent_for_external_processing,
            max_tokens=payload.max_tokens,
            temperature=payload.temperature,
            use_cache=payload.use_cache,
        )
        return AICompletionResponse(
            content=response.content,
            model_used=response.model_used,
            provider_used=response.provider_used,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            latency_ms=response.latency_ms,
            cached=response.cached,
        )
    except HTTPException:
        raise
    except Exception as error:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(error) or "Erro ao processar requisição de IA.",
        ) from error


@router.get("/quota", response_model=QuotaStatusResponse)
async def ai_quota(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session=Depends(get_db_session),
) -> QuotaStatusResponse:
    """Retorna o status de cota do usuário autenticado."""
    gateway = _get_gateway(request)

    quota_status = gateway.get_quota_status(principal.user.id)
    if quota_status is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Repositório de uso não disponível.",
        )
    return QuotaStatusResponse(
        user_id=str(quota_status.user_id),
        daily_messages_used=quota_status.daily_messages_used,
        daily_messages_limit=quota_status.daily_messages_limit,
        daily_evaluations_used=quota_status.daily_evaluations_used,
        daily_evaluations_limit=quota_status.daily_evaluations_limit,
        global_used=quota_status.global_used,
        global_limit=quota_status.global_limit,
        remaining_messages=quota_status.remaining_messages,
        remaining_evaluations=quota_status.remaining_evaluations,
        is_available=quota_status.is_available,
        reset_at=quota_status.reset_at.isoformat(),
    )


@router.get("/metrics")
async def ai_metrics(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
) -> dict:
    """Retorna métricas de observabilidade do AI Gateway."""
    gateway = _get_gateway(request)
    return gateway.get_metrics()
