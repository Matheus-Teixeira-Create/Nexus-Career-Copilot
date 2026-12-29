"""Serviço de consulta agregada de consumo de IA e cotas por usuário (Issue #60)."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from app.services.ai_gateway import (
    DEFAULT_DAILY_EVALUATION_LIMIT,
    DEFAULT_DAILY_MESSAGE_LIMIT,
    DEFAULT_GLOBAL_LIMIT,
)


class AIUsageService:
    """Agrega tokens, requisições e cotas por provedor sem expor dados pessoais."""

    def get_user_usage_summary(
        self,
        session: Session,
        user_id: UUID,
        *,
        daily_message_limit: int = DEFAULT_DAILY_MESSAGE_LIMIT,
        daily_evaluation_limit: int = DEFAULT_DAILY_EVALUATION_LIMIT,
        global_limit: int = DEFAULT_GLOBAL_LIMIT,
        gateway_service: Any | None = None,
    ) -> dict[str, Any]:
        by_provider: list[dict[str, Any]] = []
        total_requests = 0
        total_input_tokens = 0
        total_output_tokens = 0

        has_table = inspect(session.get_bind()).has_table("ai_usage")
        if has_table:
            is_sqlite = session.get_bind().dialect.name == "sqlite"
            rows = session.execute(
                text(
                    "SELECT provider, COUNT(id), COALESCE(SUM(input_tokens), 0), "
                    "COALESCE(SUM(output_tokens), 0) "
                    "FROM ai_usage WHERE user_id = :user_id "
                    "GROUP BY provider ORDER BY provider"
                ),
                {"user_id": user_id.hex if is_sqlite else user_id},
            ).all()
            if not rows and session.get_bind().dialect.name == "sqlite":
                rows = session.execute(
                    text(
                        "SELECT provider, COUNT(id), COALESCE(SUM(input_tokens), 0), "
                        "COALESCE(SUM(output_tokens), 0) "
                        "FROM ai_usage WHERE user_id = :user_id "
                        "GROUP BY provider ORDER BY provider"
                    ),
                    {"user_id": str(user_id)},
                ).all()
            for provider, req_count, in_tok, out_tok in rows:
                req_i = int(req_count or 0)
                in_i = int(in_tok or 0)
                out_i = int(out_tok or 0)
                total_requests += req_i
                total_input_tokens += in_i
                total_output_tokens += out_i
                by_provider.append({
                    "provider": str(provider),
                    "requests": req_i,
                    "input_tokens": in_i,
                    "output_tokens": out_i,
                    "total_tokens": in_i + out_i,
                })

        quota_payload: dict[str, Any] = {
            "daily_messages_used": 0,
            "daily_messages_limit": daily_message_limit,
            "daily_evaluations_used": 0,
            "daily_evaluations_limit": daily_evaluation_limit,
            "global_used": 0,
            "global_limit": global_limit,
            "remaining_messages": daily_message_limit,
            "remaining_evaluations": daily_evaluation_limit,
            "is_available": gateway_service is not None,
            "reset_at": None,
        }

        if gateway_service is not None and hasattr(gateway_service, "get_quota_status"):
            try:
                status_obj = gateway_service.get_quota_status(user_id)
            except Exception:
                status_obj = None
            if status_obj is not None:
                quota_payload = {
                    "daily_messages_used": status_obj.daily_messages_used,
                    "daily_messages_limit": status_obj.daily_messages_limit,
                    "daily_evaluations_used": status_obj.daily_evaluations_used,
                    "daily_evaluations_limit": status_obj.daily_evaluations_limit,
                    "global_used": status_obj.global_used,
                    "global_limit": status_obj.global_limit,
                    "remaining_messages": status_obj.remaining_messages,
                    "remaining_evaluations": status_obj.remaining_evaluations,
                    "is_available": status_obj.is_available,
                    "reset_at": (
                        status_obj.reset_at.isoformat()
                        if hasattr(status_obj.reset_at, "isoformat")
                        else str(status_obj.reset_at)
                    ),
                }
        elif has_table:
            start_of_day = datetime.now(timezone.utc).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            uid_param = user_id.hex if session.get_bind().dialect.name == "sqlite" else user_id
            msg_used = session.execute(
                text(
                    "SELECT COUNT(id) FROM ai_usage "
                    "WHERE user_id = :user_id AND task_complexity = 'simples' "
                    "AND created_at >= :start_of_day"
                ),
                {"user_id": uid_param, "start_of_day": start_of_day},
            ).scalar() or 0
            eval_used = session.execute(
                text(
                    "SELECT COUNT(id) FROM ai_usage "
                    "WHERE user_id = :user_id AND task_complexity != 'simples' "
                    "AND created_at >= :start_of_day"
                ),
                {"user_id": uid_param, "start_of_day": start_of_day},
            ).scalar() or 0
            quota_payload["daily_messages_used"] = int(msg_used)
            quota_payload["daily_evaluations_used"] = int(eval_used)
            quota_payload["remaining_messages"] = max(0, daily_message_limit - int(msg_used))
            quota_payload["remaining_evaluations"] = max(
                0, daily_evaluation_limit - int(eval_used)
            )

        return {
            "ai_configured": gateway_service is not None,
            "total_requests": total_requests,
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "total_tokens": total_input_tokens + total_output_tokens,
            "by_provider": by_provider,
            "quota": quota_payload,
        }
