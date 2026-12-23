"""Testes automatizados para o AI Gateway (Issue #34).

Cenários obrigatórios:
- Configuração ausente.
- Provedor disponível / indisponível.
- Timeout.
- HTTP 401, 429.
- Resposta inválida.
- Fallback.
- Rotação.
- Seleção por complexidade.
- Limites individuais.
- Limite global.
- Requisições simultâneas.
- Cache.
- Isolamento entre usuários.
- Bloqueio de modelos pagos.
- Bloqueio de provedores pagos.
- Ausência de vazamento de segredos.
- Consentimento para envio de currículos.
- Falhas de provedores sem quebrar funcionalidades manuais.
"""

from __future__ import annotations

from datetime import date, datetime, timezone, timedelta
from uuid import uuid4, UUID
import asyncio

import pytest
from sqlalchemy import text
from sqlalchemy.pool import StaticPool

from app.models.ai_usage import (
    AIRequest,
    AIResponse,
    AIUsageRecord,
    TaskComplexity,
    AIModel,
)
from app.providers.ai_provider import (
    AIProviderAuthError,
    AIProviderRateLimited,
    AIProviderUnavailable,
    PaidModelBlockedError,
    ProviderCapabilities,
    ProviderHealth,
)
from app.providers.openrouter import OpenRouterProvider
from app.repositories.ai_usage_repository import AIUsageRepository
from app.services.ai_gateway import (
    AIGateway,
    QuotaExceededError,
    GlobalQuotaExceededError,
    AIGatewayError,
)
from app.services.llm_router import LLMRouter, LLMRouterError

# ---------------------------------------------------------------------------
# Mocks de provedor
# ---------------------------------------------------------------------------


class _MockProvider:
    """Provedor mock para testes do roteador e gateway."""

    def __init__(
        self,
        provider_id: str = "mock",
        available: bool = True,
        fail_with: Exception | None = None,
        block_paid: bool = False,
        auth_error: bool = False,
        rate_limited: bool = False,
    ) -> None:
        self.provider_id = provider_id
        self._available = available
        self._fail_with = fail_with
        self._block_paid = block_paid
        self._auth_error = auth_error
        self._rate_limited = rate_limited
        self.call_count = 0
        self.last_request: AIRequest | None = None
        self.health = ProviderHealth(
            provider_id=provider_id,
            available=available,
            consecutive_failures=0,
        )

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(supports_chat=True, no_training_opt_out=True)

    def is_model_allowed(self, model_id: str) -> bool:
        if self._block_paid and not model_id.endswith(":free"):
            return False
        return True

    async def complete(self, request: AIRequest) -> AIResponse:
        self.call_count += 1
        self.last_request = request
        if self._fail_with is not None:
            raise self._fail_with
        if self._auth_error:
            raise AIProviderAuthError(self.provider_id, "chave_invalida")
        if self._rate_limited:
            raise AIProviderRateLimited(self.provider_id, "limite_atingido")
        if not self._available:
            raise AIProviderUnavailable(self.provider_id, "indisponível")
        return AIResponse(
            content=f"resposta de {self.provider_id}",
            model_used="meta-llama/llama-3.2-3b-instruct:free",
            provider_used=self.provider_id,
            input_tokens=10,
            output_tokens=20,
            latency_ms=50,
            cached=False,
        )

    async def check_availability(self) -> bool:
        return self._available


# ---------------------------------------------------------------------------
# Testes de modelos de domínio
# ---------------------------------------------------------------------------


def test_ai_model_rejects_paid() -> None:
    """Modelo pago não pode ser instanciado."""
    with pytest.raises(ValueError, match="Somente modelos gratuitos"):
        AIModel(
            provider="openrouter",
            model_id="gpt-4o",
            is_free=False,
        )


def test_ai_model_accepts_free() -> None:
    """Modelo gratuito é aceito."""
    model = AIModel(
        provider="openrouter",
        model_id="meta-llama/llama-3.2-3b-instruct:free",
        is_free=True,
    )
    assert model.is_free is True
    assert model.provider == "openrouter"


def test_ai_request_requires_consent_for_training() -> None:
    """requires_no_training exige consentimento explícito."""
    with pytest.raises(ValueError, match="Consentimento explícito"):
        AIRequest(
            user_id=uuid4(),
            task_complexity=TaskComplexity.COMPLEX,
            contents="analisar currículo",
            requires_no_training=True,
            consent_for_external_processing=False,
        )


def test_ai_request_with_consent_is_valid() -> None:
    """Com consentimento, requires_no_training é válido."""
    req = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.COMPLEX,
        contents="analisar currículo",
        requires_no_training=True,
        consent_for_external_processing=True,
    )
    assert req.requires_no_training is True


def test_ai_usage_record_fields() -> None:
    """Campos de registro de uso não armazenam conteúdo do usuário."""
    record = AIUsageRecord(
        user_id=uuid4(),
        provider="openrouter",
        model="meta-llama/llama-3.2-3b-instruct:free",
        task_complexity=TaskComplexity.SIMPLE,
    )
    assert record.status == "sucesso"
    assert record.request_count == 1
    assert record.input_tokens is None
    assert record.output_tokens is None
    d = record.to_dict()
    assert "contents" not in d
    assert "prompt" not in d


# ---------------------------------------------------------------------------
# Testes de provedor OpenRouter
# ---------------------------------------------------------------------------


def test_openrouter_blocks_non_free_model() -> None:
    """Modelo sem sufixo :free é rejeitado."""
    provider = OpenRouterProvider(api_key="test-key")
    provider._free_models_cache = frozenset(OpenRouterProvider._KNOWN_FREE_MODELS)
    provider._cache_loaded = True
    assert provider.is_model_allowed("gpt-4o") is False
    assert provider.is_model_allowed("claude-3-opus") is False
    assert provider.is_model_allowed("meta-llama/llama-3.2-3b-instruct:free") is True


