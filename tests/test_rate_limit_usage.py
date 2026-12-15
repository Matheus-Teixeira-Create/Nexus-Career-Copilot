"""Testes de limite de uso por usuário em buscas de vagas e rascunhos."""

from datetime import datetime, timezone
from uuid import uuid4

import secrets
import pytest
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.pool import StaticPool

from app.api.dependencies import get_db_session
from app.db.base import Base
from app.db.models import UserORM
from app.db.session import create_database_engine, create_session_factory
from app.main import create_app
from app.security.rate_limiting import (
    RateLimitRule,
    SqlAlchemyRateLimitStore,
    UsageRateLimiter,
    UsageRateLimitPolicy,
)
from config.settings import Settings


def _make_engine():
    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return engine


def _make_app(engine, **overrides):
    settings = Settings(app_env="test", jwt_secret_key=secrets.token_urlsafe(48), **overrides)
    factory = create_session_factory(engine)
    app = create_app(settings)

    def override_session():
        with factory() as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    app.dependency_overrides[get_db_session] = override_session
    return app


class TestUsageRateLimiter:
    def test_search_limite_estourado(self):
        engine = _make_engine()
        store = SqlAlchemyRateLimitStore(create_session_factory(engine))
        limiter = UsageRateLimiter(
            store,
            policy=UsageRateLimitPolicy(search_maximum=2, search_window_seconds=60),
        )
        user_id = uuid4()
        assert limiter.check("search", user_id) is None
        assert limiter.check("search", user_id) is None
        retry = limiter.check("search", user_id)
        assert retry is not None and retry > 0
        engine.dispose()

    def test_draft_limite_estourado(self):
        engine = _make_engine()
        store = SqlAlchemyRateLimitStore(create_session_factory(engine))
        limiter = UsageRateLimiter(
            store,
            policy=UsageRateLimitPolicy(draft_maximum=1, draft_window_seconds=60),
        )
        user_id = uuid4()
        assert limiter.check("draft", user_id) is None
        retry = limiter.check("draft", user_id)
        assert retry is not None and retry > 0
        engine.dispose()

    def test_isolamento_entre_usuarios(self):
        engine = _make_engine()
        store = SqlAlchemyRateLimitStore(create_session_factory(engine))
        limiter = UsageRateLimiter(
            store,
            policy=UsageRateLimitPolicy(search_maximum=2, search_window_seconds=60),
        )
        ana = uuid4()
        bia = uuid4()
        assert limiter.check("search", ana) is None
        assert limiter.check("search", bia) is None
        assert limiter.check("search", ana) is None  # Ana: 2ª busca ainda OK
        retry = limiter.check("search", ana)         # Ana: 3ª busca estourada
        assert retry is not None
        # Bia não é afetada pelo estouro de Ana.
        assert limiter.check("search", bia) is None
        engine.dispose()


