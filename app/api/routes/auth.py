"""Cadastro, login, renovação e encerramento de sessões."""

from datetime import UTC, datetime
import logging
import secrets
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse

from app.api.dependencies import (
    get_authentication_service,
    get_current_principal,
    get_settings,
    require_csrf,
)
from app.schemas.auth import (
    DeleteAccountRequest,
    GenericMessageResponse,
    LoginRequest,
    MePatchRequest,
    RegisterRequest,
    ResetPasswordRequest,
    UserResponse,
    VerifyEmailRequest,
    ResendVerificationRequest,
    VerifyEmailResponse,
    ForgotPasswordRequest,
    ValidateResetTokenRequest,
    ValidateResetTokenResponse,
)
from app.security.phone import mask_phone
from app.repositories.social_identity_repository import SocialIdentityRepository
from app.services.authentication_service import (
    PHONE_CONSENT_VERSION,
    AuthenticatedPrincipal,
    AuthenticationInputError,
    AuthenticationService,
    CsrfValidationError,
    EmailNotVerifiedError,
    EmailVerificationResult,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    OAuthCallbackResult,
    OAuthProviderError,
    PasswordResetResult,
    PasswordResetTokenStatus,
)
from app.services.email_delivery import create_email_delivery
from config.settings import Settings, SettingsError


router = APIRouter(prefix="/auth", tags=["autenticação"])
_logger = logging.getLogger(__name__)


def _set_auth_cookies(response: Response, credentials, settings: Settings) -> None:
    common = {
        "secure": settings.auth_cookie_secure,
        "samesite": settings.auth_cookie_samesite,
        "path": "/",
    }
    response.set_cookie(
        "access_token",
        credentials.access_token.value,
        max_age=settings.access_token_ttl_minutes * 60,
        httponly=True,
        **common,
    )
    refresh_seconds = max(
        0, int((credentials.refresh_expires_at - datetime.now(UTC)).total_seconds())
    )
    response.set_cookie(
        "refresh_token",
        credentials.refresh_token,
        max_age=refresh_seconds,
        httponly=True,
        **common,
    )
    response.set_cookie(
        "csrf_token",
        credentials.csrf_token,
        max_age=refresh_seconds,
        httponly=False,
        **common,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"


def _clear_auth_cookies(response: Response, settings: Settings) -> None:
    common = {
        "secure": settings.auth_cookie_secure,
        "samesite": settings.auth_cookie_samesite,
        "path": "/",
    }
    for name in ("access_token", "refresh_token", "csrf_token"):
        response.delete_cookie(name, **common)


def _enforce_rate_limit(
    request: Request, action: str, email: str, user_id: UUID | str | None = None
) -> None:
    """Usa o peer da conexão; X-Forwarded-For vale apenas por proxies confiáveis."""
    client_ip = request.client.host if request.client is not None else "unknown-client"
    forwarded_for = request.headers.get("X-Forwarded-For")
    effective_ip = request.app.state.auth_rate_limiter.resolve_client_ip(
        client_ip, forwarded_for
    )
    try:
        retry_after = request.app.state.auth_rate_limiter.check(
            action, effective_ip, email, user_id=user_id
        )
    except Exception as error:
        # Uma falha do armazenamento nunca libera a tentativa de autenticação.
        request_id = getattr(request.state, "request_id", None) or secrets.token_hex(8)
        _logger.error(
            "Rate limiter indisponível (tipo=%s, request_id=%s).",
            type(error).__name__,
            request_id,
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Proteção temporariamente indisponível. Tente novamente mais tarde.",
        ) from None
    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Muitas tentativas. Tente novamente mais tarde.",
            headers={"Retry-After": str(retry_after)},
        )


