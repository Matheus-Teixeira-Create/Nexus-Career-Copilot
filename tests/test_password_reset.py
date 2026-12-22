"""Testes de recuperação de senha (Issue #36).

Cobre emissão genérica de token, uso único, expiração, reutilização,
revogação de sessões, rate limit, falha de envio e migration da nova tabela.
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse, parse_qs

import hashlib
import secrets

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.dependencies import get_db_session
from app.db.models import PasswordResetTokenORM, UserORM
from app.db.session import create_session_factory
from app.main import create_app
from app.security.password_policy import (
    PASSWORD_MAX_LENGTH,
    PASSWORD_MIN_LENGTH,
    PasswordPolicyError,
    validate_password,
)
from app.security.passwords import PasswordManager
from app.security.rate_limiting import AuthRateLimitPolicy
from config.settings import Settings


def _make_app(database_engine, rate_limit_policy=None):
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
        ),
        rate_limit_policy=rate_limit_policy,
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
    return client.post("/auth/login", json={"email": email, "password": password})


def _user(session, email="ana@example.com"):
    return session.scalar(select(UserORM).where(UserORM.email_normalized == email.casefold()))


def _link_from_console(capsys):
    captured = capsys.readouterr()
    for line in captured.out.splitlines():
        if line.startswith("LINK DE REDEFINIÇÃO DE SENHA"):
            return line.split(": ", 1)[1].strip()
    raise AssertionError("link de redefinição não escrito no terminal")


def _token_from_link(link):
    return parse_qs(urlparse(link).query)["token"][0]


# --- Parte 1: política de senha ---------------------------------------------


def test_senha_valida_atende_todos_os_requisitos():
    validate_password("Ab1@cd", min_length=PASSWORD_MIN_LENGTH)


def test_senha_curta_falha_no_comprimento():
    with pytest.raises(PasswordPolicyError) as error:
        validate_password("Ab1@", min_length=PASSWORD_MIN_LENGTH)
    assert str(PASSWORD_MIN_LENGTH) in str(error.value)


def test_sem_maiuscula_falha():
    with pytest.raises(PasswordPolicyError) as error:
        validate_password("ab1@cd", min_length=PASSWORD_MIN_LENGTH)
    assert "maiúscula" in str(error.value)


def test_sem_minuscula_falha():
    with pytest.raises(PasswordPolicyError) as error:
        validate_password("AB1@CD", min_length=PASSWORD_MIN_LENGTH)
    assert "minúscula" in str(error.value)


def test_sem_numero_falha():
    with pytest.raises(PasswordPolicyError) as error:
        validate_password("Ab@cde", min_length=PASSWORD_MIN_LENGTH)
    assert "número" in str(error.value)


def test_sem_simbolo_falha():
    with pytest.raises(PasswordPolicyError) as error:
        validate_password("Ab1cde", min_length=PASSWORD_MIN_LENGTH)
    assert "símbolo" in str(error.value)


def test_limite_maximo_continua_valido():
    senha = ("Ab1@" * 256)[: PASSWORD_MAX_LENGTH - 1] + "Z"
    assert len(senha) == PASSWORD_MAX_LENGTH
    validate_password(senha, min_length=PASSWORD_MIN_LENGTH)


def test_acima_do_limite_maximo_falha():
    senha = "Ab1@" * 300  # 1200 caracteres
    assert len(senha) > PASSWORD_MAX_LENGTH
    with pytest.raises(PasswordPolicyError):
        validate_password(senha, min_length=PASSWORD_MIN_LENGTH)


# --- Parte 2: pedido de recuperação -----------------------------------------


def test_esqueci_minha_senha_sempre_202_generico(database_engine, capsys):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        _register(client)
        existente = client.post(
            "/auth/forgot-password", json={"email": "ana@example.com"}
        )
        inexistente = client.post(
            "/auth/forgot-password", json={"email": "naoexiste@example.com"}
        )
    assert existente.status_code == 202
    assert inexistente.status_code == 202
    assert existente.json() == inexistente.json()
    mensagem = existente.json()["message"].lower()
    assert "link" in mensagem and "senha" in mensagem
    assert _link_from_console(capsys).startswith("http://localhost:5173/nova-senha?token=")


def test_esqueci_minha_senha_armazena_somente_hash(database_engine, capsys):
    app = _make_app(database_engine)
    factory = create_session_factory(database_engine)
    with TestClient(app) as client:
        _register(client)
        client.post("/auth/forgot-password", json={"email": "ana@example.com"})
    link = _link_from_console(capsys)
    token = _token_from_link(link)
    with factory() as session:
        user = _user(session)
        record = session.scalar(
            select(PasswordResetTokenORM).where(
                PasswordResetTokenORM.user_id == user.id
            )
        )
    assert record is not None
    assert record.token_hash == hashlib.sha256(token.encode("utf-8")).hexdigest()
    assert record.token_hash != token
    assert record.used_at is None


def test_esqueci_minha_senha_invalida_tokens_anteriores(database_engine, capsys):
    app = _make_app(database_engine)
    factory = create_session_factory(database_engine)
    with TestClient(app) as client:
        _register(client)
        client.post("/auth/forgot-password", json={"email": "ana@example.com"})
        primeiro = _token_from_link(_link_from_console(capsys))
        client.post("/auth/forgot-password", json={"email": "ana@example.com"})
        segundo = _token_from_link(_link_from_console(capsys))
    assert primeiro != segundo
    with factory() as session:
        user = _user(session)
        registros = session.scalars(
            select(PasswordResetTokenORM).where(
                PasswordResetTokenORM.user_id == user.id
            )
        ).all()
    usados = [r for r in registros if r.used_at is not None]
    pendentes = [r for r in registros if r.used_at is None]
    assert len(usados) == 1
    assert len(pendentes) == 1
    assert hashlib.sha256(primeiro.encode("utf-8")).hexdigest() in [
        r.token_hash for r in usados
    ]


def test_esqueci_minha_senha_falha_envio_registro_tipo_somente(
    database_engine, capsys, monkeypatch
):
    import app.services.authentication_service as modulo_servico

    chamada = {"foi": False}
    gravados: list[tuple] = []

    def entrega_quebra(settings):
        chamada["foi"] = True
        raise RuntimeError("smtp indisponível")

    monkeypatch.setattr(modulo_servico, "create_email_delivery", entrega_quebra)

    original_error = modulo_servico._logger.error

    def espiao_erro(*args, **kwargs):
        gravados.append(args)

    modulo_servico._logger.error = espiao_erro

    try:
        app = _make_app(database_engine)
        with TestClient(app) as client:
            _register(client)
            response = client.post(
                "/auth/forgot-password", json={"email": "ana@example.com"}
            )
            assert chamada["foi"] is True
            assert len(gravados) >= 1
    finally:
        modulo_servico._logger.error = original_error

    assert response.status_code == 202
    # O cadastro também tenta enviar (confirmação) e falha com o mesmo mock;
    # o registro de redefinição é o que trata essa operação.
    mensagens = []
    for argumentos in gravados:
        mensagem = argumentos[0]
        if len(argumentos) > 1:
            mensagem = mensagem % argumentos[1:]
        mensagens.append(mensagem)
    texto = " ".join(mensagens)
    assert "Falha ao enviar e-mail de redefinição de senha" in texto
    assert "Falha ao enviar e-mail de confirmação" in texto
    assert "tipo=RuntimeError" in texto
    assert "ana@example.com" not in texto
    assert "token" not in texto.lower()


# --- Parte 2: redefinição ----------------------------------------------------


def test_redefinicao_token_valido(database_engine, capsys):
    app = _make_app(database_engine)
    factory = create_session_factory(database_engine)
    with TestClient(app) as client:
        _register(client)
        with factory() as session:
            user = _user(session)
            user.email_verified = True
            session.commit()
        # Cria uma sessão ativa que deve ser revogada após a troca.
        _login(client)
        access_antes = client.cookies.get("access_token")
        assert access_antes
        client.post("/auth/forgot-password", json={"email": "ana@example.com"})
    token = _token_from_link(_link_from_console(capsys))

    with TestClient(app) as client:
        resposta = client.post(
            "/auth/reset-password",
            json={"token": token, "password": "NovaSenha-999!"},
        )
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "verified"
    assert "sucesso" in resposta.json()["message"].lower()

    with factory() as session:
        user = _user(session)
        assert user.email_verified is True
        assert PasswordManager().verify("NovaSenha-999!", user.password_hash)
        assert not PasswordManager().verify("Uma-senha-forte-123", user.password_hash)
        registro = session.scalar(
            select(PasswordResetTokenORM).where(
                PasswordResetTokenORM.user_id == user.id
            )
        )
        assert registro.used_at is not None

    # Sessão anterior não entra mais.
    with TestClient(app) as client:
        client.cookies.set("access_token", access_antes)
        me = client.get("/auth/me")
        assert me.status_code == 401


def test_redefinicao_marca_email_como_verificado_quando_nao_estava(
    database_engine, capsys
):
    app = _make_app(database_engine)
    factory = create_session_factory(database_engine)
    with TestClient(app) as client:
        _register(client)
        client.post("/auth/forgot-password", json={"email": "ana@example.com"})
    token = _token_from_link(_link_from_console(capsys))
    with factory() as session:
        assert _user(session).email_verified is False

    with TestClient(app) as client:
        resposta = client.post(
            "/auth/reset-password",
            json={"token": token, "password": "NovaSenha-999!"},
        )
    assert resposta.status_code == 200
    with factory() as session:
        assert _user(session).email_verified is True


def test_redefinicao_conta_sem_senha_nao_quebra(database_engine, capsys):
    """Contas sem hash de senha (futuro login social) não geram erro."""
    app = _make_app(database_engine)
    factory = create_session_factory(database_engine)
    with factory() as session:
        user = UserORM(
            email="social@example.com",
            email_normalized="social@example.com",
            password_hash=None,
            is_active=True,
            email_verified=False,
        )
        session.add(user)
        session.commit()
    with TestClient(app) as client:
        request = client.post(
            "/auth/forgot-password", json={"email": "social@example.com"}
        )
        assert request.status_code == 202
        token = _token_from_link(_link_from_console(capsys))
        resposta = client.post(
            "/auth/reset-password",
            json={"token": token, "password": "NovaSenha-999!"},
        )
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "verified"


def test_redefinicao_senha_fraca_rejeitada(database_engine, capsys):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        _register(client)
        client.post("/auth/forgot-password", json={"email": "ana@example.com"})
        token = _token_from_link(_link_from_console(capsys))
        resposta = client.post(
            "/auth/reset-password",
            json={"token": token, "password": "curta"},
        )
    assert resposta.status_code == 422


def test_redefinicao_token_invalido(database_engine):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        resposta = client.post(
            "/auth/reset-password",
            json={"token": "token-invalido-xyz", "password": "NovaSenha-999!"},
        )
    assert resposta.status_code == 400
    assert resposta.json()["status"] == "invalid"
    assert "inválido" in resposta.json()["message"]


def test_redefinicao_token_expirado(database_engine):
    from app.services.authentication_service import AuthenticationService

    app = _make_app(database_engine)
    factory = create_session_factory(database_engine)
    with TestClient(app) as client:
        _register(client)
    with factory() as session:
        settings = Settings(
            app_env="test",
            jwt_secret_key=secrets.token_urlsafe(48),
            auth_cookie_secure=False,
            auth_cookie_samesite="lax",
            smtp_host=None,
        )
        service = AuthenticationService(session, settings)
        user = _user(session)
        agora = datetime.now(timezone.utc)
        registro = PasswordResetTokenORM(
            user_id=user.id,
            token_hash=hashlib.sha256(b"expirado").hexdigest(),
            created_at=agora - timedelta(hours=2),
            expires_at=agora - timedelta(minutes=5),
            used_at=None,
        )
        session.add(registro)
        session.flush()
        resultado = service.reset_password("expirado", "NovaSenha-999!")
    assert resultado.status == "expired"
    assert "expirou" in resultado.message


def test_redefinicao_token_ja_usado(database_engine, capsys):
    app = _make_app(database_engine)
    create_session_factory(database_engine)
    with TestClient(app) as client:
        _register(client)
        client.post("/auth/forgot-password", json={"email": "ana@example.com"})
        token = _token_from_link(_link_from_console(capsys))
        primeira = client.post(
            "/auth/reset-password",
            json={"token": token, "password": "NovaSenha-999!"},
        )
        assert primeira.status_code == 200
        segunda = client.post(
            "/auth/reset-password",
            json={"token": token, "password": "OutraSenha-999!"},
        )
    assert segunda.status_code == 400
    assert segunda.json()["status"] == "used"
    assert "utilizado" in segunda.json()["message"]


def test_conta_antiga_com_senha_curta_ainda_entra(database_engine):
    """O login não valida a política nova: senhas curtas antigas continuam válidas."""
    app = _make_app(database_engine)
    factory = create_session_factory(database_engine)
    with factory() as session:
        user = UserORM(
            email="legacy@example.com",
            email_normalized="legacy@example.com",
            password_hash=PasswordManager().hash("senha123"),
            is_active=True,
            email_verified=True,
        )
        session.add(user)
        session.commit()
    with TestClient(app) as client:
        resposta = client.post(
            "/auth/login", json={"email": "legacy@example.com", "password": "senha123"}
        )
    assert resposta.status_code == 200


# --- Rate limiting -----------------------------------------------------------


def test_limite_esqueci_minha_senha_por_ip_e_conta(database_engine):
    policy = AuthRateLimitPolicy(
        login_ip_maximum=30,
        login_account_maximum=10,
        login_window_seconds=15 * 60,
        register_ip_maximum=20,
        register_account_maximum=5,
        register_window_seconds=60 * 60,
        password_reset_ip_maximum=2,
        password_reset_account_maximum=1,
        password_reset_window_seconds=60,
    )
    app = _make_app(database_engine, rate_limit_policy=policy)
    with TestClient(app) as client:
        respostas = [
            client.post(
                "/auth/forgot-password",
                json={"email": f"pessoa{n}@example.com"},
            )
            for n in range(3)
        ]
    assert [r.status_code for r in respostas] == [202, 202, 429]
    assert respostas[-1].json() == {
        "detail": "Muitas tentativas. Tente novamente mais tarde."
    }
    assert int(respostas[-1].headers["retry-after"]) > 0


def test_limite_armazenamento_indisponivel_responde_503(database_engine):
    class QuebraArmazenamento:
        def check_and_record(self, rules):
            raise OSError("detalhe interno que não deve ser exposto")

    app = _make_app(database_engine)
    app.state.auth_rate_limiter.store = QuebraArmazenamento()
    with TestClient(app) as client:
        resposta = client.post(
            "/auth/forgot-password", json={"email": "ana@example.com"}
        )
    assert resposta.status_code == 503
    assert resposta.json() == {
        "detail": "Proteção temporariamente indisponível. Tente novamente mais tarde."
    }
    assert "detalhe interno" not in resposta.text


# --- Validação de token ao abrir (não consome) --------------------------------


def _validate(client, token: str):
    return client.get(f"/auth/validate-reset-token?token={token}")


def test_validate_reset_token_valido_nao_consumo(database_engine, capsys):
    app = _make_app(database_engine)
    create_session_factory(database_engine)
    with TestClient(app) as client:
        _register(client)
        client.post("/auth/forgot-password", json={"email": "ana@example.com"})
        token = _token_from_link(_link_from_console(capsys))

    # Primeira abertura: válido, não consome.
    with TestClient(app) as client:
        resposta = _validate(client, token)
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "valid"
    assert "válido" in resposta.json()["message"].lower()

    # O token continua usável para redefinir a senha.
    with TestClient(app) as client:
        resposta = client.post(
            "/auth/reset-password",
            json={"token": token, "password": "NovaSenha-999!"},
        )
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "verified"


def test_validate_reset_token_invalido(database_engine):
    app = _make_app(database_engine)
    with TestClient(app) as client:
        resposta = _validate(client, "token-invalido-xyz")
    assert resposta.status_code == 400
    assert resposta.json()["status"] == "invalid"


def test_validate_reset_token_expirado(database_engine):
    from app.services.authentication_service import AuthenticationService

    app = _make_app(database_engine)
    factory = create_session_factory(database_engine)
    with TestClient(app) as client:
        _register(client)
    with factory() as session:
        settings = Settings(
            app_env="test",
            jwt_secret_key=secrets.token_urlsafe(48),
            auth_cookie_secure=False,
            auth_cookie_samesite="lax",
            smtp_host=None,
        )
        service = AuthenticationService(session, settings)
        user = _user(session)
        agora = datetime.now(timezone.utc)
        registro = PasswordResetTokenORM(
            user_id=user.id,
            token_hash=hashlib.sha256(b"expirado").hexdigest(),
            created_at=agora - timedelta(hours=2),
            expires_at=agora - timedelta(minutes=5),
            used_at=None,
        )
        session.add(registro)
        session.commit()
        resultado = service.validate_password_reset_token("expirado")
    assert resultado.status == "expired"
    assert "expirou" in resultado.message

    # Pela API também (nova sessão enxerga o registro commitado).
    with TestClient(app) as client:
        resposta = _validate(client, "expirado")
    assert resposta.status_code == 400
    assert resposta.json()["status"] == "expired"


def test_validate_reset_token_ja_usado(database_engine, capsys):
    app = _make_app(database_engine)
    create_session_factory(database_engine)
    with TestClient(app) as client:
        _register(client)
        client.post("/auth/forgot-password", json={"email": "ana@example.com"})
        token = _token_from_link(_link_from_console(capsys))
        client.post(
            "/auth/reset-password",
            json={"token": token, "password": "NovaSenha-999!"},
        )

    # Segundo acesso ao mesmo link após trocar a senha: já usado.
    with TestClient(app) as client:
        resposta = _validate(client, token)
    assert resposta.status_code == 400
    assert resposta.json()["status"] == "used"
    assert "utilizado" in resposta.json()["message"].lower()


def test_validate_reset_token_rate_limit(database_engine):
    policy = AuthRateLimitPolicy(
        login_ip_maximum=30,
        login_account_maximum=10,
        login_window_seconds=15 * 60,
        register_ip_maximum=20,
        register_account_maximum=5,
        register_window_seconds=60 * 60,
        password_reset_ip_maximum=3,
        password_reset_account_maximum=3,
        password_reset_window_seconds=60,
    )
    app = _make_app(database_engine, rate_limit_policy=policy)
    with TestClient(app) as client:
        respostas = [_validate(client, "qualquer-token") for _ in range(4)]
    assert [r.status_code for r in respostas] == [400, 400, 400, 429]
    assert int(respostas[-1].headers["retry-after"]) > 0


# --- Migration ----------------------------------------------------------------


def test_password_reset_tokens_migration_upgrade_downgrade():
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    from sqlalchemy.pool import StaticPool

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
            command.upgrade(config, "e5f6a7b8c9d0")
            command.upgrade(config, "a1b2c3d4e5f6")
            assert connection.execute(
                text("SELECT 1 FROM password_reset_tokens LIMIT 1")).scalar() is None
            command.downgrade(config, "e5f6a7b8c9d0")
            tabelas = {
                row[0]
                for row in connection.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                )
            }
            assert "password_reset_tokens" not in tabelas
    finally:
        engine.dispose()
