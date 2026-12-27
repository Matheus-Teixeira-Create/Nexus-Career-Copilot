"""Rotas autenticadas para notificações, preferências e dispositivos push."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.repositories.notification_repository import NotificationRepository
from app.schemas.notifications import (
    AllPreferencesResponse,
    MarkAllReadResponse,
    NotificationListResponse,
    NotificationPreferenceResponse,
    NotificationPreferenceUpdate,
    NotificationResponse,
    PushSubscriptionRequest,
    PushSubscriptionResponse,
    UnreadCountResponse,
    VapidPublicKeyResponse,
)
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.push_delivery import get_vapid_public_key_b64
from app.security.rate_limiting import RateLimitRule

router = APIRouter(prefix="/me/notifications", tags=["notificações"])

_repo = NotificationRepository()


def _get_repo() -> NotificationRepository:
    return _repo


@router.get("", response_model=NotificationListResponse)
def list_notifications(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=20, ge=1, le=100),
    category: str | None = Query(default=None),
    unread_only: bool = Query(default=False),
) -> NotificationListResponse:
    """Lista notificações do usuário autenticado com paginação."""
    items, total = _repo.get_for_user(
        session, principal.user.id,
        offset=offset, limit=limit,
        category=category, unread_only=unread_only,
    )
    unread_count = _repo.get_unread_count(session, principal.user.id)
    items_out = [
        NotificationResponse(
            id=n.id,
            user_id=n.user_id,
            category=n.category,
            title=n.title,
            message=n.message,
            link=n.link,
            metadata=n.metadata_json or {},
            idempotency_key=n.idempotency_key,
            is_read=n.is_read,
            read_at=n.read_at,
            status=n.status,
            created_at=n.created_at,
            updated_at=n.updated_at,
        )
        for n in items
    ]
    return NotificationListResponse(
        items=items_out,
        offset=offset,
        limit=limit,
        total=total,
        unread_count=unread_count,
    )


@router.get("/unread-count", response_model=UnreadCountResponse)
def unread_count(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> UnreadCountResponse:
    """Retorna a quantidade de notificações não lidas."""
    count = _repo.get_unread_count(session, principal.user.id)
    return UnreadCountResponse(unread_count=count)


@router.post("/{notification_id}/read", status_code=status.HTTP_204_NO_CONTENT)
def mark_as_read(
    notification_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
    _: None = Depends(require_csrf),
) -> Response:
    """Marca uma notificação específica como lida."""
    ok = _repo.mark_as_read(session, principal.user.id, notification_id)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notificação não encontrada.",
        )
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/read-all", response_model=MarkAllReadResponse)
def mark_all_as_read(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
    _: None = Depends(require_csrf),
) -> MarkAllReadResponse:
    """Marca todas as notificações do usuário como lidas."""
    count = _repo.mark_all_as_read(session, principal.user.id)
    session.commit()
    return MarkAllReadResponse(marked_count=count)


@router.get("/preferences", response_model=AllPreferencesResponse)
def get_preferences(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> AllPreferencesResponse:
    """Retorna todas as preferências de notificação do usuário."""
    _repo.ensure_defaults(session, principal.user.id)
    prefs = _repo.get_preferences(session, principal.user.id)
    session.commit()
    return AllPreferencesResponse(preferences=prefs)


@router.patch("/preferences/{category}", response_model=NotificationPreferenceResponse)
def update_preference(
    category: str,
    payload: NotificationPreferenceUpdate,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
    _: None = Depends(require_csrf),
) -> NotificationPreferenceResponse:
    """Atualiza a preferência de notificação para uma categoria."""
    allowed = frozenset({
        "jobs", "applications", "interviews", "agent", "automations", "system",
    })
    if category not in allowed:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Categoria inválida.",
        )
    _check_rate_limit(
        request,
        principal.user.id,
        f"preference_update:{principal.user.id}",
        maximum=30,
        window_seconds=3600,
    )
    pref = _repo.set_preference(session, principal.user.id, category, payload.enabled)
    session.commit()
    return NotificationPreferenceResponse(
        category=pref.category, enabled=pref.enabled
    )


def _check_rate_limit(
    request: Request,
    user_id: UUID,
    key: str,
    *,
    maximum: int,
    window_seconds: int,
) -> None:
    """Aplica um limite de uso por usuário, reutilizando a infraestrutura existente."""
    store = getattr(request.app.state, "rate_limit_store", None)
    if store is None:
        return
    wait = store.check_and_record([RateLimitRule(key, maximum, window_seconds)])
    if wait is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas tentativas. Aguarde um pouco e tente novamente.",
        )


@router.get("/vapid-public-key", response_model=VapidPublicKeyResponse)
def vapid_public_key() -> VapidPublicKeyResponse:
    """Disponibiliza a chave pública VAPID para inscrição Web Push."""
    public_key = get_vapid_public_key_b64()
    if not public_key:
        # Gera um par temporário se não houver chaves configuradas
        from app.services.push_delivery import generate_vapid_keypair
        _, public_key = generate_vapid_keypair()
    return VapidPublicKeyResponse(public_key=public_key)


@router.post(
    "/push-subscriptions",
    response_model=PushSubscriptionResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_push_subscription(
    payload: PushSubscriptionRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
    _: None = Depends(require_csrf),
) -> PushSubscriptionResponse:
    """Registra uma inscrição Web Push para o usuário autenticado."""
    _check_rate_limit(
        request,
        principal.user.id,
        f"push_subscription:{principal.user.id}",
        maximum=10,
        window_seconds=3600,
    )
    user_agent = request.headers.get("user-agent")
    sub = _repo.create_subscription(
        session,
        user_id=principal.user.id,
        endpoint=payload.endpoint,
        p256dh_key=payload.p256dh_key,
        auth_key=payload.auth_key,
        device_name=payload.device_name,
        user_agent=user_agent,
    )
    session.commit()
    return PushSubscriptionResponse(
        id=sub.id,
        endpoint=sub.endpoint,
        device_name=sub.device_name,
        user_agent=sub.user_agent,
        is_active=sub.is_active,
        created_at=sub.created_at,
        updated_at=sub.updated_at,
        last_used_at=sub.last_used_at,
    )


@router.get("/push-subscriptions", response_model=list[PushSubscriptionResponse])
def list_push_subscriptions(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> list[PushSubscriptionResponse]:
    """Lista inscrições Web Push ativas do usuário."""
    subs = _repo.get_subscriptions(session, principal.user.id)
    return [
        PushSubscriptionResponse(
            id=s.id,
            endpoint=s.endpoint,
            device_name=s.device_name,
            user_agent=s.user_agent,
            is_active=s.is_active,
            created_at=s.created_at,
            updated_at=s.updated_at,
            last_used_at=s.last_used_at,
        )
        for s in subs
    ]


@router.delete("/push-subscriptions/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_push_subscription(
    subscription_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
    _: None = Depends(require_csrf),
) -> Response:
    """Remove uma inscrição Web Push do usuário."""
    ok = _repo.remove_subscription(session, principal.user.id, subscription_id)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Inscrição não encontrada.",
        )
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch(
    "/push-subscriptions/{subscription_id}/deactivate",
    status_code=status.HTTP_204_NO_CONTENT,
)
def deactivate_push_subscription(
    subscription_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
    _: None = Depends(require_csrf),
) -> Response:
    """Desativa (sem remover) uma inscrição Web Push."""
    ok = _repo.deactivate_subscription(session, principal.user.id, subscription_id)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Inscrição não encontrada.",
        )
    session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