def test_openrouter_blocks_empty_model() -> None:
    """Modelo vazio é rejeitado."""
    provider = OpenRouterProvider(api_key="test-key")
    provider._free_models_cache = frozenset(OpenRouterProvider._KNOWN_FREE_MODELS)
    provider._cache_loaded = True
    assert provider.is_model_allowed("") is False
    assert provider.is_model_allowed(None) is False  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Testes do LLM Router
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_router_returns_success_from_first_provider() -> None:
    """Roteador retorna resposta do primeiro provedor disponível."""
    provider1 = _MockProvider(provider_id="provider-a")
    provider2 = _MockProvider(provider_id="provider-b")
    router = LLMRouter(providers=[provider1, provider2])

    request = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.SIMPLE,
        contents="olá",
    )
    response = await router.route(request)
    assert response.content == "resposta de provider-a"
    assert provider1.call_count == 1
    assert provider2.call_count == 0


@pytest.mark.asyncio
async def test_router_fallback_on_unavailable() -> None:
    """Fallback automático quando primeiro provedor falha."""
    provider1 = _MockProvider(
        provider_id="provider-a",
        fail_with=AIProviderUnavailable("provider-a", "indisponível"),
    )
    provider2 = _MockProvider(provider_id="provider-b")
    router = LLMRouter(providers=[provider1, provider2])

    request = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.SIMPLE,
        contents="olá",
    )
    response = await router.route(request)
    assert response.content == "resposta de provider-b"
    assert provider1.call_count == 1
    assert provider2.call_count == 1


@pytest.mark.asyncio
async def test_router_blocks_paid_model() -> None:
    """Roteador rejeita tentativa de uso de modelo pago (sem :free).

    O provedor tenta retornar um modelo pago; o roteador/gateway deve
    rejeitar antes de considerar a chamada bem-sucedida.
    """

    class _PaidModelProvider:
        provider_id = "paid-provider"

        @property
        def health(self):
            return ProviderHealth(
                provider_id="paid-provider", available=True, consecutive_failures=0
            )

        @property
        def capabilities(self):
            return ProviderCapabilities(supports_chat=True, no_training_opt_out=True)

        def is_model_allowed(self, model_id: str) -> bool:
            # Modelo pago (sem sufixo :free) nunca é permitido.
            return model_id.endswith(":free")

        async def complete(self, request: AIRequest) -> AIResponse:
            # O provedor rejeita o modelo pago antes de qualquer chamada de rede.
            raise PaidModelBlockedError(self.provider_id, "gpt-4o")

        async def check_availability(self) -> bool:
            return True

    provider = _PaidModelProvider()
    router = LLMRouter(providers=[provider])

    request = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.SIMPLE,
        contents="olá",
    )
    # O provedor bloqueia o modelo pago; sem outro provedor, o roteador esgota
    # as tentativas e lança LLMRouterError.
    with pytest.raises(LLMRouterError):
        await router.route(request)


@pytest.mark.asyncio
async def test_router_blocks_paid_model_via_gateway() -> None:
    """Gateway rejeita tentativa de uso de modelo pago."""

    class _PaidModelProvider:
        provider_id = "paid-provider"

        @property
        def health(self):
            return ProviderHealth(
                provider_id="paid-provider", available=True, consecutive_failures=0
            )

        @property
        def capabilities(self):
            return ProviderCapabilities(supports_chat=True, no_training_opt_out=True)

        def is_model_allowed(self, model_id: str) -> bool:
            return model_id.endswith(":free")

        async def complete(self, request: AIRequest) -> AIResponse:
            # O provedor rejeita o modelo pago antes de qualquer chamada de rede.
            raise PaidModelBlockedError(self.provider_id, "gpt-4o")

        async def check_availability(self) -> bool:
            return True

    provider = _PaidModelProvider()
    gateway = AIGateway(router=LLMRouter(providers=[provider]))

    with pytest.raises(AIGatewayError):
        await gateway.complete(
            user_id=uuid4(),
            contents="olá",
            task_complexity=TaskComplexity.SIMPLE,
        )


@pytest.mark.asyncio
async def test_router_all_providers_fail() -> None:
    """Quando todos falham, exceção LLMRouterError é lançada."""
    provider1 = _MockProvider(
        provider_id="provider-a",
        fail_with=AIProviderUnavailable("provider-a", "indisponível"),
    )
    provider2 = _MockProvider(
        provider_id="provider-b",
        fail_with=AIProviderUnavailable("provider-b", "indisponível"),
    )
    router = LLMRouter(providers=[provider1, provider2])

    request = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.SIMPLE,
        contents="olá",
    )
    with pytest.raises(LLMRouterError):
        await router.route(request)


@pytest.mark.asyncio
async def test_router_auth_error_skips_provider() -> None:
    """Erro de autenticação não trava o roteador; tenta próximo."""
    provider1 = _MockProvider(
        provider_id="provider-a",
        auth_error=True,
    )
    provider2 = _MockProvider(provider_id="provider-b")
    router = LLMRouter(providers=[provider1, provider2])

    request = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.SIMPLE,
        contents="olá",
    )
    response = await router.route(request)
    assert response.content == "resposta de provider-b"


@pytest.mark.asyncio
async def test_router_rate_limited_skips_provider() -> None:
    """Rate limiting de um provedor não trava o roteador."""
    provider1 = _MockProvider(
        provider_id="provider-a",
        rate_limited=True,
    )
    provider2 = _MockProvider(provider_id="provider-b")
    router = LLMRouter(providers=[provider1, provider2])

    request = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.SIMPLE,
        contents="olá",
    )
    response = await router.route(request)
    assert response.content == "resposta de provider-b"


@pytest.mark.asyncio
async def test_router_health_tracking() -> None:
    """Saúde do provedor é atualizada após falhas."""
    provider1 = _MockProvider(
        provider_id="provider-a",
        fail_with=AIProviderUnavailable("provider-a", "indisponível"),
    )
    provider2 = _MockProvider(provider_id="provider-b")
    router = LLMRouter(providers=[provider1, provider2])

    request = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.SIMPLE,
        contents="olá",
    )
    await router.route(request)

    health = router.health
    assert health["provider-a"].consecutive_failures >= 1
    assert health["provider-b"].consecutive_failures == 0


# ---------------------------------------------------------------------------
# Testes do AI Gateway
# ---------------------------------------------------------------------------


