"""AI Gateway: interface única de comunicação com IA.

O gateway é o ponto central de todas as chamadas de IA do Nexus. Ele:
- Expõe uma interface única para geração de texto.
- Seleciona automaticamente o modelo com base na complexidade da tarefa.
- Aplica fallback automático entre provedores gratuitos.
- Controla cotas individuais e globais com isolamento entre usuários.
- Implementa cache inteligente de respostas (apenas hash, nunca conteúdo).
- Rastreia tokens, latência e disponibilidade para observabilidade.
- Impõe custo zero: bloqueia modelos e provedores pagos tecnicamente.
- Protege privacidade: currículos completos só vão a provedores sem treinamento.
"""

from __future__ import annotations

import hashlib
import logging
import time
from typing import Any
import uuid

from app.models.ai_usage import (
    AIRequest,
    AIResponse,
    AIUsageRecord,
    QuotaStatus,
    TaskComplexity,
)
from app.providers.ai_provider import (
    AIProviderAuthError,
    AIProviderError,
    AIProviderRateLimited,
    AIProviderUnavailable,
    PaidModelBlockedError,
)
from app.repositories.ai_usage_repository import AIUsageRepository
from app.services.llm_router import LLMRouter, LLMRouterError

_logger = logging.getLogger(__name__)

DEFAULT_DAILY_MESSAGE_LIMIT = 20
DEFAULT_DAILY_EVALUATION_LIMIT = 1
DEFAULT_GLOBAL_LIMIT = 100
_CACHE_TTL_SECONDS = 3600


class AIGatewayError(Exception):
    pass


class QuotaExceededError(AIGatewayError):
    pass


class GlobalQuotaExceededError(AIGatewayError):
    pass


class AIProviderNotConfiguredError(AIGatewayError):
    pass


class _CacheEntry:
    def __init__(self, value: AIResponse, ttl_seconds: int) -> None:
        self.value = value
        self._expires_at = time.time() + ttl_seconds

    @property
    def is_expired(self) -> bool:
        return time.time() > self._expires_at


