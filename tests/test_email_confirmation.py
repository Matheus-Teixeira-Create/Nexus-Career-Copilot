"""Testes de confirmação de e-mail (Issue #35 Parte A)."""

from datetime import datetime, timedelta, timezone

import hashlib
import secrets
from fastapi.testclient import TestClient
from sqlalchemy import select, delete

from app.api.dependencies import get_db_session
from app.db.models import EmailVerificationTokenORM, UserORM
from app.db.session import create_session_factory
from app.main import create_app
from config.settings import Settings


def _make_app(database_engine):
    factory = create_session_factory(database_engine)
    app = create_app(
        Settings(
            app_env="test",
            database_url=None,
            jwt_secret_key=secrets.token_urlsafe(48),
            auth_cookie_secure=False,
            auth_cookie_samesite="lax",
            smtp_host=None,
            site_base_url="http://localhost:5173",
        )
    )

    def override_database_session():
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_database_session
    return app


def _register(client, email="ana@example.com", password="Uma-senha-forte-123"):
    return client.post(
        "/auth/register",
        json={
            "email": email,
            "password": password,
            "full_name": "Ana Silva",
            "display_name": "Ana"},
    )


def _login(client, email="ana@example.com", password="Uma-senha-forte-123"):
    return client.post(
        "/auth/login",
        json={"email": email, "password": password},
    )


def test_register_returns_generic_202_and_creates_unverified_user(database_engine):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        response = _register(client)
        assert response.status_code == 202
        assert "e-mail" in response.json()["message"].lower()
        assert "confirma" in response.json()["message"].lower()

    with create_session_factory(database_engine)() as session:
        user = session.scalar(select(UserORM))
        assert user is not None
        assert user.email_verified is False


def test_register_generic_response_does_not_reveal_existing_email(database_engine):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        _register(client)
        response1 = _register(client, email="ana@example.com")
        response2 = _register(client, email="outra@example.com")
        assert response1.status_code == 202
        assert response2.status_code == 202
        assert response1.json()["message"] == response2.json()["message"]


def test_login_blocked_when_email_not_verified(database_engine):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        _register(client)
        response = _login(client)
        assert response.status_code == 428
        assert response.json()["detail"] == "Confirme seu e-mail antes de entrar."


def test_login_allowed_after_email_verified(database_engine):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        _register(client)
        with create_session_factory(database_engine)() as session:
            user = session.scalar(select(UserORM))
            user.email_verified = True
            session.commit()

        response = _login(client)
        assert response.status_code == 200
        assert response.json()["email"] == "ana@example.com"


def test_verify_email_invalid_token(database_engine):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        response = client.post("/auth/verify-email", json={"token": "token-invalido-xyz"})
        assert response.status_code == 400
        assert response.json()["status"] == "invalid"


def test_resend_verification_always_202(database_engine):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        response = client.post(
            "/auth/resend-verification",
            json={"email": "naoexiste@example.com"},
        )
        assert response.status_code == 202

        _register(client)
        response = client.post(
            "/auth/resend-verification",
            json={"email": "ana@example.com"},
        )
        assert response.status_code == 202

        with create_session_factory(database_engine)() as session:
            user = session.scalar(select(UserORM))
            user.email_verified = True
            session.commit()

        response = client.post(
            "/auth/resend-verification",
            json={"email": "ana@example.com"},
        )
        assert response.status_code == 202


def test_verify_email_valid_token_service(database_engine):
    from app.services.authentication_service import AuthenticationService
    app = _make_app(database_engine)
    with TestClient(app) as client:
        _register(client)

    factory = create_session_factory(database_engine)
    with factory() as session:
        settings = Settings(
            app_env="test",
            jwt_secret_key=secrets.token_urlsafe(48),
            auth_cookie_secure=False,
            auth_cookie_samesite="lax",
            smtp_host=None,
        )
        service = AuthenticationService(session, settings)
        user = session.scalar(select(UserORM))
        assert user is not None
        raw_token = secrets.token_urlsafe(32)
        service._create_verification_token(user)
        session.execute(
            delete(EmailVerificationTokenORM).where(
                EmailVerificationTokenORM.user_id == user.id
            )
        )
        session.flush()
        new_record = EmailVerificationTokenORM(
            user_id=user.id,
            token_hash=hashlib.sha256(raw_token.encode("utf-8")).hexdigest(),
            created_at=datetime.now(timezone.utc),
            expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
            used_at=None,
        )
        session.add(new_record)
        session.flush()

        result = service.verify_email(raw_token)
        assert result.status == "verified"
        assert user.email_verified is True