@router.post(
    "/register",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def register(
    request: Request,
    payload: RegisterRequest,
    service: AuthenticationService = Depends(get_authentication_service),
) -> GenericMessageResponse:
    _enforce_rate_limit(request, "register", str(payload.email))
    try:
        service.register(
            payload.email,
            payload.password.get_secret_value(),
            full_name=payload.full_name,
            display_name=payload.display_name,
            phone=payload.phone,
            phone_consent=payload.phone_consent,
        )
    except AuthenticationInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return GenericMessageResponse(
        message="Se o cadastro for novo, você receberá um e-mail de confirmação. "
        "Verifique sua caixa de entrada e confirme antes de entrar."
    )


@router.post("/login", response_model=UserResponse)
def login(
    request: Request,
    payload: LoginRequest,
    response: Response,
    service: AuthenticationService = Depends(get_authentication_service),
    settings: Settings = Depends(get_settings),
) -> UserResponse:
    _enforce_rate_limit(request, "login", str(payload.email))
    try:
        credentials = service.login(payload.email, payload.password.get_secret_value())
    except InvalidCredentialsError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="E-mail ou senha inválidos.",
        ) from None
    except EmailNotVerifiedError:
        raise HTTPException(
            status_code=status.HTTP_428_PRECONDITION_REQUIRED,
            detail="Confirme seu e-mail antes de entrar.",
        ) from None
    except SettingsError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Autenticação não configurada.",
        ) from None

    _set_auth_cookies(response, credentials, settings)
    return UserResponse(
        id=credentials.user.id,
        email=credentials.user.email or "",
        created_at=credentials.user.created_at,
        full_name=credentials.user.full_name,
        display_name=credentials.user.display_name,
        phone=mask_phone(credentials.user.phone_e164),
        has_phone_consent=credentials.user.phone_consent_at is not None,
    )


@router.post("/verify-email", response_model=VerifyEmailResponse)
def verify_email(
    request: Request,
    payload: VerifyEmailRequest,
    service: AuthenticationService = Depends(get_authentication_service),
) -> VerifyEmailResponse:
    result = service.verify_email(payload.token)
    status_code = status.HTTP_200_OK
    if result.status in ("invalid", "expired", "used"):
        status_code = status.HTTP_400_BAD_REQUEST
    return JSONResponse(
        status_code=status_code,
        content={"status": result.status, "message": result.message},
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@router.post(
    "/resend-verification",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def resend_verification(
    request: Request,
    payload: ResendVerificationRequest,
    service: AuthenticationService = Depends(get_authentication_service),
) -> GenericMessageResponse:
    _enforce_rate_limit(request, "register", str(payload.email))
    try:
        service.resend_verification(payload.email)
    except AuthenticationInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return GenericMessageResponse(
        message="Se a conta existir e ainda não estiver verificada, "
        "um novo link de confirmação foi enviado."
    )


@router.post(
    "/forgot-password",
    response_model=GenericMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest,
    service: AuthenticationService = Depends(get_authentication_service),
) -> GenericMessageResponse:
    """Pedido de redefinição de senha.

    Responde sempre 202 com a mesma mensagem genérica, exista a conta ou não,
    sem permitir enumeração de e-mails nem diferença perceptível de resposta.
    """
    _enforce_rate_limit(request, "password_reset", str(payload.email))
    service.request_password_reset(str(payload.email))
    return GenericMessageResponse(
        message="Se existir uma conta com este e-mail, você receberá um link "
        "para redefinir a senha. Verifique sua caixa de entrada e também a "
        "pasta Spam ou Lixo eletrônico."
    )


@router.post("/reset-password", response_model=GenericMessageResponse)
def reset_password(
    request: Request,
    payload: ResetPasswordRequest,
    service: AuthenticationService = Depends(get_authentication_service),
) -> GenericMessageResponse | JSONResponse:
    """Redefinição de senha por token de uso único.

    Consome o token, valida a nova senha, grava o hash Argon2id, revoga todas
    as sessões da conta e não inicia sessão: a pessoa entra em seguida.
    """
    _enforce_rate_limit(request, "password_reset", "")
    try:
        result = service.reset_password(
            payload.token, payload.password.get_secret_value()
        )
    except AuthenticationInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None

    status_code = status.HTTP_200_OK if result.status == "verified" else status.HTTP_400_BAD_REQUEST
    return JSONResponse(
        status_code=status_code,
        content={"status": result.status, "message": result.message},
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@router.get(
    "/validate-reset-token",
    response_model=ValidateResetTokenResponse,
)
def validate_reset_token(
    request: Request,
    token: str,
    service: AuthenticationService = Depends(get_authentication_service),
) -> ValidateResetTokenResponse | JSONResponse:
    """Valida um token de redefinição SEM consumi-lo.

    Responde válido, inválido, expirado ou já usado, sujeito ao rate limiter
    persistente da ação de redefinição de senha. Nunca revela dados da conta.
    """
    _enforce_rate_limit(request, "password_reset", "")
    status_result = service.validate_password_reset_token(token)
    status_code = status.HTTP_200_OK if status_result.status == "valid" else status.HTTP_400_BAD_REQUEST
    return JSONResponse(
        status_code=status_code,
        content={"status": status_result.status, "message": status_result.message},
        headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
    )


@router.post("/refresh", response_model=GenericMessageResponse)
def refresh(
    request: Request,
    response: Response,
    service: AuthenticationService = Depends(get_authentication_service),
    settings: Settings = Depends(get_settings),
) -> GenericMessageResponse | JSONResponse:
    try:
        credentials = service.refresh(
            request.cookies.get("refresh_token"),
            request.cookies.get("csrf_token"),
            request.headers.get("X-CSRF-Token"),
        )
    except CsrfValidationError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Validação CSRF inválida.",
        ) from None
    except InvalidRefreshTokenError:
        unauthorized = JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Sessão inválida."},
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )
        _clear_auth_cookies(unauthorized, settings)
        return unauthorized
    except SettingsError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Autenticação não configurada.",
        ) from None

    _set_auth_cookies(response, credentials, settings)
    return GenericMessageResponse(message="Sessão renovada.")


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, response_model=None)
def logout(
    request: Request,
    response: Response,
    service: AuthenticationService = Depends(get_authentication_service),
    settings: Settings = Depends(get_settings),
) -> Response | JSONResponse:
    try:
        service.logout_with_refresh(
            request.cookies.get("refresh_token"),
            request.cookies.get("csrf_token"),
            request.headers.get("X-CSRF-Token"),
        )
    except CsrfValidationError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Validação CSRF inválida.",
        ) from None
    except InvalidRefreshTokenError:
        unauthorized = JSONResponse(
            status_code=status.HTTP_401_UNAUTHORIZED,
            content={"detail": "Sessão inválida."},
            headers={"Cache-Control": "no-store", "Pragma": "no-cache"},
        )
        _clear_auth_cookies(unauthorized, settings)
        return unauthorized
    _clear_auth_cookies(response, settings)
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


