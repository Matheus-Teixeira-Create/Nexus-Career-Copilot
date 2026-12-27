"""Schemas validados para rotas de notificações."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


NOTIFICATION_CATEGORIES = frozenset({
    "jobs", "applications", "interviews", "agent", "automations", "system",
})


def _validate_category(value: str) -> str:
    if value not in NOTIFICATION_CATEGORIES:
        raise ValueError(f"Categoria inválida: {value}")
    return value


class NotificationResponse(BaseModel):
    """Notificação retornada pela API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    category: str
    title: str
    message: str
    link: str | None = None
    metadata: dict = Field(default_factory=dict)
    idempotency_key: str | None = None
    is_read: bool
    read_at: datetime | None = None
    status: str
    created_at: datetime
    updated_at: datetime


class NotificationListResponse(BaseModel):
    """Lista paginada de notificações."""

    items: list[NotificationResponse]
    offset: int
    limit: int
    total: int
    unread_count: int


class UnreadCountResponse(BaseModel):
    """Contagem de notificações não lidas."""

    unread_count: int


class NotificationPreferenceResponse(BaseModel):
    """Preferência de notificação por categoria."""

    model_config = ConfigDict(from_attributes=True)

    category: str
    enabled: bool


class NotificationPreferenceUpdate(BaseModel):
    """Atualização de preferência de notificação."""

    enabled: bool


class AllPreferencesResponse(BaseModel):
    """Todas as preferências do usuário."""

    preferences: dict[str, bool]


class PushSubscriptionRequest(BaseModel):
    """Registro de inscrição Web Push."""

    endpoint: str = Field(min_length=1, max_length=4096)
    p256dh_key: str = Field(min_length=1)
    auth_key: str = Field(min_length=1)
    device_name: str | None = Field(default=None, max_length=200)
    user_agent: str | None = Field(default=None, max_length=500)

    @field_validator("endpoint")
    @classmethod
    def validate_endpoint(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("Endpoint deve usar HTTPS")
        return value


class PushSubscriptionResponse(BaseModel):
    """Inscrição Web Push retornada pela API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    endpoint: str
    device_name: str | None = None
    user_agent: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    last_used_at: datetime | None = None


class VapidPublicKeyResponse(BaseModel):
    """Chave pública VAPID para inscrição Web Push."""

    public_key: str


class DeviceInfo(BaseModel):
    """Informação não sensível de um dispositivo autorizado."""

    id: UUID
    device_name: str | None = None
    user_agent: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    last_used_at: datetime | None = None


class MarkReadRequest(BaseModel):
    """Marcação de notificação como lida."""

    notification_id: UUID


class MarkAllReadResponse(BaseModel):
    """Resultado da marcação em lode como lida."""

    marked_count: int
