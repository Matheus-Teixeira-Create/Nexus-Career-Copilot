"""Modelos de domínio para aprovações de ações e autonomia do agente (Issue #60)."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import UUID, uuid4


class ApprovalValidationError(ValueError):
    """Indica dados inválidos em aprovação ou configuração de autonomia."""


class ApprovalStatus(str, Enum):
    """Estados consistentes de uma solicitação de aprovação."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXECUTED = "executed"


class SensitiveActionType(str, Enum):
    """Ações externas ou sensíveis que exigem consentimento explícito."""

    APPLICATION_SUBMISSION = "application_submission"
    DOCUMENT_SHARING = "document_sharing"
    EXTERNAL_MESSAGE = "external_message"
    AI_EXTERNAL_PROCESSING = "ai_external_processing"


# Regra de segurança obrigatória: estas ações NUNCA podem dispensar aprovação.
MANDATORY_APPROVAL_ACTIONS: frozenset[SensitiveActionType] = frozenset({
    SensitiveActionType.APPLICATION_SUBMISSION,
    SensitiveActionType.DOCUMENT_SHARING,
    SensitiveActionType.EXTERNAL_MESSAGE,
    SensitiveActionType.AI_EXTERNAL_PROCESSING,
})


ALLOWED_APPROVAL_TRANSITIONS: dict[ApprovalStatus, frozenset[ApprovalStatus]] = {
    ApprovalStatus.PENDING: frozenset({ApprovalStatus.APPROVED, ApprovalStatus.REJECTED}),
    ApprovalStatus.APPROVED: frozenset({ApprovalStatus.EXECUTED}),
    ApprovalStatus.REJECTED: frozenset(),
    ApprovalStatus.EXECUTED: frozenset(),
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def sanitize_action_metadata(metadata: dict[str, Any] | None) -> dict[str, Any]:
    """Permite apenas metadados técnicos curtos sem dados pessoais ou segredos."""
    if not metadata:
        return {}
    if not isinstance(metadata, dict):
        raise ApprovalValidationError("metadata deve ser um objeto JSON.")
    allowed_keys = frozenset({
        "vacancy_id",
        "draft_id",
        "application_id",
        "document_id",
        "platform",
        "target_label",
        "reason_code",
    })
    cleaned: dict[str, Any] = {}
    for key, value in metadata.items():
        if key not in allowed_keys:
            continue
        if value is None or isinstance(value, (bool, int)):
            cleaned[key] = value
        elif isinstance(value, str):
            cleaned[key] = value.strip()[:160]
    return cleaned


@dataclass(frozen=True, slots=True)
class ActionApproval:
    """Solicitação auditável de aprovação para uma ação externa sensível."""

    id: UUID
    user_id: UUID
    action_type: SensitiveActionType
    summary: str
    status: ApprovalStatus = ApprovalStatus.PENDING
    idempotency_key: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    decision_note: str | None = None
    decided_by_user_id: UUID | None = None
    decided_at: datetime | None = None
    executed_at: datetime | None = None
    version: int = 1
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, UUID) or not isinstance(self.id, UUID):
            raise ApprovalValidationError("IDs devem ser UUID válidos.")
        object.__setattr__(self, "action_type", SensitiveActionType(self.action_type))
        object.__setattr__(self, "status", ApprovalStatus(self.status))
        summary = (self.summary or "").strip()
        if not summary:
            raise ApprovalValidationError("summary é obrigatório.")
        object.__setattr__(self, "summary", summary[:240])
        if self.idempotency_key is not None:
            key = self.idempotency_key.strip()
            object.__setattr__(self, "idempotency_key", key[:160] if key else None)
        if self.decision_note is not None:
            note = self.decision_note.strip()
            object.__setattr__(self, "decision_note", note[:300] if note else None)
        object.__setattr__(self, "metadata", sanitize_action_metadata(self.metadata))

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "action_type": self.action_type.value,
            "status": self.status.value,
            "summary": self.summary,
            "metadata": dict(self.metadata),
            "decision_note": self.decision_note,
            "decided_by_user_id": (
                str(self.decided_by_user_id) if self.decided_by_user_id else None
            ),
            "decided_at": self.decided_at.isoformat() if self.decided_at else None,
            "executed_at": self.executed_at.isoformat() if self.executed_at else None,
            "version": self.version,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class AutonomyConfig:
    """Configuração de autonomia do agente por usuário.

    Apenas ações internas seguras e reversíveis podem ser automatizadas.
    Ações externas sensíveis permanecem bloqueadas sem aprovação explícita.
    """

    user_id: UUID
    auto_job_search: bool = False
    auto_compatibility_analysis: bool = True
    auto_draft_preparation: bool = False
    require_approval_for_external_actions: bool = True
    id: UUID = field(default_factory=uuid4)
    version: int = 1
    created_at: datetime = field(default_factory=_utc_now)
    updated_at: datetime = field(default_factory=_utc_now)

    def __post_init__(self) -> None:
        if not isinstance(self.user_id, UUID):
            raise ApprovalValidationError("user_id deve ser UUID.")
        # Garante invariante de segurança independentemente da entrada.
        if not self.require_approval_for_external_actions:
            raise ApprovalValidationError(
                "Ações externas sensíveis exigem aprovação explícita obrigatória."
            )
