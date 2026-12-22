"""Interface e exceções para provedores de IA do gateway.

Contrato desacoplado: cada adaptador de provedor implementa esta interface.
O gateway impõe custo zero — provedores pagos ou modelos de preço ambíguo
são rejeitados antes de qualquer chamada de rede.
"""

from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from app.models.ai_usage import AIRequest, AIResponse


class AIProviderError(Exception):
    """Falha de integração com provedor de IA."""

    def __init__(self, provider_id: str, code: str = "provider_error") -> None:
        super().__init__(code)
        self.provider_id = provider_id
        self.code = code


class AIProviderUnavailable(AIProviderError):
    """O provedor está temporariamente indisponível."""


class AIProviderRateLimited(AIProviderError):
    """O provedor atingiu o limite de taxa."""


class AIProviderAuthError(AIProviderError):
    """Falha de autenticação com o provedor (chave inválida)."""


class AIProviderContractError(AIProviderError):
    """A resposta não pôde ser validada ou normalizada pelo adaptador."""


class PaidModelBlockedError(AIProviderError):
    """Tentativa de uso de modelo pago ou de preço não verificável."""

    def __init__(self, provider_id: str, model_id: str) -> None:
        super().__init__(
            provider_id,
            "modelo_pago_bloqueado",
        )
        self.model_id = model_id


@dataclass(frozen=True, slots=True)
class ProviderHealth:
    """Status de saúde de um provedor."""

    provider_id: str
    available: bool
    last_error: str | None = None
    last_check: float | None = None
    consecutive_failures: int = 0


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """Capacidades declaradas de um provedor de IA."""

    supports_chat: bool = True
    supports_completion: bool = True
    supports_embedding: bool = False
    no_training_opt_out: bool = False
    max_context_tokens: int | None = None
    requests_per_minute: int | None = None
    notes: tuple[str, ...] = ()


@runtime_checkable
class AIProvider(Protocol):
    """Porta para um provedor de IA gratuito.

    Implementações NÃO devem:
    - Chamar modelos pagos.
    - Fazer fallback para provedores pagos.
    - Enviar API keys em logs ou mensagens de erro.
    - Retornar conteúdo do usuário em exceções.
    """

    @property
    def provider_id(self) -> str: ...

    @property
    def capabilities(self) -> ProviderCapabilities: ...

    @property
    def health(self) -> ProviderHealth: ...

    def is_model_allowed(self, model_id: str) -> bool:
        """Retorna True somente se o modelo é gratuito e verificável."""

    async def complete(self, request: AIRequest) -> AIResponse:
        """Executa uma conclusão de IA e retorna a resposta normalizada."""

    async def check_availability(self) -> bool:
        """Verifica se o provedor está disponível sem consumir cota."""
