"""Repositório de uso de IA com isolamento por usuário e cotas atômicas.

Registra apenas metadados técnicos (provedor, modelo, tokens, status, data).
Nunca armazena conteúdo do usuário, prompts ou currículos.

Atomicidade de cota
-------------------
O consumo de cota e o registro de uso são feitos como uma única operação
atômica dentro de uma transação:

* Para SQLite, inicia-se ``BEGIN IMMEDIATE`` para obter um bloqueio de
  escrita imediatamente, impedindo que outros escritores avancem enquanto
  a cota é verificada e incrementada.
* Para PostgreSQL, usa-se ``SELECT ... FOR UPDATE`` sobre a linha de
  contador da cota, dentro de transação, para bloquear a linha até o
  commit/rollback.

Dessa forma, requisições simultâneas disputando a última unidade da cota
individual ou global nunca a ultrapassam: a segunda requisição enxerga o
contador já incrementado e é rejeitada antes de gravar o uso.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from uuid import UUID, uuid4

from sqlalchemy import text

from app.db.session import session_scope
from app.models.ai_usage import AIUsageRecord, TaskComplexity

# UUID reservado (sem correspondência na tabela users) usado para agrupar
# o contador da cota global compartilhada entre todos os usuários.
GLOBAL_QUOTA_USER_ID = UUID("00000000-0000-0000-0000-000000000000")

_QUOTA_TYPE_MESSAGES = "messages"
_QUOTA_TYPE_EVALUATIONS = "evaluations"
_QUOTA_TYPE_GLOBAL = "global"


class AIUsageRepository:
    """Persistência e consultas de uso de IA."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    # ------------------------------------------------------------------
    # Consumo atomico de cota
    # ------------------------------------------------------------------

    def consume_quota_atomically(
        self,
        record: AIUsageRecord,
        *,
        daily_message_limit: int,
        daily_evaluation_limit: int,
        global_limit: int,
    ) -> None:
        """Verifica e consome cota de forma atomica, persistindo o uso.

        Realiza, em uma unica transacao, o bloqueio dos contadores de cota
        (individual e global), a verificacao de limites e a gravacao do
        registro de uso. Se qualquer limite for excedido, a transacao e
        revertida e ``QuotaExceededError`` / ``GlobalQuotaExceededError``
        e lancada.

        O commit e feito aqui porque ``session_scope`` apenas fecha a
        sessao e reverte em caso de erro; a confirmacao cabe a quem cria a
        sessao, ou seja, este repositorio (veja decisao tecnica em
        docs/ai_gateway.md, secao "Gerenciamento de transacoes").
        """
        from app.services.ai_gateway import (
            GlobalQuotaExceededError,
            QuotaExceededError,
        )

        now = datetime.now(timezone.utc)
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        utc_day = start_of_day.date()

        if record.task_complexity == TaskComplexity.SIMPLE:
            quota_type = _QUOTA_TYPE_MESSAGES
            individual_limit = daily_message_limit
        else:
            quota_type = _QUOTA_TYPE_EVALUATIONS
            individual_limit = daily_evaluation_limit

        session = self._session_factory()
        try:
            dialect = session.get_bind().dialect.name
            # Adquire o bloqueio de escrita ANTES de ler os contadores.
            # SQLite nao suporta SELECT ... FOR UPDATE; BEGIN IMMEDIATE
            # serializa gravacoes (um escritor por vez) e e suficiente.
            # PostgreSQL usa BEGIN e SELECT ... FOR UPDATE para travar as
            # linhas de contador ate o commit/rollback.
            if dialect == "sqlite":
                session.execute(text("BEGIN IMMEDIATE"))
            else:
                session.execute(text("BEGIN"))
            try:
                # Garante e lê a linha do contador individual do usuário.
                individual_count = self._read_quota_counter(
                    session,
                    user_id=record.user_id,
                    quota_type=quota_type,
                    utc_day=utc_day,
                    for_update=(dialect == "postgresql"),
                )

                # Garante e lê a linha do contador global.
                global_count = self._read_quota_counter(
                    session,
                    user_id=GLOBAL_QUOTA_USER_ID,
                    quota_type=_QUOTA_TYPE_GLOBAL,
                    utc_day=utc_day,
                    for_update=(dialect == "postgresql"),
                )

                # Verifica limites ANTES de gravar.
                if global_count >= global_limit:
                    raise GlobalQuotaExceededError(
                        "A cota global de IA foi esgotada para hoje. A IA volta amanhã."
                    )

                if individual_count >= individual_limit:
                    raise QuotaExceededError(
                        "Limite de IA atingido para hoje. A IA volta amanhã."
                    )

                # Persiste o registro de uso.
                session.execute(
                    text(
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
                        """
                    ),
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

                # Incrementa os contadores de cota.
                self._increment_quota_counter(
                    session,
                    user_id=record.user_id,
                    quota_type=quota_type,
                    utc_day=utc_day,
                )
                self._increment_quota_counter(
                    session,
                    user_id=GLOBAL_QUOTA_USER_ID,
                    quota_type=_QUOTA_TYPE_GLOBAL,
                    utc_day=utc_day,
                )
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()
        finally:
            session.close()

    def _read_quota_counter(
        self,
        session,
        *,
        user_id: UUID,
        quota_type: str,
        utc_day: date,
        for_update: bool = False,
    ) -> int:
        """Garante a existencia da linha de contador e retorna o valor atual.

        A criacao e idempotente: usa ``INSERT ... ON CONFLICT DO NOTHING``
        sobre a restricao UNIQUE (user_id, quota_type, utc_day), de modo que
        duas transacoes concorrentes disputando a criacao do mesmo contador
        nao geram erro nem linhas duplicadas. Em PostgreSQL (for_update=True)
        bloqueia a linha com FOR UPDATE; no SQLite o bloqueio e fornecido
        pelo ``BEGIN IMMEDIATE`` iniciado pelo chamador.
        """
        # Cria o contador se ainda nao existir, sem falhar em caso de
        # concorrencia (ON CONFLICT DO NOTHING respeita a UNIQUE existente).
        session.execute(
            text(
                """
                INSERT INTO ai_daily_quota (
                    id, user_id, quota_type, utc_day, count,
                    created_at, updated_at
                ) VALUES (
                    :id, :user_id, :quota_type, :utc_day, 0,
                    :created_at, :updated_at
                )
                ON CONFLICT (user_id, quota_type, utc_day) DO NOTHING
                """
            ),
            {
                "id": str(uuid4()),
                "user_id": str(user_id),
                "quota_type": quota_type,
                "utc_day": utc_day,
                "created_at": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc),
            },
        )
        lock_clause = " FOR UPDATE" if for_update else ""
        row = session.execute(
            text(
                f"""
                SELECT count
                FROM ai_daily_quota
                WHERE user_id = :user_id
                  AND quota_type = :quota_type
                  AND utc_day = :utc_day
                {lock_clause}
                """
            ),
            {
                "user_id": str(user_id),
                "quota_type": quota_type,
                "utc_day": utc_day,
            },
        ).scalar()

        return int(row or 0)

    def _increment_quota_counter(
        self,
        session,
        *,
        user_id: UUID,
        quota_type: str,
        utc_day: date,
    ) -> None:
        session.execute(
            text(
                """
                UPDATE ai_daily_quota
                SET count = count + 1, updated_at = :updated_at
                WHERE user_id = :user_id
                  AND quota_type = :quota_type
                  AND utc_day = :utc_day
                """
            ),
            {
                "user_id": str(user_id),
                "quota_type": quota_type,
                "utc_day": utc_day,
                "updated_at": datetime.now(timezone.utc),
            },
        )

    def reserve_quota_atomically(
        self,
        *,
        user_id: UUID,
        task_complexity: TaskComplexity,
        utc_day: date,
        daily_message_limit: int,
        daily_evaluation_limit: int,
        global_limit: int,
    ) -> None:
        """Reserva uma unidade de cota ANTES da chamada ao provedor.

        Bloqueia os contadores (individual e global), verifica os limites e
        incrementa ambos os contadores de forma atomica. Se qualquer limite
        estiver esgotado, a transacao e revertida e a excecao adequada e
        lancada sem que nenhuma unidade seja consumida.
        """
        from app.services.ai_gateway import (
            GlobalQuotaExceededError,
            QuotaExceededError,
        )

        if task_complexity == TaskComplexity.SIMPLE:
            quota_type = _QUOTA_TYPE_MESSAGES
            individual_limit = daily_message_limit
        else:
            quota_type = _QUOTA_TYPE_EVALUATIONS
            individual_limit = daily_evaluation_limit

        session = self._session_factory()
        try:
            dialect = session.get_bind().dialect.name
            if dialect == "sqlite":
                session.execute(text("BEGIN IMMEDIATE"))
            else:
                session.execute(text("BEGIN"))
            try:
                individual_count = self._read_quota_counter(
                    session,
                    user_id=user_id,
                    quota_type=quota_type,
                    utc_day=utc_day,
                    for_update=(dialect == "postgresql"),
                )
                global_count = self._read_quota_counter(
                    session,
                    user_id=GLOBAL_QUOTA_USER_ID,
                    quota_type=_QUOTA_TYPE_GLOBAL,
                    utc_day=utc_day,
                    for_update=(dialect == "postgresql"),
                )

                if global_count >= global_limit:
                    raise GlobalQuotaExceededError(
                        "A cota global de IA foi esgotada para hoje. A IA volta amanhã."
                    )
                if individual_count >= individual_limit:
                    raise QuotaExceededError(
                        "Limite de IA atingido para hoje. A IA volta amanhã."
                    )

                self._increment_quota_counter(
                    session,
                    user_id=user_id,
                    quota_type=quota_type,
                    utc_day=utc_day,
                )
                self._increment_quota_counter(
                    session,
                    user_id=GLOBAL_QUOTA_USER_ID,
                    quota_type=_QUOTA_TYPE_GLOBAL,
                    utc_day=utc_day,
                )
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()
        finally:
            session.close()

    def release_quota(
        self,
        *,
        user_id: UUID,
        quota_type: str,
        utc_day: date,
    ) -> None:
        """Libera (decrementa) uma unidade de cota previamente reservada.

        Usado quando a chamada ao provedor falha definitivamente (erro,
        timeout ou cancelamento), evitando que contadores fiquem
        inconsistentes com reservas nao confirmadas.
        """
        session = self._session_factory()
        try:
            dialect = session.get_bind().dialect.name
            if dialect == "sqlite":
                session.execute(text("BEGIN IMMEDIATE"))
            else:
                session.execute(text("BEGIN"))
            try:
                session.execute(
                    text(
                        """
                        UPDATE ai_daily_quota
                        SET count = CASE WHEN count > 0 THEN count - 1 ELSE 0 END,
                            updated_at = :updated_at
                        WHERE user_id = :user_id
                          AND quota_type = :quota_type
                          AND utc_day = :utc_day
                        """
                    ),
                    {
                        "user_id": str(user_id),
                        "quota_type": quota_type,
                        "utc_day": utc_day,
                        "updated_at": datetime.now(timezone.utc),
                    },
                )
                session.execute(
                    text(
                        """
                        UPDATE ai_daily_quota
                        SET count = CASE WHEN count > 0 THEN count - 1 ELSE 0 END,
                            updated_at = :updated_at
                        WHERE user_id = :global_user_id
                          AND quota_type = :global_type
                          AND utc_day = :utc_day
                        """
                    ),
                    {
                        "global_user_id": str(GLOBAL_QUOTA_USER_ID),
                        "global_type": _QUOTA_TYPE_GLOBAL,
                        "utc_day": utc_day,
                        "updated_at": datetime.now(timezone.utc),
                    },
                )
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()
        finally:
            session.close()

    # ------------------------------------------------------------------
    # Registro de uso legado (mantido por compatibilidade)
    # ------------------------------------------------------------------

    def record_usage(self, record: AIUsageRecord) -> None:
        """Registra um evento de uso de IA (sem controle de cota).

        Mantido para compatibilidade com o uso direto do repositorio. O
        controle de cota atomico deve ser feito via
        :meth:`consume_quota_atomically`.
        """
        with session_scope(self._session_factory) as session:
            session.execute(
                text(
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
                ),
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
            session.commit()

    def get_user_usage_today(self, user_id: UUID) -> dict[str, int]:
        """Retorna o uso do usuário no dia atual (UTC)."""
        now = datetime.now(timezone.utc)
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        with session_scope(self._session_factory) as session:
            row = session.execute(
                text(
                    """
                    SELECT
                        COALESCE(SUM(CASE WHEN task_complexity = 'simples'
                            THEN request_count ELSE 0 END), 0) AS messages,
                        COALESCE(SUM(CASE WHEN task_complexity != 'simples'
                            THEN request_count ELSE 0 END), 0) AS evaluations
                    FROM ai_usage
                    WHERE user_id = :user_id AND created_at >= :start_of_day
                    """
                ),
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
                text(
                    """
                    SELECT COALESCE(SUM(request_count), 0) AS total
                    FROM ai_usage
                    WHERE created_at >= :start_of_day
                    """
                ),
                {"start_of_day": start_of_day},
            ).scalar()
        return int(row or 0)

    def get_user_quota_used_today(self, user_id: UUID, quota_type: str) -> int:
        """Retorno de leitura rapida do contador individual de cota (sem bloqueio).

        Usado apenas para pré-verificação / feedback ao usuario. A garantia
        de atomicidade e feita por ``consume_quota_atomically``.
        """
        now = datetime.now(timezone.utc)
        utc_day = now.replace(hour=0, minute=0, second=0, microsecond=0).date()
        with session_scope(self._session_factory) as session:
            row = session.execute(
                text(
                    """
                    SELECT count
                    FROM ai_daily_quota
                    WHERE user_id = :user_id
                      AND quota_type = :quota_type
                      AND utc_day = :utc_day
                    """
                ),
                {
                    "user_id": str(user_id),
                    "quota_type": quota_type,
                    "utc_day": utc_day,
                },
            ).scalar()
        return int(row or 0)

    def get_global_quota_used_today(self) -> int:
        """Retorno de leitura rapida do contador global de cota (sem bloqueio)."""
        now = datetime.now(timezone.utc)
        utc_day = now.replace(hour=0, minute=0, second=0, microsecond=0).date()
        with session_scope(self._session_factory) as session:
            row = session.execute(
                text(
                    """
                    SELECT count
                    FROM ai_daily_quota
                    WHERE user_id = :user_id
                      AND quota_type = :quota_type
                      AND utc_day = :utc_day
                    """
                ),
                {
                    "user_id": str(GLOBAL_QUOTA_USER_ID),
                    "quota_type": _QUOTA_TYPE_GLOBAL,
                    "utc_day": utc_day,
                },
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
                text("DELETE FROM ai_usage WHERE created_at < :cutoff"),
                {"cutoff": cutoff},
            )
        return result.rowcount or 0
