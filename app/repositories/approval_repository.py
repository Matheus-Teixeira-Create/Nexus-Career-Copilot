"""Persistência de aprovações e autonomia do agente, isoladas por usuário (Issue #60)."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.db.models import ActionApprovalORM, AutonomyConfigORM
from app.models.approval import (
    ActionApproval,
    ApprovalStatus,
    AutonomyConfig,
    SensitiveActionType,
)


class ApprovalRepository:
    """Persistência das solicitações de aprovação de ações externas sensíveis."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório para aprovações.")

    def create(self, session: Session, approval: ActionApproval) -> ActionApproval:
        self._validate_user_id(approval.user_id)
        row = ActionApprovalORM(
            id=approval.id,
            user_id=approval.user_id,
            action_type=approval.action_type.value,
            status=approval.status.value,
            summary=approval.summary,
            idempotency_key=approval.idempotency_key,
            metadata_json=dict(approval.metadata),
            decision_note=approval.decision_note,
            decided_by_user_id=approval.decided_by_user_id,
            decided_at=approval.decided_at,
            executed_at=approval.executed_at,
            created_at=approval.created_at,
            updated_at=approval.updated_at,
        )
        session.add(row)
        session.flush()
        return self._to_domain(row)

    def get_by_id_for_user(
        self, session: Session, user_id: UUID, approval_id: UUID
    ) -> ActionApproval | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(ActionApprovalORM).where(
                ActionApprovalORM.id == approval_id,
                ActionApprovalORM.user_id == user_id,
            )
        )
        return self._to_domain(row) if row else None

    def get_by_idempotency_key(
        self, session: Session, user_id: UUID, idempotency_key: str
    ) -> ActionApproval | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(ActionApprovalORM).where(
                ActionApprovalORM.user_id == user_id,
                ActionApprovalORM.idempotency_key == idempotency_key,
            )
        )
        return self._to_domain(row) if row else None

    def list_by_user(
        self,
        session: Session,
        user_id: UUID,
        *,
        status: ApprovalStatus | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[ActionApproval]:
        self._validate_user_id(user_id)
        stmt = select(ActionApprovalORM).where(ActionApprovalORM.user_id == user_id)
        if status is not None:
            stmt = stmt.where(ActionApprovalORM.status == status.value)
        stmt = stmt.order_by(ActionApprovalORM.created_at.desc()).offset(offset).limit(limit)
        rows = session.scalars(stmt).all()
        return [self._to_domain(row) for row in rows]

    def save(
        self,
        session: Session,
        approval: ActionApproval,
        *,
        expected_version: int | None = None,
    ) -> ActionApproval:
        self._validate_user_id(approval.user_id)
        row = session.scalar(
            select(ActionApprovalORM).where(
                ActionApprovalORM.id == approval.id,
                ActionApprovalORM.user_id == approval.user_id,
            )
        )
        if row is None:
            raise LookupError("Aprovação não encontrada para este usuário.")
        if expected_version is not None and row.version != expected_version:
            raise StaleDataError("A aprovação foi alterada durante a requisição.")
        row.status = approval.status.value
        row.decision_note = approval.decision_note
        row.decided_by_user_id = approval.decided_by_user_id
        row.decided_at = approval.decided_at
        row.executed_at = approval.executed_at
        row.updated_at = approval.updated_at
        session.flush()
        return self._to_domain(row)

    @staticmethod
    def _to_domain(row: ActionApprovalORM) -> ActionApproval:
        return ActionApproval(
            id=row.id,
            user_id=row.user_id,
            action_type=SensitiveActionType(row.action_type),
            status=ApprovalStatus(row.status),
            summary=row.summary,
            idempotency_key=row.idempotency_key,
            metadata=dict(row.metadata_json or {}),
            decision_note=row.decision_note,
            decided_by_user_id=row.decided_by_user_id,
            decided_at=row.decided_at,
            executed_at=row.executed_at,
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


class AutonomyConfigRepository:
    """Persistência da configuração de autonomia do agente por usuário."""

    @staticmethod
    def _validate_user_id(user_id: UUID | None) -> None:
        if user_id is None:
            raise ValueError("user_id é obrigatório para configuração de autonomia.")

    def get_by_user_id(self, session: Session, user_id: UUID) -> AutonomyConfig | None:
        self._validate_user_id(user_id)
        row = session.scalar(
            select(AutonomyConfigORM).where(AutonomyConfigORM.user_id == user_id)
        )
        return self._to_domain(row) if row else None

    def upsert(self, session: Session, config: AutonomyConfig) -> AutonomyConfig:
        self._validate_user_id(config.user_id)
        row = session.scalar(
            select(AutonomyConfigORM).where(AutonomyConfigORM.user_id == config.user_id)
        )
        if row is None:
            row = AutonomyConfigORM(
                id=config.id,
                user_id=config.user_id,
                auto_job_search=config.auto_job_search,
                auto_compatibility_analysis=config.auto_compatibility_analysis,
                auto_draft_preparation=config.auto_draft_preparation,
                require_approval_for_external_actions=True,
                created_at=config.created_at,
                updated_at=config.updated_at,
            )
            session.add(row)
        else:
            row.auto_job_search = config.auto_job_search
            row.auto_compatibility_analysis = config.auto_compatibility_analysis
            row.auto_draft_preparation = config.auto_draft_preparation
            row.require_approval_for_external_actions = True
            row.updated_at = config.updated_at
        session.flush()
        return self._to_domain(row)

    @staticmethod
    def _to_domain(row: AutonomyConfigORM) -> AutonomyConfig:
        return AutonomyConfig(
            id=row.id,
            user_id=row.user_id,
            auto_job_search=bool(row.auto_job_search),
            auto_compatibility_analysis=bool(row.auto_compatibility_analysis),
            auto_draft_preparation=bool(row.auto_draft_preparation),
            require_approval_for_external_actions=bool(row.require_approval_for_external_actions),
            version=row.version,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )
