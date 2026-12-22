"""Modelos de domínio para rascunhos rastreáveis de candidatura."""

from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import Enum
from uuid import UUID, uuid4


class DraftValidationError(ValueError):
    """Dados inválidos em um rascunho de candidatura."""


class DraftItemType(str, Enum):
    RESUME_SECTION = "resume_section"
    COVER_LETTER = "cover_letter"
    ANSWER = "answer"


def _text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise DraftValidationError(f"{field} deve ser um texto não vazio.")
    return value.strip()


@dataclass(frozen=True, slots=True)
class DraftItem:
    item_type: DraftItemType | str
    position: int
    label: str
    content: str
    sources: tuple[str, ...] = ()
    user_edited: bool = False
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        try:
            kind = DraftItemType(self.item_type)
        except (ValueError, TypeError):
            raise DraftValidationError("Tipo de item de rascunho inválido.") from None
        if isinstance(self.position, bool) or not isinstance(
                self.position, int) or self.position < 0:
            raise DraftValidationError("position deve ser um inteiro não negativo.")
        if not isinstance(self.id, UUID):
            raise DraftValidationError("id do item deve ser UUID.")
        if not isinstance(self.user_edited, bool):
            raise DraftValidationError("user_edited deve ser booleano.")
        if not isinstance(self.sources, (list, tuple)) or any(
                not isinstance(s, str) or not s for s in self.sources):
            raise DraftValidationError("sources deve conter caminhos de origem em texto.")
        object.__setattr__(self, "item_type", kind)
        object.__setattr__(self, "label", _text(self.label, "label"))
        object.__setattr__(self, "content", _text(self.content, "content"))
        object.__setattr__(self, "sources", tuple(dict.fromkeys(self.sources)))

    def edited(self, content: str) -> "DraftItem":
        return replace(self, content=content, user_edited=True)


@dataclass(frozen=True, slots=True)
class DraftPending:
    key: str
    description: str
    resolved: bool = False
    id: UUID = field(default_factory=uuid4)

    def __post_init__(self) -> None:
        object.__setattr__(self, "key", _text(self.key, "key"))
        object.__setattr__(self, "description", _text(self.description, "description"))
        if not isinstance(self.resolved, bool) or not isinstance(self.id, UUID):
            raise DraftValidationError("Estado ou id da pendência inválido.")


@dataclass(frozen=True, slots=True)
class ApplicationDraft:
    user_id: UUID
    vacancy_id: UUID
    items: tuple[DraftItem, ...] = ()
    pending: tuple[DraftPending, ...] = ()
    id: UUID = field(default_factory=uuid4)
    version: int = 1
    created_at: datetime | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, UUID) or not isinstance(self.vacancy_id, UUID):
            raise DraftValidationError("user_id e vacancy_id devem ser UUID.")
        if (
            not isinstance(self.id, UUID)
            or isinstance(self.version, bool)
            or not isinstance(self.version, int)
            or self.version < 1
        ):
            raise DraftValidationError("id ou versão de rascunho inválidos.")
        if not isinstance(self.items, (tuple, list)) or any(
                not isinstance(x, DraftItem) for x in self.items):
            raise DraftValidationError("items deve conter itens de rascunho.")
        if not isinstance(self.pending, (tuple, list)) or any(
                not isinstance(x, DraftPending) for x in self.pending):
            raise DraftValidationError("pending deve conter pendências válidas.")
        if len({item.id for item in self.items}) != len(self.items):
            raise DraftValidationError("IDs dos itens não podem se repetir.")
        if len({item.key for item in self.pending}) != len(self.pending):
            raise DraftValidationError("Chaves de pendência não podem se repetir.")
        now = datetime.now(timezone.utc)
        for name in ("created_at", "updated_at"):
            value = getattr(self, name) or now
            if value.tzinfo is None or value.utcoffset() is None:
                raise DraftValidationError(f"{name} deve conter fuso horário.")
            object.__setattr__(self, name, value.astimezone(timezone.utc))
        object.__setattr__(self, "items", tuple(sorted(self.items, key=lambda item: item.position)))
        object.__setattr__(self, "pending", tuple(self.pending))