def _oauth_cookie_response(
    redirect_url: str,
    cookie_value: str | None,
    settings: Settings,
    clear: bool = False,
) -> RedirectResponse:
    response = RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)
    common = {
        "secure": settings.auth_cookie_secure,
        "samesite": settings.auth_cookie_samesite,
        "path": "/",
        "httponly": True,
    }
    if clear:
        response.delete_cookie("nexus_oauth_state", **common)
    elif cookie_value:
        response.set_cookie(
            "nexus_oauth_state",
            cookie_value,
            max_age=600,
            **common,
        )
    return response


@router.get("/oauth/providers", response_model=list[str])
def oauth_providers(
    settings: Settings = Depends(get_settings),
) -> list[str]:
    """Provedores sociais habilitados (apenas nomes, sem credenciais)."""
    return settings.enabled_oauth_providers()


@router.get("/oauth/{provider}/start")
def oauth_start(
    provider: str,
    intent: Literal["login", "link"] = "login",
    request: Request = None,
    settings: Settings = Depends(get_settings),
    service: AuthenticationService = Depends(get_authentication_service),
    principal: AuthenticatedPrincipal | None = Depends(get_current_principal),
) -> RedirectResponse:
    if intent not in ("login", "link"):
        raise HTTPException(status_code=404, detail="Provedor não encontrado.")
    if intent == "link" and principal is None:
        raise HTTPException(status_code=401, detail="Sessão inválida.")
    if request is not None:
        action = "oauth_start_link" if intent == "link" else "oauth_start_login"
        if intent == "link":
            # Chave de conta = ID do usuário via HMAC; nunca o e-mail.
            _enforce_rate_limit(request, action, "", user_id=principal.user.id)
        else:
            _enforce_rate_limit(request, action, "")
    try:
        data, auth_url = service.oauth_start_data(provider, intent)
    except OAuthProviderError:
        raise HTTPException(status_code=404, detail="Provedor não encontrado.")
    return _oauth_cookie_response(auth_url, encode_cookie(settings, data), settings)


@router.get("/oauth/{provider}/callback")
def oauth_callback(
    provider: str,
    code: str | None = None,
    error: str | None = None,
    request: Request = None,
    settings: Settings = Depends(get_settings),
    service: AuthenticationService = Depends(get_authentication_service),
    principal: AuthenticatedPrincipal | None = Depends(get_current_principal),
) -> RedirectResponse:
    if request is not None:
        _enforce_rate_limit(request, "oauth_callback", "")
    cookie_value = request.cookies.get("nexus_oauth_state") if request else None
    result = service.oauth_login_or_link(
        provider, code, error, cookie_value, principal, datetime.now(UTC)
    )
    response = _oauth_cookie_response("/login", None, settings, clear=True)
    if result.action == "link_done":
        response = RedirectResponse(
            url="/perfil?social=linked", status_code=status.HTTP_302_FOUND
        )
    elif result.action == "redirect_login_error":
        response = RedirectResponse(
            url=f"/login?erro={result.error_code or 'falha_no_login_social'}",
            status_code=status.HTTP_302_FOUND,
        )
    elif result.action == "login" and result.credentials is not None:
        _set_auth_cookies(response, result.credentials, settings)
        response = RedirectResponse(url="/", status_code=status.HTTP_302_FOUND)
    return response


