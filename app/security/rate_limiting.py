"""Rate limiting substituível para operações públicas de autenticação."""

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID
import hashlib
import hmac
import ipaddress
import math
import secrets
from threading import Lock
import time
from datetime import datetime, timezone
from typing import Protocol

from sqlalchemy import delete

from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db.models import RateLimitEventORM
from app.db.session import session_scope


@dataclass(frozen=True, slots=True)
class RateLimitRule:
    """Limite aplicado a uma chave durante uma janela deslizante."""

    key: str
    maximum: int
    window_seconds: int

    def __post_init__(self) -> None:
        if not self.key or len(self.key) > 512 or self.maximum < 1 or self.window_seconds < 1:
            raise ValueError("A regra de rate limiting deve ter chave e limites positivos.")


class RateLimitStoreError(RuntimeError):
    """Indica indisponibilidade ou esgotamento seguro do armazenamento de limites."""


class RateLimitStore(Protocol):
    """Contrato atômico para limites locais ou compartilhados.

    Implementações compartilhadas devem verificar todas as regras e registrar
    os eventos atomicamente, com expiração no backend. Falhas devem gerar
    ``RateLimitStoreError`` para que as rotas falhem de forma fechada.
    """

    def check_and_record(self, rules: Sequence[RateLimitRule]) -> int | None:
        """Retorna segundos para retry, ou ``None`` quando as regras permitem."""


class InMemoryRateLimitStore:
    """Armazenamento de processo único; não serve para produção distribuída."""

    def __init__(self, clock=time.monotonic, *, max_buckets: int = 100_000) -> None:
        if max_buckets < 1:
            raise ValueError("max_buckets deve ser positivo.")
        self._clock = clock
        self._max_buckets = max_buckets
        self._events: dict[str, deque[float]] = {}
        self._windows: dict[str, int] = {}
        self._lock = Lock()
        self._operations = 0

    def check_and_record(self, rules: Sequence[RateLimitRule]) -> int | None:
        now = self._clock()
        with self._lock:
            self._operations += 1
            if self._operations % 128 == 0:
                self._remove_expired_buckets(now)

            waits: list[int] = []
            active: list[tuple[RateLimitRule, deque[float]]] = []
            for rule in rules:
                events = self._events.get(rule.key)
                if events is None:
                    if len(self._events) >= self._max_buckets:
                        self._remove_expired_buckets(now)
                    if len(self._events) >= self._max_buckets:
                        raise RateLimitStoreError("Capacidade do armazenamento local esgotada.")
                    events = self._events.setdefault(rule.key, deque())
                self._windows[rule.key] = max(
                    rule.window_seconds, self._windows.get(rule.key, 0)
                )
                cutoff = now - rule.window_seconds
                while events and events[0] <= cutoff:
                    events.popleft()
                active.append((rule, events))
                if len(events) >= rule.maximum:
                    waits.append(max(1, math.ceil(events[0] + rule.window_seconds - now)))

            if waits:
                return max(waits)

            for _, events in active:
                events.append(now)
            return None

    def _remove_expired_buckets(self, now: float) -> None:
        for key, events in tuple(self._events.items()):
            window = self._windows.get(key, 0)
            while events and events[0] <= now - window:
                events.popleft()
            if not events:
                self._events.pop(key, None)
                self._windows.pop(key, None)


def _window_end(now: datetime, window_seconds: int) -> datetime:
    """Fim (exclusivo) da janela fixa alinhada que contém ``now``.

    Sempre retorna um instante estritamente posterior a ``now``, para que a
    limpeza de janelas expiradas nunca apague o bucket corrente.
    """
    start = math.floor(now.timestamp() / window_seconds) * window_seconds
    return datetime.fromtimestamp(start + window_seconds, tz=timezone.utc)


def _seconds_until(window_end: datetime, now: datetime) -> int:
    return max(1, math.ceil((window_end - now).total_seconds()))


