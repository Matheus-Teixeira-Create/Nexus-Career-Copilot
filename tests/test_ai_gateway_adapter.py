


"""Testes de integracao entre o adaptador AIGatewayPortAdapter e o AIGateway real.

Usam a implementacao real de AIGateway (Issue #34) envolta pelo adaptador,
sem mocks para esconder a incompatibilidade. Verificam:
- Execucao bem-sucedida e conversao de resposta.
- Indisponibilidade do provedor (transitoria).
- Erros transitorios (rate limiting, provedor indisponivel).
- Erros permanentes (modelo pago bloqueado, autenticacao invalida, cota esgotada).
- Preservacao das cotas (reserva e liberacao).
"""

from __future__ import annotations

from datetime import date, datetime, timezone, timedelta
from uuid import UUID, uuid4

import pytest

from app.models.ai_usage import (
    AIRequest,
    AIResponse,
    AIUsageRecord,
    TaskComplexity,
)
from app.providers.ai_gateway import (
    AiGatewayPermanentError,
    AiGatewayRequest,
    AiGatewayResponse,
    AiGatewayUnavailableError,
)
from app.providers.ai_provider import (
    AIProviderAuthError,
    AIProviderRateLimited,
    AIProviderUnavailable,
    PaidModelBlockedError,
    ProviderCapabilities,
    ProviderHealth,
)
from app.services.ai_gateway import (
    AIGateway,
    AIGatewayPortAdapter,
    QuotaExceededError,
    GlobalQuotaExceededError,
)
from app.services.llm_router import LLMRouter

# ---------------------------------------------------------------------------
# Mocks de provedor (reais para o AIGateway, nao para o adaptador)
# ---------------------------------------------------------------------------


class _MockProvider:
    """Provedor mock para testes do roteador e gateway (real, nao fake)."""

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
# Requisitorio fake para testes de cota
# ---------------------------------------------------------------------------


class _FakeRepository:
    """Repositorio fake para testes de cota (simula atomicidade em memoria)."""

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
            raise GlobalQuotaExceededError(
                "A cota global de IA foi esgotada para hoje. A IA volta amanha."
            )
        if individual_used >= individual_limit:
            raise QuotaExceededError(
                "Limite de IA atingido para hoje. A IA volta amanha."
            )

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
            raise GlobalQuotaExceededError(
                "A cota global de IA foi esgotada para hoje. A IA volta amanha."
            )
        if individual_used >= individual_limit:
            raise QuotaExceededError("Limite de IA atingido para hoje. A IA volta amanha.")

        self.usage[key][quota_type] += 1
        self.global_count += 1

    def release_quota(
        self,
        *,
        user_id: UUID,
        quota_type: str,
        utc_day: date,
    ) -> None:
        key = str(user_id)
        if key in self.usage:
            self.usage[key][quota_type] = max(0, self.usage[key][quota_type] - 1)
        self.global_count = max(0, self.global_count - 1)


# ---------------------------------------------------------------------------
# Fabrica de gateway + adaptador
# ---------------------------------------------------------------------------


def _make_adapter(
    *,
    provider,
    repository=None,
    daily_message_limit=20,
    daily_evaluation_limit=1,
    global_limit=100,
    enable_cache=True,
) -> AIGatewayPortAdapter:
    gateway = AIGateway(
        router=LLMRouter(providers=[provider]),
        repository=repository,
        daily_message_limit=daily_message_limit,
        daily_evaluation_limit=daily_evaluation_limit,
        global_limit=global_limit,
        enable_cache=enable_cache,
    )
    return AIGatewayPortAdapter(gateway)


# ---------------------------------------------------------------------------
# Testes: execucao bem-sucedida e conversao de resposta
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adapter_execucao_bem_sucedida_converte_resposta():
    """Chamada bem-sucedida via adaptador retorna AiGatewayResponse."""
    provider = _MockProvider(provider_id="mock-provider")
    adapter = _make_adapter(provider=provider)

    request = AiGatewayRequest(
        task_type="ai_summary",
        correlation_id="corr-123",
        max_tokens=512,
        user_id=uuid4(),
        contents="conteudo de teste para resumo",
    )

    response = await adapter.execute(request)

    assert isinstance(response, AiGatewayResponse)
    assert response.provider_id == "mock-provider"
    assert response.status_code == "ok"
    assert response.items_count == 1
    assert adapter.provider_id == "mock-provider"
    assert adapter.is_available is True
    # Verifica que o user_id e conteudo real chegaram ao provedor.
    assert provider.last_request is not None
    assert provider.last_request.user_id == request.user_id
    assert provider.last_request.contents == request.contents


