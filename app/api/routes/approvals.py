"""Rotas autenticadas da central de aprovações de ações sensíveis (Issue #60)."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.approval import (
    ActionApproval,
    ApprovalStatus,
    ApprovalValidationError,
    SensitiveActionType,
)
from app.schemas.agent_center import (
    ApprovalDecisionRequest,
    ApprovalListResponse,
    ApprovalResponse,
    CreateApprovalRequest,
)
from app.services.approval_service import (
    ApprovalRequiredError,
    ApprovalService,
    ApprovalTransitionError,
)
from app.services.authentication_service import AuthenticatedPrincipal


router = APIRouter(prefix="/me/approvals", tags=["aprovações"])


def _to_response(item: ActionApproval) -> ApprovalResponse:
    return ApprovalResponse(
        id=item.id,
        action_type=item.action_type.value,
        status=item.status.value,
        summary=item.summary,
        metadata=dict(item.metadata),
        decision_note=item.decision_note,
        decided_by_user_id=item.decided_by_user_id,
        decided_at=item.decided_at,
        executed_at=item.executed_at,
        version=item.version,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


@router.get("", response_model=ApprovalListResponse)
def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> ApprovalListResponse:
    parsed_status: ApprovalStatus | None = None
    if status_filter:
        try:
            parsed_status = ApprovalStatus(status_filter.strip().casefold())
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Status de aprovação inválido.",
            ) from None
    items = ApprovalService().list_approvals(
        db, principal.user.id, status=parsed_status, limit=limit, offset=offset
    )
    return ApprovalListResponse(items=[_to_response(item) for item in items])


@router.post("", response_model=ApprovalResponse, status_code=status.HTTP_201_CREATED)
def create_approval_request(
    payload: CreateApprovalRequest,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> ApprovalResponse:
    try:
        action_type = SensitiveActionType(payload.action_type.strip().casefold())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Tipo de ação sensível inválido.",
        ) from None
    try:
        item, created = ApprovalService().request_approval(
            db,
            user_id=principal.user.id,
            action_type=action_type,
            summary=payload.summary,
            metadata=payload.metadata,
            idempotency_key=payload.idempotency_key,
        )
    except ApprovalValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    if not created:
        response.status_code = status.HTTP_200_OK
    return _to_response(item)


@router.get("/{approval_id}", response_model=ApprovalResponse)
def get_approval(
    approval_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> ApprovalResponse:
    item = ApprovalService().get_approval(db, principal.user.id, approval_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Solicitação de aprovação não encontrada.",
        )
    return _to_response(item)


@router.post("/{approval_id}/approve", response_model=ApprovalResponse)
def approve_action(
    approval_id: UUID,
    payload: ApprovalDecisionRequest | None = None,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> ApprovalResponse:
    try:
        item = ApprovalService().decide(
            db,
            user_id=principal.user.id,
            approval_id=approval_id,
            decision=ApprovalStatus.APPROVED,
            note=payload.note if payload else None,
        )
    except ApprovalTransitionError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from None
    except (IntegrityError, StaleDataError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A aprovação foi alterada simultaneamente. Recarregue e tente novamente.",
        ) from None
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Solicitação de aprovação não encontrada.",
        )
    return _to_response(item)


@router.post("/{approval_id}/reject", response_model=ApprovalResponse)
def reject_action(
    approval_id: UUID,
    payload: ApprovalDecisionRequest | None = None,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> ApprovalResponse:
    try:
        item = ApprovalService().decide(
            db,
            user_id=principal.user.id,
            approval_id=approval_id,
            decision=ApprovalStatus.REJECTED,
            note=payload.note if payload else None,
        )
    except ApprovalTransitionError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from None
    except (IntegrityError, StaleDataError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A aprovação foi alterada simultaneamente. Recarregue e tente novamente.",
        ) from None
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Solicitação de aprovação não encontrada.",
        )
    return _to_response(item)


@router.post("/{approval_id}/execute", response_model=ApprovalResponse)
def mark_approved_action_executed(
    approval_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> ApprovalResponse:
    """Marca uma ação explicitamente aprovada como executada (evita duplicidade)."""
    try:
        item = ApprovalService().assert_and_mark_executed(
            db,
            user_id=principal.user.id,
            approval_id=approval_id,
        )
    except ApprovalRequiredError as error:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(error),
        ) from None
    except ApprovalTransitionError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from None
    except (IntegrityError, StaleDataError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A aprovação foi alterada simultaneamente.",
        ) from None
    return _to_response(item)
