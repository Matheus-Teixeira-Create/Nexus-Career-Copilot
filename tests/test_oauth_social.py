"""Testes de login social (Google/LinkedIn) com provedores simulados.

Gera chaves RSA reais, assina id_tokens e expõe JWKS/mock de token,
sem depender de rede nem de provedores externos.
"""

from base64 import urlsafe_b64encode
from datetime import UTC, datetime, timedelta
import secrets

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.db.models import AccountDeleteRequestORM
from app.services.authentication_service import AuthenticationService
from config.settings import Settings

CLIENT_ID = "client-id-teste"
CLIENT_SECRET = "client-secret-teste"
REDIRECT_URI = "http://127.0.0.1:5173/auth/oauth/google/callback"


def _b64uint(data: bytes) -> str:
    return urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def make_rsa_key_pair():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return private_key, private_key.public_key()


def public_key_jwk(public_key, kid="test-key-1"):
    numbers = public_key.public_numbers()
    n = numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, "big")
    e = numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big")
    return {
        "kty": "RSA",
        "kid": kid,
        "use": "sig",
        "alg": "RS256",
        "n": _b64uint(n),
        "e": _b64uint(e),
    }


def make_id_token(private_key, claims: dict, kid: str = "test-key-1") -> str:
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": kid})


def make_settings(enabled_google: bool = True) -> Settings:
    env = {
        "APP_ENV": "test",
        "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "SITE_BASE_URL": "http://127.0.0.1:5173",
        "DATABASE_URL": "sqlite:///:memory:",
    }
    if enabled_google:
        env["GOOGLE_CLIENT_ID"] = CLIENT_ID
        env["GOOGLE_CLIENT_SECRET"] = CLIENT_SECRET
    return Settings.from_env(env)


class FakeOAuthClient:
    """Substitui o httpx.Client, mas mantém a validação real de assinatura JWKS."""

    def __init__(self, settings, token_response: dict, jwks: dict):
        self.settings = settings
        self.token_response = token_response
        self.jwks = jwks

    def get_provider(self, name: str):
        from app.security.oauth_client import _PROVIDERS, ProviderConfig

        base = _PROVIDERS.get(name)
        if base is None:
            return None
        client_id = client_secret = ""
        if name == "google":
            client_id = self.settings.google_client_id or ""
            client_secret = self.settings.google_client_secret or ""
        elif name == "linkedin":
            client_id = self.settings.linkedin_client_id or ""
            client_secret = self.settings.linkedin_client_secret or ""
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

    def exchange_code(self, provider, code, code_verifier, redirect_uri):
        return dict(self.token_response)

    def _fetch_jwks(self, provider):
        return dict(self.jwks)

    def validate_and_get_user(self, provider, id_token, nonce):
        from app.security.oauth_client import OAuthClient, ProviderUser

        provider_config = self.get_provider(provider)
        claims = OAuthClient._validate_id_token_signature(self, provider_config, id_token)
        if claims.get("nonce") != nonce:
            from app.security.oauth_client import OAuthProviderError

            raise OAuthProviderError()
        email = claims.get("email") or ""
        email_verified = bool(claims.get("email_verified"))
        return ProviderUser(
            sub=str(claims["sub"]),
            email=str(email).casefold(),
            email_verified=email_verified,
            name=claims.get("name"),
        )


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    yield session
    session.close()


@pytest.fixture
def settings():
    return make_settings()


@pytest.fixture
def key_pair():
    return make_rsa_key_pair()


@pytest.fixture
def svc(session, settings, monkeypatch, key_pair):
    from app.repositories.user_repository import UserRepository
    from app.repositories.auth_session_repository import AuthSessionRepository
    from app.security.passwords import get_password_manager

    private_key, public_key = key_pair
    jwks = {"keys": [public_key_jwk(public_key)]}
    svc = AuthenticationService(
        session, settings,
        users=UserRepository(),
        sessions=AuthSessionRepository(),
        passwords=get_password_manager(),
    )
    svc._oauth_client = lambda: FakeOAuthClient(
        settings,
        {"id_token": make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": "nonce-esperado",
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })},
        jwks,
    )
    return svc


