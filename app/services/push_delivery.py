"""Gerenciamento de chaves VAPID para notificações Web Push."""

import base64
import json
import logging
import os
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

logger = logging.getLogger(__name__)

_VAPID_SUBJECT_DEFAULT = "mailto:nexus@career-copilot.local"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64url_decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode((value + padding).encode("ascii"))


def generate_vapid_keypair() -> tuple[str, str]:
    """Gera um par de chaves VAPID.

    Retorna (chave privada, chave pública) em Base64 URL-safe, sem padding.

    A chave privada é a codificação Base64 URL-safe dos bytes DER da chave
    privada PKCS8. Esse é o formato esperado por ``pywebpush`` via
    ``Vapid.from_string()`` (que faz ``b64urldecode`` e depois
    ``load_der_private_key``).

    A chave pública é a codificação Base64 URL-safe dos bytes brutos da chave
    pública (ponto não comprimido X962), que é o formato esperado pelo
    navegador (applicationServerKey) e pela API Web Push.
    """
    private_key = ec.generate_private_key(ec.SECP256R1())
    public_key = private_key.public_key()

    private_der = private_key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_raw = public_key.public_bytes(
        encoding=serialization.Encoding.X962,
        format=serialization.PublicFormat.UncompressedPoint,
    )

    return _b64url_encode(private_der), _b64url_encode(public_raw)


def _load_vapid_private_key_b64() -> str | None:
    """Carrega a chave privada VAPID do ambiente, lida sob demanda.

    O valor de VAPID_PRIVATE_KEY_PEM já é esperado em Base64 URL-safe dos
    bytes DER da chave privada. Não há decodificação para PEM: a string é
    repassada tal qual para ``pywebpush.webpush(vapid_private_key=...)``,
    que internamente chama ``Vapid.from_string()`` e faz o decodificação
    Base64 URL-safe seguida de ``load_der_private_key``.

    Não depende de valores capturados na importação do módulo.
    """
    value = os.environ.get("VAPID_PRIVATE_KEY_PEM")
    if not value:
        return None
    try:
        _b64url_decode(value)
    except Exception:
        logger.warning("VAPID_PRIVATE_KEY_PEM nao esta em Base64 URL-safe valido.")
        return None
    return value


def get_vapid_public_key_b64() -> str | None:
    """Retorna a chave pública VAPID em Base64 URL-safe para o frontend.

    O valor de VAPID_PUBLIC_KEY_PEM já é esperado nesse formato, portanto não
    há codificação dupla.
    """
    value = os.environ.get("VAPID_PUBLIC_KEY_PEM")
    if not value:
        return None
    try:
        _b64url_decode(value)
    except Exception:
        logger.warning("VAPID_PUBLIC_KEY_PEM nao esta em Base64 URL-safe valido.")
        return None
    return value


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
        self._private_key_b64 = _load_vapid_private_key_b64()
        self._public_key_b64 = get_vapid_public_key_b64()
        self._subject = os.environ.get("VAPID_SUBJECT", _VAPID_SUBJECT_DEFAULT)

    def is_configured(self) -> bool:
        return bool(self._private_key_b64 and self._public_key_b64)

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
                data=json.dumps(payload),
                vapid_private_key=self._private_key_b64,
                vapid_claims=vapid_claims,
                ttl=ttl,
            )
            return PushDeliveryResult(status="sent")
        except WebPushException as exc:
            http_status = (
                getattr(exc.response, "status_code", None) if exc.response else None
            )
            if http_status in (404, 410):
                return PushDeliveryResult(
                    status="failed",
                    error_code="subscription_invalid",
                    error_message="Inscricao invalida.",
                    http_status=http_status,
                )
            return PushDeliveryResult(
                status="failed",
                error_code="push_failed",
                error_message="Falha na entrega push.",
                http_status=http_status,
            )
        except Exception as exc:
            logger.error("Falha inesperada na entrega push: %s", type(exc).__name__)
            return PushDeliveryResult(
                status="failed",
                error_code="unexpected",
                error_message="Falha inesperada na entrega push.",
            )
