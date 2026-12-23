"""Adaptador OpenRouter para o AI Gateway.

Fonte oficial: https://openrouter.ai (consulta em 22/12/2026)

Modelos gratuitos identificados pelo sufixo ``:free`` no model_id.
O OpenRouter expõe a lista de modelos via GET /api/v1/models; modelos com
preço ``0`` para input e output são considerados gratuitos.

Limites conhecidos (sujeitos a alteração pelo provedor, verificar na fonte):
- Rate limits variam por modelo gratuito; o adaptador trata HTTP 429.
- Não há garantia de uptime SLA para modelos gratuitos.

Privacidade:
- O cabeçalho HTTP-Referer e X-OpenRouter-App-Visibility são usados apenas
  para atribuição da aplicação, nunca para enviar dados pessoais.
- O parâmetro X-OpenRouter-ZDR (Zero Data Retention) pode ser enviado
  quando suportado pelo modelo, para solicitar não retenção de dados.
- Conteúdo do usuário nunca é registrado em logs.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
import time
from typing import Any

from httpx import AsyncClient, HTTPStatusError, RequestError, TimeoutException

from app.models.ai_usage import AIRequest, AIResponse, TaskComplexity
from app.providers.ai_provider import (
    AIProviderAuthError,
    AIProviderContractError,
    AIProviderError,
    AIProviderRateLimited,
    AIProviderUnavailable,
    PaidModelBlockedError,
    ProviderCapabilities,
    ProviderHealth,
)

_logger = logging.getLogger(__name__)

_OPENROUTER_BASE = "https://openrouter.ai/api/v1"
_MODELS_ENDPOINT = f"{_OPENROUTER_BASE}/models"
_CHAT_ENDPOINT = f"{_OPENROUTER_BASE}/chat/completions"
_TIMEOUT_SECONDS = 30

_PROVIDER_ID = "openrouter"

_KNOWN_FREE_MODELS: frozenset[str] = frozenset({
    "meta-llama/llama-3.2-3b-instruct:free",
    "meta-llama/llama-3.1-8b-instruct:free",
    "google/gemini-2.0-flash-exp:free",
    "microsoft/phi-4-mini:free",
    "qwen/qwen3-8b:free",
    "deepseek/deepseek-chat:free",
    "mistralai/mistral-7b-instruct:free",
    "nousresearch/hermes-3-llama-3.1-8b:free",
})

_COMPLEX_NO_TRAINING_MODELS: frozenset[str] = frozenset({
    "google/gemini-2.0-flash-exp:free",
    "meta-llama/llama-3.1-8b-instruct:free",
})


class OpenRouterProvider:
    """Adaptador do OpenRouter para modelos gratuitos verificados."""

    provider_id = _PROVIDER_ID

    # Nomes dos modelos gratuitos verificados pelo catálogo oficial.
    # Exposto como atributo de classe para uso em testes e introspecção.
    _KNOWN_FREE_MODELS = _KNOWN_FREE_MODELS

    def __init__(
        self,
        *,
        api_key: str | None = None,
        http_client: AsyncClient | None = None,
        known_free_models: frozenset[str] | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("OpenRouter requer API key configurada.")
        self._api_key = api_key
        self._client = http_client or AsyncClient(timeout=_TIMEOUT_SECONDS)
        self._known_free_models = known_free_models or _KNOWN_FREE_MODELS
        self._free_models_cache: frozenset[str] | None = None
        self._cache_loaded = False
        self._health = ProviderHealth(
            provider_id=self.provider_id,
            available=False,
            consecutive_failures=0,
        )

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_chat=True,
            supports_completion=True,
            supports_embedding=False,
            no_training_opt_out=True,
            max_context_tokens=128_000,
            notes=(
                "Apenas modelos gratuitos (sufixo :free) são permitidos. "
                "ZDR (Zero Data Retention) suportado quando o modelo permite.",
            ),
        )

    @property
    def health(self) -> ProviderHealth:
        return self._health

    def is_model_allowed(self, model_id: str) -> bool:
        """Retorna True somente se o modelo é gratuito e verificável.

        Nao confia exclusivamente no sufixo ``:free``. Exige que o modelo
        esteja confirmado como gratuito (preco zero para input e output) no
        cache populado pela consulta dinamica ao catálogo oficial. Se o cache
        ainda nao foi carregado, nao autoriza (falha segura): a verificacao
        definitiva ocorre antes de qualquer chamada de rede em ``complete()``.
        """
        if not model_id:
            return False
        if not model_id.endswith(":free"):
            return False
        if self._free_models_cache is None:
            return False  # sem verificacao atual, nao autoriza
        return model_id in self._free_models_cache

    async def _load_free_models(self) -> frozenset[str]:
        """Carrega a lista de modelos gratuitos da API do OpenRouter.

        A gratuidade e comprovada dinamicamente pelo preço zero (input e
        output) no catálogo oficial. Nao confia exclusivamente no sufixo
        ``:free``. Se a API estiver indisponível, nao utiliza automaticamente
        a lista estatica como garantia de gratuidade: retorna vazio (falha
        segura), a menos que ja exista cache de consulta anterior bem-sucedida.
        """
        if self._cache_loaded and self._free_models_cache is not None:
            return self._free_models_cache
        try:
            response = await self._client.get(
                _MODELS_ENDPOINT,
                headers=self._auth_headers(),
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, Mapping) or not isinstance(
                data.get("data"), list
            ):
                _logger.warning(
                    "Falha ao listar modelos OpenRouter (resposta inválida)."
                )
                self._free_models_cache = frozenset()
                self._cache_loaded = True
                return self._free_models_cache
            free_models: set[str] = set()
            for item in data["data"]:
                if not isinstance(item, Mapping):
                    continue
                pricing = item.get("pricing") or {}
                if not isinstance(pricing, Mapping):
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
                    free_models.add(model_id)
            self._free_models_cache = frozenset(free_models)
            self._cache_loaded = True
            return self._free_models_cache
        except Exception as error:  # noqa: BLE001
            _logger.warning(
                "Falha ao descobrir modelos gratuitos OpenRouter (tipo=%s).",
                type(error).__name__,
            )
            # Nao utiliza lista estatica como garantia de gratuidade.
            # Se ja havia cache de consulta anterior bem-sucedida, mantem;
            # senao, retorna vazio (falha segura) sem marcar como carregado,
            # permitindo nova tentativa posteriormente.
            if self._free_models_cache is None:
                return frozenset()
            return self._free_models_cache

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://nexus-career-copilot.local",
            "X-OpenRouter-App-Visibility": "hidden",
            "X-OpenRouter-Title": "Nexus Career Copilot",
        }

    async def check_availability(self) -> bool:
        """Verifica disponibilidade sem consumir cota de modelo."""
        try:
            free_models = await self._load_free_models()
            self._health = ProviderHealth(
                provider_id=self.provider_id,
                available=bool(free_models),
                consecutive_failures=0,
            )
            return self._health.available
        except Exception as error:  # noqa: BLE001
            self._health = ProviderHealth(
                provider_id=self.provider_id,
                available=False,
                last_error=type(error).__name__,
                consecutive_failures=self._health.consecutive_failures + 1,
            )
            return False

    async def complete(self, request: AIRequest) -> AIResponse:
        model_id = self._select_model(request.task_complexity)
        if not self.is_model_allowed(model_id):
            raise PaidModelBlockedError(self.provider_id, model_id)

        free_models = await self._load_free_models()
        if model_id not in free_models:
            raise PaidModelBlockedError(self.provider_id, model_id)

        if request.task_complexity == TaskComplexity.COMPLEX:
            if model_id not in _COMPLEX_NO_TRAINING_MODELS:
                raise PaidModelBlockedError(
                    self.provider_id,
                    f"{model_id} (não aprovado para tarefa complexa sem treinamento)",
                )

        headers = self._auth_headers()
        if request.requires_no_training:
            headers["X-OpenRouter-ZDR"] = "true"

        payload: dict[str, Any] = {
            "model": model_id,
            "messages": [
                {"role": "user", "content": request.contents},
            ],
        }
        if request.max_tokens is not None:
            payload["max_tokens"] = request.max_tokens
        if request.temperature is not None:
            payload["temperature"] = request.temperature

        start_ns = time.perf_counter_ns()
        try:
            response = await self._client.post(
                _CHAT_ENDPOINT,
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
        except TimeoutException as error:
            self._record_failure(type(error).__name__)
            raise AIProviderUnavailable(
                self.provider_id, "falha_temporaria"
            ) from error
        except HTTPStatusError as error:
            status = error.response.status_code if error.response is not None else 0
            self._record_failure(f"http_{status}")
            if status in (401, 403):
                raise AIProviderAuthError(
                    self.provider_id, "chave_invalida"
                ) from None
            if status == 429:
                raise AIProviderRateLimited(
                    self.provider_id, "limite_atingido"
                ) from None
            if 500 <= status < 600:
                raise AIProviderUnavailable(
                    self.provider_id, "falha_temporaria"
                ) from None
            raise AIProviderUnavailable(
                self.provider_id, "resposta_invalida"
            ) from None
        except RequestError as error:
            self._record_failure(type(error).__name__)
            raise AIProviderUnavailable(
                self.provider_id, "falha_temporaria"
            ) from error

        try:
            data = response.json()
        except ValueError as error:
            self._record_failure("resposta_invalida")
            raise AIProviderContractError(
                self.provider_id, "resposta_invalida"
            ) from error

        self._record_success()

        try:
            choices = data.get("choices")
            if not isinstance(choices, list) or not choices:
                raise AIProviderContractError(
                    self.provider_id, "sem_escolhas"
                )
            message = choices[0].get("message")
            if not isinstance(message, Mapping):
                raise AIProviderContractError(
                    self.provider_id, "mensagem_invalida"
                )
            content = message.get("content")
            if not isinstance(content, str):
                raise AIProviderContractError(
                    self.provider_id, "conteudo_invalido"
                )

            usage = data.get("usage") or {}
            input_tokens = usage.get("prompt_tokens")
            output_tokens = usage.get("completion_tokens")

            latency_ms = int((time.perf_counter_ns() - start_ns) / 1_000_000)

            return AIResponse(
                content=content,
                model_used=model_id,
                provider_used=self.provider_id,
                input_tokens=(
                    int(input_tokens)
                    if isinstance(input_tokens, (int, float))
                    else None
                ),
                output_tokens=(
                    int(output_tokens)
                    if isinstance(output_tokens, (int, float))
                    else None
                ),
                latency_ms=latency_ms,
                cached=False,
            )
        except AIProviderContractError:
            raise
        except Exception as error:  # noqa: BLE001
            self._record_failure("erro_interno")
            raise AIProviderContractError(
                self.provider_id, "erro_interno"
            ) from error

    def _select_model(self, complexity: TaskComplexity) -> str:
        """Seleciona o modelo gratuito apropriado para a complexidade."""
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
        for model in preferred:
            if self.is_model_allowed(model):
                return model
        for model in sorted(self._known_free_models):
            if self.is_model_allowed(model):
                return model
        raise AIProviderError(
            self.provider_id, "nenhum_modelo_gratuito_disponível"
        )

    def _record_failure(self, error_type: str) -> None:
        self._health = ProviderHealth(
            provider_id=self.provider_id,
            available=self._health.available,
            last_error=error_type,
            last_check=time.time(),
            consecutive_failures=self._health.consecutive_failures + 1,
        )

    def _record_success(self) -> None:
        self._health = ProviderHealth(
            provider_id=self.provider_id,
            available=True,
            last_error=None,
            last_check=time.time(),
            consecutive_failures=0,
        )

    async def close(self) -> None:
        await self._client.aclose()
