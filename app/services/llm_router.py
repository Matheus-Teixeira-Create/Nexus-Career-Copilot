"""Free LLM Router: seleção automática, fallback e rotação entre provedores gratuitos.

O roteador:
- Seleciona o modelo com base na complexidade da tarefa.
- Aplica fallback automático entre modelos e provedores quando um falha.
- Rotaciona entre modelos disponíveis para evitar concentração de uso.
- Bloqueia tecnicamente qualquer tentativa de uso de modelo pago.
- Rastreia a saúde de cada provedor (falhas consecutivas, disponibilidade).
"""

from __future__ import annotations

from collections.abc import Sequence
import logging
import time

from app.models.ai_usage import AIRequest, AIResponse, TaskComplexity
from app.providers.ai_provider import (
    AIProvider,
    AIProviderAuthError,
    AIProviderError,
    AIProviderRateLimited,
    AIProviderUnavailable,
    PaidModelBlockedError,
    ProviderHealth,
)

_logger = logging.getLogger(__name__)

_BACKOFF_BASE_SECONDS = 1.0
_BACKOFF_MAX_SECONDS = 30.0
_MAX_PROVIDER_ATTEMPTS = 3


class LLMRouterError(Exception):
    """Falha do roteador LLM após esgotar todos os provedores/modelos.

    Preserva a exceção original como ``cause`` para que o adaptador possa
    distinguir erros permanentes (ex.: modelo pago, auth inválida) de
    erros transitórios (ex.: rate limiting, provedor indisponível).
    """

    def __init__(self, message: str, cause: BaseException | None = None) -> None:
        super().__init__(message)
        self.cause = cause