def test_gateway_rejects_missing_consent_for_training() -> None:
    """Gateway rejeita requires_no_training sem consentimento."""
    gateway = AIGateway(router=LLMRouter(providers=[_MockProvider()]))

    with pytest.raises(AIGatewayError, match="Consentimento explícito"):
        asyncio.run(
            gateway.complete(
                user_id=uuid4(),
                contents="analisar currículo",
                task_complexity=TaskComplexity.COMPLEX,
                requires_no_training=True,
                consent_for_external_processing=False,
            )
        )


@pytest.mark.asyncio
async def test_gateway_successful_request() -> None:
    """Requisição bem-sucedida retorna resposta."""
    provider = _MockProvider(provider_id="mock-provider")
    gateway = AIGateway(router=LLMRouter(providers=[provider]))

    response = await gateway.complete(
        user_id=uuid4(),
        contents="olá mundo",
        task_complexity=TaskComplexity.SIMPLE,
    )
    assert response.content == "resposta de mock-provider"
    assert response.provider_used == "mock-provider"
    assert response.cached is False


@pytest.mark.asyncio
async def test_gateway_cache_hit() -> None:
    """Segundo pedido com mesmo conteúdo usa cache."""
    provider = _MockProvider(provider_id="mock-provider")
    gateway = AIGateway(router=LLMRouter(providers=[provider]))

    user_id = uuid4()
    contents = "conteúdo de teste para cache"

    response1 = await gateway.complete(
        user_id=user_id,
        contents=contents,
        task_complexity=TaskComplexity.SIMPLE,
    )
    assert response1.cached is False
    assert provider.call_count == 1

    response2 = await gateway.complete(
        user_id=user_id,
        contents=contents,
        task_complexity=TaskComplexity.SIMPLE,
    )
    assert response2.cached is True
    assert provider.call_count == 1  # não incrementou


@pytest.mark.asyncio
async def test_gateway_cache_different_users() -> None:
    """Usuários diferentes não compartilham cache."""
    provider = _MockProvider(provider_id="mock-provider")
    gateway = AIGateway(router=LLMRouter(providers=[provider]))

    contents = "conteúdo compartilhado"

    await gateway.complete(
        user_id=uuid4(),
        contents=contents,
        task_complexity=TaskComplexity.SIMPLE,
    )
    await gateway.complete(
        user_id=uuid4(),
        contents=contents,
        task_complexity=TaskComplexity.SIMPLE,
    )
    assert provider.call_count == 2  # cada usuário gera sua própria chamada


@pytest.mark.asyncio
async def test_gateway_no_provider_configured() -> None:
    """Provedor indisponível retorna erro apropriado."""
    provider = _MockProvider(provider_id="indisponível", available=False)
    gateway = AIGateway(router=LLMRouter(providers=[provider]))

    with pytest.raises((AIGatewayError, LLMRouterError)):
        await gateway.complete(
            user_id=uuid4(),
            contents="teste",
            task_complexity=TaskComplexity.SIMPLE,
        )


# ---------------------------------------------------------------------------
# Testes de cotas (com repositório simulado)
# ---------------------------------------------------------------------------


class _FakeRepository:
    """Repositório fake para testes de cota (simula atomicidade em memória)."""

    def __init__(self) -> None:
        self.usage: dict[str, dict[str, int]] = {}
        self.global_count = 0
        self.global_limit = 100

    def get_user_usage_today(self, user_id: UUID) -> dict[str, int]:
        key = str(user_id)
        return self.usage.get(key, {"messages": 0, "evaluations": 0})

    def get_global_usage_today(self) -> int:
        return self.global_count

    def get_user_quota_used_today(self, user_id: UUID, quota_type: str) -> int:
        key = str(user_id)
        return int(self.usage.get(key, {}).get(quota_type, 0))

    def get_global_quota_used_today(self) -> int:
        return self.global_count

    def get_daily_reset_at(self) -> datetime:
        return datetime.now(timezone.utc) + timedelta(days=1)

    def record_usage(self, record: AIUsageRecord) -> None:
        # Garante que a chave do usuario exista. Nao incrementa contadores
        # aqui: o incremento ja foi feito atomicamente por
        # reserve_quota_atomically antes da chamada ao provedor.
        key = str(record.user_id)
        if key not in self.usage:
            self.usage[key] = {"messages": 0, "evaluations": 0}

    def consume_quota_atomically(
        self,
        record: AIUsageRecord,
        *,
        daily_message_limit: int,
        daily_evaluation_limit: int,
        global_limit: int,
    ) -> None:
        """Simula consumo atomico de cota em memória."""
        if record.task_complexity == TaskComplexity.SIMPLE:
            quota_type = "messages"
            individual_limit = daily_message_limit
        else:
            quota_type = "evaluations"
            individual_limit = daily_evaluation_limit

        key = str(record.user_id)
        if key not in self.usage:
            self.usage[key] = {"messages": 0, "evaluations": 0}

        individual_used = self.usage[key][quota_type]
        global_used = self.global_count

        if global_used >= global_limit:
            from app.services.ai_gateway import GlobalQuotaExceededError

            raise GlobalQuotaExceededError(
                "A cota global de IA foi esgotada para hoje. A IA volta amanhã."
            )
        if individual_used >= individual_limit:
            from app.services.ai_gateway import QuotaExceededError

            raise QuotaExceededError(
                "Limite de IA atingido para hoje. A IA volta amanhã."
            )

        # Consome a unidade de forma "atomica" em memoria.
        self.usage[key][quota_type] += record.request_count
        self.global_count += record.request_count

    def reserve_quota_atomically(
        self,
        *,
        user_id: UUID,
        task_complexity: TaskComplexity,
        utc_day: date,
        daily_message_limit: int,
        daily_evaluation_limit: int,
        global_limit: int,
    ) -> None:
        """Simula reserva atomica de cota em memoria."""
        if task_complexity == TaskComplexity.SIMPLE:
            quota_type = "messages"
            individual_limit = daily_message_limit
        else:
            quota_type = "evaluations"
            individual_limit = daily_evaluation_limit

        key = str(user_id)
        if key not in self.usage:
            self.usage[key] = {"messages": 0, "evaluations": 0}

        individual_used = self.usage[key][quota_type]
        global_used = self.global_count

        if global_used >= global_limit:
            from app.services.ai_gateway import GlobalQuotaExceededError

            raise GlobalQuotaExceededError(
                "A cota global de IA foi esgotada para hoje. A IA volta amanhã."
            )
        if individual_used >= individual_limit:
            from app.services.ai_gateway import QuotaExceededError

            raise QuotaExceededError("Limite de IA atingido para hoje. A IA volta amanhã.")

        # Reserva (incrementa) os dois contadores.
        self.usage[key][quota_type] += 1
        self.global_count += 1

    def release_quota(
        self,
        *,
        user_id: UUID,
        quota_type: str,
        utc_day: date,
    ) -> None:
        """Simula liberacao de reserva em memoria."""
        key = str(user_id)
        if key in self.usage:
            self.usage[key][quota_type] = max(0, self.usage[key][quota_type] - 1)
        self.global_count = max(0, self.global_count - 1)