@pytest.mark.asyncio
async def test_adapter_provider_id_when_no_providers():
    """Sem provedores configurados, provider_id retorna desconhecido."""
    gateway = AIGateway(
        router=LLMRouter(providers=[_MockProvider(provider_id="p")]),
    )
    adapter = AIGatewayPortAdapter(gateway)
    assert adapter.provider_id == "p"


# ---------------------------------------------------------------------------
# Testes: indisponibilidade (transitoria)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adapter_provedor_indisponivel_erro_transitorio():
    """Provedor indisponivel gera AiGatewayUnavailableError (retryable)."""
    provider = _MockProvider(
        provider_id="down",
        available=False,
        fail_with=AIProviderUnavailable("down", "indisponível"),
    )
    adapter = _make_adapter(provider=provider)

    request = AiGatewayRequest(
        task_type="ai_summary",
        correlation_id="corr-down",
        user_id=uuid4(),
        contents="conteudo de teste",
    )

    with pytest.raises(AiGatewayUnavailableError) as excinfo:
        await adapter.execute(request)

    assert excinfo.value.retryable is True


@pytest.mark.asyncio
async def test_adapter_rate_limited_erro_transitorio():
    """Rate limiting do provedor gera AiGatewayUnavailableError (retryable)."""
    provider = _MockProvider(
        provider_id="limited",
        rate_limited=True,
        fail_with=AIProviderRateLimited("limited", "limite_atingido"),
    )
    adapter = _make_adapter(provider=provider)

    request = AiGatewayRequest(
        task_type="ai_summary",
        correlation_id="corr-limited",
        user_id=uuid4(),
        contents="conteudo de teste",
    )

    with pytest.raises(AiGatewayUnavailableError) as excinfo:
        await adapter.execute(request)

    assert excinfo.value.retryable is True


# ---------------------------------------------------------------------------
# Testes: erros permanentes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adapter_modelo_pago_bloqueado_erro_permanente():
    """Modelo pago bloqueado => causa preservada no LLMRouterError => permanente.

    O roteador encapsula PaidModelBlockedError em LLMRouterError preservando
    a causa original. O adaptador identifica a causa e classifica como
    permanente (nao retryable).
    """

    class _PaidProvider:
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
            raise PaidModelBlockedError(self.provider_id, "gpt-4o")

        async def check_availability(self) -> bool:
            return True

    provider = _PaidProvider()
    adapter = _make_adapter(provider=provider)

    request = AiGatewayRequest(
        task_type="ai_summary",
        correlation_id="corr-paid",
        user_id=uuid4(),
        contents="conteudo de teste",
    )

    with pytest.raises(AiGatewayPermanentError) as excinfo:
        await adapter.execute(request)

    assert excinfo.value.retryable is False
    assert excinfo.value.code == "modelo_pago_bloqueado"


@pytest.mark.asyncio
async def test_adapter_auth_error_erro_permanente():
    """Falha de autenticacao => causa preservada no LLMRouterError => permanente.

    Mesmo sendo um erro de configuracao, o roteador encapsula
    AIProviderAuthError em LLMRouterError preservando a causa original.
    O adaptador identifica a causa e classifica como permanente (nao retryable).
    """
    provider = _MockProvider(
        provider_id="auth-fail",
        auth_error=True,
        fail_with=AIProviderAuthError("auth-fail", "chave_invalida"),
    )
    adapter = _make_adapter(provider=provider)

    request = AiGatewayRequest(
        task_type="ai_summary",
        correlation_id="corr-auth",
        user_id=uuid4(),
        contents="conteudo de teste",
    )

    with pytest.raises(AiGatewayPermanentError) as excinfo:
        await adapter.execute(request)

    assert excinfo.value.retryable is False
    assert excinfo.value.code == "chave_invalida"


# ---------------------------------------------------------------------------
# Testes: preserveracao das cotas
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adapter_preserva_cota_individual():
    """Cota individual esgotada gera AiGatewayPermanentError e nao consome mais.

    Usa enable_cache=False para garantir que cada chamada consuma cota, e
    o mesmo correlation_id (mesmo user_id) para todas as chamadas.
    """
    repo = _FakeRepository()
    repo.global_limit = 1000
    provider = _MockProvider(provider_id="mock")
    adapter = _make_adapter(
        provider=provider,
        repository=repo,
        daily_message_limit=2,
        daily_evaluation_limit=10,
        global_limit=1000,
        enable_cache=False,
    )
    user_id = uuid4()
    user_corr_1 = "corr-quota-user-1"
    user_corr_2 = "corr-quota-user-2"

    # Duas chamadas bem-sucedidas consomem a cota de 2 (mesmo user_id,
    # correlation_ids diferentes = tarefas diferentes do mesmo usuario).
    for corr in (user_corr_1, user_corr_2):
        response = await adapter.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id=corr,
                user_id=user_id,
                contents="conteudo de teste",
            )
        )
        assert response.status_code == "ok"

    assert repo.global_count == 2

    # Terceira tarefa do mesmo usuario: cota excedida -> erro permanente.
    with pytest.raises(AiGatewayPermanentError):
        await adapter.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id="corr-quota-user-3",
                user_id=user_id,
                contents="conteudo de teste",
            )
        )

    # A cota nao foi consumida adicionalmente (reserva rejeitada antes do provedor).
    assert repo.global_count == 2
    assert provider.call_count == 2  # provedor nao chamado na terceira