@router.delete(
    "/oauth/{provider}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
def oauth_unlink(
    provider: str,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: AuthenticationService = Depends(get_authentication_service),
) -> Response:
    if not service.oauth_unlink(principal, provider):
        raise HTTPException(status_code=403, detail="Não é possível desvincular o único meio de entrada da conta.")
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post(
    "/me/delete-request",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=GenericMessageResponse,
    dependencies=[Depends(require_csrf)],
)
def oauth_delete_request(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: AuthenticationService = Depends(get_authentication_service),
    settings: Settings = Depends(get_settings),
) -> GenericMessageResponse:
    _enforce_rate_limit(request, "delete_account", str(principal.user.email or ""))
    raw_token = service.create_delete_request(principal.user, settings)
    delivery = create_email_delivery(settings)
    base = settings.site_base_url.rstrip("/") if settings.site_base_url else ""
    link = f"{base}/nova-senha?token={raw_token}"
    try:
        delivery.send_reset_link(str(principal.user.email or ""), link)
    except Exception:
        _logger.error(
            "Falha ao enviar link de exclusão (tipo=%s).",
            type(Exception).__name__,
        )
    return GenericMessageResponse(
        message="Se a conta estiver sem senha, você receberá um link de confirmação de exclusão por e-mail."
    )


@router.post(
    "/me/delete-confirm",
    status_code=status.HTTP_200_OK,
    response_model=GenericMessageResponse,
    dependencies=[Depends(require_csrf)],
)
def oauth_delete_confirm(
    request: Request,
    payload: DeleteAccountRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: AuthenticationService = Depends(get_authentication_service),
) -> GenericMessageResponse:
    _enforce_rate_limit(request, "delete_account", str(principal.user.email or ""))
    try:
        service.confirm_delete_request(payload.token, principal)
    except AuthenticationInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    return GenericMessageResponse(message="Conta excluída com sucesso.")


@router.get("/me", response_model=UserResponse)
def get_authenticated_user(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: AuthenticationService = Depends(get_authentication_service),
) -> UserResponse:
    user = principal.user
    return UserResponse(
        id=user.id,
        email=user.email or "",
        created_at=user.created_at,
        full_name=user.full_name,
        display_name=user.display_name,
        phone=mask_phone(user.phone_e164),
        has_phone_consent=user.phone_consent_at is not None,
        linked_providers=service.get_linked_providers(user),
        has_password=service.user_has_password(user),
    )


@router.patch("/me", response_model=UserResponse, dependencies=[Depends(require_csrf)])
def update_own_profile(
    request: Request,
    payload: MePatchRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: AuthenticationService = Depends(get_authentication_service),
) -> UserResponse:
    try:
        phone_e164: str | None = None
        if payload.phone is not None:
            if payload.phone == "":
                phone_e164 = None
            else:
                from app.security.phone import normalize_phone

                try:
                    phone_e164 = normalize_phone(payload.phone)
                except ValueError:
                    raise AuthenticationInputError("Telefone informado é inválido.") from None

        service.users.update_profile(
            service.session,
            principal.user,
            full_name=payload.full_name,
            display_name=payload.display_name,
            phone_e164=phone_e164,
            phone_consent_at=datetime.now(UTC) if phone_e164 is not None else None,
            phone_consent_version=(
                PHONE_CONSENT_VERSION if phone_e164 is not None else None
            ),
        )
    except AuthenticationInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None

    user = principal.user
    return UserResponse(
        id=user.id,
        email=user.email or "",
        created_at=user.created_at,
        full_name=user.full_name,
        display_name=user.display_name,
        phone=mask_phone(user.phone_e164),
        has_phone_consent=user.phone_consent_at is not None,
    )


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_csrf)])
def delete_own_account(
    request: Request,
    payload: DeleteAccountRequest,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    service: AuthenticationService = Depends(get_authentication_service),
    settings: Settings = Depends(get_settings),
) -> Response:
    _enforce_rate_limit(request, "delete_account", str(principal.user.email or ""))
    try:
        service.delete_account(principal, payload.password)
    except AuthenticationInputError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_auth_cookies(response, settings)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return response
