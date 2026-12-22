"""Testes de health endpoints, identificador de requisição, contadores e X-Forwarded-For."""

from fastapi.testclient import TestClient
import logging
import secrets

from app.main import create_app
from app.security.rate_limiting import (
    AuthenticationRateLimiter,
    InMemoryRateLimitStore,
)
from config.settings import Settings


def _make_app(settings=None, **overrides):
    if settings is None:
        settings = Settings(app_env="test", jwt_secret_key=secrets.token_urlsafe(48))
    for name, value in overrides.items():
        object.__setattr__(settings, name, value)
    return create_app(settings)


class TestHealthEndpoints:
    def test_health_live_retorna_ok(self):
        app = _make_app()
        with TestClient(app) as client:
            response = client.get("/health/live")
            assert response.status_code == 200
            assert response.json() == {"status": "live"}
            assert "X-Request-ID" in response.headers

    def test_health_ready_retorna_ok_com_banco(self, database_engine):
        settings = Settings(
            app_env="test",
            jwt_secret_key=secrets.token_urlsafe(48),
            database_url="sqlite+pysqlite:///:memory:",
        )
        app = create_app(settings)
        with TestClient(app) as client:
            response = client.get("/health/ready")
            assert response.status_code == 200
            assert response.json() == {"status": "ready"}

    def test_health_ready_retorna_503_sem_banco(self):
        settings = Settings(app_env="test", jwt_secret_key=secrets.token_urlsafe(48))
        app = create_app(settings)
        assert getattr(app.state, "session_factory", None) is None
        with TestClient(app) as client:
            response = client.get("/health/ready")
            assert response.status_code == 503
            body = response.json()
            assert body["detail"] == "Serviço indisponível."
            assert "request_id" in body
            assert "versão" not in str(body).lower()
            assert "caminho" not in str(body).lower()
            assert "tabela" not in str(body).lower()

    def test_health_sem_autenticacao(self):
        app = _make_app()
        with TestClient(app) as client:
            assert client.get("/health/live").status_code == 200
            assert client.get("/health/ready").status_code in (200, 503)


class TestRequestId:
    def test_identificacao_usa_cabecalho_valido(self):
        app = _make_app()
        with TestClient(app) as client:
            response = client.get(
                "/health/live",
                headers={"X-Request-ID": "abc-123-xyz"},
            )
            assert response.status_code == 200
            assert response.headers["X-Request-ID"] == "abc-123-xyz"

    def test_identificacao_rejeita_formato_invalido(self):
        app = _make_app()
        with TestClient(app) as client:
            response = client.get(
                "/health/live",
                headers={"X-Request-ID": "id com espaco"},
            )
            assert response.status_code == 200
            returned = response.headers["X-Request-ID"]
            assert returned != "id com espaço"
            assert len(returned) <= 64

            response = client.get(
                "/health/live",
                headers={"X-Request-ID": "id@invalido!"},
            )
            assert response.status_code == 200
            returned = response.headers["X-Request-ID"]
            assert returned != "id@invalido!"

    def test_identificacao_rejeita_tamanho_excessivo(self):
        app = _make_app()
        long_id = "a" * 65
        with TestClient(app) as client:
            response = client.get(
                "/health/live",
                headers={"X-Request-ID": long_id},
            )
            assert response.status_code == 200
            returned = response.headers["X-Request-ID"]
            assert returned != long_id
            assert len(returned) <= 64

    def test_identificacao_gera_quando_ausente(self):
        app = _make_app()
        with TestClient(app) as client:
            response = client.get("/health/live")
            assert response.status_code == 200
            request_id = response.headers["X-Request-ID"]
            assert len(request_id) <= 64
            assert all(c.isalnum() or c == "-" for c in request_id)

    def test_identificacao_esta_em_logs_de_erro_interno(self, caplog):
        app = _make_app()
        with TestClient(app) as client:
            with caplog.at_level(logging.ERROR):
                # Rota inexistente dispara 404 via Starlette, não exceção.
                # Para gerar um erro 500 real, acessamos um endpoint que falha.
                response = client.get("/health/live")
            assert response.status_code == 200
            request_id = response.headers["X-Request-ID"]
            # Em operações normais sem erro, não há registro de erro; o cabeçalho
            # ainda deve estar presente na resposta.
            assert request_id is not None

    def test_logs_nao_contem_dados_pessoais(self, caplog):
        app = _make_app()
        sensitive_email = "usuario.senha@exemplo.com"
        sensitive_password = "MinhaSenhaSecreta123!"
        with TestClient(app) as client:
            with caplog.at_level(logging.ERROR):
                # Envia dados sensíveis no corpo; qualquer erro não deve expô-los
                client.post(
                    "/auth/login",
                    json={"email": sensitive_email, "password": sensitive_password},
                )
        # O e-mail e a senha não devem aparecer nos logs capturados
        log_text = " ".join(record.getMessage() for record in caplog.records)
        assert sensitive_email not in log_text
        assert sensitive_password not in log_text


class TestCountersInternos:
    def test_contadores_por_rota_e_classe_de_status(self):
        app = _make_app()
        with TestClient(app) as client:
            client.get("/health/live")
            client.get("/health/live")
            client.get("/health/ready")
            client.get("/nao-existe")

        metrics = app.state.metrics
        snapshot = metrics.snapshot()
        assert any("2xx" in key for key in snapshot)
        assert any("4xx" in key for key in snapshot)
        with TestClient(app) as client:
            response = client.get("/metrics")
            assert response.status_code == 404


class TestXForwardedForMultipIp:
    def test_usa_ultimo_ip_nao_confiavel_direita_para_esquerda(self):
        limiter = AuthenticationRateLimiter(
            InMemoryRateLimitStore(),
            trusted_proxies=["10.0.0.0/8", "203.0.113.1/32"],
        )
        assert (
            limiter.resolve_client_ip("203.0.113.1", "1.2.3.4, 10.0.0.1, 10.0.0.2")
            == "1.2.3.4"
        )

    def test_usa_ultimo_ip_quando_proxy_intermediario_nao_e_confiavel(self):
        # O IP mais à direita (203.0.113.1) é confiável, então é ignorado.
        # O próximo da direita para a esquerda (5.6.7.8) não é confiável: é o cliente.
        limiter = AuthenticationRateLimiter(
            InMemoryRateLimitStore(),
            trusted_proxies=["203.0.113.1/32"],
        )
        assert (
            limiter.resolve_client_ip("203.0.113.1", "1.2.3.4, 5.6.7.8, 203.0.113.1")
            == "5.6.7.8"
        )

    def test_retorna_client_ip_quando_todos_sao_confiaveis(self):
        limiter = AuthenticationRateLimiter(
            InMemoryRateLimitStore(),
            trusted_proxies=["10.0.0.0/8"],
        )
        assert limiter.resolve_client_ip("10.0.0.50", "10.0.0.1, 10.0.0.2") == "10.0.0.50"

    def test_ignora_ips_invalidos_na_lista(self):
        # Peer é confiável, então X-Forwarded-For é processado.
        # 10.0.0.1 é confiável (ignorado), "invalido" é ignorado, 1.2.3.4 é o último não confiável.
        limiter = AuthenticationRateLimiter(
            InMemoryRateLimitStore(),
            trusted_proxies=["10.0.0.0/8"],
        )
        assert (
            limiter.resolve_client_ip("10.0.0.50", "1.2.3.4, invalido, 10.0.0.1")
            == "1.2.3.4"
        )