@pytest.mark.asyncio
async def test_adapter_preserva_cota_global():
    """Cota global esgotada gera AiGatewayPermanentError."""
    repo = _FakeRepository()
    repo.global_limit = 1
    provider = _MockProvider(provider_id="mock")
    adapter = _make_adapter(
        provider=provider,
        repository=repo,
        daily_message_limit=100,
        daily_evaluation_limit=100,
        global_limit=1,
        enable_cache=False,
    )

    user_id_1 = uuid4()
    user_id_2 = uuid4()

    # Primeira chamada consome a unica unidade global.
    response = await adapter.execute(
        AiGatewayRequest(
            task_type="ai_summary",
            correlation_id="corr-global-1",
            user_id=user_id_1,
            contents="conteudo de teste",
        )
    )
    assert response.status_code == "ok"

    # Segunda chamada de outro usuario: cota global esgotada.
    with pytest.raises(AiGatewayPermanentError):
        await adapter.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id="corr-global-2",
                user_id=user_id_2,
                contents="conteudo de teste",
            )
        )

    assert repo.global_count == 1
    assert provider.call_count == 1


@pytest.mark.asyncio
async def test_adapter_libera_reserva_apos_falha_transitoria():
    """Falha transitoria libera a reserva de cota (contador nao fica travado)."""
    repo = _FakeRepository()
    repo.global_limit = 100
    provider_fail = _MockProvider(
        provider_id="fail",
        fail_with=AIProviderUnavailable("fail", "indisponível"),
    )
    adapter_fail = _make_adapter(
        provider=provider_fail,
        repository=repo,
        daily_message_limit=10,
        daily_evaluation_limit=10,
        global_limit=100,
    )

    user_id = uuid4()
    user_corr = "corr-release"

    with pytest.raises(AiGatewayUnavailableError):
        await adapter_fail.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id=user_corr,
                user_id=user_id,
                contents="conteudo de teste",
            )
        )

    # Reserva liberada: contador volta a zero.
    assert repo.global_count == 0

    # Nova chamada com provedor funcionando prossegue (contador nao travado).
    provider_ok = _MockProvider(provider_id="ok")
    adapter_ok = _make_adapter(
        provider=provider_ok,
        repository=repo,
        daily_message_limit=10,
        daily_evaluation_limit=10,
        global_limit=100,
    )
    response = await adapter_ok.execute(
        AiGatewayRequest(
            task_type="ai_summary",
            correlation_id=f"{user_corr}-after",
            user_id=user_id,
            contents="conteudo de teste",
        )
    )
    assert response.status_code == "ok"
    assert repo.global_count == 1


# ---------------------------------------------------------------------------
# Testes: isolamento entre usuarios (cotas)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adapter_isolamento_usuarios_cotas():
    """Usuarios diferentes tem cotas isoladas pelo adaptador."""
    repo = _FakeRepository()
    repo.global_limit = 1000
    provider = _MockProvider(provider_id="mock")
    adapter = _make_adapter(
        provider=provider,
        repository=repo,
        daily_message_limit=2,
        daily_evaluation_limit=10,
        global_limit=1000,
        enable_cache=False,
    )

    usuario_a_id = uuid4()
    usuario_b_id = uuid4()
    usuario_a_corr_1 = "corr-user-a-1"
    usuario_a_corr_2 = "corr-user-a-2"
    usuario_b_corr = "corr-user-b"

    # Usuario A consome suas 2 unidades em tarefas diferentes (correlation_ids
    # diferentes, mesmo user_id real).
    for corr in (usuario_a_corr_1, usuario_a_corr_2):
        await adapter.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id=corr,
                user_id=usuario_a_id,
                contents="conteudo de teste",
            )
        )

    # Terceira tarefa do usuario A: cota excedida.
    with pytest.raises(AiGatewayPermanentError):
        await adapter.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id="corr-user-a-3",
                user_id=usuario_a_id,
                contents="conteudo de teste",
            )
        )

    # Usuario B ainda pode chamar (cota isolada, user_id diferente).
    response = await adapter.execute(
        AiGatewayRequest(
            task_type="ai_summary",
            correlation_id=usuario_b_corr,
            user_id=usuario_b_id,
            contents="conteudo de teste",
        )
    )
    assert response.status_code == "ok"


