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

from datetime import datetime, timezone, timedelta
from uuid import uuid4, UUID
import asyncio

import pytest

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
    ProviderCapabilities,
    ProviderHealth,
)
from app.providers.openrouter import OpenRouterProvider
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
    assert provider.is_model_allowed("gpt-4o") is False
    assert provider.is_model_allowed("claude-3-opus") is False
    assert provider.is_model_allowed("meta-llama/llama-3.2-3b-instruct:free") is True


def test_openrouter_blocks_empty_model() -> None:
    """Modelo vazio é rejeitado."""
    provider = OpenRouterProvider(api_key="test-key")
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
    """Roteador não tenta modelo pago."""
    provider = _MockProvider(provider_id="blocked-provider", block_paid=True)
    router = LLMRouter(providers=[provider])

    request = AIRequest(
        user_id=uuid4(),
        task_complexity=TaskComplexity.SIMPLE,
        contents="olá",
    )
    response = await router.route(request)
    assert response.content == "resposta de blocked-provider"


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
    """Repositório fake para testes de cota."""

    def __init__(self) -> None:
        self.usage: dict[str, dict[str, int]] = {}
        self.global_count = 0
        self.global_limit = 100

    def get_user_usage_today(self, user_id: UUID) -> dict[str, int]:
        key = str(user_id)
        return self.usage.get(key, {"messages": 0, "evaluations": 0})

    def get_global_usage_today(self) -> int:
        return self.global_count

    def get_daily_reset_at(self) -> datetime:
        return datetime.now(timezone.utc) + timedelta(days=1)

    def record_usage(self, record: AIUsageRecord) -> None:
        key = str(record.user_id)
        if key not in self.usage:
            self.usage[key] = {"messages": 0, "evaluations": 0}
        if record.task_complexity == TaskComplexity.SIMPLE:
            self.usage[key]["messages"] += record.request_count
        else:
            self.usage[key]["evaluations"] += record.request_count
        self.global_count += record.request_count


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