class AIGateway:
    def __init__(
        self,
        router: LLMRouter,
        repository: AIUsageRepository | None = None,
        *,
        daily_message_limit: int = DEFAULT_DAILY_MESSAGE_LIMIT,
        daily_evaluation_limit: int = DEFAULT_DAILY_EVALUATION_LIMIT,
        global_limit: int = DEFAULT_GLOBAL_LIMIT,
        cache_ttl_seconds: int = _CACHE_TTL_SECONDS,
        enable_cache: bool = True,
    ) -> None:
        self._router = router
        self._repository = repository
        self._daily_message_limit = daily_message_limit
        self._daily_evaluation_limit = daily_evaluation_limit
        self._global_limit = global_limit
        self._cache_ttl_seconds = cache_ttl_seconds
        self._enable_cache = enable_cache
        self._cache: dict[str, _CacheEntry] = {}
        self._metrics: dict[str, Any] = {
            "total_requests": 0,
            "successful_requests": 0,
            "failed_requests": 0,
            "cache_hits": 0,
            "cache_misses": 0,
            "total_input_tokens": 0,
            "total_output_tokens": 0,
            "total_latency_ms": 0,
            "provider_errors": {},
            "blocked_paid_model_attempts": 0,
        }

    # ------------------------------------------------------------------
    # Interface principal
    # ------------------------------------------------------------------

    async def complete(
        self,
        user_id: uuid.UUID,
        contents: str,
        *,
        task_complexity: TaskComplexity = TaskComplexity.SIMPLE,
        requires_no_training: bool = False,
        consent_for_external_processing: bool = False,
        max_tokens: int | None = None,
        temperature: float | None = None,
        use_cache: bool = True,
    ) -> AIResponse:
        if requires_no_training and not consent_for_external_processing:
            raise AIGatewayError(
                "Consentimento explícito é obrigatório para envio a provedor externo."
            )

        # Regra obrigatória de privacidade: enquanto não houver evidência
        # suficiente de que o processamento de currículos atenda aos
        # requisitos de privacidade do projeto, bloquear o envio de
        # currículos completos (requires_no_training=True). O cabeçalho ZDR
        # é um cabeçalho de melhor-esforço e NÃO é garantia contratual de
        # ausência de treinamento; o consentimento explícito, por si só,
        # não substitui essa garantia.
        if requires_no_training:
            raise AIGatewayError(
                "O envio de currículos completos a provedores externos está "
                "temporariamente suspenso: não há evidência suficiente de que o "
                "processamento atenda aos requisitos de privacidade do projeto "
                "(o cabeçalho ZDR não é garantia contratual de ausência de "
                "treinamento). O consentimento explícito, por si só, não "
                "substitui essa garantia."
            )

        await self._check_quotas(user_id, task_complexity)

        cache_key = None
        if self._enable_cache and use_cache:
            cache_key = self._compute_cache_key(
                user_id, contents, task_complexity, requires_no_training
            )
            cached = self._get_from_cache(cache_key)
            if cached is not None:
                self._metrics["cache_hits"] += 1
                _logger.info(
                    "Cache hit (usuario=%s, complexidade=%s).",
                    user_id,
                    task_complexity.value,
                )
                return cached
            self._metrics["cache_misses"] += 1

        request = AIRequest(
            user_id=user_id,
            task_complexity=task_complexity,
            contents=contents,
            requires_no_training=requires_no_training,
            consent_for_external_processing=consent_for_external_processing,
            max_tokens=max_tokens,
            temperature=temperature,
        )

        self._metrics["total_requests"] += 1
        start_ns = time.perf_counter_ns()

        try:
            response = await self._router.route(request)
        except PaidModelBlockedError as error:
            self._metrics["failed_requests"] += 1
            self._metrics["blocked_paid_model_attempts"] += 1
            _logger.warning(
                "Tentativa de modelo pago bloqueada (usuario=%s).",
                user_id,
            )
            raise AIGatewayError(
                "Modelo pago não permitido. O sistema utiliza apenas provedores gratuitos."
            ) from error
        except LLMRouterError as error:
            self._metrics["failed_requests"] += 1
            _logger.error(
                "Falha no roteador LLM (usuario=%s, erro=%s).",
                user_id,
                str(error),
            )
            raise AIGatewayError(
                "Nenhum provedor de IA gratuito disponível no momento."
            ) from error
        except AIProviderAuthError as error:
            self._metrics["failed_requests"] += 1
            self._record_provider_error(error.provider_id, "chave_invalida")
            _logger.error(
                "Falha de autenticação do provedor (provedor=%s).",
                error.provider_id,
            )
            raise AIGatewayError(
                "Provedor de IA indisponível. Tente novamente mais tarde."
            ) from error
        except AIProviderRateLimited as error:
            self._metrics["failed_requests"] += 1
            self._record_provider_error(error.provider_id, "limite_atingido")
            _logger.warning(
                "Rate limiting do provedor (provedor=%s).",
                error.provider_id,
            )
            raise AIGatewayError(
                "Limite do provedor de IA atingido. Tente novamente mais tarde."
            ) from error
        except AIProviderUnavailable as error:
            self._metrics["failed_requests"] += 1
            self._record_provider_error(error.provider_id, "indisponível")
            _logger.warning(
                "Provedor indisponível (provedor=%s).",
                error.provider_id,
            )
            raise AIGatewayError(
                "Provedor de IA indisponível. Tente novamente mais tarde."
            ) from error
        except AIProviderError as error:
            self._metrics["failed_requests"] += 1
            self._record_provider_error(error.provider_id, error.code)
            _logger.error(
                "Erro do provedor (provedor=%s, código=%s).",
                error.provider_id,
                error.code,
            )
            raise AIGatewayError(
                "Erro ao processar requisição de IA. Tente novamente mais tarde."
            ) from error

        latency_ms = int((time.perf_counter_ns() - start_ns) / 1_000_000)
        if self._repository is not None:
            record = AIUsageRecord(
                user_id=user_id,
                provider=response.provider_used,
                model=response.model_used,
                task_complexity=task_complexity,
                input_tokens=response.input_tokens,
                output_tokens=response.output_tokens,
                status="sucesso",
                metadata={
                    "latency_ms": latency_ms,
                    "cached": False,
                },
            )
            try:
                self._repository.consume_quota_atomically(
                    record,
                    daily_message_limit=self._daily_message_limit,
                    daily_evaluation_limit=self._daily_evaluation_limit,
                    global_limit=self._global_limit,
                )
            except (QuotaExceededError, GlobalQuotaExceededError):
                # Cota excedida no momento da gravacao atomica: nao contabiliza
                # o sucesso e propaga o erro de cota ao chamador.
                raise
            except Exception as error:  # noqa: BLE001
                _logger.warning(
                    "Falha ao registrar uso de IA (usuario=%s, tipo=%s).",
                    user_id,
                    type(error).__name__,
                )

        self._metrics["successful_requests"] += 1
        if response.input_tokens is not None:
            self._metrics["total_input_tokens"] += response.input_tokens
        if response.output_tokens is not None:
            self._metrics["total_output_tokens"] += response.output_tokens
        self._metrics["total_latency_ms"] += latency_ms

        if cache_key is not None and self._enable_cache:
            self._put_in_cache(cache_key, response)

        _logger.info(
            "Requisição IA concluída (usuario=%s, provedor=%s, modelo=%s, "
            "tokens_in=%s, tokens_out=%s, latency_ms=%s).",
            user_id,
            response.provider_used,
            response.model_used,
            response.input_tokens,
            response.output_tokens,
            latency_ms,
        )

        return response

    # ------------------------------------------------------------------
    # Cotas
    # ------------------------------------------------------------------

    async def _check_quotas(
        self,
        user_id: uuid.UUID,
        task_complexity: TaskComplexity,
    ) -> None:
        if self._repository is None:
            return

        usage = {
            "messages": self._repository.get_user_quota_used_today(
                user_id, "messages"
            ),
            "evaluations": self._repository.get_user_quota_used_today(
                user_id, "evaluations"
            ),
        }
        global_usage = self._repository.get_global_quota_used_today()

        if global_usage >= self._global_limit:
            _logger.warning(
                "Cota global excedida (uso=%d, limite=%d).",
                global_usage,
                self._global_limit,
            )
            raise GlobalQuotaExceededError(
                "A cota global de IA foi esgotada para hoje. A IA volta amanhã."
            )

        if task_complexity == TaskComplexity.SIMPLE:
            if usage["messages"] >= self._daily_message_limit:
                _logger.warning(
                    "Cota de mensagens excedida (usuario=%s, uso=%d, limite=%d).",
                    user_id,
                    usage["messages"],
                    self._daily_message_limit,
                )
                raise QuotaExceededError(
                    "Limite de mensagens de chat atingido para hoje. A IA volta amanhã."
                )
        elif task_complexity in (TaskComplexity.MEDIUM, TaskComplexity.COMPLEX):
            if usage["evaluations"] >= self._daily_evaluation_limit:
                _logger.warning(
                    "Cota de avaliações excedida (usuario=%s, uso=%d, limite=%d).",
                    user_id,
                    usage["evaluations"],
                    self._daily_evaluation_limit,
                )
                raise QuotaExceededError(
                    "Limite de avaliações atingido para hoje. A IA volta amanhã."
                )

    # ------------------------------------------------------------------
    # Quota status
    # ------------------------------------------------------------------

    def get_quota_status(self, user_id: uuid.UUID) -> QuotaStatus | None:
        if self._repository is None:
            return None
        usage = {
            "messages": self._repository.get_user_quota_used_today(
                user_id, "messages"
            ),
            "evaluations": self._repository.get_user_quota_used_today(
                user_id, "evaluations"
            ),
        }
        global_usage = self._repository.get_global_quota_used_today()
        reset_at = self._repository.get_daily_reset_at()
        return QuotaStatus(
            user_id=user_id,
            daily_messages_used=usage["messages"],
            daily_messages_limit=self._daily_message_limit,
            daily_evaluations_used=usage["evaluations"],
            daily_evaluations_limit=self._daily_evaluation_limit,
            global_used=global_usage,
            global_limit=self._global_limit,
            remaining_messages=max(0, self._daily_message_limit - usage["messages"]),
            remaining_evaluations=max(
                0, self._daily_evaluation_limit - usage["evaluations"]
            ),
            is_available=global_usage < self._global_limit,
            reset_at=reset_at,
        )

    # ------------------------------------------------------------------
    # Cache
    # ------------------------------------------------------------------

    def _compute_cache_key(
        self,
        user_id: uuid.UUID,
        contents: str,
        task_complexity: TaskComplexity,
        requires_no_training: bool,
    ) -> str:
        material = f"{user_id}:{contents}:{task_complexity.value}:{requires_no_training}"
        return hashlib.sha256(material.encode("utf-8")).hexdigest()

    def _get_from_cache(self, cache_key: str) -> AIResponse | None:
        entry = self._cache.get(cache_key)
        if entry is None or entry.is_expired:
            self._cache.pop(cache_key, None)
            return None
        response = entry.value
        return AIResponse(
            content=response.content,
            model_used=response.model_used,
            provider_used=response.provider_used,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            latency_ms=response.latency_ms,
            cached=True,
        )

    def _put_in_cache(self, cache_key: str, response: AIResponse) -> None:
        self._cache[cache_key] = _CacheEntry(response, self._cache_ttl_seconds)
        if len(self._cache) > 10_000:
            expired = [k for k, v in self._cache.items() if v.is_expired]
            for k in expired:
                self._cache.pop(k, None)

    # ------------------------------------------------------------------
    # Métricas e observabilidade
    # ------------------------------------------------------------------

    def get_metrics(self) -> dict[str, Any]:
        total = self._metrics["total_requests"]
        success = self._metrics["successful_requests"]
        return {
            "total_requests": total,
            "successful_requests": success,
            "failed_requests": self._metrics["failed_requests"],
            "success_rate": round(success / total * 100, 2) if total else 0.0,
            "cache_hits": self._metrics["cache_hits"],
            "cache_misses": self._metrics["cache_misses"],
            "cache_hit_rate": round(
                self._metrics["cache_hits"]
                / max(1, self._metrics["cache_hits"] + self._metrics["cache_misses"])
                * 100,
                2,
            ),
            "total_input_tokens": self._metrics["total_input_tokens"],
            "total_output_tokens": self._metrics["total_output_tokens"],
            "total_tokens": self._metrics["total_input_tokens"]
            + self._metrics["total_output_tokens"],
            "average_latency_ms": round(
                self._metrics["total_latency_ms"] / max(1, success), 2
            ),
            "provider_errors": dict(self._metrics["provider_errors"]),
            "blocked_paid_model_attempts": self._metrics[
                "blocked_paid_model_attempts"
            ],
            "router_health": self._router.health,
        }

    def _record_provider_error(self, provider_id: str, code: str) -> None:
        key = f"{provider_id}:{code}"
        self._metrics["provider_errors"][key] = (
            self._metrics["provider_errors"].get(key, 0) + 1
        )

    async def close(self) -> None:
        pass
