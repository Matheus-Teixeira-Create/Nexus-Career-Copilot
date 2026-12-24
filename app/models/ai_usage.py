"""Modelos de domínio para controle de uso do AI Gateway.

Todos os modelos são independentes de persistência e focam em:
- Isolamento entre usuários.
- Rastreamento de consumo (requisições, tokens) sem armazenar conteúdo pessoal.
- Bloqueio técnico de provedores e modelos pagos.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid


class TaskComplexity(str, Enum):
    """Classificação de complexidade da tarefa de IA.

    - simple: chat de critérios, perguntas diretas.
    - medium: avaliação de compatibilidade, preparação de rascunho.
    - complex: análise de currículo completo (requer provedor sem treinamento).
    """

    SIMPLE = "simples"
    MEDIUM = "media"
    COMPLEX = "complexa"


class AIProviderType(str, Enum):
    """Tipos de provedor suportados pelo gateway."""

    OPENROUTER = "openrouter"


@dataclass(frozen=True, slots=True)
class AIModel:
    """Modelo de IA disponível, com garantia de custo zero.

    ``is_free`` deve ser True e verificável na fonte oficial do provedor.
    Modelos pagos ou de preço ambíguo são rejeitados no cadastro.
    """

    provider: str
    model_id: str
    is_free: bool
    context_window: int | None = None
    supports_training_opt_out: bool = False
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.provider or not self.model_id:
            raise ValueError("provider e model_id são obrigatórios.")
        if not self.is_free:
            raise ValueError("Somente modelos gratuitos podem ser cadastrados.")
        object.__setattr__(
            self,
            "provider",
            self.provider.casefold(),
        )
        object.__setattr__(
            self,
            "model_id",
            self.model_id.strip(),
        )


@dataclass(frozen=True, slots=True)
class AIRequest:
    """Requisição de IA submetida ao gateway.

    ``contents`` nunca é registrado em logs nem persistido.
    ``requires_no_training`` exige que o provedor não use o conteúdo para
    treinamento (ex.: envio de currículo completo).
    """

    user_id: uuid.UUID
    task_complexity: TaskComplexity
    contents: str
    requires_no_training: bool = False
    consent_for_external_processing: bool = False
    max_tokens: int | None = None
    temperature: float | None = None

    def __post_init__(self) -> None:
        if not self.contents or not self.contents.strip():
            raise ValueError("contents não pode ficar vazio.")
        if self.requires_no_training and not self.consent_for_external_processing:
            raise ValueError(
                "Consentimento explícito é obrigatório para envio a provedor externo."
            )
        if self.temperature is not None and not (0.0 <= self.temperature <= 2.0):
            raise ValueError("temperature deve estar entre 0.0 e 2.0.")
        if self.max_tokens is not None and self.max_tokens <= 0:
            raise ValueError("max_tokens deve ser positivo.")


@dataclass(frozen=True, slots=True)
class AIResponse:
    """Resposta de IA retornada pelo gateway."""

    content: str
    model_used: str
    provider_used: str
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int | None = None
    cached: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class AIUsageRecord:
    """Registro de consumo de IA, sem conteúdo do usuário.

    Usado para controle de cotas, monitoramento e auditoria.
    """

    user_id: uuid.UUID
    provider: str
    model: str
    task_complexity: TaskComplexity
    id: uuid.UUID = field(default_factory=uuid.uuid4)
    request_count: int = 1
    input_tokens: int | None = None
    output_tokens: int | None = None
    status: str = "sucesso"
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["id"] = str(self.id)
        data["user_id"] = str(self.user_id)
        data["created_at"] = self.created_at.isoformat()
        return data


@dataclass(frozen=True, slots=True)
class QuotaStatus:
    """Status de cota de um usuário."""

    user_id: uuid.UUID
    daily_messages_used: int
    daily_messages_limit: int
    daily_evaluations_used: int
    daily_evaluations_limit: int
    global_used: int
    global_limit: int
    remaining_messages: int
    remaining_evaluations: int
    is_available: bool
    reset_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
