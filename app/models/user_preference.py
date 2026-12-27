"""Modelos de domínio para memória de preferências e assistente central (Issue #58)."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from app.models.search_criteria import (
    ALLOWED_CRITERIA_FIELDS,
    LIST_CRITERIA_FIELDS,
    MAX_ITEM_TEXT_LENGTH,
    MAX_LIST_ITEMS,
    MAX_MESSAGE_LENGTH,
    CriteriaValidationError,
    normalize_criterion_value,
)


class PreferencePriority(str, Enum):
    """Prioridade da preferência memorizada."""

    MANDATORY = "obrigatorio"
    FLEXIBLE = "flexivel"


class PreferenceSource(str, Enum):
    """Origem da informação armazenada na memória do usuário."""

    USER_DECLARED = "usuario"
    PROFILE_REUSED = "perfil"
    AI_SUGGESTED = "ia_sugerida"
    CRITERIA_SYNC = "criterios"
    MANUAL_EDIT = "edicao_manual"


class PreferenceStatus(str, Enum):
    """Estado de confirmação da preferência."""

    ACTIVE = "ativo"
    PENDING_CONFIRMATION = "pendente_confirmacao"
    REMOVED = "removido"


ALLOWED_PREFERENCE_CATEGORIES = frozenset(
    set(ALLOWED_CRITERIA_FIELDS)
    | {
        "career_goal",
        "company_culture",
        "industry",
    }
)

LIST_PREFERENCE_CATEGORIES = frozenset(
    set(LIST_CRITERIA_FIELDS)
    | {
        "company_culture",
        "industry",
    }
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_preference_value(category: str, value: Any) -> Any:
    """Valida e normaliza o valor de uma preferência conforme a categoria."""
    if category not in ALLOWED_PREFERENCE_CATEGORIES:
        raise CriteriaValidationError(f"Categoria de preferência não suportada: {category}.")
    if category in ALLOWED_CRITERIA_FIELDS:
        return normalize_criterion_value(category, value)
    if value is None:
        return [] if category in LIST_PREFERENCE_CATEGORIES else None
    if category in LIST_PREFERENCE_CATEGORIES:
        if isinstance(value, str):
            raw_items = [part.strip() for part in value.split(",")]
        elif isinstance(value, (list, tuple)):
            raw_items = []
            for item in value:
                if item is None:
                    continue
                if not isinstance(item, str):
                    raise CriteriaValidationError(f"{category} deve conter apenas textos.")
                raw_items.append(item.strip())
        else:
            raise CriteriaValidationError(f"{category} deve ser uma lista de textos.")
        result: list[str] = []
        seen: set[str] = set()
        for item in raw_items:
            if not item:
                continue
            item = item[:MAX_ITEM_TEXT_LENGTH].strip()
            if item.casefold() not in seen:
                result.append(item)
                seen.add(item.casefold())
            if len(result) >= MAX_LIST_ITEMS:
                break
        return result
    if not isinstance(value, str):
        raise CriteriaValidationError(f"{category} deve ser um texto ou None.")
    text = value.strip()
    if not text:
        return None
    return text[:MAX_ITEM_TEXT_LENGTH].strip()


@dataclass(frozen=True, slots=True)
class UserPreference:
    """Preferência persistente isolada por usuário."""

    id: UUID
    user_id: UUID
    category: str
    value: Any
    priority: PreferencePriority = PreferencePriority.FLEXIBLE
    source: PreferenceSource = PreferenceSource.USER_DECLARED
    status: PreferenceStatus = PreferenceStatus.ACTIVE
    confidence: float = 1.0
    negated: bool = False
    change_history: tuple[dict[str, Any], ...] = ()
    version: int = 1
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if self.category not in ALLOWED_PREFERENCE_CATEGORIES:
            raise CriteriaValidationError(
                f"Categoria de preferência não suportada: {self.category}."
            )
        if isinstance(self.priority, str):
            object.__setattr__(self, "priority", PreferencePriority(self.priority))
        if isinstance(self.source, str):
            object.__setattr__(self, "source", PreferenceSource(self.source))
        if isinstance(self.status, str):
            object.__setattr__(self, "status", PreferenceStatus(self.status))
        if not isinstance(self.negated, bool):
            raise CriteriaValidationError("negated deve ser booleano.")
        conf = float(self.confidence)
        if conf < 0.0 or conf > 1.0:
            raise CriteriaValidationError("confidence deve estar entre 0.0 e 1.0.")
        object.__setattr__(self, "confidence", round(conf, 2))
        object.__setattr__(
            self, "value", normalize_preference_value(self.category, self.value)
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "category": self.category,
            "value": list(self.value) if isinstance(self.value, list) else self.value,
            "priority": self.priority.value,
            "source": self.source.value,
            "status": self.status.value,
            "confidence": self.confidence,
            "negated": self.negated,
            "version": self.version,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class AssistantMessage:
    """Mensagem trocada com o assistente conversacional central."""

    role: str
    content: str
    intent: str | None = None
    id: str = field(default_factory=lambda: str(uuid4()))
    created_at: str = field(default_factory=lambda: _utc_now().isoformat())

    def __post_init__(self) -> None:
        if self.role not in ("user", "assistant"):
            raise CriteriaValidationError("role deve ser 'user' ou 'assistant'.")
        if not isinstance(self.content, str):
            raise CriteriaValidationError("content deve ser um texto.")
        text = self.content.strip()
        if not text:
            raise CriteriaValidationError("content não pode ficar vazio.")
        if len(text) > MAX_MESSAGE_LENGTH:
            raise CriteriaValidationError(
                f"A mensagem excede o limite máximo de {MAX_MESSAGE_LENGTH} caracteres."
            )
        object.__setattr__(self, "content", text)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "role": self.role,
            "content": self.content,
            "intent": self.intent,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AssistantMessage":
        return cls(
            id=str(data.get("id") or uuid4()),
            role=str(data["role"]),
            content=str(data["content"]),
            intent=str(data["intent"]) if data.get("intent") else None,
            created_at=str(data.get("created_at") or _utc_now().isoformat()),
        )


@dataclass(frozen=True, slots=True)
class AssistantContradiction:
    """Conflito detectado entre nova mensagem e memória existente."""

    category: str
    previous_value: str
    new_value: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "category": self.category,
            "previous_value": self.previous_value,
            "new_value": self.new_value,
            "message": self.message,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AssistantContradiction":
        return cls(
            category=str(data["category"]),
            previous_value=str(data.get("previous_value", "")),
            new_value=str(data.get("new_value", "")),
            message=str(data.get("message", "")),
        )


@dataclass(frozen=True, slots=True)
class AssistantQuestion:
    """Pergunta complementar solicitada somente quando necessária."""

    category: str
    question: str
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {
            "category": self.category,
            "question": self.question,
            "reason": self.reason,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AssistantQuestion":
        return cls(
            category=str(data["category"]),
            question=str(data.get("question", "")),
            reason=str(data.get("reason", "")),
        )


@dataclass(frozen=True, slots=True)
class AssistantConversation:
    """Conversa persistente com o assistente central do Nexus."""

    id: UUID
    user_id: UUID
    title: str = "Nova conversa"
    messages: tuple[AssistantMessage, ...] = ()
    summary: str | None = None
    detected_intent: str | None = None
    contradictions: tuple[AssistantContradiction, ...] = ()
    questions: tuple[AssistantQuestion, ...] = ()
    synced_criteria_fields: tuple[str, ...] = ()
    ai_provider_used: str | None = None
    ai_model_used: str | None = None
    version: int = 1
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)