class TestUsageEndpoints:
    def _register_and_login(self, client, email, engine):
        client.post(
            "/auth/register",
            json={
                "email": email,
                "password": "Uma-senha-forte-123",
                "full_name": "Usuario Teste",
                "display_name": "Usuario",
            },
        )
        with create_session_factory(engine)() as session:
            user = session.scalar(select(UserORM).where(UserORM.email_normalized == email.casefold()))
            if user is not None:
                user.email_verified = True
                session.commit()
        response = client.post(
            "/auth/login",
            json={"email": email, "password": "Uma-senha-forte-123"},
        )
        assert response.status_code == 200
        return {
            name: client.cookies.get(name)
            for name in ("access_token", "refresh_token", "csrf_token")
        }

    def test_429_com_retry_after_quando_limite_estourado(self):
        engine = _make_engine()
        app = _make_app(
            engine,
            search_rate_limit_maximum=1,
            search_rate_limit_window_seconds=60,
        )
        with TestClient(app) as client:
            credentials = self._register_and_login(client, "ana@example.com", engine)
            client.cookies.set("csrf_token", credentials["csrf_token"])
            headers = {"X-CSRF-Token": credentials["csrf_token"]}
            for _ in range(2):
                response = client.post(
                    "/me/job-search", headers=headers, json={}
                )
                assert response.status_code in (404, 422, 429), response.status_code
            response = client.post("/me/job-search", headers=headers, json={})
            assert response.status_code == 429
            assert "Retry-After" in response.headers
            assert int(response.headers["Retry-After"]) > 0
        engine.dispose()

    def test_draft_429_quando_limite_estourado(self):
        engine = _make_engine()
        app = _make_app(
            engine,
            draft_rate_limit_maximum=1,
            draft_rate_limit_window_seconds=60,
        )
        with TestClient(app) as client:
            credentials = self._register_and_login(client, "bia@example.com", engine)
            client.cookies.set("csrf_token", credentials["csrf_token"])
            headers = {"X-CSRF-Token": credentials["csrf_token"]}
            client.post(
                "/me/application-drafts",
                headers=headers,
                json={"vacancy_id": str(uuid4())},
            )
            response = client.post(
                "/me/application-drafts",
                headers=headers,
                json={"vacancy_id": str(uuid4())},
            )
            assert response.status_code == 429
            assert "Retry-After" in response.headers
        engine.dispose()

    def _client_for(self, app, email, engine):
        client = TestClient(app)
        credentials = self._register_and_login(client, email, engine)
        client.cookies.set("csrf_token", credentials["csrf_token"])
        headers = {"X-CSRF-Token": credentials["csrf_token"]}
        return client, headers

    def test_isolamento_usuarios_na_rota(self):
        engine = _make_engine()
        app = _make_app(
            engine,
            search_rate_limit_maximum=1,
            search_rate_limit_window_seconds=60,
        )
        client_ana, headers_ana = self._client_for(app, "ana@example.com", engine)
        client_bia, headers_bia = self._client_for(app, "bia@example.com", engine)
        try:
            client_ana.post("/me/job-search", headers=headers_ana, json={})
            response_ana = client_ana.post("/me/job-search", headers=headers_ana, json={})
            assert response_ana.status_code == 429

            response_bia = client_bia.post("/me/job-search", headers=headers_bia, json={})
            assert response_bia.status_code != 429
        finally:
            client_ana.close()
            client_bia.close()
        engine.dispose()

    def test_503_quando_armazenamento_falha(self, monkeypatch):
        engine = _make_engine()
        app = _make_app(engine)

        def boom(*args, **kwargs):
            raise RuntimeError("banco indisponível")

        monkeypatch.setattr(app.state.usage_rate_limiter, "check", boom)

        with TestClient(app) as client:
            credentials = self._register_and_login(client, "caio@example.com", engine)
            client.cookies.set("csrf_token", credentials["csrf_token"])
            headers = {"X-CSRF-Token": credentials["csrf_token"]}
            response = client.post("/me/job-search", headers=headers, json={})
            assert response.status_code == 503
        engine.dispose()

    def test_configuracao_por_variavel_de_ambiente(self):
        engine = _make_engine()
        app = _make_app(
            engine,
            search_rate_limit_maximum=3,
            search_rate_limit_window_seconds=60,
            draft_rate_limit_maximum=7,
            draft_rate_limit_window_seconds=120,
        )
        limiter = app.state.usage_rate_limiter
        assert limiter.policy.search_maximum == 3
        assert limiter.policy.search_window_seconds == 60
        assert limiter.policy.draft_maximum == 7
        assert limiter.policy.draft_window_seconds == 120
        engine.dispose()

    def test_chave_nao_expoe_id_em_texto(self):
        engine = _make_engine()
        store = SqlAlchemyRateLimitStore(create_session_factory(engine))
        limiter = UsageRateLimiter(
            store,
            policy=UsageRateLimitPolicy(search_maximum=1, search_window_seconds=60),
        )
        user_id = uuid4()
        assert limiter.check("search", user_id) is None
        with create_session_factory(engine)() as session:
            from app.db.models import RateLimitEventORM
            from sqlalchemy import select

            rows = session.scalars(select(RateLimitEventORM)).all()
            assert len(rows) == 1
            assert str(user_id) not in rows[0].key
        engine.dispose()