def test_verify_email_used_token_service(database_engine):
    from app.services.authentication_service import AuthenticationService
    app = _make_app(database_engine)
    with TestClient(app) as client:
        _register(client)

    factory = create_session_factory(database_engine)
    with factory() as session:
        settings = Settings(
            app_env="test",
            jwt_secret_key=secrets.token_urlsafe(48),
            auth_cookie_secure=False,
            auth_cookie_samesite="lax",
            smtp_host=None,
        )
        service = AuthenticationService(session, settings)
        user = session.scalar(select(UserORM))
        assert user is not None
        now = datetime.now(timezone.utc)
        used_record = EmailVerificationTokenORM(
            user_id=user.id,
            token_hash=hashlib.sha256(b"used-token").hexdigest(),
            created_at=now - timedelta(hours=1),
            expires_at=now + timedelta(hours=1),
            used_at=now,
        )
        session.add(used_record)
        session.flush()

        result = service.verify_email("used-token")
        assert result.status == "used"
        assert "já foi utilizado" in result.message


def test_verify_email_expired_token_service(database_engine):
    from app.services.authentication_service import AuthenticationService
    app = _make_app(database_engine)
    with TestClient(app) as client:
        _register(client)

    factory = create_session_factory(database_engine)
    with factory() as session:
        settings = Settings(
            app_env="test",
            jwt_secret_key=secrets.token_urlsafe(48),
            auth_cookie_secure=False,
            auth_cookie_samesite="lax",
            smtp_host=None,
        )
        service = AuthenticationService(session, settings)
        user = session.scalar(select(UserORM))
        assert user is not None
        now = datetime.now(timezone.utc)
        expired_record = EmailVerificationTokenORM(
            user_id=user.id,
            token_hash=hashlib.sha256(b"expired-token").hexdigest(),
            created_at=now - timedelta(hours=25),
            expires_at=now - timedelta(hours=1),
            used_at=None,
        )
        session.add(expired_record)
        session.flush()

        result = service.verify_email("expired-token")
        assert result.status == "expired"
        assert "expirou" in result.message


def test_resend_verification_invalidates_previous_tokens(database_engine):
    from app.services.authentication_service import AuthenticationService
    factory = create_session_factory(database_engine)
    with factory() as session:
        settings = Settings(
            app_env="test",
            jwt_secret_key=secrets.token_urlsafe(48),
            auth_cookie_secure=False,
            auth_cookie_samesite="lax",
            smtp_host=None,
        )
        service = AuthenticationService(session, settings)
        user = UserORM(
            email="ana@example.com",
            email_normalized="ana@example.com",
            password_hash="$argon2id$hash",
            is_active=True,
            email_verified=False,
        )
        session.add(user)
        session.flush()
        service._create_verification_token(user)
        service._create_verification_token(user)

        tokens = session.scalars(
            select(EmailVerificationTokenORM).where(
                EmailVerificationTokenORM.user_id == user.id,
                EmailVerificationTokenORM.used_at.is_(None),
            )
        ).all()
        assert len(tokens) == 2

        service.resend_verification(user.email)

        tokens = session.scalars(
            select(EmailVerificationTokenORM).where(
                EmailVerificationTokenORM.user_id == user.id,
            )
        ).all()
        # Os 2 tokens anteriores devem estar invalidos, o novo nao.
        used_tokens = [t for t in tokens if t.used_at is not None]
        unused_tokens = [t for t in tokens if t.used_at is None]
        assert len(used_tokens) == 2
        assert len(unused_tokens) == 1
        assert len(tokens) == 3


def _link_from_console(capsys):
    captured = capsys.readouterr()
    for line in captured.out.splitlines():
        if line.startswith("LINK DE CONFIRMAÇÃO"):
            return line.split(": ", 1)[1].strip()
    raise AssertionError("link de confirmação não escrito no terminal")


def _token_from_link(link):
    from urllib.parse import urlparse, parse_qs
    return parse_qs(urlparse(link).query)["token"][0]


