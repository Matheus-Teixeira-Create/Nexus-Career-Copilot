"""Serviço de aprovações explícitas para ações externas sensíveis (Issue #60)."""

from dataclasses import replace
from datetime import datetime, timezone
import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy.orm import Session

from app.models.approval import (
    ALLOWED_APPROVAL_TRANSITIONS,
    ActionApproval,
    ApprovalStatus,
    SensitiveActionType,
)
from app.repositories.approval_repository import ApprovalRepository


_logger = logging.getLogger(__name__)


class ApprovalTransitionError(ValueError):
    """Transição de estado de aprovação inválida ou duplicada."""


class ApprovalRequiredError(PermissionError):
    """Tentativa de executar ação externa sensível sem aprovação prévia."""


class ApprovalService:
    """Gerencia aprovações auditáveis e impede execuções sem consentimento."""

    def __init__(self, repository: ApprovalRepository | None = None) -> None:
        self._repo = repository or ApprovalRepository()

    def request_approval(
        self,
        session: Session,
        *,
        user_id: UUID,
        action_type: SensitiveActionType,
        summary: str,
        metadata: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[ActionApproval, bool]:
        """Cria solicitação pendente; idempotente quando idempotency_key já existe."""
        if idempotency_key:
            existing = self._repo.get_by_idempotency_key(
                session, user_id, idempotency_key.strip()
            )
            if existing is not None:
                return existing, False

        now = datetime.now(timezone.utc)
        approval = ActionApproval(
            id=uuid4(),
            user_id=user_id,
            action_type=action_type,
            status=ApprovalStatus.PENDING,
            summary=summary,
            metadata=metadata or {},
            idempotency_key=idempotency_key,
            created_at=now,
            updated_at=now,
        )
        saved = self._repo.create(session, approval)
        _logger.info(
            "Aprovação solicitada (usuario=%s, acao=%s, approval_id=%s).",
            user_id,
            saved.action_type.value,
            saved.id,
        )
        return saved, True

    def decide(
        self,
        session: Session,
        *,
        user_id: UUID,
        approval_id: UUID,
        decision: ApprovalStatus,
        note: str | None = None,
    ) -> ActionApproval | None:
        """Aprova ou rejeita uma solicitação pendente pertencente ao usuário."""
        if decision not in (ApprovalStatus.APPROVED, ApprovalStatus.REJECTED):
            raise ApprovalTransitionError("Decisão deve ser 'approved' ou 'rejected'.")

        current = self._repo.get_by_id_for_user(session, user_id, approval_id)
        if current is None:
            return None

        allowed = ALLOWED_APPROVAL_TRANSITIONS.get(current.status, frozenset())
        if decision not in allowed:
            raise ApprovalTransitionError(
                f"Não é possível alterar aprovação de '{current.status.value}' "
                f"para '{decision.value}'."
            )

        now = datetime.now(timezone.utc)
        updated = replace(
            current,
            status=decision,
            decision_note=(note.strip()[:300] if note and note.strip() else None),
            decided_by_user_id=user_id,
            decided_at=now,
            updated_at=now,
        )
        saved = self._repo.save(session, updated, expected_version=current.version)
        _logger.info(
            "Aprovação decidida (usuario=%s, approval_id=%s, status=%s).",
            user_id,
            saved.id,
            saved.status.value,
        )
        return saved

    def assert_and_mark_executed(
        self,
        session: Session,
        *,
        user_id: UUID,
        approval_id: UUID,
        expected_action_type: SensitiveActionType | None = None,
    ) -> ActionApproval:
        """Bloqueia execução sem aprovação explícita e impede execução duplicada."""
        current = self._repo.get_by_id_for_user(session, user_id, approval_id)
        if current is None:
            raise ApprovalRequiredError("Aprovação explícita não encontrada para este usuário.")
        if expected_action_type is not None and current.action_type is not expected_action_type:
            raise ApprovalRequiredError("A aprovação não corresponde à ação solicitada.")
        if current.status is ApprovalStatus.EXECUTED:
            raise ApprovalTransitionError("Esta ação aprovada já foi executada anteriormente.")
        if current.status is not ApprovalStatus.APPROVED:
            raise ApprovalRequiredError(
                f"Ação bloqueada: aprovação está no estado '{current.status.value}'."
            )

        now = datetime.now(timezone.utc)
        updated = replace(
            current,
            status=ApprovalStatus.EXECUTED,
            executed_at=now,
            updated_at=now,
        )
        return self._repo.save(session, updated, expected_version=current.version)

    def list_approvals(
        self,
        session: Session,
        user_id: UUID,
        *,
        status: ApprovalStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ActionApproval]:
        return self._repo.list_by_user(
            session, user_id, status=status, limit=limit, offset=offset
        )

    def get_approval(
        self, session: Session, user_id: UUID, approval_id: UUID
    ) -> ActionApproval | None:
        return self._repo.get_by_id_for_user(session, user_id, approval_id)