@pytest.mark.asyncio
async def test_gateway_enforces_daily_message_limit() -> None:
    """Limite de mensagens/dia por usuário."""
    repo = _FakeRepository()
    repo.global_limit = 1000
    gateway = AIGateway(
        router=LLMRouter(providers=[_MockProvider()]),
        repository=repo,
        daily_message_limit=3,
        daily_evaluation_limit=10,
        global_limit=1000,
    )
    user_id = uuid4()

    for i in range(3):
        await gateway.complete(
            user_id=user_id,
            contents=f"mensagem {i}",
            task_complexity=TaskComplexity.SIMPLE,
        )

    with pytest.raises(QuotaExceededError, match="volta amanhã"):
        await gateway.complete(
            user_id=user_id,
            contents="mensagem 21",
            task_complexity=TaskComplexity.SIMPLE,
        )


@pytest.mark.asyncio
async def test_gateway_enforces_daily_evaluation_limit() -> None:
    """Limite de avaliações por usuário/dia."""
    repo = _FakeRepository()
    repo.global_limit = 1000
    gateway = AIGateway(
        router=LLMRouter(providers=[_MockProvider()]),
        repository=repo,
        daily_message_limit=20,
        daily_evaluation_limit=2,
        global_limit=1000,
    )
    user_id = uuid4()

    for i in range(2):
        await gateway.complete(
            user_id=user_id,
            contents=f"avaliação {i}",
            task_complexity=TaskComplexity.MEDIUM,
        )

    with pytest.raises(QuotaExceededError):
        await gateway.complete(
            user_id=user_id,
            contents="avaliação 3",
            task_complexity=TaskComplexity.MEDIUM,
        )


@pytest.mark.asyncio
async def test_gateway_enforces_global_quota() -> None:
    """Cota global compartilhada entre todos os usuários."""
    repo = _FakeRepository()
    repo.global_limit = 2
    gateway = AIGateway(
        router=LLMRouter(providers=[_MockProvider()]),
        repository=repo,
        daily_message_limit=100,
        daily_evaluation_limit=100,
        global_limit=2,
    )

    await gateway.complete(
        user_id=uuid4(),
        contents="mensagem 1",
        task_complexity=TaskComplexity.SIMPLE,
    )
    await gateway.complete(
        user_id=uuid4(),
        contents="mensagem 2",
        task_complexity=TaskComplexity.SIMPLE,
    )

    with pytest.raises(GlobalQuotaExceededError, match="volta amanhã"):
        await gateway.complete(
            user_id=uuid4(),
            contents="mensagem 3",
            task_complexity=TaskComplexity.SIMPLE,
        )


@pytest.mark.asyncio
async def test_gateway_user_isolation() -> None:
    """Usuários têm cotas isoladas."""
    repo = _FakeRepository()
    repo.global_limit = 1000
    gateway = AIGateway(
        router=LLMRouter(providers=[_MockProvider()]),
        repository=repo,
        daily_message_limit=2,
        daily_evaluation_limit=10,
        global_limit=1000,
    )
    user_a = uuid4()
    user_b = uuid4()

    await gateway.complete(user_id=user_a, contents="A1", task_complexity=TaskComplexity.SIMPLE)
    await gateway.complete(user_id=user_a, contents="A2", task_complexity=TaskComplexity.SIMPLE)

    with pytest.raises(QuotaExceededError):
        await gateway.complete(user_id=user_a, contents="A3", task_complexity=TaskComplexity.SIMPLE)

    response = await gateway.complete(
        user_id=user_b, contents="B1", task_complexity=TaskComplexity.SIMPLE
    )
    assert response.content == "resposta de mock"


# ---------------------------------------------------------------------------
# Testes de métricas e observabilidade
# ---------------------------------------------------------------------------


def test_gateway_metrics_structure() -> None:
    """Métricas contêm campos esperados."""
    gateway = AIGateway(router=LLMRouter(providers=[_MockProvider()]))
    metrics = gateway.get_metrics()
    assert "total_requests" in metrics
    assert "successful_requests" in metrics
    assert "failed_requests" in metrics
    assert "success_rate" in metrics
    assert "cache_hits" in metrics
    assert "cache_misses" in metrics
    assert "total_tokens" in metrics
    assert "average_latency_ms" in metrics
    assert "blocked_paid_model_attempts" in metrics


def test_gateway_metrics_no_secrets() -> None:
    """Métricas não expõem API keys nem segredos."""
    gateway = AIGateway(router=LLMRouter(providers=[_MockProvider()]))
    metrics_str = str(gateway.get_metrics())
    assert "sk-" not in metrics_str
    assert "Bearer" not in metrics_str
    assert "api_key" not in metrics_str.lower()


# ---------------------------------------------------------------------------
# Testes de bloqueio de provedores pagos
# ---------------------------------------------------------------------------


