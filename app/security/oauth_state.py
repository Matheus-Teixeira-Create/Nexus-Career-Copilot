"""Gerenciamento de state, nonce e code_verifier (PKCE) em cookie assinado.

O cookie é HttpOnly, SameSite=Lax, de vida curta (10 minutos) e assinado com
HMAC-SHA256 usando a chave JWT da aplicação. Ele vincula a requisição de
início do fluxo OAuth ao callback sem expor dados sensíveis.
"""

from base64 import urlsafe_b64decode, urlsafe_b64encode
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import json
import secrets
from typing import Literal

from config.settings import Settings

_COOKIE_NAME = "nexus_oauth_state"
_COOKIE_MAX_AGE_SECONDS = 600  # 10 minutos


@dataclass(frozen=True, slots=True)
class OAuthSessionData:
    provider: str
    state: str
    nonce: str
    code_verifier: str
    intent: Literal["login", "link"]
    expires_at: str


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _b64url(data: bytes) -> str:
    return urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return urlsafe_b64decode(text + padding)


def generate_state() -> str:
    return secrets.token_urlsafe(32)


def generate_nonce() -> str:
    return secrets.token_urlsafe(32)


def generate_code_verifier() -> str:
    return secrets.token_urlsafe(32)


def code_challenge_from_verifier(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("utf-8")).digest()
    return _b64url(digest)


def sign_payload(settings: Settings, payload: bytes) -> str:
    secret = (settings.jwt_secret_key or "").encode("utf-8")
    signature = hmac.new(secret, payload, hashlib.sha256).digest()
    return _b64url(signature)


def encode_cookie(settings: Settings, data: OAuthSessionData) -> str:
    payload = json.dumps(
        {
            "provider": data.provider,
            "state": data.state,
            "nonce": data.nonce,
            "code_verifier": data.code_verifier,
            "intent": data.intent,
            "exp": data.expires_at,
        },
        separators=(",", ":"),
    ).encode("utf-8")
    return _b64url(payload) + "." + sign_payload(settings, payload)


def decode_cookie(
    settings: Settings, value: str
) -> OAuthSessionData | None:
    try:
        payload_b64, signature_b64 = value.rsplit(".", 1)
    except ValueError:
        return None
    try:
        payload = _b64url_decode(payload_b64)
        expected = sign_payload(settings, payload)
        if not hmac.compare_digest(expected, signature_b64):
            return None
        decoded = json.loads(payload.decode("utf-8"))
        expires_at = datetime.fromisoformat(decoded["exp"])
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if _now_utc() >= expires_at:
            return None
        return OAuthSessionData(
            provider=decoded["provider"],
            state=decoded["state"],
            nonce=decoded["nonce"],
            code_verifier=decoded["code_verifier"],
            intent=decoded["intent"],  # type: ignore[arg-type]
            expires_at=decoded["exp"],
        )
    except Exception:
        return None


def build_oauth_session_data(
    settings: Settings,
    provider: str,
    intent: Literal["login", "link"],
) -> OAuthSessionData:
    return OAuthSessionData(
        provider=provider,
        state=generate_state(),
        nonce=generate_nonce(),
        code_verifier=generate_code_verifier(),
        intent=intent,
        expires_at=(_now_utc() + timedelta(seconds=_COOKIE_MAX_AGE_SECONDS)).isoformat(),
    )
