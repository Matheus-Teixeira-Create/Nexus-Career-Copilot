"""Serviço de configuração de autonomia por usuário (Issue #60)."""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.approval import ApprovalValidationError, AutonomyConfig
from app.repositories.approval_repository import AutonomyConfigRepository


class AutonomyConfigService:
    """Gerencia permissões de automação sem permitir bypass em ações sensíveis."""

    def __init__(self, repository: AutonomyConfigRepository | None = None) -> None:
        self._repo = repository or AutonomyConfigRepository()

    def get_or_default(self, session: Session, user_id: UUID) -> AutonomyConfig:
        existing = self._repo.get_by_user_id(session, user_id)
        if existing is not None:
            return existing
        return AutonomyConfig(user_id=user_id)

    def update(
        self,
        session: Session,
        *,
        user_id: UUID,
        auto_job_search: bool | None = None,
        auto_compatibility_analysis: bool | None = None,
        auto_draft_preparation: bool | None = None,
        require_approval_for_external_actions: bool | None = None,
    ) -> AutonomyConfig:
        if require_approval_for_external_actions is False:
            raise ApprovalValidationError(
                "Ações externas sensíveis exigem aprovação explícita obrigatória "
                "e não podem ser liberadas automaticamente."
            )

        current = self.get_or_default(session, user_id)
        now = datetime.now(timezone.utc)
        updated = AutonomyConfig(
            id=current.id,
            user_id=user_id,
            auto_job_search=(
                current.auto_job_search if auto_job_search is None else bool(auto_job_search)
            ),
            auto_compatibility_analysis=(
                current.auto_compatibility_analysis
                if auto_compatibility_analysis is None
                else bool(auto_compatibility_analysis)
            ),
            auto_draft_preparation=(
                current.auto_draft_preparation
                if auto_draft_preparation is None
                else bool(auto_draft_preparation)
            ),
            require_approval_for_external_actions=True,
            version=current.version,
            created_at=current.created_at,
            updated_at=now,
        )
        return self._repo.upsert(session, updated)