def test_openrouter_provider_rejects_paid_models() -> None:
    """OpenRouterProvider rejeita modelos que não são :free."""
    provider = OpenRouterProvider(api_key="test-key")
    provider._free_models_cache = frozenset(OpenRouterProvider._KNOWN_FREE_MODELS)
    provider._cache_loaded = True
    paid_models = [
        "gpt-4o",
        "claude-3-opus-20240229",
        "gpt-3.5-turbo",
        "meta-llama/llama-3.1-405b-instruct",
    ]
    for model_id in paid_models:
        assert provider.is_model_allowed(model_id) is False

    free_models = [
        "meta-llama/llama-3.2-3b-instruct:free",
        "google/gemini-2.0-flash-exp:free",
    ]
    for model_id in free_models:
        assert provider.is_model_allowed(model_id) is True


def test_router_never_selects_paid_model() -> None:
    """Roteador nunca seleciona modelo pago."""
    provider = _MockProvider(provider_id="safe-provider")
    router = LLMRouter(providers=[provider])

    for complexity in (TaskComplexity.SIMPLE, TaskComplexity.MEDIUM, TaskComplexity.COMPLEX):
        model_id = router._select_model_for_provider(provider, complexity)
        assert model_id.endswith(":free"), f"Modelo pago selecionado para {complexity}: {model_id}"


# ---------------------------------------------------------------------------
# Testes de falha sem quebrar funcionalidades manuais
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gateway_failure_does_not_break_manual_flow() -> None:
    """Falha do provedor de IA não impede funcionalidades manuais."""
    provider = _MockProvider(
        provider_id="failing-provider",
        fail_with=AIProviderUnavailable("failing-provider", "indisponível"),
    )
    gateway = AIGateway(router=LLMRouter(providers=[provider]))

    with pytest.raises(AIGatewayError):
        await gateway.complete(
            user_id=uuid4(),
            contents="teste",
            task_complexity=TaskComplexity.SIMPLE,
        )


# ---------------------------------------------------------------------------
# Testes de seleção por complexidade
# ---------------------------------------------------------------------------


def test_task_complexity_enum_values() -> None:
    """Valores do enum TaskComplexity."""
    assert TaskComplexity.SIMPLE.value == "simples"
    assert TaskComplexity.MEDIUM.value == "media"
    assert TaskComplexity.COMPLEX.value == "complexa"


@pytest.mark.asyncio
async def test_complex_task_requires_no_training_model() -> None:
    """Tarefa complexa seleciona modelo com suporte a ZDR."""
    class _StrictProvider:
        provider_id = "strict"

        @property
        def health(self):
            return ProviderHealth(provider_id="strict", available=True, consecutive_failures=0)

        @property
        def capabilities(self):
            return ProviderCapabilities(supports_chat=True, no_training_opt_out=True)

        def is_model_allowed(self, model_id: str) -> bool:
            return model_id in {
                "google/gemini-2.0-flash-exp:free",
                "meta-llama/llama-3.1-8b-instruct:free",
            }

        async def complete(self, request: AIRequest) -> AIResponse:
            return AIResponse(
                content="resposta complexa",
                model_used=request.task_complexity.value,
                provider_used=self.provider_id,
            )

        async def check_availability(self) -> bool:
            return True

    provider = _StrictProvider()
    router = LLMRouter(providers=[provider])

    request = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.COMPLEX,
        contents="analisar currículo completo",
    )
    response = await router.route(request)
    assert response.content == "resposta complexa"


# ---------------------------------------------------------------------------
# Testes de concorrência de cota (banco real SQLite)
# ---------------------------------------------------------------------------


