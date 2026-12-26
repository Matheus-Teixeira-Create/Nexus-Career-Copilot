"""Contrato de integração entre o Agent Orchestrator e o AI Gateway (#34).

A Issue #34 (AI Gateway) ainda não está mesclada na branch principal. Este
contrato define uma porta mínima e gratuita para que o orquestrador possa
integrar o gateway assim que ele estiver disponível, sem duplicar sua
implementação e garantindo que falhas do provedor de IA sejam tratadas com
segurança (retryable vs permanente) e sem gravar prompts ou dados pessoais.
"""

import uuid
from dataclasses import dataclass
from typing import Protocol


class AiGatewayError(RuntimeError):
    """Erro base de comunicação com o provedor de IA."""

    def __init__(self, code: str = "ai_provider_error", *, retryable: bool = True) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class AiGatewayUnavailableError(AiGatewayError):
    """Falha transitória ou indisponibilidade temporária do provedor de IA."""

    def __init__(self, code: str = "ai_provider_unavailable") -> None:
        super().__init__(code, retryable=True)


class AiGatewayPermanentError(AiGatewayError):
    """Falha permanente (ex.: provedor não configurado ou requisição inválida)."""

    def __init__(self, code: str = "ai_provider_not_configured") -> None:
        super().__init__(code, retryable=False)


@dataclass(frozen=True, slots=True)
class AiGatewayRequest:
    """Solicitação técnica enviada ao AI Gateway sem persistência de conteúdo.

    ``user_id`` é a identidade real do usuário, usada para isolamento de cota.
    Nunca deve ser sintetizada a partir de correlation_id.
    ``contents`` é o conteúdo real da tarefa a ser processado pelo Gateway.
    """

    task_type: str
    correlation_id: str
    max_tokens: int = 512
    user_id: uuid.UUID | None = None
    contents: str = ""


@dataclass(frozen=True, slots=True)
class AiGatewayResponse:
    """Resposta técnica resumida do AI Gateway (sem expor segredos)."""

    provider_id: str
    status_code: str = "ok"
    items_count: int = 1


class AiGatewayPort(Protocol):
    """Interface implementada pelo AI Gateway (#34) ou por fakes em testes."""

    @property
    def provider_id(self) -> str:
        """Identificador do provedor ativo."""

    @property
    def is_available(self) -> bool:
        """Indica se há ao menos um provedor gratuito configurado e disponível."""

    async def execute(self, request: AiGatewayRequest) -> AiGatewayResponse:
        """Executa uma chamada controlada à IA e devolve apenas metadados seguros."""