def test_cadastro_exige_confirmacao_de_email_e_libera_apos_verificar(database_engine, capsys):
    """E2E pela API, sem atalhos no banco: cadastro → login 428 → verify → login 200."""
    app = _make_app(database_engine)
    with TestClient(app) as client:
        # 1) Cadastro com e-mail novo → 202, conta não verificada.
        resposta = _register(client, email="novo@example.com", password="Uma-senha-forte-123")
        assert resposta.status_code == 202

        # 2) Login deve ser bloqueado com 428.
        resposta = _login(client, email="novo@example.com", password="Uma-senha-forte-123")
        assert resposta.status_code == 428
        assert resposta.json()["detail"] == "Confirme seu e-mail antes de entrar."

        # 3) Obtém o token de confirmação do link enviado (apenas pelo console).
        link = _link_from_console(capsys)
        token = _token_from_link(link)

        # 4) Confirma o e-mail com o token.
        resposta = client.post("/auth/verify-email", json={"token": token})
        assert resposta.status_code == 200
        assert resposta.json()["status"] == "verified"

        # 5) Login agora deve funcionar (200).
        resposta = _login(client, email="novo@example.com", password="Uma-senha-forte-123")
        assert resposta.status_code == 200
        assert resposta.json()["email"] == "novo@example.com"


def test_cadastro_email_ja_existente_nao_altera_estado(database_engine):
    """Cadastro com e-mail já existente (verificado ou não) não permite login
    nem altera o estado da conta existente."""
    app = _make_app(database_engine)
    with TestClient(app) as client:
        # Cadastra e verifica a conta existente.
        _register(client, email="existente@example.com", password="Uma-senha-forte-123")
        with create_session_factory(database_engine)() as session:
            user = session.scalar(select(UserORM))
            user.email_verified = True
            session.commit()
        _login(client, email="existente@example.com", password="Uma-senha-forte-123")
        assert client.cookies.get("access_token") is not None

        # Tenta cadastrar novamente com o mesmo e-mail: resposta genérica 202.
        resposta = _register(client, email="existente@example.com", password="OutraSenha-123!")
        assert resposta.status_code == 202

        # A conta existente continua acessível com a senha original (não foi alterada).
        resposta = _login(client, email="existente@example.com", password="Uma-senha-forte-123")
        assert resposta.status_code == 200

        # A senha nova não funciona na conta existente.
        resposta = _login(client, email="existente@example.com", password="OutraSenha-123!")
        assert resposta.status_code == 401


def test_marca_contas_existentes_como_verificadas_upgrade_downgrade():
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    from sqlalchemy.pool import StaticPool
    from uuid import uuid4

    from app.db.session import create_database_engine

    repo_root = Path(__file__).resolve().parents[1]
    config = Config(str(repo_root / "alembic.ini"))
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            # Vai até a revisao ANTES da migration de marcacao
            command.upgrade(config, "f4a7b2c9d1e0")
            connection.execute(
                text(
                    "INSERT INTO users (id, created_at, email, email_normalized, password_hash, "
                    "is_active, email_verified) "
                    "VALUES (:id, :created_at, :email, :email_normalized, "
                    ":password_hash, :is_active, :email_verified)"
                ),
                {
                    "id": uuid4().hex,
                    "created_at": "2026-01-01 00:00:00.000000",
                    "email": "legacy@example.com",
                    "email_normalized": "legacy@example.com",
                    "password_hash": "$argon2id$hash",
                    "is_active": 1,
                    "email_verified": 0,
                },
            )
            connection.commit()

            row = connection.execute(
                text("SELECT email_verified FROM users WHERE email = :email"),
                {"email": "legacy@example.com"},
            ).one()
            assert bool(row.email_verified) is False

            # Aplica a migration de marcacao de contas existentes
            command.upgrade(config, "e5f6a7b8c9d0")

            row = connection.execute(
                text("SELECT email_verified FROM users WHERE email = :email"),
                {"email": "legacy@example.com"},
            ).one()
            assert bool(row.email_verified) is True

            # Downgrade remove a marcacao
            command.downgrade(config, "f4a7b2c9d1e0")
            row = connection.execute(
                text("SELECT email_verified FROM users WHERE email = :email"),
                {"email": "legacy@example.com"},
            ).one()
            assert bool(row.email_verified) is False
    finally:
        engine.dispose()