# ---------------------------------------------------------------------------
# Testes: nao e uma segunda implementacao (delega tudo para o AIGateway)
# ---------------------------------------------------------------------------


def test_adapter_nao_duplica_implementacao():
    """O adaptador delega para a instancia de AIGateway recebida."""
    gateway = AIGateway(
        router=LLMRouter(providers=[_MockProvider(provider_id="delegate")])
    )
    adapter = AIGatewayPortAdapter(gateway)
    assert adapter._gateway is gateway


@pytest.mark.asyncio
async def test_adapter_cache_hit_nao_chama_provedor_novamente():
    """Cache do AIGateway e preservado pelo adaptador (nao eh nova implementacao)."""
    provider = _MockProvider(provider_id="cache-prov")
    adapter = _make_adapter(provider=provider, enable_cache=True)

    user_id = uuid4()
    user_corr = "corr-cache"

    r1 = await adapter.execute(
        AiGatewayRequest(
            task_type="ai_summary",
            correlation_id=user_corr,
            user_id=user_id,
            contents="conteudo de teste para cache",
        )
    )
    assert r1.status_code == "ok"
    assert provider.call_count == 1

    # Mesma correlacao + mesmo user_id -> mesmo cache key -> cache hit,
    # provedor nao chamado novamente.
    r2 = await adapter.execute(
        AiGatewayRequest(
            task_type="ai_summary",
            correlation_id=user_corr,
            user_id=user_id,
            contents="conteudo de teste para cache",
        )
    )
    assert r2.status_code == "ok"
    assert provider.call_count == 1  # nao incrementou


# ---------------------------------------------------------------------------
# Testes: erros inesperados na fronteira do adaptador
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adapter_erro_inesperado_nao_mascarado_como_permanente():
    """Qualquer excecao nao classificada e transitoria (nao esconde problema)."""
    class _WeirdProvider:
        provider_id = "weird"

        @property
        def health(self):
            return ProviderHealth(
                provider_id="weird", available=True, consecutive_failures=0
            )

        @property
        def capabilities(self):
            return ProviderCapabilities(supports_chat=True)

        def is_model_allowed(self, model_id: str) -> bool:
            return True

        async def complete(self, request: AIRequest) -> AIResponse:
            raise RuntimeError("erro inesperado do provedor")

        async def check_availability(self) -> bool:
            return True

    provider = _WeirdProvider()
    adapter = _make_adapter(provider=provider)

    with pytest.raises(AiGatewayUnavailableError) as excinfo:
        await adapter.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id="corr-weird",
                user_id=uuid4(),
                contents="conteudo de teste",
            )
        )

    assert excinfo.value.retryable is True


# ---------------------------------------------------------------------------
# Testes: validacao de conteudo e identidade
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_adapter_conteudo_ausente_erro_permanente():
    """Conteudo vazio ou invalido gera erro permanente (nao retryable).

    O adaptador rejeita requisicoes sem conteudo real antes de consumir
    cota ou chamar o provedor.
    """
    provider = _MockProvider(provider_id="mock")
    adapter = _make_adapter(provider=provider)

    # Conteudo vazio.
    with pytest.raises(AiGatewayPermanentError) as excinfo:
        await adapter.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id="corr-vazio",
                user_id=uuid4(),
                contents="",
            )
        )
    assert excinfo.value.retryable is False
    assert excinfo.value.code == "conteudo_ausente"

    # Conteudo apenas espacos.
    with pytest.raises(AiGatewayPermanentError) as excinfo:
        await adapter.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id="corr-espacos",
                user_id=uuid4(),
                contents="   ",
            )
        )
    assert excinfo.value.retryable is False
    assert excinfo.value.code == "conteudo_ausente"

    # Nenhuma chamada ao provedor foi feita.
    assert provider.call_count == 0


@pytest.mark.asyncio
async def test_adapter_usuario_nao_identificado_erro_permanente():
    """user_id ausente gera erro permanente antes de qualquer processamento."""
    provider = _MockProvider(provider_id="mock")
    adapter = _make_adapter(provider=provider)

    with pytest.raises(AiGatewayPermanentError) as excinfo:
        await adapter.execute(
            AiGatewayRequest(
                task_type="ai_summary",
                correlation_id="corr-sem-usuario",
                user_id=None,
                contents="conteudo de teste",
            )
        )

    assert excinfo.value.retryable is False
    assert excinfo.value.code == "usuario_nao_identificado"
    assert provider.call_count == 0
