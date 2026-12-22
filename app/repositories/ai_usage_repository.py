"""Repositório de uso de IA com isolamento por usuário e cotas atômicas.

Registra apenas metadados técnicos (provedor, modelo, tokens, status, data).
Nunca armazena conteúdo do usuário, prompts ou currículos.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import UUID

from app.db.session import session_scope
from app.models.ai_usage import AIUsageRecord

# Tabela dinamicamente criada via ORM; usamos SQL direto para simplicidade
# e compatibilidade com SQLite/PostgreSQL.


class AIUsageRepository:
    """Persistência e consultas de uso de IA."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    def record_usage(self, record: AIUsageRecord) -> None:
        """Registra um evento de uso de IA de forma atômica."""
        with session_scope(self._session_factory) as session:
            session.execute(
                """
                INSERT INTO ai_usage (
                    id, user_id, provider, model, task_complexity,
                    request_count, input_tokens, output_tokens, status,
                    created_at, metadata
                ) VALUES (
                    :id, :user_id, :provider, :model, :task_complexity,
                    :request_count, :input_tokens, :output_tokens, :status,
                    :created_at, :metadata
                )
                """,
                {
                    "id": str(record.id),
                    "user_id": str(record.user_id),
                    "provider": record.provider,
                    "model": record.model,
                    "task_complexity": record.task_complexity.value,
                    "request_count": record.request_count,
                    "input_tokens": record.input_tokens,
                    "output_tokens": record.output_tokens,
                    "status": record.status,
                    "created_at": record.created_at,
                    "metadata": str(record.metadata),
                },
            )

    def get_user_usage_today(self, user_id: UUID) -> dict[str, int]:
        """Retorna o uso do usuário no dia atual (UTC)."""
        now = datetime.now(timezone.utc)
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        with session_scope(self._session_factory) as session:
            row = session.execute(
                """
                SELECT
                    COALESCE(SUM(CASE WHEN task_complexity = 'simples'
                        THEN request_count ELSE 0 END), 0) AS messages,
                    COALESCE(SUM(CASE WHEN task_complexity != 'simples'
                        THEN request_count ELSE 0 END), 0) AS evaluations
                FROM ai_usage
                WHERE user_id = :user_id AND created_at >= :start_of_day
                """,
                {"user_id": str(user_id), "start_of_day": start_of_day},
            ).mappings().first()
        return {
            "messages": int(row["messages"] or 0),
            "evaluations": int(row["evaluations"] or 0),
        }

    def get_global_usage_today(self) -> int:
        """Retorna o uso global no dia atual (UTC)."""
        now = datetime.now(timezone.utc)
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        with session_scope(self._session_factory) as session:
            row = session.execute(
                """
                SELECT COALESCE(SUM(request_count), 0) AS total
                FROM ai_usage
                WHERE created_at >= :start_of_day
                """,
                {"start_of_day": start_of_day},
            ).scalar()
        return int(row or 0)

    def get_daily_reset_at(self) -> datetime:
        """Retorna o instante de reset da cota diária (meia-noite UTC amanhã)."""
        now = datetime.now(timezone.utc)
        tomorrow = now.replace(hour=0, minute=0, second=0, microsecond=0)
        from datetime import timedelta
        return tomorrow + timedelta(days=1)

    def cleanup_old_records(self, older_than_days: int = 30) -> int:
        """Remove registros antigos de uso (manutenção)."""
        cutoff = datetime.now(timezone.utc)
        from datetime import timedelta
        cutoff = cutoff - timedelta(days=older_than_days)
        with session_scope(self._session_factory) as session:
            result = session.execute(
                "DELETE FROM ai_usage WHERE created_at < :cutoff",
                {"cutoff": cutoff},
            )
        return result.rowcount or 0
