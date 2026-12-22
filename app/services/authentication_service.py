"""Cadastro, login e gerenciamento de sessões autenticadas."""

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal, Iterator
import hashlib
import hmac
import logging
import secrets
from uuid import UUID

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    AccountDeleteRequestORM,
    ApplicationDraftORM,
    ApplicationORM,
    AuthSessionORM,
    EmailVerificationTokenORM,
    NexusActivityORM,
    PasswordResetTokenORM,
    SavedJobORM,
    SearchCriteriaORM,
    SocialIdentityORM,
    UserORM,
)
from app.repositories.account_delete_request_repository import (
    AccountDeleteRequestRepository,
)
from app.repositories.auth_session_repository import AuthSessionRepository
from app.repositories.social_identity_repository import SocialIdentityRepository
from app.repositories.user_repository import UserRepository
from app.security.oauth_client import OAuthClient, OAuthProviderError
from app.security.oauth_state import (
    OAuthSessionData,
    build_oauth_session_data,
    code_challenge_from_verifier,
    decode_cookie,
)
from app.security.password_policy import PasswordPolicyError, validate_password
from app.security.passwords import PasswordManager, get_password_manager
from app.security.phone import normalize_phone
from app.security.tokens import AccessTokenManager, InvalidAccessToken, IssuedAccessToken
from app.services.email_delivery import create_email_delivery
from config.settings import Settings

_logger = logging.getLogger(__name__)

PHONE_CONSENT_VERSION = "1.0"


class AuthenticationInputError(ValueError):
    """Indica dados inválidos para uma operação de autenticação."""


class InvalidCredentialsError(ValueError):
    """Mensagem deliberadamente genérica para falhas de login."""


class EmailNotVerifiedError(ValueError):
    """Indica que as credenciais estão corretas, mas o e-mail ainda não foi verificado."""


class EmailVerificationResult:
    """Resultado da verificação de um token de confirmação de e-mail."""

    def __init__(self, status: str, message: str) -> None:
        self.status = status
        self.message = message

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, EmailVerificationResult):
            return NotImplemented
        return self.status == other.status and self.message == other.message

    def __repr__(self) -> str:
        return f"EmailVerificationResult(status={self.status!r}, message={self.message!r})"


class PasswordResetResult:
    """Resultado da redefinição de senha por token de uso único."""

    def __init__(self, status: str, message: str) -> None:
        self.status = status
        self.message = message

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, PasswordResetResult):
            return NotImplemented
        return self.status == other.status and self.message == other.message

    def __repr__(self) -> str:
        return f"PasswordResetResult(status={self.status!r}, message={self.message!r})"


class PasswordResetTokenStatus:
    """Status de um token de redefinição, obtido SEM consumi-lo.

    Nunca revela mais do que válido, inválido, expirado ou já usado.
    """

    def __init__(self, status: str, message: str) -> None:
        self.status = status
        self.message = message

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, PasswordResetTokenStatus):
            return NotImplemented
        return self.status == other.status and self.message == other.message

    def __repr__(self) -> str:
        return f"PasswordResetTokenStatus(status={self.status!r}, message={self.message!r})"


class InvalidRefreshTokenError(ValueError):
    """Indica refresh token inválido, expirado, revogado ou reutilizado."""


class CsrfValidationError(ValueError):
    """Indica falha na validação CSRF de uma operação com cookies."""


@dataclass(frozen=True, slots=True)
class AuthenticatedPrincipal:
    user: UserORM
    session_id: UUID


@dataclass(frozen=True, slots=True)
class SessionCredentials:
    user: UserORM
    session_id: UUID
    access_token: IssuedAccessToken = field(repr=False)
    refresh_token: str = field(repr=False)
    csrf_token: str = field(repr=False)
    refresh_expires_at: datetime


@dataclass(frozen=True, slots=True)
class OAuthCallbackResult:
    """Resultado do callback de login social."""

    action: Literal["login", "link_done", "redirect_login_error"]
    credentials: SessionCredentials | None = None
    error_code: str | None = None
    provider: str | None = None
    message: str = ""


