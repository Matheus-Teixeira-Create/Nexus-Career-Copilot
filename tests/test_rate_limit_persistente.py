"""Testes do armazenamento persistente de rate limiting e de X-Forwarded-For."""

from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select
from sqlalchemy.pool import StaticPool

from app.db.models import RateLimitEventORM
from app.db.session import create_database_engine, create_session_factory
from app.security.rate_limiting import (
    AuthRateLimitPolicy,
    AuthenticationRateLimiter,
    InMemoryRateLimitStore,
    RateLimitRule,
    SqlAlchemyRateLimitStore,
)


class FakeDateTimeClock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


def _policy() -> AuthRateLimitPolicy:
    return AuthRateLimitPolicy(
        login_ip_maximum=2,
        login_account_maximum=2,
        login_window_seconds=60,
        register_ip_maximum=2,
        register_account_maximum=1,
        register_window_seconds=60,
    )


def _store(engine, clock: FakeDateTimeClock) -> SqlAlchemyRateLimitStore:
    factory = create_session_factory(engine)
    return SqlAlchemyRateLimitStore(factory, clock=clock)


def _row_count(engine) -> int:
    factory = create_session_factory(engine)
    with factory() as session:
        return len(session.scalars(select(RateLimitEventORM)).all())


def test_sql_store_blocks_when_limit_exceeded(database_engine) -> None:
    clock = FakeDateTimeClock(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc))
    store = _store(database_engine, clock)
    rule = RateLimitRule(key="auth:login:ip:1", maximum=2, window_seconds=60)

    assert store.check_and_record((rule,)) is None
    assert store.check_and_record((rule,)) is None
    retry_after = store.check_and_record((rule,))
    assert retry_after is not None
    assert retry_after > 0


def test_sql_store_resets_after_window(database_engine) -> None:
    clock = FakeDateTimeClock(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc))
    store = _store(database_engine, clock)
    rule = RateLimitRule(key="k", maximum=1, window_seconds=60)

    assert store.check_and_record((rule,)) is None
    assert store.check_and_record((rule,)) is not None

    clock.value = datetime(2026, 1, 1, 12, 1, 1, tzinfo=timezone.utc)
    assert store.check_and_record((rule,)) is None


def test_sql_store_isolates_keys(database_engine) -> None:
    clock = FakeDateTimeClock(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc))
    store = _store(database_engine, clock)
    rule_a = RateLimitRule(key="a", maximum=1, window_seconds=60)
    rule_b = RateLimitRule(key="b", maximum=1, window_seconds=60)

    assert store.check_and_record((rule_a,)) is None
    assert store.check_and_record((rule_b,)) is None
    assert store.check_and_record((rule_a,)) is not None


def test_sql_store_cleans_expired_rows_opportunistically(database_engine) -> None:
    clock = FakeDateTimeClock(datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc))
    store = _store(database_engine, clock)
    rule = RateLimitRule(key="k", maximum=1, window_seconds=60)

    store.check_and_record((rule,))
    assert _row_count(database_engine) == 1

    clock.value = datetime(2026, 1, 1, 12, 1, 1, tzinfo=timezone.utc)
    store.check_and_record((rule,))
    assert _row_count(database_engine) == 1


def test_resolve_client_ip_uses_forwarded_for_only_for_trusted_proxy() -> None:
    limiter = AuthenticationRateLimiter(
        InMemoryRateLimitStore(),
        trusted_proxies=["203.0.113.1/32", "10.0.0.0/8"],
    )
    assert limiter.resolve_client_ip("203.0.113.1", "10.0.0.5") == "203.0.113.1"
    assert limiter.resolve_client_ip("10.0.0.50", "203.0.113.99") == "203.0.113.99"

    # Vários IPs: percorre da direita para a esquerda, ignora confiáveis,
    # retorna o último não confiável (o do cliente, à esquerda)
    assert (
        limiter.resolve_client_ip("203.0.113.1", "1.2.3.4, 10.0.0.1, 10.0.0.2")
        == "1.2.3.4"
    )


def test_resolve_client_ip_ignores_forwarded_for_without_trusted_proxies() -> None:
    limiter = AuthenticationRateLimiter(InMemoryRateLimitStore())
    assert limiter.resolve_client_ip("10.0.0.5", "203.0.113.99") == "10.0.0.5"


def test_resolve_client_ip_ignores_forwarded_for_when_peer_is_not_trusted() -> None:
    limiter = AuthenticationRateLimiter(
        InMemoryRateLimitStore(),
        trusted_proxies=["203.0.113.1/32"],
    )
    assert limiter.resolve_client_ip("10.0.0.5", "203.0.113.99") == "10.0.0.5"


def test_rate_limit_migration_upgrade_and_downgrade() -> None:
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
            command.upgrade(config, "head")
            tables = set(inspect(connection).get_table_names())
            assert "rate_limit_events" in tables
            columns = {
                column["name"] for column in inspect(connection).get_columns("rate_limit_events")
            }
            assert {"id", "key", "window_end", "hits", "created_at"}.issubset(columns)
            command.downgrade(config, "d92f15a6c804")
            remaining = set(inspect(connection).get_table_names())
            assert "rate_limit_events" not in remaining
    finally:
        engine.dispose()