class LLMRouter:
    """Roteador de modelos de IA gratuitos com fallback e rotação."""

    def __init__(
        self,
        providers: Sequence[AIProvider],
        *,
        max_attempts: int = _MAX_PROVIDER_ATTEMPTS,
        backoff_base: float = _BACKOFF_BASE_SECONDS,
        backoff_max: float = _BACKOFF_MAX_SECONDS,
    ) -> None:
        if not providers:
            raise ValueError("Pelo menos um provedor é obrigatório.")
        self._providers: list[AIProvider] = list(providers)
        self._max_attempts = max_attempts
        self._backoff_base = backoff_base
        self._backoff_max = backoff_max
        self._provider_index = 0
        self._provider_health: dict[str, ProviderHealth] = {
            p.provider_id: p.health for p in self._providers
        }

    @property
    def providers(self) -> tuple[str, ...]:
        return tuple(p.provider_id for p in self._providers)

    @property
    def health(self) -> dict[str, ProviderHealth]:
        return dict(self._provider_health)

    async def check_all_availability(self) -> dict[str, bool]:
        results: dict[str, bool] = {}
        for provider in self._providers:
            try:
                available = await provider.check_availability()
                results[provider.provider_id] = available
                self._provider_health[provider.provider_id] = provider.health
            except Exception as error:  # noqa: BLE001
                results[provider.provider_id] = False
                self._provider_health[provider.provider_id] = ProviderHealth(
                    provider_id=provider.provider_id,
                    available=False,
                    last_error=type(error).__name__,
                    consecutive_failures=1,
                )
        return results

    def _next_provider_index(self) -> int:
        index = self._provider_index
        self._provider_index = (self._provider_index + 1) % len(self._providers)
        return index

    def _sorted_providers(self) -> list[AIProvider]:
        return sorted(
            self._providers,
            key=lambda p: (
                self._provider_health.get(p.provider_id, p.health).consecutive_failures,
                p.provider_id,
            ),
        )

    def _calculate_backoff(self, attempt: int) -> float:
        delay = self._backoff_base * (2 ** (attempt - 1))
        return min(delay, self._backoff_max)

    async def route(
        self,
        request: AIRequest,
    ) -> AIResponse:
        last_error: str | None = None
        last_error_exc: BaseException | None = None
        attempted_models: list[str] = []

        # Popula o cache de modelos gratuitos de cada provedor (consulta ao
        # catálogo oficial) antes de selecionar modelos, para que
        # is_model_allowed valide com base em dados reais de preço zero e não
        # apenas no sufixo ``:free``.
        for provider in self._providers:
            try:
                await provider.check_availability()
            except Exception:  # noqa: BLE001
                # Provedor indisponível na verificação inicial; será tratado
                # como falha durante o roteamento.
                pass

        ordered_providers = self._sorted_providers()

        for attempt in range(1, self._max_attempts + 1):
            for provider in ordered_providers:
                provider_id = provider.provider_id
                health = self._provider_health.get(
                    provider_id, provider.health
                )

                if health.consecutive_failures >= 3 and not health.available:
                    continue

                try:
                    model_id = self._select_model_for_provider(
                        provider, request.task_complexity
                    )
                    attempted_models.append(model_id)

                    if not provider.is_model_allowed(model_id):
                        raise PaidModelBlockedError(provider_id, model_id)

                    response = await provider.complete(request)

                    self._provider_health[provider_id] = provider.health
                    _logger.info(
                        "Requisição IA atendida (provedor=%s, modelo=%s, complexidade=%s).",
                        provider_id,
                        model_id,
                        request.task_complexity.value,
                    )
                    return response

                except PaidModelBlockedError as error:
                    _logger.warning(
                        "Modelo pago bloqueado (provedor=%s, modelo=%s).",
                        provider_id,
                        getattr(error, "model_id", model_id),
                    )
                    self._record_provider_failure(provider_id, "modelo_pago_bloqueado")
                    last_error = str(error)
                    last_error_exc = error
                    continue

                except AIProviderAuthError as error:
                    _logger.warning(
                        "Falha de autenticação (provedor=%s, tipo=%s).",
                        provider_id,
                        type(error).__name__,
                    )
                    self._record_provider_failure(provider_id, "chave_invalida")
                    last_error = str(error)
                    last_error_exc = error
                    continue

                except AIProviderRateLimited as error:
                    _logger.warning(
                        "Rate limiting do provedor (provedor=%s, tipo=%s).",
                        provider_id,
                        type(error).__name__,
                    )
                    self._record_provider_failure(provider_id, "limite_atingido")
                    last_error = str(error)
                    last_error_exc = error
                    continue

                except AIProviderUnavailable as error:
                    _logger.warning(
                        "Provedor indisponível (provedor=%s, tipo=%s).",
                        provider_id,
                        type(error).__name__,
                    )
                    self._record_provider_failure(provider_id, "indisponível")
                    last_error = str(error)
                    last_error_exc = error
                    continue

                except AIProviderError as error:
                    _logger.warning(
                        "Erro do provedor (provedor=%s, código=%s).",
                        provider_id,
                        error.code,
                    )
                    self._record_provider_failure(provider_id, error.code)
                    last_error = str(error)
                    last_error_exc = error
                    continue

            if attempt < self._max_attempts:
                backoff = self._calculate_backoff(attempt)
                _logger.info(
                    "Tentativa %d/%d falhou; aguardando %.1fs antes da próxima.",
                    attempt,
                    self._max_attempts,
                    backoff,
                )
                import asyncio

                await asyncio.sleep(backoff)

        raise LLMRouterError(
            f"Todos os provedores/esgotados após {self._max_attempts} tentativas. "
            f"Modelos tentados: {attempted_models}. Último erro: {last_error}",
            cause=last_error_exc,
        )

    def _select_model_for_provider(
        self,
        provider: AIProvider,
        complexity: TaskComplexity,
    ) -> str:
        if complexity == TaskComplexity.COMPLEX:
            preferred = (
                "google/gemini-2.0-flash-exp:free",
                "meta-llama/llama-3.1-8b-instruct:free",
            )
        elif complexity == TaskComplexity.MEDIUM:
            preferred = (
                "meta-llama/llama-3.1-8b-instruct:free",
                "google/gemini-2.0-flash-exp:free",
            )
        else:
            preferred = (
                "meta-llama/llama-3.2-3b-instruct:free",
                "meta-llama/llama-3.1-8b-instruct:free",
            )

        for model_id in preferred:
            if provider.is_model_allowed(model_id):
                return model_id

        raise AIProviderError(
            provider.provider_id, "nenhum_modelo_permitido_para_complexidade"
        )

    def _record_provider_failure(self, provider_id: str, error_type: str) -> None:
        current = self._provider_health.get(provider_id)
        if current is None:
            current = ProviderHealth(
                provider_id=provider_id,
                available=False,
                consecutive_failures=0,
            )
        self._provider_health[provider_id] = ProviderHealth(
            provider_id=provider_id,
            available=current.available,
            last_error=error_type,
            last_check=time.time(),
            consecutive_failures=current.consecutive_failures + 1,
        )
