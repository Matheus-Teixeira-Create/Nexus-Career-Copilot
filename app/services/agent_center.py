"""Serviço agregador do Nexus Agent Center (Issue #60)."""

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.approval import ApprovalStatus
from app.repositories.search_feedback_repository import IntelligentSearchRunRepository
from app.repositories.task_activity_repository import TaskActivityRepository
from app.repositories.task_repository import TaskRepository
from app.repositories.task_schedule_repository import TaskScheduleRepository
from app.repositories.user_preference_repository import (
    AssistantConversationRepository,
    UserPreferenceRepository,
)
from app.services.ai_usage_service import AIUsageService
from app.services.approval_service import ApprovalService
from app.services.autonomy_config import AutonomyConfigService
from app.services.preference_memory import PreferenceMemoryService


class AgentCenterService:
    """Consolida dados existentes das Issues #13, #34, #40, #58 e #59 por usuário."""

    def build_overview(
        self,
        session: Session,
        user_id: UUID,
        *,
        gateway_service: Any | None = None,
        daily_message_limit: int = 20,
        daily_evaluation_limit: int = 1,
        global_limit: int = 100,
    ) -> dict[str, Any]:
        conversations = AssistantConversationRepository().list_by_user(
            session, user_id, limit=10
        )
        tasks = TaskRepository().list_by_user(session, user_id, limit=20)
        activities = TaskActivityRepository().list_by_user(session, user_id, limit=20)
        schedules = TaskScheduleRepository().list_by_user(session, user_id)
        search_runs = IntelligentSearchRunRepository().list_by_user(
            session, user_id, limit=10
        )
        approvals = ApprovalService().list_approvals(session, user_id, limit=20)
        pending_count = sum(1 for a in approvals if a.status is ApprovalStatus.PENDING)
        autonomy = AutonomyConfigService().get_or_default(session, user_id)
        prefs = UserPreferenceRepository().list_by_user(session, user_id)
        memory_summary = PreferenceMemoryService.build_understanding_summary(prefs)
        ai_usage = AIUsageService().get_user_usage_summary(
            session,
            user_id,
            daily_message_limit=daily_message_limit,
            daily_evaluation_limit=daily_evaluation_limit,
            global_limit=global_limit,
            gateway_service=gateway_service,
        )

        return {
            "counts": {
                "conversations": len(conversations),
                "tasks": len(tasks),
                "search_runs": len(search_runs),
                "pending_approvals": pending_count,
                "active_automations": sum(1 for s in schedules if s.enabled),
                "active_preferences": memory_summary["total_active"],
                "pending_preferences": memory_summary["total_pending"],
            },
            "conversations": [
                {
                    "id": str(c.id),
                    "title": c.title,
                    "messages_count": len(c.messages),
                    "detected_intent": c.detected_intent,
                    "updated_at": c.updated_at.isoformat(),
                }
                for c in conversations
            ],
            "tasks": [
                {
                    "id": str(t.id),
                    "task_type": t.task_type.value,
                    "status": t.status.value,
                    "error_code": t.error_code.value if t.error_code else None,
                    "attempt_count": t.attempt_count,
                    "max_attempts": t.max_attempts,
                    "created_at": t.created_at.isoformat(),
                    "updated_at": t.updated_at.isoformat(),
                    "completed_at": t.completed_at.isoformat() if t.completed_at else None,
                }
                for t in tasks
            ],
            "search_runs": [
                {
                    "id": str(r.id),
                    "trigger": r.trigger.value,
                    "status": r.status,
                    "total_raw": r.total_raw,
                    "total_unique": r.total_unique,
                    "deduplicated_count": r.deduplicated_count,
                    "started_at": r.started_at.isoformat(),
                    "finished_at": r.finished_at.isoformat(),
                }
                for r in search_runs
            ],
            "approvals": [a.to_dict() for a in approvals],
            "autonomy": {
                "auto_job_search": autonomy.auto_job_search,
                "auto_compatibility_analysis": autonomy.auto_compatibility_analysis,
                "auto_draft_preparation": autonomy.auto_draft_preparation,
                "require_approval_for_external_actions": True,
                "updated_at": autonomy.updated_at.isoformat(),
            },
            "automations": [
                {
                    "id": str(s.id),
                    "task_type": s.task_type.value,
                    "timezone": s.timezone,
                    "run_hour": s.run_hour,
                    "run_minute": s.run_minute,
                    "enabled": s.enabled,
                    "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
                    "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
                }
                for s in schedules
            ],
            "activities": [
                {
                    "id": str(a.id),
                    "task_id": str(a.task_id),
                    "activity_type": a.activity_type.value,
                    "previous_status": a.previous_status.value if a.previous_status else None,
                    "new_status": a.new_status.value if a.new_status else None,
                    "result_code": a.result_code,
                    "error_code": a.error_code.value if a.error_code else None,
                    "occurred_at": a.occurred_at.isoformat(),
                }
                for a in activities
            ],
            "memory_summary": memory_summary,
            "ai_usage": ai_usage,
        }
