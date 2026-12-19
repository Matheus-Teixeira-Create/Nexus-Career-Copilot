"""Cliente OAuth/OpenID Connect para login social.

Responsabilidades:
- Trocar o authorization code por tokens (incluindo id_token) no provedor.
- Buscar e validar a assinatura do id_token com as chaves públicas JWKS.
- Extrair sub, email, email_verified e nome do provedor.

Usa ``httpx`` com timeouts curtos e trata falha de rede como erro genérico,
sem expor tokens nem dados pessoais em exceções propagadas.
"""

from base64 import urlsafe_b64decode
from dataclasses import dataclass
import json
import logging

import httpx
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
from jwt import PyJWTError, decode as jwt_decode

from config.settings import Settings

_logger = logging.getLogger(__name__)


class OAuthProviderError(Exception):
    """Erro genérico de provedor social, sem detalhes técnicos expostos."""

    def __init__(self, message: str = "Provedor indisponível.") -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    name: str
    client_id: str
    client_secret: str
    authorization_url: str
    token_url: str
    jwks_url: str
    issuer: str
    scopes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ProviderUser:
    sub: str
    email: str
    email_verified: bool
    name: str | None


_PROVIDERS: dict[str, ProviderConfig] = {
    "google": ProviderConfig(
        name="google",
        client_id="",
        client_secret="",
        authorization_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        jwks_url="https://www.googleapis.com/oauth2/v3/certs",
        issuer="https://accounts.google.com",
        scopes=("openid", "profile", "email"),
    ),
    "linkedin": ProviderConfig(
        name="linkedin",
        client_id="",
        client_secret="",
        authorization_url="https://www.linkedin.com/oauth/v2/authorization",
        token_url="https://www.linkedin.com/oauth/v2/accessToken",
        jwks_url="https://www.linkedin.com/oauth/openid/connect/jwks",
        issuer="https://www.linkedin.com",
        scopes=("openid", "profile", "email"),
    ),
}


def _b64url_decode_uint(text: str) -> int:
    padding = "=" * (-len(text) % 4)
    return int.from_bytes(urlsafe_b64decode(text + padding), "big")


def _jwk_to_rsa_public_key(jwk: dict) -> object:
    n = _b64url_decode_uint(jwk["n"])
    e = _b64url_decode_uint(jwk["e"])
    return RSAPublicNumbers(e, n).public_key()


class OAuthClient:
    def __init__(
        self, settings: Settings, http_client: httpx.Client | None = None
    ) -> None:
        self.settings = settings
        self._http = http_client or httpx.Client(timeout=10.0)

    def get_provider(self, name: str) -> ProviderConfig | None:
        base = _PROVIDERS.get(name)
        if base is None:
            return None
        if name == "google":
            client_id = self.settings.google_client_id or ""
            client_secret = self.settings.google_client_secret or ""
        elif name == "linkedin":
            client_id = self.settings.linkedin_client_id or ""
            client_secret = self.settings.linkedin_client_secret or ""
        else:
            return None
        if not client_id or not client_secret:
            return None
        return ProviderConfig(
            name=base.name,
            client_id=client_id,
            client_secret=client_secret,
            authorization_url=base.authorization_url,
            token_url=base.token_url,
            jwks_url=base.jwks_url,
            issuer=base.issuer,
            scopes=base.scopes,
        )

    def enabled_providers(self) -> list[str]:
        return [name for name in ("google", "linkedin") if self.get_provider(name) is not None]

    def _post_json(self, url: str, data: dict) -> dict:
        try:
            response = self._http.post(url, data=data, timeout=10.0)
        except (httpx.RequestError, httpx.HTTPStatusError) as error:
            _logger.error("Falha de rede no provedor OAuth (tipo=%s).", type(error).__name__)
            raise OAuthProviderError() from None
        if response.status_code >= 400:
            _logger.error("Provedor OAuth respondeu %s.", response.status_code)
            raise OAuthProviderError()
        return response.json()

    def exchange_code(
        self,
        provider: ProviderConfig,
        code: str,
        code_verifier: str,
        redirect_uri: str,
    ) -> dict:
        """Troca o authorization code por tokens (access_token e id_token)."""
        return self._post_json(
            provider.token_url,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": provider.client_id,
                "client_secret": provider.client_secret,
                "code_verifier": code_verifier,
            },
        )

    def _fetch_jwks(self, provider: ProviderConfig) -> dict:
        try:
            response = self._http.get(provider.jwks_url, timeout=10.0)
        except (httpx.RequestError, httpx.HTTPStatusError) as error:
            _logger.error("Falha ao buscar JWKS do provedor (tipo=%s).", type(error).__name__)
            raise OAuthProviderError() from None
        if response.status_code >= 400:
            raise OAuthProviderError()
        return response.json()

    def _validate_id_token_signature(self, provider: ProviderConfig, id_token: str) -> dict:
        try:
            header_b64 = id_token.split(".")[0]
            padding = "=" * (-len(header_b64) % 4)
            header = json.loads(urlsafe_b64decode(header_b64 + padding))
        except Exception:
            raise OAuthProviderError() from None
        kid = header.get("kid")
        if not kid:
            raise OAuthProviderError()
        jwks = self._fetch_jwks(provider)
        key = None
        for jwk in jwks.get("keys", []):
            if jwk.get("kid") == kid:
                key = _jwk_to_rsa_public_key(jwk)
                break
        if key is None:
            raise OAuthProviderError()
        try:
            claims = jwt_decode(
                id_token,
                key,
                algorithms=["RS256"],
                audience=provider.client_id,
                issuer=provider.issuer,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except PyJWTError:
            raise OAuthProviderError() from None
        return claims

    def validate_and_get_user(
        self, provider: ProviderConfig, id_token: str, nonce: str
    ) -> ProviderUser:
        claims = self._validate_id_token_signature(provider, id_token)
        if claims.get("nonce") != nonce:
            raise OAuthProviderError()
        email = claims.get("email") or ""
        if not email:
            email = self._fetch_userinfo_email(provider, id_token) or ""
        email_verified = bool(claims.get("email_verified"))
        if not email_verified:
            userinfo = self._fetch_userinfo(provider, id_token)
            if userinfo:
                email_verified = bool(userinfo.get("email_verified"))
        return ProviderUser(
            sub=str(claims["sub"]),
            email=str(email).casefold(),
            email_verified=email_verified,
            name=claims.get("name"),
        )

    def _fetch_userinfo(self, provider: ProviderConfig, id_token: str) -> dict | None:
        return None

    def _fetch_userinfo_email(self, provider: ProviderConfig, id_token: str) -> str | None:
        return None