@dataclass(frozen=True, slots=True)
class AuthRateLimitPolicy:
    """Limites independentes por IP e conta para cadastro, login e redefinição de senha."""

    login_ip_maximum: int = 30
    login_account_maximum: int = 10
    login_window_seconds: int = 15 * 60
    register_ip_maximum: int = 20
    register_account_maximum: int = 5
    register_window_seconds: int = 60 * 60
    password_reset_ip_maximum: int = 30
    password_reset_account_maximum: int = 10
    password_reset_window_seconds: int = 15 * 60
    delete_account_ip_maximum: int = 5
    delete_account_account_maximum: int = 3
    delete_account_window_seconds: int = 60 * 60
    oauth_start_ip_maximum: int = 20
    oauth_start_window_seconds: int = 60 * 60
    oauth_callback_ip_maximum: int = 30
    oauth_callback_window_seconds: int = 15 * 60


@dataclass(frozen=True, slots=True)
class UsageRateLimitPolicy:
    """Limites de uso por usuário autenticado em buscas e rascunhos."""

    search_maximum: int = 10
    search_window_seconds: int = 60 * 60
    draft_maximum: int = 10
    draft_window_seconds: int = 60 * 60


class AuthenticationRateLimiter:
    """Aplica limites por IP e e-mail sem armazenar e-mails em claro como chave."""

    def __init__(
        self,
        store: RateLimitStore,
        policy: AuthRateLimitPolicy | None = None,
        fingerprint_key: bytes | None = None,
        trusted_proxies: Sequence[str] | None = None,
    ) -> None:
        self.store = store
        self.policy = policy or AuthRateLimitPolicy()
        # O segredo JWT compartilhado torna as chaves de conta estáveis entre
        # processos; em desenvolvimento sem segredo, a chave é só do processo.
        self._fingerprint_key = fingerprint_key or secrets.token_bytes(32)
        self._trusted_proxies: list = []
        for entry in trusted_proxies or ():
            self._trusted_proxies.append(ipaddress.ip_network(entry, strict=False))

    def check(
        self,
        action: str,
        client_ip: str,
        email: str,
        user_id: UUID | str | None = None,
    ) -> int | None:
        if action == "login":
            ip_maximum = self.policy.login_ip_maximum
            account_maximum = self.policy.login_account_maximum
            window = self.policy.login_window_seconds
        elif action == "register":
            ip_maximum = self.policy.register_ip_maximum
            account_maximum = self.policy.register_account_maximum
            window = self.policy.register_window_seconds
        elif action == "password_reset":
            ip_maximum = self.policy.password_reset_ip_maximum
            account_maximum = self.policy.password_reset_account_maximum
            window = self.policy.password_reset_window_seconds
        elif action == "delete_account":
            ip_maximum = self.policy.delete_account_ip_maximum
            account_maximum = self.policy.delete_account_account_maximum
            window = self.policy.delete_account_window_seconds
        elif action in ("oauth_start_login", "oauth_start_link"):
            ip_maximum = self.policy.oauth_start_ip_maximum
            window = self.policy.oauth_start_window_seconds
            account_maximum = (
                self.policy.oauth_start_ip_maximum if action == "oauth_start_link" else None
            )
        elif action == "oauth_callback":
            ip_maximum = self.policy.oauth_callback_ip_maximum
            window = self.policy.oauth_callback_window_seconds
            account_maximum = None
        else:
            raise ValueError("Operação de autenticação sem limite configurado.")

        # A chave de conta é o HMAC do identificador do usuário quando há um
        # usuário autenticado (ex.: vinculação social). Nunca o e-mail em claro.
        if user_id is not None:
            account_digest = hmac.new(
                self._fingerprint_key,
                str(user_id).encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
        else:
            # Reutiliza a mesma normalização aplicada pelo serviço de
            # autenticação, impedindo variações de caixa e espaços de criar
            # chaves distintas.
            normalized_email = email.strip().casefold()
            account_digest = hmac.new(
                self._fingerprint_key,
                normalized_email.encode("utf-8"),
                hashlib.sha256,
            ).hexdigest()
        prefix = f"auth:{action}"
        rules: list[RateLimitRule] = [
            RateLimitRule(f"{prefix}:ip:{client_ip}", ip_maximum, window),
        ]
        if account_maximum is not None:
            rules.append(
                RateLimitRule(
                    f"{prefix}:account:{account_digest}",
                    account_maximum,
                    window))
        return self.store.check_and_record(rules)

    def resolve_client_ip(self, client_ip: str, forwarded_for: str | None = None) -> str:
        """Resolve o IP do cliente, honrando X-Forwarded-For apenas por proxies confiáveis.

        Quando não há proxies confiáveis configurados (padrão) ou o peer direto não
        é um deles, o cabeçalho X-Forwarded-For enviado pelo cliente é ignorado.
        Com X-Forwarded-For contendo vários IPs, percorre da direita para a esquerda,
        ignora proxies confiáveis e usa o último IP que não é de proxy confiável;
        nunca usa o primeiro IP da lista.
        """
        if not self._trusted_proxies or forwarded_for is None:
            return client_ip
        try:
            peer = ipaddress.ip_address(client_ip)
        except ValueError:
            return client_ip
        if any(peer in network for network in self._trusted_proxies):
            hops = [hop.strip() for hop in forwarded_for.split(",")]
            for hop in reversed(hops):
                try:
                    hop_address = ipaddress.ip_address(hop)
                except ValueError:
                    continue
                if any(hop_address in network for network in self._trusted_proxies):
                    continue
                return hop
            return client_ip
        return client_ip


class SqlAlchemyRateLimitStore:
    """Armazenamento de rate limiting persistente no banco relacional.

    A contagem usa ``INSERT ... ON CONFLICT ... DO UPDATE`` para ser atômica
    em SQLite e PostgreSQL. Registros expirados são removidos de forma
    oportunista a cada gravação. É reutilizável por qualquer ação (não apenas
    autenticação), porque recebe as regras já montadas pelo chamador.
    """

    def __init__(self, session_factory, clock=None) -> None:
        self._session_factory = session_factory
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def _insert_for(self, session):
        """Retorna o construtor de INSERT do dialeto da conexão (suporta ON CONFLICT)."""
        dialect = session.bind.dialect.name
        if dialect == "postgresql":
            return postgresql_insert
        return sqlite_insert

    def check_and_record(self, rules: Sequence[RateLimitRule]) -> int | None:
        now = self._clock()
        with session_scope(self._session_factory) as session:
            # Limpeza oportunista de janelas já expiradas.
            session.execute(
                delete(RateLimitEventORM).where(RateLimitEventORM.window_end <= now)
            )

            waits: list[int] = []
            table = RateLimitEventORM.__table__
            insert_cls = self._insert_for(session)
            for rule in rules:
                window_end = _window_end(now, rule.window_seconds)
                upsert = (
                    insert_cls(table)
                    .values(
                        key=rule.key,
                        window_end=window_end,
                        hits=1,
                        created_at=now,
                    )
                    .on_conflict_do_update(
                        index_elements=[table.c.key, table.c.window_end],
                        set_={"hits": table.c.hits + 1, "created_at": now},
                    )
                    .returning(table.c.hits)
                )
                hits = session.execute(upsert).scalar_one()
                if hits > rule.maximum:
                    waits.append(_seconds_until(window_end, now))

            session.commit()
            return max(waits) if waits else None


class UsageRateLimiter:
    """Aplica limites de uso por usuário autenticado em buscas e rascunhos.

    A chave é um HMAC do identificador do usuário; nunca o e-mail nem o ID em
    texto claro. Cada tipo de ação tem seu próprio contador.
    """

    def __init__(
        self,
        store: RateLimitStore,
        policy: UsageRateLimitPolicy | None = None,
        fingerprint_key: bytes | None = None,
    ) -> None:
        self.store = store
        self.policy = policy or UsageRateLimitPolicy()
        self._fingerprint_key = fingerprint_key or secrets.token_bytes(32)

    def check(self, action: str, user_id: UUID | str) -> int | None:
        """Retorna segundos para retry, ou ``None`` quando a ação é permitida."""
        if action == "search":
            maximum = self.policy.search_maximum
            window = self.policy.search_window_seconds
        elif action == "draft":
            maximum = self.policy.draft_maximum
            window = self.policy.draft_window_seconds
        else:
            raise ValueError("Ação de uso sem limite configurado.")

        user_digest = hmac.new(
            self._fingerprint_key,
            str(user_id).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        prefix = f"usage:{action}"
        return self.store.check_and_record(
            (
                RateLimitRule(f"{prefix}:user:{user_digest}", maximum, window),
            )
        )
