"""Gerenciamento de chaves VAPID para notificações Web Push."""

import base64
import logging
import os
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

logger = logging.getLogger(__name__)

_VAPID_PRIVATE_KEY_PEM = os.environ.get("VAPID_PRIVATE_KEY_PEM")
_VAPID_PUBLIC_KEY_PEM = os.environ.get("VAPID_PUBLIC_KEY_PEM")
_VAPID_SUBJECT = os.environ.get("VAPID_SUBJECT", "mailto:nexus@career-copilot.local")


def _load_private_key():
    if not _VAPID_PRIVATE_KEY_PEM:
        return None
    return serialization.load_pem_private_key(
        _VAPID_PRIVATE_KEY_PEM.encode("utf-8"), password=None
    )


def _load_public_key():
    if not _VAPID_PUBLIC_KEY_PEM:
        return None
    return serialization.load_pem_public_key(_VAPID_PUBLIC_KEY_PEM.encode("utf-8"))


def generate_vapid_keypair() -> tuple[str, str]:
    """Gera um par de chaves VAPID (privada, pública) em formato base64 URL-safe."""
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_key = private_key.public_key()

    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    private_b64 = base64.urlsafe_b64encode(private_pem).decode("ascii").rstrip("=")
    public_b64 = base64.urlsafe_b64encode(public_pem).decode("ascii").rstrip("=")
    return private_b64, public_b64


def get_vapid_public_key_b64() -> str | None:
    """Retorna a chave pública VAPID em base64 URL-safe para o frontend."""
    if not _VAPID_PUBLIC_KEY_PEM:
        return None
    return base64.urlsafe_b64encode(
        _VAPID_PUBLIC_KEY_PEM.encode("utf-8")
    ).decode("ascii").rstrip("=")


class PushDeliveryResult:
    """Resultado de uma tentativa de entrega push."""

    def __init__(
        self,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
        http_status: int | None = None,
    ) -> None:
        self.status = status
        self.error_code = error_code
        self.error_message = error_message
        self.http_status = http_status


class PushDeliveryService:
    """Envia notificações Web Push para inscrições ativas."""

    def __init__(self) -> None:
        self._private_key = _load_private_key()
        self._public_key = _load_public_key()
        self._subject = _VAPID_SUBJECT

    def is_configured(self) -> bool:
        return self._private_key is not None and self._public_key is not None

    def deliver(
        self,
        *,
        endpoint: str,
        p256dh_key: str,
        auth_key: str,
        payload: dict[str, Any],
        ttl: int = 86400,
    ) -> PushDeliveryResult:
        """Tenta entregar uma notificação push para uma inscrição específica."""
        if not self.is_configured():
            return PushDeliveryResult(
                status="failed",
                error_code="vapid_not_configured",
                error_message="Chaves VAPID nao configuradas no backend.",
            )

        try:
            from pywebpush import WebPushException, webpush
        except ImportError:
            logger.warning("pywebpush nao instalado; entrega push desabilitada.")
            return PushDeliveryResult(
                status="failed",
                error_code="pywebpush_not_installed",
                error_message="biblioteca pywebpush nao instalada.",
            )

        vapid_claims = {"sub": self._subject}

        try:
            webpush(
                subscription_info={
                    "endpoint": endpoint,
                    "keys": {"p256dh": p256dh_key, "auth": auth_key},
                },
                data=__import__("json").dumps(payload),
                vapid_private_key=self._private_key,
                vapid_public_key=self._public_key,
                vapid_claims=vapid_claims,
                ttl=ttl,
            )
            return PushDeliveryResult(status="sent")
        except WebPushException as exc:
            http_status = getattr(exc.response, "status_code", None) if exc.response else None
            error_code = str(exc) if exc else "unknown"

            if http_status in (404, 410):
                return PushDeliveryResult(
                    status="failed",
                    error_code="subscription_invalid",
                    error_message=f"Inscricao invalida (HTTP {http_status})",
                    http_status=http_status,
                )

            return PushDeliveryResult(
                status="failed",
                error_code="push_failed",
                error_message=f"Falha na entrega push (HTTP {http_status}): {error_code}",
                http_status=http_status,
            )
        except Exception as exc:
            logger.error("Falha inesperada na entrega push: %s", exc)
            return PushDeliveryResult(
                status="failed",
                error_code="unexpected",
                error_message=str(exc),
            )