class TestOAuthProviders:
    def test_providers_vazio_sem_credenciais(self):
        settings = make_settings(enabled_google=False)
        assert settings.enabled_oauth_providers() == []

    def test_providers_google(self, settings):
        assert settings.enabled_oauth_providers() == ["google"]


class TestOAuthStart:
    def test_start_provedor_desabilitado(self, session):
        from app.repositories.user_repository import UserRepository
        from app.repositories.auth_session_repository import AuthSessionRepository
        from app.security.passwords import get_password_manager
        settings2 = make_settings(enabled_google=False)
        svc2 = AuthenticationService(
            session, settings2,
            users=UserRepository(), sessions=AuthSessionRepository(),
            passwords=get_password_manager(),
        )
        with pytest.raises(Exception):
            svc2.oauth_start_data("google", "login")

    def test_start_retorna_url_e_dados(self, svc, settings):
        data, url = svc.oauth_start_data("google", "login")
        assert "accounts.google.com" in url
        assert data.state
        assert data.nonce
        assert data.code_verifier
        assert data.provider == "google"
        assert data.intent == "login"


def _cookie(settings):
    from app.security.oauth_state import build_oauth_session_data, encode_cookie
    data = build_oauth_session_data(settings, "google", "login")
    return encode_cookie(settings, data), data


