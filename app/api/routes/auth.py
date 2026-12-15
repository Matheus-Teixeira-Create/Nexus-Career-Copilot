"""Cadastro, login, renovação e encerramento de sessões."""

from datetime import UTC, datetime
import logging
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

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
from app.services.authentication_service import (
    PHONE_CONSENT_VERSION,
    AuthenticatedPrincipal,
    AuthenticatedPrincipal,
    AuthenticationInputError,
    AuthenticationService,
    CsrfValidationError,
    EmailNotVerifiedError,
    EmailVerificationResult,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    PasswordResetResult,
    PasswordResetTokenStatus,
)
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


def _enforce_rate_limit(request: Request, action: str, email: str) -> None:
    """Usa o peer da conexão; X-Forwarded-For vale apenas por proxies confiáveis."""
    client_ip = request.client.host if request.client is not None else "unknown-client"
    forwarded_for = request.headers.get("X-Forwarded-For")
    effective_ip = request.app.state.auth_rate_limiter.resolve_client_ip(
        client_ip, forwarded_for
    )
    try:
        retry_after = request.app.state.auth_rate_limiter.check(action, effective_ip, email)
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


@router.get("/me", response_model=UserResponse)
def get_authenticated_user(
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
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