def _utc(value: datetime) -> datetime:
    """Normaliza timestamps do SQLite, que pode remover a informação de fuso."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _token_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


NOME_RESERVA = "Usuário"
NOME_MAXIMO = 120


def _limpar_nome(nome: str | None) -> str:
    """Remove caracteres de controle, espaços nas pontas e retorna o nome limpo.

    Caracteres de controle (U+0000 a U+001F e U+007F) são descartados para não
    poluir nem expor nomes inseguros vindos do provedor social.
    """
    if not isinstance(nome, str):
        return ""
    sem_controle = "".join(ch for ch in nome if ord(ch) >= 0x20 and ord(ch) != 0x7F)
    return sem_controle.strip()


@contextmanager
def _write_transaction(session: Session) -> Iterator[None]:
    """Usa savepoint se a requisição já abriu uma transação de leitura."""
    transaction = session.begin_nested() if session.in_transaction() else session.begin()
    with transaction:
        yield


class AuthenticationService:
    """Coordena regras de autenticação sem expor credenciais nas respostas."""

    def __init__(
        self,
        session: Session,
        settings: Settings,
        users: UserRepository | None = None,
        sessions: AuthSessionRepository | None = None,
        passwords: PasswordManager | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.users = users or UserRepository()
        self.sessions = sessions or AuthSessionRepository()
        self.passwords = passwords or get_password_manager()

    @staticmethod
    def normalize_email(email: str) -> str:
        if not isinstance(email, str):
            raise AuthenticationInputError("Informe um endereço de e-mail válido.")
        try:
            normalized = validate_email(email.strip(), check_deliverability=False).normalized
        except EmailNotValidError:
            raise AuthenticationInputError("Informe um endereço de e-mail válido.") from None
        return normalized.casefold()

    def register(
        self,
        email: str,
        password: str,
        *,
        full_name: str | None = None,
        display_name: str | None = None,
        phone: str | None = None,
        phone_consent: bool = False,
    ) -> UserORM:
        """Cadastra uma conta não verificada e emite token de confirmação.

        Nunca revela se o e-mail já existe: a resposta do endpoint é sempre
        genérica. Se o envio de e-mail falhar, a conta é criada mesmo assim, o
        erro é registrado sem token nem e-mail, e a pessoa pode pedir reenvio.
        """
        normalized_email = self.normalize_email(email)
        self._validate_new_password(password)
        password_hash = self.passwords.hash(password)

        phone_e164: str | None = None
        phone_consent_at: datetime | None = None
        if phone:
            try:
                phone_e164 = normalize_phone(phone)
            except ValueError:
                raise AuthenticationInputError("Telefone informado é inválido.") from None
            if not phone_consent:
                raise AuthenticationInputError(
                    "É necessário marcar o consentimento para usar o telefone informado."
                )
            phone_consent_at = datetime.now(UTC)

        user: UserORM | None = None
        try:
            with _write_transaction(self.session):
                existing = self.users.get_by_normalized_email(self.session, normalized_email)
                if existing is None:
                    user = self.users.create(
                        self.session,
                        normalized_email,
                        normalized_email,
                        password_hash,
                        email_verified=False,
                        full_name=full_name,
                        display_name=display_name,
                        phone_e164=phone_e164,
                        phone_consent_at=phone_consent_at,
                        phone_consent_version=PHONE_CONSENT_VERSION if phone_consent else None,
                    )
                else:
                    user = existing
                    # Invalida tokens de confirmação anteriores para este usuário.
                    self._invalidate_verification_tokens_for_user(user.id)
        except IntegrityError:
            # Corrida de cadastro simultâneo: tenta recuperar o usuário existente.
            user = self.users.get_by_normalized_email(self.session, normalized_email)
            if user is None:
                raise
            self._invalidate_verification_tokens_for_user(user.id)

        assert user is not None
        token = self._create_verification_token(user)
        confirmation_link = self._build_confirmation_link(token)

        try:
            delivery = create_email_delivery(self.settings)
            delivery.send_confirmation_link(normalized_email, confirmation_link)
        except Exception as error:  # noqa: BLE001 - falha de envio não bloqueia o cadastro
            # Registra apenas o tipo da falha e o ID de requisição, nunca token nem e-mail.
            request_id = getattr(self.session, "request_id", None) or secrets.token_hex(8)
            _logger.error(
                "Falha ao enviar e-mail de confirmação (tipo=%s, request_id=%s).",
                type(error).__name__,
                request_id,
            )

        return user

    def delete_account(
        self,
        principal: AuthenticatedPrincipal,
        password: str,
        *,
        email_confirmation_token: str | None = None,
    ) -> None:
        """Exclui a conta autenticada e todos os dados ligados em uma transação.

        Exige a senha atual. Para contas sem senha (futuro login social),
        ``email_confirmation_token`` é o caminho previsto por e-mail, ainda
        não implementado.
        """
        user = principal.user
        now = datetime.now(UTC)

        with _write_transaction(self.session):
            # Verifica a senha quando houver hash armazenado.
            if user.password_hash:
                if not self.passwords.verify(password, user.password_hash):
                    raise AuthenticationInputError("Senha atual incorreta.")
            elif email_confirmation_token is None:
                raise AuthenticationInputError(
                    "Conta sem senha cadastrada: confirme o e-mail para excluir a conta."
                )

            # Revoga todas as sessões e refresh tokens do usuário.
            self.sessions.revoke_all_for_user(self.session, user.id, now)

            # Exclui em cascata todos os dados relacionados ao usuário.
            # As relationships do ORM com cascade="all, delete-orphan" cuidam
            # da maioria; as tabelas com FK direta também são removidas.
            for table in (
                SearchCriteriaORM,
                ApplicationDraftORM,
                ApplicationORM,
                NexusActivityORM,
                SavedJobORM,
                AuthSessionORM,
                EmailVerificationTokenORM,
                PasswordResetTokenORM,
                SocialIdentityORM,
                AccountDeleteRequestORM,
            ):
                self.session.execute(
                    table.__table__.delete().where(table.user_id == user.id)
                )

            # Exclui o próprio usuário.
            self.session.delete(user)
            self.session.flush()

    def _create_verification_token(self, user: UserORM) -> str:
        """Gera token de 32 bytes aleatórios, armazena só o hash, validade 24 horas."""
        raw_token = secrets.token_urlsafe(32)
        token_hash = _token_hash(raw_token)
        expires_at = datetime.now(UTC) + timedelta(hours=24)
        token_record = EmailVerificationTokenORM(
            user_id=user.id,
            token_hash=token_hash,
            created_at=datetime.now(UTC),
            expires_at=expires_at,
            used_at=None,
        )
        self.session.add(token_record)
        self.session.flush()
        return raw_token

    def _invalidate_verification_tokens_for_user(self, user_id: UUID) -> None:
        """Marca como usados todos os tokens de confirmação pendentes do usuário."""
        now = datetime.now(UTC)
        tokens = self.session.scalars(
            select(EmailVerificationTokenORM).where(
                EmailVerificationTokenORM.user_id == user_id,
                EmailVerificationTokenORM.used_at.is_(None),
            )
        ).all()
        for token_record in tokens:
            token_record.used_at = now

    def _build_confirmation_link(self, token: str) -> str:
        base = self.settings.site_base_url or ""
        if base:
            return f"{base.rstrip('/')}/confirmar-email?token={token}"
        return f"/confirmar-email?token={token}"

    def login(self, email: str, password: str) -> SessionCredentials:
        normalized_email = self.normalize_email(email)
        now = datetime.now(UTC)
        result: SessionCredentials | None = None
        with _write_transaction(self.session):
            user = self.users.get_by_normalized_email(self.session, normalized_email)
            encoded_hash = user.password_hash if user is not None else None
            password_valid = self.passwords.verify(password, encoded_hash)
            if user is None or not user.is_active or not password_valid:
                raise InvalidCredentialsError("E-mail ou senha inválidos.")

            if not user.email_verified:
                raise EmailNotVerifiedError("Confirme seu e-mail antes de entrar.")

            if user.password_hash and self.passwords.needs_rehash(user.password_hash):
                self.users.update_password_hash(user, self.passwords.hash(password))

            refresh_ttl = timedelta(days=self.settings.refresh_token_ttl_days)
            session_expires_at = now + refresh_ttl
            refresh_token = secrets.token_urlsafe(48)
            csrf_token = secrets.token_urlsafe(32)
            auth_session, _ = self.sessions.create(
                self.session,
                user.id,
                session_expires_at,
                _token_hash(csrf_token),
                _token_hash(refresh_token),
                session_expires_at,
            )
            access_token = self._token_manager().issue(user.id, auth_session.id, now)
            result = SessionCredentials(
                user=user,
                session_id=auth_session.id,
                access_token=access_token,
                refresh_token=refresh_token,
                csrf_token=csrf_token,
                refresh_expires_at=session_expires_at,
            )
        assert result is not None
        return result

    def authenticate_access_token(self, token: str) -> AuthenticatedPrincipal:
        claims = self._token_manager().decode(token)
        now = datetime.now(UTC)
        auth_session = self.sessions.get_active_session(
            self.session, claims.session_id, claims.user_id, now
        )
        user = self.users.get_by_id(self.session, claims.user_id)
        if auth_session is None or user is None or not user.is_active:
            raise InvalidAccessToken("Token de acesso inválido.")
        return AuthenticatedPrincipal(user=user, session_id=auth_session.id)

    def refresh(
        self,
        refresh_token: str | None,
        csrf_cookie: str | None,
        csrf_header: str | None,
    ) -> SessionCredentials:
        if not refresh_token:
            raise InvalidRefreshTokenError("Sessão inválida.")
        if not self._csrf_values_match(csrf_cookie, csrf_header):
            raise CsrfValidationError("Validação CSRF inválida.")

        now = datetime.now(UTC)
        new_refresh_token = secrets.token_urlsafe(48)
        new_csrf_token = secrets.token_urlsafe(32)
        result: SessionCredentials | None = None
        failure: InvalidRefreshTokenError | CsrfValidationError | None = None

        # Se o token já foi usado, a revogação é confirmada antes do erro ser
        # convertido em HTTP 401 pelo endpoint. Assim, o rollback da resposta
        # não restaura uma sessão cujo refresh token foi reutilizado.
        with _write_transaction(self.session):
            current = self.sessions.get_by_refresh_hash(
                self.session, _token_hash(refresh_token), lock=True
            )
            if current is None:
                failure = InvalidRefreshTokenError("Sessão inválida.")
            else:
                auth_session = current.auth_session
                session_expiration = _utc(auth_session.expires_at)
                token_expiration = _utc(current.expires_at)
                if current.revoked_at is not None:
                    self.sessions.revoke_session(self.session, auth_session, now)
                    failure = InvalidRefreshTokenError("Sessão inválida.")
                elif (
                    auth_session.revoked_at is not None
                    or session_expiration <= now
                    or token_expiration <= now
                ):
                    failure = InvalidRefreshTokenError("Sessão inválida.")
                elif not hmac.compare_digest(
                    auth_session.csrf_token_hash, _token_hash(csrf_header or "")
                ):
                    failure = CsrfValidationError("Validação CSRF inválida.")
                else:
                    refresh_expires_at = min(
                        now + timedelta(days=self.settings.refresh_token_ttl_days),
                        session_expiration,
                    )
                    self.sessions.rotate(
                        self.session,
                        current,
                        now,
                        _token_hash(new_refresh_token),
                        refresh_expires_at,
                        _token_hash(new_csrf_token),
                    )
                    access_token = self._token_manager().issue(
                        auth_session.user_id, auth_session.id, now
                    )
                    user = self.users.get_by_id(self.session, auth_session.user_id)
                    if user is None or not user.is_active:
                        self.sessions.revoke_session(self.session, auth_session, now)
                        failure = InvalidRefreshTokenError("Sessão inválida.")
                    else:
                        result = SessionCredentials(
                            user=user,
                            session_id=auth_session.id,
                            access_token=access_token,
                            refresh_token=new_refresh_token,
                            csrf_token=new_csrf_token,
                            refresh_expires_at=refresh_expires_at,
                        )

        if failure is not None:
            raise failure
        assert result is not None
        return result

    def verify_csrf_for_principal(
        self,
        principal: AuthenticatedPrincipal,
        csrf_cookie: str | None,
        csrf_header: str | None,
    ) -> None:
        if not self._csrf_values_match(csrf_cookie, csrf_header):
            raise CsrfValidationError("Validação CSRF inválida.")
        auth_session = self.sessions.get_active_session(
            self.session, principal.session_id, principal.user.id, datetime.now(UTC)
        )
        if auth_session is None or not hmac.compare_digest(
            auth_session.csrf_token_hash, _token_hash(csrf_header or "")
        ):
            raise CsrfValidationError("Validação CSRF inválida.")

    def logout(self, principal: AuthenticatedPrincipal) -> None:
        with _write_transaction(self.session):
            self.sessions.revoke_session_by_id(
                self.session,
                principal.session_id,
                principal.user.id,
                datetime.now(UTC),
            )

    def logout_with_refresh(
        self,
        refresh_token: str | None,
        csrf_cookie: str | None,
        csrf_header: str | None,
    ) -> None:
        """Revoga a sessão usando o refresh cookie, mesmo após expirar o access JWT."""
        if not refresh_token:
            raise InvalidRefreshTokenError("Sessão inválida.")
        if not self._csrf_values_match(csrf_cookie, csrf_header):
            raise CsrfValidationError("Validação CSRF inválida.")
        with _write_transaction(self.session):
            current = self.sessions.get_by_refresh_hash(
                self.session, _token_hash(refresh_token), lock=True
            )
            if current is None:
                raise InvalidRefreshTokenError("Sessão inválida.")
            auth_session = current.auth_session
            if not hmac.compare_digest(
                auth_session.csrf_token_hash, _token_hash(csrf_header or "")
            ):
                raise CsrfValidationError("Validação CSRF inválida.")
            self.sessions.revoke_session(self.session, auth_session, datetime.now(UTC))

    def verify_email(self, token: str) -> EmailVerificationResult:
        """Consome o token de forma atômica (uso único) e marca email_verified.

        Não inicia sessão. Retorna resultado com status e mensagem para a tela.
        """
        token_hash = _token_hash(token)
        now = datetime.now(UTC)

        with _write_transaction(self.session):
            token_record = self.session.scalars(
                select(EmailVerificationTokenORM).where(
                    EmailVerificationTokenORM.token_hash == token_hash
                )
            ).first()

            if token_record is None:
                return EmailVerificationResult(
                    status="invalid",
                    message="Este link de confirmação é inválido. Solicite um novo.",
                )

            if token_record.used_at is not None:
                return EmailVerificationResult(
                    status="used",
                    message="Este link de confirmação já foi utilizado. Faça login com sua senha.",
                )

            if _utc(token_record.expires_at) <= now:
                return EmailVerificationResult(
                    status="expired",
                    message=(
                        "Este link de confirmação expirou. "
                        "Solicite um novo cadastro ou reenvio."
                    ),
                )

            user = self.users.get_by_id(self.session, token_record.user_id)
            if user is None:
                return EmailVerificationResult(
                    status="invalid",
                    message="Este link de confirmação é inválido. Solicite um novo.",
                )

            # Consome o token de forma atômica (uso único).
            token_record.used_at = now
            user.email_verified = True
            self.session.flush()

        return EmailVerificationResult(
            status="verified",
            message="E-mail confirmado com sucesso. Agora você pode entrar com sua senha.",
        )

    def resend_verification(self, email: str) -> None:
        """Reenvia o link de confirmação apenas se a conta existir e não estiver verificada.

        Invalida tokens anteriores. Sempre retorna sem revelar se o e-mail existe;
        o rate limiting é aplicado na rota.
        """
        normalized_email = self.normalize_email(email)
        user = self.users.get_by_normalized_email(self.session, normalized_email)
        if user is None or user.email_verified:
            return

        self._invalidate_verification_tokens_for_user(user.id)
        token = self._create_verification_token(user)
        confirmation_link = self._build_confirmation_link(token)

        try:
            delivery = create_email_delivery(self.settings)
            delivery.send_confirmation_link(normalized_email, confirmation_link)
        except Exception as error:  # noqa: BLE001
            request_id = getattr(self.session, "request_id", None) or secrets.token_hex(8)
            _logger.error(
                "Falha ao reenviar e-mail de confirmação (tipo=%s, request_id=%s).",
                type(error).__name__,
                request_id,
            )

    def request_password_reset(self, email: str) -> None:
        """Emite token de redefinição de senha sem revelar se o e-mail existe.

        Sempre segue o mesmo fluxo visível: se a conta existir, cria o token
        (só o hash), invalida tokens anteriores e tenta enviar o link. Falhas
        de envio registram apenas o tipo do erro e não bloqueiam a resposta.
        """
        normalized_email = self.normalize_email(email)
        user = self.users.get_by_normalized_email(self.session, normalized_email)
        if user is None:
            return

        self._invalidate_password_reset_tokens_for_user(user.id)
        raw_token = secrets.token_urlsafe(32)
        token_hash = _token_hash(raw_token)
        expires_at = datetime.now(UTC) + timedelta(
            hours=self.settings.password_reset_token_ttl_hours
        )
        token_record = PasswordResetTokenORM(
            user_id=user.id,
            token_hash=token_hash,
            created_at=datetime.now(UTC),
            expires_at=expires_at,
            used_at=None,
        )
        self.session.add(token_record)
        self.session.flush()
        reset_link = self._build_reset_link(raw_token)

        try:
            delivery = create_email_delivery(self.settings)
            delivery.send_reset_link(normalized_email, reset_link)
        except Exception as error:  # noqa: BLE001 - falha de envio não bloqueia
            request_id = getattr(self.session, "request_id", None) or secrets.token_hex(8)
            _logger.error(
                "Falha ao enviar e-mail de redefinição de senha (tipo=%s, request_id=%s).",
                type(error).__name__,
                request_id,
            )

    def validate_password_reset_token(self, token: str) -> PasswordResetTokenStatus:
        """Valida um token de redefinição SEM consumi-lo.

        Responde válido, inválido, expirado ou já usado. Não grava used_at,
        não marca nada e não revela dados da conta além do status do token.
        Compara datas em UTC.
        """
        token_hash = _token_hash(token)
        now = datetime.now(UTC)

        with _write_transaction(self.session):
            token_record = self.session.scalars(
                select(PasswordResetTokenORM).where(
                    PasswordResetTokenORM.token_hash == token_hash
                )
            ).first()

            if token_record is None:
                return PasswordResetTokenStatus(
                    status="invalid",
                    message="Este token de redefinição é inválido. Solicite um novo link.",
                )

            if token_record.used_at is not None:
                return PasswordResetTokenStatus(
                    status="used",
                    message="Este token de redefinição já foi utilizado. Solicite um novo link.",
                )

            if _utc(token_record.expires_at) <= now:
                return PasswordResetTokenStatus(
                    status="expired",
                    message="Este token de redefinição expirou. Solicite um novo link.",
                )

        return PasswordResetTokenStatus(
            status="valid",
            message="Token de redefinição válido.",
        )

    def reset_password(self, token: str, new_password: str) -> PasswordResetResult:
        """Consome o token de forma atômica e define a nova senha.

        Não inicia sessão. Revoga todas as sessões e refresh tokens da conta e
        invalida os demais tokens de redefinição. Quando o e-mail ainda não
        estava verificado, marca email_verified (quem usou o link controla a
        caixa de entrada).
        """
        try:
            validate_password(new_password, min_length=self.settings.password_min_length)
        except PasswordPolicyError as error:
            return PasswordResetResult(
                status="invalid_password",
                message=str(error),
            )

        token_hash = _token_hash(token)
        now = datetime.now(UTC)

        with _write_transaction(self.session):
            token_record = self.session.scalars(
                select(PasswordResetTokenORM).where(
                    PasswordResetTokenORM.token_hash == token_hash
                )
            ).first()

            if token_record is None:
                return PasswordResetResult(
                    status="invalid",
                    message="Este token de redefinição é inválido. Solicite um novo link.",
                )

            if token_record.used_at is not None:
                return PasswordResetResult(
                    status="used",
                    message="Este token de redefinição já foi utilizado. Solicite um novo link.",
                )

            if _utc(token_record.expires_at) <= now:
                return PasswordResetResult(
                    status="expired",
                    message="Este token de redefinição expirou. Solicite um novo link.",
                )

            user = self.users.get_by_id(self.session, token_record.user_id)
            if user is None:
                return PasswordResetResult(
                    status="invalid",
                    message="Este token de redefinição é inválido. Solicite um novo link.",
                )

            token_record.used_at = now
            self._invalidate_password_reset_tokens_for_user(user.id)
            user.password_hash = self.passwords.hash(new_password)
            self.sessions.revoke_all_for_user(self.session, user.id, datetime.now(UTC))
            if not user.email_verified:
                user.email_verified = True
            self.session.flush()

        return PasswordResetResult(
            status="verified",
            message="Sua senha foi redefinida com sucesso. Agora entre com a nova senha.",
        )

    def _build_reset_link(self, token: str) -> str:
        base = self.settings.site_base_url or ""
        if base:
            return f"{base.rstrip('/')}/nova-senha?token={token}"
        return f"/nova-senha?token={token}"

    def _invalidate_password_reset_tokens_for_user(self, user_id: UUID) -> None:
        """Marca como usados todos os tokens de redefinição pendentes do usuário."""
        now = datetime.now(UTC)
        tokens = self.session.scalars(
            select(PasswordResetTokenORM).where(
                PasswordResetTokenORM.user_id == user_id,
                PasswordResetTokenORM.used_at.is_(None),
            )
        ).all()
        for token_record in tokens:
            token_record.used_at = now

    def _oauth_client(self) -> OAuthClient:
        return OAuthClient(self.settings)

    def _issue_session(self, user: UserORM, now: datetime) -> SessionCredentials:
        refresh_ttl = timedelta(days=self.settings.refresh_token_ttl_days)
        session_expires_at = now + refresh_ttl
        refresh_token = secrets.token_urlsafe(48)
        csrf_token = secrets.token_urlsafe(32)
        auth_session, _ = self.sessions.create(
            self.session,
            user.id,
            session_expires_at,
            _token_hash(csrf_token),
            _token_hash(refresh_token),
            session_expires_at,
        )
        access_token = self._token_manager().issue(user.id, auth_session.id, now)
        return SessionCredentials(
            user=user,
            session_id=auth_session.id,
            access_token=access_token,
            refresh_token=refresh_token,
            csrf_token=csrf_token,
            refresh_expires_at=session_expires_at,
        )

    def oauth_start_data(
        self, provider: str, intent: Literal["login", "link"]
    ) -> tuple[OAuthSessionData, str]:
        client = self._oauth_client()
        provider_config = client.get_provider(provider)
        if provider_config is None:
            raise OAuthProviderError()
        data = build_oauth_session_data(self.settings, provider, intent)
        redirect_uri = self.settings.oauth_redirect_uri(provider)
        params = {
            "client_id": provider_config.client_id,
            "redirect_uri": redirect_uri,
            "scope": " ".join(provider_config.scopes),
            "response_type": "code",
            "state": data.state,
            "nonce": data.nonce,
            "code_challenge": code_challenge_from_verifier(data.code_verifier),
            "code_challenge_method": "S256",
            "prompt": "consent" if intent == "login" else "login",
        }
        query = "&".join(f"{key}={value}" for key, value in params.items())
        auth_url = f"{provider_config.authorization_url}?{query}"
        return data, auth_url

    def oauth_login_or_link(
        self,
        provider: str,
        code: str | None,
        error: str | None,
        cookie_value: str | None,
        principal: AuthenticatedPrincipal | None,
        now: datetime,
    ) -> OAuthCallbackResult:
        if error or not code or not cookie_value:
            return OAuthCallbackResult(
                action="redirect_login_error", error_code="falha_no_login_social"
            )
        session_data = decode_cookie(self.settings, cookie_value)
        if session_data is None or session_data.provider != provider:
            return OAuthCallbackResult(
                action="redirect_login_error", error_code="falha_no_login_social"
            )
        client = self._oauth_client()
        provider_config = client.get_provider(provider)
        if provider_config is None:
            return OAuthCallbackResult(
                action="redirect_login_error", error_code="provedor_indisponivel"
            )
        try:
            tokens = client.exchange_code(
                provider_config,
                code,
                session_data.code_verifier,
                self.settings.oauth_redirect_uri(provider),
            )
        except OAuthProviderError:
            return OAuthCallbackResult(
                action="redirect_login_error", error_code="falha_no_login_social"
            )
        id_token = tokens.get("id_token")
        if not id_token:
            return OAuthCallbackResult(
                action="redirect_login_error", error_code="falha_no_login_social"
            )
        try:
            provider_user = client.validate_and_get_user(
                provider, id_token, session_data.nonce
            )
        except OAuthProviderError:
            return OAuthCallbackResult(
                action="redirect_login_error", error_code="falha_no_login_social"
            )
        if not provider_user.email_verified or not provider_user.email:
            return OAuthCallbackResult(
                action="redirect_login_error",
                error_code="email_nao_verificado_no_provedor",
            )

        with _write_transaction(self.session):
            existing_identity = self.session.scalar(
                select(SocialIdentityORM).where(
                    SocialIdentityORM.provider == provider,
                    SocialIdentityORM.subject == provider_user.sub,
                )
            )
            if existing_identity is not None:
                if session_data.intent == "link":
                    if existing_identity.user_id == principal.user.id:
                        return OAuthCallbackResult(
                            action="link_done",
                            provider=provider,
                            message="Identidade já vinculada.",
                        )
                    return OAuthCallbackResult(
                        action="redirect_login_error",
                        error_code="falha_no_login_social",
                    )
                user = self.users.get_by_id(self.session, existing_identity.user_id)
                if user is None or not user.is_active:
                    return OAuthCallbackResult(
                        action="redirect_login_error", error_code="falha_no_login_social"
                    )
                credentials = self._issue_session(user, now)
                return OAuthCallbackResult(
                    action="login", credentials=credentials
                )

            if session_data.intent == "link":
                if principal is None:
                    return OAuthCallbackResult(
                        action="redirect_login_error", error_code="falha_no_login_social"
                    )
                other_identity = self.session.scalar(
                    select(SocialIdentityORM).where(
                        SocialIdentityORM.provider == provider,
                        SocialIdentityORM.subject == provider_user.sub,
                    )
                )
                if other_identity is not None:
                    return OAuthCallbackResult(
                        action="redirect_login_error",
                        error_code="falha_no_login_social",
                    )
                social = SocialIdentityORM(
                    user_id=principal.user.id,
                    provider=provider,
                    subject=provider_user.sub,
                )
                self.session.add(social)
                self.session.flush()
                return OAuthCallbackResult(
                    action="link_done", provider=provider,
                    message="Provedor vinculado com sucesso.",
                )

            normalized_email = provider_user.email.casefold()
            existing_user = self.users.get_by_normalized_email(
                self.session, normalized_email
            )
            if existing_user is not None:
                return OAuthCallbackResult(
                    action="redirect_login_error",
                    error_code="email_ja_cadastrado",
                )

            nome_bruto = provider_user.name or provider_user.email.split("@")[0]
            nome = _limpar_nome(nome_bruto) or NOME_RESERVA
            nome = nome[:NOME_MAXIMO]
            primeiro_nome = (nome.split()[0] if nome.split() else NOME_RESERVA)[:NOME_MAXIMO]
            user = self.users.create(
                self.session,
                normalized_email,
                normalized_email,
                password_hash=None,
                email_verified=True,
                full_name=nome,
                display_name=primeiro_nome,
                phone_e164=None,
                phone_consent_at=None,
                phone_consent_version=None,
            )
            social = SocialIdentityORM(
                user_id=user.id, provider=provider, subject=provider_user.sub
            )
            self.session.add(social)
            self.session.flush()
            credentials = self._issue_session(user, now)
            return OAuthCallbackResult(
                action="login", credentials=credentials
            )

    def oauth_unlink(self, principal: AuthenticatedPrincipal, provider: str) -> bool:
        """Desvincula um provedor social da conta autenticada.

        Recusa se for o único meio de entrada (conta sem senha e sem outra
        identidade social).
        """
        user = principal.user
        has_password = bool(user.password_hash)
        linked = self.get_linked_providers(user)
        if not has_password and len(linked) <= 1 and provider in linked:
            return False
        social = SocialIdentityRepository()
        return social.delete(self.session, user.id, provider)

    def create_delete_request(self, user: UserORM, settings: Settings) -> str:
        raw_token = secrets.token_urlsafe(32)
        token_hash = _token_hash(raw_token)
        expires_at = datetime.now(UTC) + timedelta(minutes=30)
        AccountDeleteRequestRepository().create(
            self.session, user.id, token_hash, expires_at
        )
        return raw_token

    def confirm_delete_request(
        self, token_hash: str, principal: AuthenticatedPrincipal
    ) -> None:
        request = AccountDeleteRequestRepository().get_by_token_hash(
            self.session, token_hash
        )
        expires_at = request.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=UTC)
        if (
            request is None
            or request.used_at is not None
            or request.user_id != principal.user.id
            or datetime.now(UTC) > expires_at
        ):
            raise AuthenticationInputError("Link de exclusão inválido ou expirado.")
        request.used_at = datetime.now(UTC)
        self.session.add(request)
        self.session.flush()
        self.delete_account(principal, "", email_confirmation_token=token_hash)

    def get_linked_providers(self, user: UserORM) -> list[str]:
        return SocialIdentityRepository().list_providers_by_user(self.session, user.id)

    def user_has_password(self, user: UserORM) -> bool:
        return bool(user.password_hash)

    def _validate_new_password(self, password: str) -> None:
        try:
            validate_password(password, min_length=self.settings.password_min_length)
        except PasswordPolicyError as error:
            raise AuthenticationInputError(str(error)) from None

    @staticmethod
    def _csrf_values_match(cookie: str | None, header: str | None) -> bool:
        return bool(cookie and header and hmac.compare_digest(cookie, header))

    def _token_manager(self) -> AccessTokenManager:
        return AccessTokenManager(self.settings)