class TestOAuthCallback:
    def test_callback_sucesso_cria_conta(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-novo",
            "email": "novo@exemplo.com",
            "email_verified": True,
            "name": "Novo Usuario",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "login"
        assert result.credentials is not None
        user = result.credentials.user
        assert user.email == "novo@exemplo.com"
        assert user.email_verified is True
        assert user.password_hash is None

    def test_callback_nome_limite_120_caracteres(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        private_key, _ = key_pair
        nome_longo = "Nome Sobrenome " * 10  # 170 caracteres
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-nome-longo",
            "email": "nomelongo@exemplo.com",
            "email_verified": True,
            "name": nome_longo,
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]},
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "login"
        user = result.credentials.user
        assert len(user.full_name) <= 120
        assert len(user.display_name) <= 120
        # Apelido = primeiro nome.
        assert user.display_name == user.full_name.split()[0]

    def test_callback_nome_com_caracteres_de_controle(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        private_key, _ = key_pair
        nome = "Usu\x00ário\x1f Exemplo\x7f"  # caracteres de controle entre letras
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-controle",
            "email": "controle@exemplo.com",
            "email_verified": True,
            "name": nome,
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]},
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "login"
        user = result.credentials.user
        assert "\x00" not in user.full_name
        assert "\x1f" not in user.full_name
        assert "\x7f" not in user.full_name
        assert user.full_name == "Usuário Exemplo"
        assert user.display_name == "Usuário"

    def test_callback_nome_vazio_usa_reserva(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        private_key, _ = key_pair
        nome = " \x00\t "  # só espaços e controle -> vazio após limpeza
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-vazio",
            "email": "vazio@exemplo.com",
            "email_verified": True,
            "name": nome,
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]},
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "login"
        user = result.credentials.user
        assert user.full_name == "Usuário"
        assert user.display_name == "Usuário"

    def test_callback_cookie_malformado(self, svc, settings):
        result = svc.oauth_login_or_link(
            "google",
            "code",
            None,
            "cookie-malformado",
            None,
            datetime.now(UTC))
        assert result.action == "redirect_login_error"
        assert result.error_code == "falha_no_login_social"

    def test_callback_nonce_invalido(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": "nonce-errado",
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "redirect_login_error"

    def test_callback_assinatura_invalida(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        outra_priv, outra_pub = make_rsa_key_pair()
        id_token = make_id_token(outra_priv, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "redirect_login_error"

    def test_callback_email_nao_verificado(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": False,
            "name": "Usuario Exemplo",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "redirect_login_error"
        assert result.error_code == "email_nao_verificado_no_provedor"

    def test_callback_login_com_identidade_existente(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        from app.db.models import SocialIdentityORM
        user = svc.users.create(session, "usuario@exemplo.com", "usuario@exemplo.com",
                                "hash-falso", email_verified=True,
                                full_name="Usuario", display_name="Usuario")
        session.add(SocialIdentityORM(user_id=user.id, provider="google", subject="subject-123"))
        session.flush()
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "login"
        assert result.credentials.user.id == user.id

    def test_callback_email_ja_cadastrado_sem_vinculo(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        user = svc.users.create(session, "usuario@exemplo.com", "usuario@exemplo.com",
                                "hash-falso", email_verified=True,
                                full_name="Usuario", display_name="Usuario")
        session.flush()
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-diferente",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "redirect_login_error"
        assert result.error_code == "email_ja_cadastrado"
        user2 = svc.users.get_by_normalized_email(session, "usuario@exemplo.com")
        assert user2.id == user.id


class TestOAuthLink:
    def test_link_vincula_identidade(self, svc, session, settings, key_pair):
        from app.security.oauth_state import build_oauth_session_data, encode_cookie
        user = svc.users.create(session, "outro@exemplo.com", "outro@exemplo.com",
                                "hash-falso", email_verified=True,
                                full_name="Outro", display_name="Outro")
        session.flush()
        data = build_oauth_session_data(settings, "google", "link")
        cookie_value = encode_cookie(settings, data)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-link-1",
            "email": "outro@exemplo.com",
            "email_verified": True,
            "name": "Outro",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        principal = _Principal(user)
        result = svc.oauth_login_or_link(
            "google",
            "code",
            None,
            cookie_value,
            principal,
            datetime.now(UTC))
        assert result.action == "link_done"
        assert svc.get_linked_providers(user) == ["google"]

    def test_link_recusa_subject_de_outra_conta(self, svc, session, settings, key_pair):
        from app.db.models import SocialIdentityORM
        dono = svc.users.create(session, "dono@exemplo.com", "dono@exemplo.com",
                                "hash-falso", email_verified=True,
                                full_name="Dono", display_name="Dono")
        outro = svc.users.create(session, "outro@exemplo.com", "outro@exemplo.com",
                                 "hash-falso", email_verified=True,
                                 full_name="Outro", display_name="Outro")
        session.add(SocialIdentityORM(user_id=dono.id, provider="google", subject="subject-shared"))
        session.flush()
        from app.security.oauth_state import build_oauth_session_data, encode_cookie
        data = build_oauth_session_data(settings, "google", "link")
        cookie_value = encode_cookie(settings, data)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-shared",
            "email": "outro@exemplo.com",
            "email_verified": True,
            "name": "Outro",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        principal = _Principal(outro)
        result = svc.oauth_login_or_link(
            "google",
            "code",
            None,
            cookie_value,
            principal,
            datetime.now(UTC))
        assert result.action == "redirect_login_error"


class _Principal:
    def __init__(self, user):
        self.user = user


AuthenticationService._principal_for_test = staticmethod(
    lambda self, user: _Principal(user) if user else None)


class TestOAuthUnlink:
    def test_desvincular_ultimo_meio_recusa(self, svc, session):
        from app.db.models import SocialIdentityORM
        user = svc.users.create(session, "nosenha@exemplo.com", "nosenha@exemplo.com",
                                None, email_verified=True,
                                full_name="NoSenha", display_name="NoSenha")
        session.add(
            SocialIdentityORM(
                user_id=user.id,
                provider="google",
                subject="subject-nosenha"))
        session.flush()
        principal = _Principal(user)
        removido = svc.oauth_unlink(principal, "google")
        assert removido is False


class TestOAuthDelete:
    def test_cria_e_confirma_exclusao(self, svc, session, settings, key_pair):
        from app.db.models import SocialIdentityORM
        import hashlib
        private_key, _ = key_pair
        user = svc.users.create(session, "delete@exemplo.com", "delete@exemplo.com",
                                None, email_verified=True,
                                full_name="Delete", display_name="Delete")
        session.add(SocialIdentityORM(user_id=user.id, provider="google", subject="subject-delete"))
        session.flush()
        raw_token = svc.create_delete_request(user, settings)
        assert raw_token
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        request = svc.session.scalar(
            select(AccountDeleteRequestORM).where(
                AccountDeleteRequestORM.token_hash == token_hash
            )
        )
        assert request is not None
        svc.confirm_delete_request(token_hash, _Principal(user))
        assert svc.users.get_by_id(session, user.id) is None


class TestAuthNoPassword:
    def test_login_senha_conta_sem_senha_recusa(self, svc, session):
        from app.services.authentication_service import InvalidCredentialsError
        user = svc.users.create(session, "nosenha2@exemplo.com", "nosenha2@exemplo.com",
                                None, email_verified=True,
                                full_name="NS", display_name="NS")
        session.flush()
        with pytest.raises(InvalidCredentialsError):
            svc.login("nosenha2@exemplo.com", "qualquer-senha")


class TestOAuthCallbackIssAud:
    def test_callback_iss_errado(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://outro-emissor.com",
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "redirect_login_error"
        assert result.error_code == "falha_no_login_social"

    def test_callback_aud_errado(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": "audience-errada",
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "redirect_login_error"
        assert result.error_code == "falha_no_login_social"

    def test_callback_token_expirado(self, svc, session, settings, key_pair):
        cookie_value, data = _cookie(settings)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) - timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, cookie_value, None, datetime.now(UTC))
        assert result.action == "redirect_login_error"

    def test_callback_state_de_outro_navegador(self, svc, session, settings, key_pair):
        from app.security.oauth_state import build_oauth_session_data, encode_cookie
        cookie_value, data = _cookie(settings)
        outra_data = build_oauth_session_data(settings, "google", "login")
        outro_cookie = encode_cookie(settings, outra_data)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": data.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google", "code", None, outro_cookie, None, datetime.now(UTC))
        assert result.action == "redirect_login_error"
        assert result.error_code == "falha_no_login_social"

    def test_callback_cookie_state_expirado(self, svc, session, settings, key_pair):
        from app.security.oauth_state import build_oauth_session_data, encode_cookie
        from datetime import UTC, datetime, timedelta
        from dataclasses import replace
        expirada = build_oauth_session_data(settings, "google", "login")
        expirada = replace(
            expirada,
            expires_at=(
                datetime.now(UTC) -
                timedelta(
                    seconds=10)).isoformat())
        cookie_expirado = encode_cookie(settings, expirada)
        private_key, _ = key_pair
        id_token = make_id_token(private_key, {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "sub": "subject-123",
            "email": "usuario@exemplo.com",
            "email_verified": True,
            "name": "Usuario Exemplo",
            "nonce": expirada.nonce,
            "exp": (datetime.now(UTC) + timedelta(hours=1)).timestamp(),
        })
        svc._oauth_client = lambda: FakeOAuthClient(
            settings, {"id_token": id_token},
            {"keys": [public_key_jwk(key_pair[1])]}
        )
        result = svc.oauth_login_or_link(
            "google",
            "code",
            None,
            cookie_expirado,
            None,
            datetime.now(UTC))
        assert result.action == "redirect_login_error"
        assert result.error_code == "falha_no_login_social"


class TestOAuthDeleteLink:
    def test_exclusao_link_expirado_recusa(self, svc, session, settings):
        from app.db.models import AccountDeleteRequestORM
        import hashlib
        user = svc.users.create(session, "expdel@exemplo.com", "expdel@exemplo.com",
                                None, email_verified=True,
                                full_name="Exp", display_name="Exp")
        session.flush()
        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        from datetime import UTC, datetime, timedelta
        expires_at = datetime.now(UTC) - timedelta(minutes=5)
        request = AccountDeleteRequestORM(
            user_id=user.id, token_hash=token_hash,
            created_at=expires_at - timedelta(minutes=30),
            expires_at=expires_at,
            used_at=None,
        )
        session.add(request)
        session.flush()
        from app.services.authentication_service import AuthenticationInputError
        with pytest.raises(AuthenticationInputError):
            svc.confirm_delete_request(token_hash, _Principal(user))

    def test_exclusao_link_valido_remove_conta(self, svc, session, settings):
        import hashlib
        user = svc.users.create(session, "validdel@exemplo.com", "validdel@exemplo.com",
                                None, email_verified=True,
                                full_name="Valid", display_name="Valid")
        session.flush()
        raw_token = svc.create_delete_request(user, settings)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        svc.confirm_delete_request(token_hash, _Principal(user))
        assert svc.users.get_by_id(session, user.id) is None

    def test_exclusao_link_reutilizado_recusa(self, svc, session, settings):
        from app.db.models import AccountDeleteRequestORM
        import hashlib
        from datetime import UTC, datetime, timedelta
        user = svc.users.create(session, "reusedel@exemplo.com", "reusedel@exemplo.com",
                                None, email_verified=True,
                                full_name="Reuse", display_name="Reuse")
        session.flush()
        raw_token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        expires_at = datetime.now(UTC) + timedelta(minutes=30)
        request = AccountDeleteRequestORM(
            user_id=user.id, token_hash=token_hash,
            created_at=datetime.now(UTC),
            expires_at=expires_at,
            used_at=datetime.now(UTC),  # ja foi usado
        )
        session.add(request)
        session.flush()
        from app.services.authentication_service import AuthenticationInputError
        with pytest.raises(AuthenticationInputError):
            svc.confirm_delete_request(token_hash, _Principal(user))


class TestOAuthRateLimit:
    def test_limite_oauth_start_por_ip(self):
        from app.security.rate_limiting import (
            AuthenticationRateLimiter, InMemoryRateLimitStore, AuthRateLimitPolicy,
        )

        store = InMemoryRateLimitStore(clock=lambda: 1000.0)
        policy = AuthRateLimitPolicy(
            oauth_start_ip_maximum=2,
            oauth_start_window_seconds=60 * 60,
        )
        limiter = AuthenticationRateLimiter(store, policy=policy)

        assert limiter.check("oauth_start_login", "10.0.0.5", "") is None
        assert limiter.check("oauth_start_login", "10.0.0.5", "") is None
        retry = limiter.check("oauth_start_login", "10.0.0.5", "")
        assert retry is not None
        assert retry >= 1

    def test_limite_oauth_start_link_contas_separadas(self):
        from app.security.rate_limiting import (
            AuthenticationRateLimiter, InMemoryRateLimitStore, AuthRateLimitPolicy,
        )

        store = InMemoryRateLimitStore(clock=lambda: 1000.0)
        policy = AuthRateLimitPolicy(
            oauth_start_ip_maximum=3,
            oauth_start_window_seconds=60 * 60,
        )
        limiter = AuthenticationRateLimiter(store, policy=policy)

        # Usuário um esgota o próprio contador de conta (limite 3).
        assert limiter.check("oauth_start_link", "10.0.0.5", "", user_id="usuario-um") is None
        assert limiter.check("oauth_start_link", "10.0.0.5", "", user_id="usuario-um") is None
        assert limiter.check("oauth_start_link", "10.0.0.5", "", user_id="usuario-um") is None
        retry = limiter.check("oauth_start_link", "10.0.0.5", "", user_id="usuario-um")
        assert retry is not None
        assert retry >= 1

        # Usuário diferente, IP diferente: não é limitado pelo esgotamento do
        # outro usuário. Com IP novo, apenas um contador de conta compartilhado
        # (global) o barraria; como passa, os contadores são por usuário.
        assert limiter.check("oauth_start_link", "10.0.0.6", "", user_id="usuario-dois") is None

    def test_falha_armazenamento_rate_limit(self):
        from app.security.rate_limiting import (
            AuthenticationRateLimiter, RateLimitStoreError,
        )

        class BrokenStore:
            def check_and_record(self, rules):
                raise RateLimitStoreError("indisponível")

        limiter = AuthenticationRateLimiter(BrokenStore())
        with pytest.raises(RateLimitStoreError):
            limiter.check("oauth_start_login", "10.0.0.5", "")