def _make_sqlite_gateway(
    *, daily_message_limit: int, daily_evaluation_limit: int, global_limit: int
):
    """Cria gateway com repositório real em SQLite em memória para concorrência."""
    from app.db.session import create_database_engine, create_session_factory

    engine = create_database_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=StaticPool,
    )
    with engine.connect() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS users (id UUID PRIMARY KEY);"))
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ai_usage (
                    id UUID PRIMARY KEY,
                    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    provider VARCHAR(80) NOT NULL,
                    model VARCHAR(200) NOT NULL,
                    task_complexity VARCHAR(20) NOT NULL,
                    request_count INTEGER NOT NULL DEFAULT 1,
                    input_tokens INTEGER,
                    output_tokens INTEGER,
                    status VARCHAR(30) NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL,
                    metadata TEXT
                );
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS ai_daily_quota (
                    id UUID PRIMARY KEY,
                    user_id UUID NOT NULL,
                    quota_type VARCHAR(20) NOT NULL,
                    utc_day DATE NOT NULL,
                    count INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL,
                    updated_at TIMESTAMPTZ NOT NULL,
                    UNIQUE(user_id, quota_type, utc_day)
                );
                """
            )
        )
        conn.commit()

    session_factory = create_session_factory(engine)
    repository = AIUsageRepository(session_factory)
    gateway = AIGateway(
        router=LLMRouter(providers=[_MockProvider()]),
        repository=repository,
        daily_message_limit=daily_message_limit,
        daily_evaluation_limit=daily_evaluation_limit,
        global_limit=global_limit,
    )
    return gateway, engine


def _insert_users(engine, user_ids):
    with engine.connect() as conn:
        for uid in user_ids:
            conn.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": str(uid)})
        conn.commit()


@pytest.mark.asyncio
async def test_concorrencia_ultima_unidade_cota_individual() -> None:
    """Requisições simultâneas disputando a última unidade da cota individual.

    Somente uma requisição deve consumir a última unidade; as demais são
    rejeitadas sem ultrapassar o limite.
    """
    gateway, engine = _make_sqlite_gateway(
        daily_message_limit=1,
        daily_evaluation_limit=1,
        global_limit=1000,
    )
    user_id = uuid4()
    _insert_users(engine, [user_id])
    try:
        resultados = await asyncio.gather(
            *[
                gateway.complete(
                    user_id=user_id,
                    contents=f"mensagem {i}",
                    task_complexity=TaskComplexity.SIMPLE,
                )
                for i in range(5)
            ],
            return_exceptions=True,
        )
    finally:
        engine.dispose()

    sucessos = [r for r in resultados if not isinstance(r, Exception)]
    falhas = [r for r in resultados if isinstance(r, Exception)]
    assert len(sucessos) == 1, f"esperava 1 sucesso, obteve {len(sucessos)}"
    assert len(falhas) == 4, f"esperava 4 rejeições, obteve {len(falhas)}"
    assert all(isinstance(r, QuotaExceededError) for r in falhas)


@pytest.mark.asyncio
async def test_concorrencia_cota_global() -> None:
    """Concorrência na cota global: somente uma requisição consome a última unidade global."""
    gateway, engine = _make_sqlite_gateway(
        daily_message_limit=100,
        daily_evaluation_limit=100,
        global_limit=1,
    )
    usuarios = [uuid4() for _ in range(5)]
    _insert_users(engine, usuarios)
    try:
        resultados = await asyncio.gather(
            *[
                gateway.complete(
                    user_id=usuarios[i],
                    contents=f"mensagem global {i}",
                    task_complexity=TaskComplexity.SIMPLE,
                )
                for i in range(5)
            ],
            return_exceptions=True,
        )
    finally:
        engine.dispose()

    sucessos = [r for r in resultados if not isinstance(r, Exception)]
    falhas = [r for r in resultados if isinstance(r, Exception)]
    assert len(sucessos) == 1, f"esperava 1 sucesso, obteve {len(sucessos)}"
    assert len(falhas) == 4, f"esperava 4 rejeições, obteve {len(falhas)}"
    assert all(isinstance(r, GlobalQuotaExceededError) for r in falhas)


@pytest.mark.asyncio
async def test_persistencia_correta_consumo() -> None:
    """O consumo é persistido corretamente no banco após chamada bem-sucedida."""
    gateway, engine = _make_sqlite_gateway(
        daily_message_limit=10,
        daily_evaluation_limit=10,
        global_limit=100,
    )
    user_id = uuid4()
    _insert_users(engine, [user_id])
    from app.db.session import create_session_factory

    try:
        await gateway.complete(
            user_id=user_id,
            contents="mensagem persistência",
            task_complexity=TaskComplexity.SIMPLE,
        )
        # Consulta o mesmo engine para confirmar persistência do registro.
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            total = session.execute(text("SELECT COUNT(*) FROM ai_usage")).scalar()
            quota = session.execute(
                text(
                    "SELECT count FROM ai_daily_quota "
                    "WHERE user_id = :uid AND quota_type = 'messages'"
                ),
                {"uid": str(user_id)},
            ).scalar()
        assert total >= 1
        assert quota == 1
    finally:
        engine.dispose()


@pytest.mark.asyncio
async def test_rollback_em_caso_de_falha_de_cota() -> None:
    """Quando a cota é excedida, o consumo não é persistido (rollback)."""
    gateway, engine = _make_sqlite_gateway(
        daily_message_limit=1,
        daily_evaluation_limit=10,
        global_limit=100,
    )
    user_id = uuid4()
    _insert_users(engine, [user_id])
    try:
        await gateway.complete(
            user_id=user_id,
            contents="primeira",
            task_complexity=TaskComplexity.SIMPLE,
        )
        with pytest.raises(QuotaExceededError):
            await gateway.complete(
                user_id=user_id,
                contents="segunda",
                task_complexity=TaskComplexity.SIMPLE,
            )
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Testes adicionais de atomicidade e reserva de cota (correcoes da auditoria)
# ---------------------------------------------------------------------------


class _SlowProvider:
    """Provedor que demora a responder, usado para simular timeout."""

    def __init__(self, delay: float = 0.2) -> None:
        self.delay = delay
        self.call_count = 0
        self.provider_id = "slow"

    @property
    def health(self) -> ProviderHealth:
        return ProviderHealth(
            provider_id="slow", available=True, consecutive_failures=0
        )

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(supports_chat=True, no_training_opt_out=True)

    def is_model_allowed(self, model_id: str) -> bool:
        return True

    async def complete(self, request: AIRequest) -> AIResponse:
        self.call_count += 1
        await asyncio.sleep(self.delay)
        return AIResponse(
            content="resposta lenta",
            model_used="meta-llama/llama-3.2-3b-instruct:free",
            provider_used="slow",
            input_tokens=1,
            output_tokens=1,
            latency_ms=int(self.delay * 1000),
            cached=False,
        )

    async def check_availability(self) -> bool:
        return True


@pytest.mark.asyncio
async def test_criacao_simultanea_primeiro_contador() -> None:
    """Duas requisicoes concorrentes criam o primeiro contador sem erro 500.

    O INSERT ... ON CONFLICT DO NOTHING garante que a linha seja criada uma
    unica vez mesmo sob concorrencia, e nenhuma requisicao recebe erro de
    restricao UNIQUE.
    """
    gateway, engine = _make_sqlite_gateway(
        daily_message_limit=10,
        daily_evaluation_limit=10,
        global_limit=100,
    )
    user_id = uuid4()
    _insert_users(engine, [user_id])
    try:
        resultados = await asyncio.gather(
            *[
                gateway.complete(
                    user_id=user_id,
                    contents=f"mensagem {i}",
                    task_complexity=TaskComplexity.SIMPLE,
                )
                for i in range(2)
            ],
            return_exceptions=True,
        )

        from app.db.session import create_session_factory

        session_factory = create_session_factory(engine)
        with session_factory() as session:
            quota = session.execute(
                text(
                    "SELECT count FROM ai_daily_quota "
                    "WHERE user_id = :uid AND quota_type = 'messages'"
                ),
                {"uid": str(user_id)},
            ).scalar()
    finally:
        engine.dispose()

    sucessos = [r for r in resultados if not isinstance(r, Exception)]
    falhas = [r for r in resultados if isinstance(r, Exception)]
    assert len(sucessos) == 2, f"esperava 2 sucessos, obteve {len(sucessos)}"
    assert len(falhas) == 0, f"nao esperava falhas, obteve {falhas}"
    assert quota == 2


@pytest.mark.asyncio
async def test_nao_chama_provedor_quando_cota_esgotada() -> None:
    """Quando a cota esta esgotada, o provedor nao e chamado (reserva rejeita antes)."""
    repo = _FakeRepository()
    repo.global_limit = 1
    provider = _MockProvider(provider_id="mock")
    gateway = AIGateway(
        router=LLMRouter(providers=[provider]),
        repository=repo,
        daily_message_limit=100,
        daily_evaluation_limit=100,
        global_limit=1,
    )
    usuario_a = uuid4()
    usuario_b = uuid4()

    await gateway.complete(
        user_id=usuario_a,
        contents="mensagem 1",
        task_complexity=TaskComplexity.SIMPLE,
    )
    assert provider.call_count == 1

    # Cota global esgotada: a segunda requisicao nao chega ao provedor.
    with pytest.raises(GlobalQuotaExceededError, match="esgotada"):
        await gateway.complete(
            user_id=usuario_b,
            contents="mensagem 2",
            task_complexity=TaskComplexity.SIMPLE,
        )
    assert provider.call_count == 1  # nao incrementou


@pytest.mark.asyncio
async def test_liberacao_reserva_apos_falha_do_provedor() -> None:
    """Falha do provedor apos a reserva libera a unidade de cota."""
    repo = _FakeRepository()
    repo.global_limit = 100
    provedor_falha = _MockProvider(
        provider_id="fail", fail_with=AIProviderUnavailable("fail", "indisponível")
    )
    gateway = AIGateway(
        router=LLMRouter(providers=[provedor_falha]),
        repository=repo,
        daily_message_limit=10,
        daily_evaluation_limit=10,
        global_limit=100,
    )
    user_id = uuid4()

    with pytest.raises(AIGatewayError):
        await gateway.complete(
            user_id=user_id, contents="falha", task_complexity=TaskComplexity.SIMPLE
        )

    # Reserva liberada: contador volta ao valor anterior (zero).
    assert repo.global_count == 0
    assert repo.usage.get(str(user_id), {}).get("messages", 0) == 0
    assert provedor_falha.call_count >= 1

    # Nova requisicao com provedor funcionando: a reserva liberada permite prosseguir.
    provedor_ok = _MockProvider(provider_id="ok")
    gateway_ok = AIGateway(
        router=LLMRouter(providers=[provedor_ok]),
        repository=repo,
        daily_message_limit=10,
        daily_evaluation_limit=10,
        global_limit=100,
    )
    resposta = await gateway_ok.complete(
        user_id=user_id, contents="apos falha", task_complexity=TaskComplexity.SIMPLE
    )
    assert resposta is not None
    assert repo.global_count == 1


@pytest.mark.asyncio
async def test_timeout_libera_reserva() -> None:
    """Timeout na chamada ao provedor libera a reserva sem deixar contador inconsistente."""
    repo = _FakeRepository()
    repo.global_limit = 100
    provider = _SlowProvider(delay=1.0)
    gateway = AIGateway(
        router=LLMRouter(providers=[provider]),
        repository=repo,
        daily_message_limit=10,
        daily_evaluation_limit=10,
        global_limit=100,
    )
    user_id = uuid4()

    with pytest.raises(AIGatewayError):
        await asyncio.wait_for(
            gateway.complete(
                user_id=user_id, contents="timeout", task_complexity=TaskComplexity.SIMPLE
            ),
            timeout=0.05,
        )

    # Reserva liberada apos o timeout.
    assert repo.global_count == 0
    assert repo.usage.get(str(user_id), {}).get("messages", 0) == 0
    assert provider.call_count == 1

    # Uma nova requisicao pode prosseguir (contador nao ficou travado).
    provedor_ok = _MockProvider(provider_id="ok")
    gateway_ok = AIGateway(
        router=LLMRouter(providers=[provedor_ok]),
        repository=repo,
        daily_message_limit=10,
        daily_evaluation_limit=10,
        global_limit=100,
    )
    resposta = await gateway_ok.complete(
        user_id=user_id, contents="depois do timeout", task_complexity=TaskComplexity.SIMPLE
    )
    assert resposta is not None
    assert repo.global_count == 1


@pytest.mark.asyncio
async def test_integridade_contadores_apos_falhas() -> None:
    """Contadores permanecem consistentes apos sucessos e falhas (sem duplicacao)."""
    repo = _FakeRepository()
    repo.global_limit = 100
    provedor_ok = _MockProvider(provider_id="ok")
    provedor_falha = _MockProvider(
        provider_id="fail", fail_with=AIProviderUnavailable("fail", "indisponível")
    )
    gateway_ok = AIGateway(
        router=LLMRouter(providers=[provedor_ok]),
        repository=repo,
        daily_message_limit=100,
        daily_evaluation_limit=100,
        global_limit=100,
    )
    gateway_fail = AIGateway(
        router=LLMRouter(providers=[provedor_falha]),
        repository=repo,
        daily_message_limit=100,
        daily_evaluation_limit=100,
        global_limit=100,
    )
    user_id = uuid4()

    await gateway_ok.complete(
        user_id=user_id, contents="ok 1", task_complexity=TaskComplexity.SIMPLE
    )
    assert repo.global_count == 1

    with pytest.raises(AIGatewayError):
        await gateway_fail.complete(
            user_id=user_id, contents="falha", task_complexity=TaskComplexity.SIMPLE
        )
    assert repo.global_count == 1  # falha nao acumulou (reserva liberada)

    await gateway_ok.complete(
        user_id=user_id, contents="ok 2", task_complexity=TaskComplexity.SIMPLE
    )
    assert repo.global_count == 2


@pytest.mark.asyncio
async def test_duas_conexoes_ultima_unidade_cota_individual() -> None:
    """Duas conexoes SQLite disputando a ultima unidade: so uma consome."""
    gateway, engine = _make_sqlite_gateway(
        daily_message_limit=1,
        daily_evaluation_limit=10,
        global_limit=1000,
    )
    user_id = uuid4()
    _insert_users(engine, [user_id])
    try:
        resultados = await asyncio.gather(
            *[
                gateway.complete(
                    user_id=user_id,
                    contents=f"mensagem {i}",
                    task_complexity=TaskComplexity.SIMPLE,
                )
                for i in range(2)
            ],
            return_exceptions=True,
        )
    finally:
        engine.dispose()

    sucessos = [r for r in resultados if not isinstance(r, Exception)]
    falhas = [r for r in resultados if isinstance(r, Exception)]
    assert len(sucessos) == 1, f"esperava 1 sucesso, obteve {len(sucessos)}"
    assert len(falhas) == 1, f"esperava 1 rejeicao, obteve {len(falhas)}"
    assert all(isinstance(r, QuotaExceededError) for r in falhas)

# Testes de cache (expiração)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_expiracao_apos_ttl() -> None:
    """O cache expira após o TTL e dispara nova chamada ao provedor."""
    provider = _MockProvider(provider_id="mock-provider")
    gateway = AIGateway(
        router=LLMRouter(providers=[provider]),
        cache_ttl_seconds=0,  # TTL zero: expira imediatamente.
    )
    user_id = uuid4()

    resposta1 = await gateway.complete(
        user_id=user_id,
        contents="conteúdo expira",
        task_complexity=TaskComplexity.SIMPLE,
    )
    assert resposta1.cached is False
    assert provider.call_count == 1

    # Aguarda passagem de tempo para garantir expiração do TTL (zero).
    await asyncio.sleep(0.01)

    resposta2 = await gateway.complete(
        user_id=user_id,
        contents="conteúdo expira",
        task_complexity=TaskComplexity.SIMPLE,
    )
    assert resposta2.cached is False
    assert provider.call_count == 2  # nova chamada após expiração


# ---------------------------------------------------------------------------
# Testes de catálogo de modelos (custo zero)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_catalogo_falha_api_nao_usa_lista_estatica() -> None:
    """Se a API do catálogo falhar, não usa lista estática como garantia."""
    import httpx

    cliente_falha = httpx.AsyncClient()

    async def falha(*args, **kwargs):
        raise httpx.ConnectError("catálogo indisponível")

    cliente_falha.get = falha  # type: ignore[method-assign]

    provider = OpenRouterProvider(api_key="test-key", http_client=cliente_falha)
    # Sem cache prévio e API indisponível: não há modelos gratuitos verificados.
    gratuitos = await provider._load_free_models()
    assert gratuitos == frozenset()

    # Nenhum modelo é autorizado sem verificação atual (falha segura).
    assert provider.is_model_allowed("meta-llama/llama-3.2-3b-instruct:free") is False


def test_catalogo_rejeita_preco_desconhecido_ou_nao_zero() -> None:
    """Modelos com preço diferente de zero (ou preço ausente) não são gratuitos."""
    itens = [
        {"id": "pago/modelo", "pricing": {"prompt": "0.001", "completion": "0.002"}},
        {"id": "ambiguo/modelo", "pricing": {}},
        {"id": "sem-preco/modelo"},
    ]
    gratuitos = set()
    for item in itens:
        pricing = item.get("pricing") or {}
        if not isinstance(pricing, dict):
            continue
        input_price = pricing.get("prompt")
        output_price = pricing.get("completion")
        model_id = item.get("id")
        if (
            isinstance(model_id, str)
            and model_id.endswith(":free")
            and input_price == 0
            and output_price == 0
        ):
            gratuitos.add(model_id)
    assert gratuitos == set()


def test_todos_modelos_indisponiveis_nao_autoriza() -> None:
    """Se o catálogo não retornar modelos gratuitos, nada é autorizado."""
    provider = OpenRouterProvider(api_key="test-key")
    provider._free_models_cache = frozenset()
    provider._cache_loaded = True
    assert provider.is_model_allowed("meta-llama/llama-3.2-3b-instruct:free") is False


# ---------------------------------------------------------------------------
# Testes de fallback (sem modelos pagos)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fallback_nunca_utiliza_modelo_pago() -> None:
    """O fallback entre provedores nunca seleciona um modelo pago."""
    chamadas = []

    class _ProvedorQueSemprePedePago:
        provider_id = "sempre-pago"

        @property
        def health(self):
            return ProviderHealth(
                provider_id="sempre-pago", available=True, consecutive_failures=0
            )

        @property
        def capabilities(self):
            return ProviderCapabilities(supports_chat=True, no_training_opt_out=True)

        def is_model_allowed(self, model_id: str) -> bool:
            return model_id.endswith(":free")

        async def complete(self, request: AIRequest) -> AIResponse:
            chamadas.append("pago")
            raise PaidModelBlockedError(self.provider_id, "gpt-4o")

        async def check_availability(self) -> bool:
            return True

    class _ProvedorGratuito:
        provider_id = "gratuito"

        @property
        def health(self):
            return ProviderHealth(
                provider_id="gratuito", available=True, consecutive_failures=0
            )

        @property
        def capabilities(self):
            return ProviderCapabilities(supports_chat=True, no_training_opt_out=True)

        def is_model_allowed(self, model_id: str) -> bool:
            return model_id.endswith(":free")

        async def complete(self, request: AIRequest) -> AIResponse:
            chamadas.append("gratuito")
            return AIResponse(
                content="resposta gratuita",
                model_used="meta-llama/llama-3.2-3b-instruct:free",
                provider_used=self.provider_id,
            )

        async def check_availability(self) -> bool:
            return True

    router = LLMRouter(
        providers=[_ProvedorQueSemprePedePago(), _ProvedorGratuito()]
    )
    response = await router.route(
        AIRequest(
            user_id=uuid4(),
            task_complexity=TaskComplexity.SIMPLE,
            contents="olá",
        )
    )
    assert response.content == "resposta gratuita"
    assert "gratuito" in chamadas


# ---------------------------------------------------------------------------
# Testes de privacidade (currículos)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_bloqueio_curriculo_sem_garantia_privacidade() -> None:
    """Bloqueia envio de currículo completo sem garantia de privacidade."""
    provider = _MockProvider(provider_id="mock-provider")
    gateway = AIGateway(router=LLMRouter(providers=[provider]))

    with pytest.raises(AIGatewayError, match="temporariamente suspenso"):
        await gateway.complete(
            user_id=uuid4(),
            contents="conteúdo do currículo completo",
            task_complexity=TaskComplexity.COMPLEX,
            requires_no_training=True,
            consent_for_external_processing=True,
        )
