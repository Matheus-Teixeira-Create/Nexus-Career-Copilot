"""Modelos de domínio para feedback e execuções de busca inteligente (Issue #59)."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID


class FeedbackSentiment(str, Enum):
    """Avaliação explícita do usuário sobre uma recomendação de vaga."""

    POSITIVE = "positivo"
    NEGATIVE = "negativo"


class SearchTrigger(str, Enum):
    """Origem da execução da busca inteligente."""

    ON_DEMAND = "sob_demanda"
    DAILY_SCHEDULED = "diaria"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True, slots=True)
class SearchFeedback:
    """Feedback positivo ou negativo isolado por usuário e vaga."""

    id: UUID
    user_id: UUID
    vacancy_id: UUID
    sentiment: FeedbackSentiment
    reason: str | None = None
    company: str | None = None
    work_mode: str | None = None
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if isinstance(self.sentiment, str):
            object.__setattr__(self, "sentiment", FeedbackSentiment(self.sentiment))
        if self.reason is not None:
            cleaned = self.reason.strip()
            object.__setattr__(self, "reason", cleaned[:300] if cleaned else None)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "vacancy_id": str(self.vacancy_id),
            "sentiment": self.sentiment.value,
            "reason": self.reason,
            "company": self.company,
            "work_mode": self.work_mode,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class IntelligentSearchRun:
    """Registro persistente de uma execução de busca inteligente."""

    id: UUID
    user_id: UUID
    trigger: SearchTrigger
    status: str
    provider_ids: tuple[str, ...] = ()
    failures: tuple[dict[str, str], ...] = ()
    total_raw: int = 0
    total_unique: int = 0
    deduplicated_count: int = 0
    items: tuple[dict[str, Any], ...] = ()
    window_key: str | None = None
    started_at: datetime = field(default_factory=_utc_now)
    finished_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if isinstance(self.trigger, str):
            object.__setattr__(self, "trigger", SearchTrigger(self.trigger))
