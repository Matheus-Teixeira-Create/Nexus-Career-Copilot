"""Orquestrador central de execução persistente do Nexus Agent."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import asyncio
import logging
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.nexus_activity import NexusActivityResult
from app.models.task import (
    AgentTask,
    SENSITIVE_TASK_TYPES,
    TaskAuthorizationError,
    TaskErrorCode,
    TaskStatus,
    TaskType,
    TaskValidationError,
    sanitize_result_summary,
    sanitize_task_payload,
)
from app.models.task_activity import TaskActivity, TaskActivityType
from app.providers.ai_gateway import (
    AiGatewayError,
    AiGatewayPermanentError,
    AiGatewayPort,
    AiGatewayRequest,
    AiGatewayUnavailableError,
)
from app.providers.job_search import JobSearchProvider
from app.repositories.task_activity_repository import TaskActivityRepository
from app.repositories.task_repository import TaskRepository
from app.services.nexus_service import NexusService


_logger = logging.getLogger(__name__)


class TaskRateLimitError(RuntimeError):
    """Indica que o usuário atingiu o limite de criação de tarefas na janela."""


class TaskExecutionError(RuntimeError):
    """Erro técnico controlado lançado por um handler de tarefa."""

    def __init__(
        self,
        error_code: TaskErrorCode,
        *,
        retryable: bool = False,
        ai_used: bool = False,
    ) -> None:
        super().__init__(error_code.value)
        self.error_code = error_code
        self.retryable = retryable
        self.ai_used = ai_used


@dataclass(frozen=True, slots=True)
class OrchestratorPolicy:
    """Limites configuráveis de concorrência, retry, lease e consumo."""

    max_concurrent_tasks: int = 4
    max_attempts: int = 3
    base_backoff_seconds: int = 5
    max_backoff_seconds: int = 300
    lease_seconds: int = 120
    max_tasks_per_user_window: int = 20
    rate_limit_window_seconds: int = 3600
    max_ai_calls_per_task: int = 1
    max_ai_calls_per_user_window: int = 10


@dataclass(frozen=True, slots=True)
class EnqueueResult:
    """Resultado do enfileiramento indicando se houve deduplicação."""

    task: AgentTask
    created: bool


@dataclass(frozen=True, slots=True)
class HandlerOutcome:
    """Saída técnica segura produzida por um handler de tarefa."""

    result_code: str = "completed"
    summary: dict[str, Any] = field(default_factory=dict)
    ai_used: bool = False
    ai_provider: str | None = None


TaskHandler = Callable[[Session, AgentTask], Awaitable[HandlerOutcome]]


def compute_backoff_seconds(
    attempt_number: int, *, base_seconds: int, max_seconds: int
) -> int:
    """Calcula backoff exponencial limitado para evitar loops agressivos."""
    exponent = max(0, attempt_number - 1)
    return min(base_seconds * (2 ** exponent), max_seconds)


class AgentOrchestrator:
    """Gerencia fila persistente, máquina de estados, retry, IA e auditoria."""

    def __init__(
        self,
        *,
        policy: OrchestratorPolicy | None = None,
        task_repository: TaskRepository | None = None,
        activity_repository: TaskActivityRepository | None = None,
        ai_gateway: AiGatewayPort | None = None,
        job_search_providers: tuple[JobSearchProvider, ...] = (),
        clock: Callable[[], datetime] | None = None,
        worker_id: str = "nexus-agent-worker",
        handlers: dict[TaskType, TaskHandler] | None = None,
        on_task_outcome: Callable[[AgentTask, str], None] | None = None,
    ) -> None:
        self.policy = policy or OrchestratorPolicy()
        self.tasks = task_repository or TaskRepository()
        self.activities = activity_repository or TaskActivityRepository()
        self.ai_gateway = ai_gateway
        self.job_search_providers = tuple(job_search_providers)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self.worker_id = worker_id[:80]
        self._semaphore = asyncio.Semaphore(max(1, self.policy.max_concurrent_tasks))
        self._handlers: dict[TaskType, TaskHandler] = dict(handlers or {})
        self._on_task_outcome = on_task_outcome
        self._register_default_handlers()

    def register_handler(self, task_type: TaskType, handler: TaskHandler) -> None:
        """Registra ou substitui um handler para um tipo de tarefa autorizado."""
        self._handlers[TaskType(task_type)] = handler

    def _register_default_handlers(self) -> None:
        self._handlers.setdefault(TaskType.JOB_SEARCH, self._handle_job_search)
        self._handlers.setdefault(
            TaskType.COMPATIBILITY_CHECK, self._handle_compatibility_check
        )
        self._handlers.setdefault(
            TaskType.DRAFT_PREPARATION, self._handle_draft_preparation
        )
        self._handlers.setdefault(TaskType.AI_SUMMARY, self._handle_ai_summary)
        self._handlers.setdefault(TaskType.MAINTENANCE, self._handle_maintenance)

    def _now(self) -> datetime:
        current = self._clock()
        if current.tzinfo is None:
            return current.replace(tzinfo=timezone.utc)
        return current.astimezone(timezone.utc)

    def _record_activity(
        self,
        session: Session,
        *,
        task: AgentTask,
        activity_type: TaskActivityType,
        previous_status: TaskStatus | None = None,
        new_status: TaskStatus | None = None,
        result_code: str | None = None,
        error_code: TaskErrorCode | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> TaskActivity:
        activity = TaskActivity(
            task_id=task.id,
            user_id=task.user_id,
            activity_type=activity_type,
            previous_status=previous_status,
            new_status=new_status,
            result_code=result_code,
            error_code=error_code,
            attempt_number=task.attempt_count,
            metadata=metadata or {},
            occurred_at=self._now(),
        )
        return self.activities.add(session, activity)

    def _notify_task_outcome(self, task: AgentTask, result_code: str) -> None:
        """Dispara o callback opcional de resultado de tarefa (ex.: notificações).

        O orquestrador não importa o serviço de notificações: o chamador que
        montar a aplicação é quem injeta o callback, mantendo o acoplamento
        fraco entre os módulos.
        """
        if self._on_task_outcome is None:
            return
        try:
            self._on_task_outcome(task, result_code)
        except Exception:  # noqa: BLE001
            _logger.warning(
                "Falha ao notificar resultado de tarefa (task_id=%s).", task.id
            )

    def enqueue_task(
        self,
        session: Session,
        *,
        user_id: UUID,
        task_type: TaskType,
        payload: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
        max_attempts: int | None = None,
        approved_by_user: bool = False,
        requires_ai: bool | None = None,
        next_run_at: datetime | None = None,
    ) -> EnqueueResult:
        """Valida, aplica idempotência/cotas e persiste uma tarefa em ``pending``."""
        resolved_type = TaskType(task_type)
        clean_payload = sanitize_task_payload(payload)
        resolved_requires_ai = (
            resolved_type is TaskType.AI_SUMMARY
            if requires_ai is None
            else bool(requires_ai)
        )
        if resolved_type in SENSITIVE_TASK_TYPES and not approved_by_user:
            raise TaskAuthorizationError(
                "A tarefa solicitada exige aprovação explícita do usuário."
            )

        # "contents" só é permitido para tarefas do tipo AI_SUMMARY.
        if "contents" in clean_payload and resolved_type is not TaskType.AI_SUMMARY:
            raise TaskValidationError(
                "A chave 'contents' no payload é permitida apenas para tarefas "
                "do tipo AI_SUMMARY."
            )

        # AI_SUMMARY exige conteudo real no payload.
        if resolved_type is TaskType.AI_SUMMARY and "contents" not in clean_payload:
            raise TaskValidationError(
                "Tarefas do tipo AI_SUMMARY exigem a chave 'contents' no payload."
            )

        if idempotency_key is not None:
            cleaned_key = idempotency_key.strip()
            if not cleaned_key or len(cleaned_key) > 160:
                raise TaskValidationError(
                    "idempotency_key deve ter entre 1 e 160 caracteres."
                )
            existing = self.tasks.get_by_idempotency_key(session, user_id, cleaned_key)
            if existing is not None:
                self._record_activity(
                    session,
                    task=existing,
                    activity_type=TaskActivityType.DEDUPLICATED,
                    previous_status=existing.status,
                    new_status=existing.status,
                    result_code="duplicate_ignored",
                )
                return EnqueueResult(task=existing, created=False)
            idempotency_key = cleaned_key

        now = self._now()
        window_start = now - timedelta(seconds=self.policy.rate_limit_window_seconds)
        recent_count = self.tasks.count_user_tasks_since(session, user_id, window_start)
        if recent_count >= self.policy.max_tasks_per_user_window:
            raise TaskRateLimitError(
                "Limite de criação de tarefas por janela atingido."
            )

        attempts = (
            self.policy.max_attempts if max_attempts is None else max_attempts
        )
        task = AgentTask(
            user_id=user_id,
            task_type=resolved_type,
            status=TaskStatus.PENDING,
            idempotency_key=idempotency_key,
            payload=clean_payload,
            max_attempts=attempts,
            next_run_at=next_run_at,
            approved_by_user=approved_by_user or (resolved_type not in SENSITIVE_TASK_TYPES),
            requires_ai=resolved_requires_ai,
            created_at=now,
            updated_at=now,
        )
        try:
            with session.begin_nested():
                created = self.tasks.create(session, task)
        except IntegrityError:
            if idempotency_key is not None:
                existing = self.tasks.get_by_idempotency_key(
                    session, user_id, idempotency_key
                )
                if existing is not None:
                    self._record_activity(
                        session,
                        task=existing,
                        activity_type=TaskActivityType.DEDUPLICATED,
                        previous_status=existing.status,
                        new_status=existing.status,
                        result_code="duplicate_ignored",
                    )
                    return EnqueueResult(task=existing, created=False)
            raise

        self._record_activity(
            session,
            task=created,
            activity_type=TaskActivityType.CREATED,
            previous_status=None,
            new_status=TaskStatus.PENDING,
            result_code="enqueued",
            metadata={
                "schedule_id": clean_payload.get("schedule_id"),
                "window_date": clean_payload.get("window_date"),
            },
        )
        _logger.info(
            "Tarefa criada (task_id=%s, tipo=%s, status=%s).",
            created.id,
            created.task_type.value,
            created.status.value,
        )
        return EnqueueResult(task=created, created=True)

    async def dispatch_next(
        self, session: Session, *, user_id: UUID | None = None
    ) -> AgentTask | None:
        """Reivindica e executa a próxima tarefa pendente respeitando concorrência."""
        if self.tasks.count_running(session) >= self.policy.max_concurrent_tasks:
            return None
        async with self._semaphore:
            if self.tasks.count_running(session) >= self.policy.max_concurrent_tasks:
                return None
            claimed = self.tasks.claim_next_pending(
                session,
                worker_id=self.worker_id,
                now_utc=self._now(),
                lease_seconds=self.policy.lease_seconds,
                user_id=user_id,
            )
            if claimed is None:
                return None
            return await self._execute_claimed(session, claimed)

    async def execute_task(
        self, session: Session, *, user_id: UUID, task_id: UUID
    ) -> AgentTask | None:
        """Executa uma tarefa específica pertencente ao usuário autenticado."""
        if self.tasks.count_running(session) >= self.policy.max_concurrent_tasks:
            return self.tasks.get_by_id_and_user(session, task_id, user_id)
        async with self._semaphore:
            claimed = self.tasks.claim_by_id_and_user(
                session,
                task_id=task_id,
                user_id=user_id,
                worker_id=self.worker_id,
                now_utc=self._now(),
                lease_seconds=self.policy.lease_seconds,
            )
            if claimed is None:
                return self.tasks.get_by_id_and_user(session, task_id, user_id)
            return await self._execute_claimed(session, claimed)

    async def _execute_claimed(
        self, session: Session, task: AgentTask
    ) -> AgentTask:
        self._record_activity(
            session,
            task=task,
            activity_type=TaskActivityType.STARTED,
            previous_status=TaskStatus.PENDING,
            new_status=TaskStatus.RUNNING,
            result_code="running",
            metadata={"worker_id": self.worker_id},
        )

        if task.task_type in SENSITIVE_TASK_TYPES and not task.approved_by_user:
            return self._fail_permanently(
                session, task, TaskErrorCode.SENSITIVE_ACTION_NOT_APPROVED
            )

        if not task.requires_ai:
            self._record_activity(
                session,
                task=task,
                activity_type=TaskActivityType.AI_SKIPPED,
                previous_status=TaskStatus.RUNNING,
                new_status=TaskStatus.RUNNING,
                result_code="not_required",
            )
        else:
            limit_error = self._check_ai_limits(session, task)
            if limit_error is not None:
                self._record_activity(
                    session,
                    task=task,
                    activity_type=TaskActivityType.RATE_LIMITED,
                    previous_status=TaskStatus.RUNNING,
                    new_status=TaskStatus.RUNNING,
                    error_code=limit_error,
                )
                return self._fail_permanently(session, task, limit_error)

        handler = self._handlers.get(task.task_type)
        if handler is None:
            return self._fail_permanently(
                session, task, TaskErrorCode.HANDLER_NOT_FOUND
            )

        try:
            outcome = await handler(session, task)
        except TaskExecutionError as error:
            if error.ai_used:
                self._record_activity(
                    session,
                    task=task,
                    activity_type=TaskActivityType.AI_FAILED,
                    previous_status=TaskStatus.RUNNING,
                    new_status=TaskStatus.RUNNING,
                    error_code=error.error_code,
                )
            if error.retryable:
                return self._handle_retryable_failure(
                    session,
                    task,
                    error.error_code,
                    increment_ai_calls=1 if error.ai_used else 0,
                )
            return self._fail_permanently(
                session,
                task,
                error.error_code,
                increment_ai_calls=1 if error.ai_used else 0,
            )
        except SQLAlchemyError:
            _logger.error(
                "Indisponibilidade do banco ao executar tarefa (task_id=%s).",
                task.id,
            )
            return self._handle_retryable_failure(
                session, task, TaskErrorCode.DATABASE_UNAVAILABLE
            )
        except Exception as error:
            _logger.error(
                "Falha inesperada ao executar tarefa (task_id=%s, tipo=%s).",
                task.id,
                type(error).__name__,
            )
            return self._handle_retryable_failure(
                session, task, TaskErrorCode.INTERNAL_ERROR
            )

        # Caso a tarefa tenha sido pausada/cancelada enquanto executava, preserva o estado.
        latest = self.tasks.get_by_id_and_user(session, task.id, task.user_id)
        if latest is None or latest.status is not TaskStatus.RUNNING:
            return latest or task

        if outcome.ai_used:
            self._record_activity(
                session,
                task=task,
                activity_type=TaskActivityType.AI_CALLED,
                previous_status=TaskStatus.RUNNING,
                new_status=TaskStatus.RUNNING,
                result_code="ai_ok",
                metadata={"ai_provider": outcome.ai_provider},
            )

        now = self._now()
        summary = sanitize_result_summary(
            {
                **outcome.summary,
                "status_code": outcome.result_code,
                "ai_used": outcome.ai_used,
                "ai_provider": outcome.ai_provider,
            }
        )
        completed = self.tasks.transition(
            session,
            task_id=task.id,
            user_id=task.user_id,
            target_status=TaskStatus.COMPLETED,
            now_utc=now,
            result_summary=summary,
            clear_lease=True,
            set_completed_at=True,
            increment_ai_calls=1 if outcome.ai_used else 0,
        )
        assert completed is not None
        self._record_activity(
            session,
            task=completed,
            activity_type=TaskActivityType.COMPLETED,
            previous_status=TaskStatus.RUNNING,
            new_status=TaskStatus.COMPLETED,
            result_code=outcome.result_code,
            metadata={"items_count": (summary or {}).get("items_count")},
        )
        self._notify_task_outcome(completed, outcome.result_code)
        _logger.info(
            "Tarefa concluída (task_id=%s, tipo=%s, tentativas=%d).",
            completed.id,
            completed.task_type.value,
            completed.attempt_count,
        )
        return completed

    def _check_ai_limits(
        self, session: Session, task: AgentTask
    ) -> TaskErrorCode | None:
        if task.ai_calls_count >= self.policy.max_ai_calls_per_task:
            return TaskErrorCode.AI_CALL_LIMIT_EXCEEDED
        window_start = self._now() - timedelta(
            seconds=self.policy.rate_limit_window_seconds
        )
        user_ai_calls = self.tasks.count_user_ai_calls_since(
            session, task.user_id, window_start
        )
        if user_ai_calls >= self.policy.max_ai_calls_per_user_window:
            return TaskErrorCode.AI_CALL_LIMIT_EXCEEDED
        return None

    def _handle_retryable_failure(
        self,
        session: Session,
        task: AgentTask,
        error_code: TaskErrorCode,
        *,
        increment_ai_calls: int = 0,
    ) -> AgentTask:
        latest = self.tasks.get_by_id_and_user(session, task.id, task.user_id)
        if latest is None or latest.status is not TaskStatus.RUNNING:
            return latest or task

        if latest.attempt_count >= latest.max_attempts:
            return self._fail_permanently(
                session,
                latest,
                error_code,
                increment_ai_calls=increment_ai_calls,
            )

        now = self._now()
        backoff = compute_backoff_seconds(
            latest.attempt_count,
            base_seconds=self.policy.base_backoff_seconds,
            max_seconds=self.policy.max_backoff_seconds,
        )
        next_run = now + timedelta(seconds=backoff)
        requeued = self.tasks.transition(
            session,
            task_id=latest.id,
            user_id=latest.user_id,
            target_status=TaskStatus.PENDING,
            now_utc=now,
            error_code=error_code,
            next_run_at=next_run,
            clear_lease=True,
            increment_ai_calls=increment_ai_calls,
        )
        assert requeued is not None
        self._record_activity(
            session,
            task=requeued,
            activity_type=TaskActivityType.RETRY_SCHEDULED,
            previous_status=TaskStatus.RUNNING,
            new_status=TaskStatus.PENDING,
            error_code=error_code,
            result_code="retry_pending",
            metadata={"backoff_seconds": backoff},
        )
        _logger.warning(
            "Retry agendado (task_id=%s, codigo=%s, tentativa=%d, backoff_s=%d).",
            requeued.id,
            error_code.value,
            requeued.attempt_count,
            backoff,
        )
        return requeued

    def _fail_permanently(
        self,
        session: Session,
        task: AgentTask,
        error_code: TaskErrorCode,
        *,
        increment_ai_calls: int = 0,
    ) -> AgentTask:
        now = self._now()
        failed = self.tasks.transition(
            session,
            task_id=task.id,
            user_id=task.user_id,
            target_status=TaskStatus.FAILED,
            now_utc=now,
            error_code=error_code,
            clear_lease=True,
            set_completed_at=True,
            increment_ai_calls=increment_ai_calls,
        )
        assert failed is not None
        self._record_activity(
            session,
            task=failed,
            activity_type=TaskActivityType.FAILED,
            previous_status=task.status,
            new_status=TaskStatus.FAILED,
            error_code=error_code,
            result_code="failed",
        )
        self._notify_task_outcome(failed, "failed")
        _logger.warning(
            "Tarefa falhou definitivamente (task_id=%s, codigo=%s, tentativas=%d).",
            failed.id,
            error_code.value,
            failed.attempt_count,
        )
        return failed

    def recover_interrupted_tasks(
        self, session: Session, *, limit: int = 50
    ) -> tuple[AgentTask, ...]:
        """Recupera tarefas presas em ``running`` com lease expirado."""
        now = self._now()
        expired = self.tasks.list_expired_running(session, now, limit=limit)
        recovered: list[AgentTask] = []
        for task in expired:
            if task.attempt_count >= task.max_attempts:
                updated = self._fail_permanently(
                    session, task, TaskErrorCode.LEASE_EXPIRED
                )
            else:
                backoff = compute_backoff_seconds(
                    task.attempt_count,
                    base_seconds=self.policy.base_backoff_seconds,
                    max_seconds=self.policy.max_backoff_seconds,
                )
                updated = self.tasks.transition(
                    session,
                    task_id=task.id,
                    user_id=task.user_id,
                    target_status=TaskStatus.PENDING,
                    now_utc=now,
                    error_code=TaskErrorCode.LEASE_EXPIRED,
                    next_run_at=now + timedelta(seconds=backoff),
                    clear_lease=True,
                )
                assert updated is not None
                self._record_activity(
                    session,
                    task=updated,
                    activity_type=TaskActivityType.RECOVERED,
                    previous_status=TaskStatus.RUNNING,
                    new_status=TaskStatus.PENDING,
                    error_code=TaskErrorCode.LEASE_EXPIRED,
                    result_code="requeued_after_lease_expiry",
                    metadata={"backoff_seconds": backoff},
                )
            recovered.append(updated)
        return tuple(recovered)

    def pause_task(
        self, session: Session, user_id: UUID, task_id: UUID
    ) -> AgentTask | None:
        """Pausa uma tarefa pendente ou em execução pertencente ao usuário."""
        current = self.tasks.get_by_id_and_user(session, task_id, user_id)
        if current is None:
            return None
        updated = self.tasks.transition(
            session,
            task_id=task_id,
            user_id=user_id,
            target_status=TaskStatus.PAUSED,
            now_utc=self._now(),
            clear_lease=True,
        )
        assert updated is not None
        self._record_activity(
            session,
            task=updated,
            activity_type=TaskActivityType.PAUSED,
            previous_status=current.status,
            new_status=TaskStatus.PAUSED,
            result_code="paused_by_user",
        )
        return updated

    def resume_task(
        self, session: Session, user_id: UUID, task_id: UUID
    ) -> AgentTask | None:
        """Retoma uma tarefa pausada pertencente ao usuário."""
        current = self.tasks.get_by_id_and_user(session, task_id, user_id)
        if current is None:
            return None
        updated = self.tasks.transition(
            session,
            task_id=task_id,
            user_id=user_id,
            target_status=TaskStatus.PENDING,
            now_utc=self._now(),
            next_run_at=self._now(),
        )
        assert updated is not None
        self._record_activity(
            session,
            task=updated,
            activity_type=TaskActivityType.RESUMED,
            previous_status=current.status,
            new_status=TaskStatus.PENDING,
            result_code="resumed_by_user",
        )
        return updated

    def cancel_task(
        self, session: Session, user_id: UUID, task_id: UUID
    ) -> AgentTask | None:
        """Cancela uma tarefa não finalizada pertencente ao usuário."""
        current = self.tasks.get_by_id_and_user(session, task_id, user_id)
        if current is None:
            return None
        updated = self.tasks.transition(
            session,
            task_id=task_id,
            user_id=user_id,
            target_status=TaskStatus.CANCELLED,
            now_utc=self._now(),
            clear_lease=True,
            set_completed_at=True,
        )
        assert updated is not None
        self._record_activity(
            session,
            task=updated,
            activity_type=TaskActivityType.CANCELLED,
            previous_status=current.status,
            new_status=TaskStatus.CANCELLED,
            result_code="cancelled_by_user",
        )
        return updated

    def get_task(
        self, session: Session, user_id: UUID, task_id: UUID
    ) -> AgentTask | None:
        return self.tasks.get_by_id_and_user(session, task_id, user_id)

    def list_tasks(
        self,
        session: Session,
        user_id: UUID,
        *,
        status: TaskStatus | None = None,
        task_type: TaskType | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[AgentTask, ...]:
        return self.tasks.list_by_user(
            session,
            user_id,
            status=status,
            task_type=task_type,
            offset=offset,
            limit=limit,
        )

    def list_task_activities(
        self,
        session: Session,
        user_id: UUID,
        task_id: UUID,
        *,
        offset: int = 0,
        limit: int = 100,
    ) -> tuple[TaskActivity, ...] | None:
        task = self.tasks.get_by_id_and_user(session, task_id, user_id)
        if task is None:
            return None
        return self.activities.list_by_task_and_user(
            session, task_id, user_id, offset=offset, limit=limit
        )

    def list_user_activities(
        self,
        session: Session,
        user_id: UUID,
        *,
        activity_type: TaskActivityType | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[TaskActivity, ...]:
        return self.activities.list_by_user(
            session, user_id, activity_type=activity_type, offset=offset, limit=limit
        )

    async def _handle_job_search(
        self, session: Session, task: AgentTask
    ) -> HandlerOutcome:
        outcome = await NexusService().search(
            session, task.user_id, self.job_search_providers
        )
        if outcome.state is NexusActivityResult.FAILED:
            raise TaskExecutionError(
                TaskErrorCode.PROVIDERS_UNAVAILABLE, retryable=True
            )
        if outcome.state is NexusActivityResult.BLOCKED:
            reason = (
                outcome.reason_code.value if outcome.reason_code else "blocked"
            )
            return HandlerOutcome(
                result_code="blocked",
                summary={"reason_code": reason, "items_count": 0},
            )
        items_count = len(outcome.result.items) if outcome.result is not None else 0
        return HandlerOutcome(
            result_code="completed",
            summary={
                "items_count": items_count,
                "reason_code": (
                    outcome.reason_code.value if outcome.reason_code else None
                ),
            },
        )

    async def _handle_compatibility_check(
        self, session: Session, task: AgentTask
    ) -> HandlerOutcome:
        raw_vacancy_id = task.payload.get("vacancy_id")
        if not raw_vacancy_id:
            raise TaskExecutionError(TaskErrorCode.INVALID_PAYLOAD, retryable=False)
        try:
            vacancy_id = UUID(str(raw_vacancy_id))
        except ValueError:
            raise TaskExecutionError(
                TaskErrorCode.INVALID_PAYLOAD, retryable=False
            ) from None
        outcome = NexusService().compatibility(session, task.user_id, vacancy_id)
        if not outcome.vacancy_found:
            raise TaskExecutionError(TaskErrorCode.VACANCY_NOT_FOUND, retryable=False)
        if outcome.result is None:
            return HandlerOutcome(
                result_code="blocked",
                summary={
                    "reason_code": (
                        outcome.reason_code.value
                        if outcome.reason_code
                        else TaskErrorCode.PROFILE_MISSING.value
                    ),
                    "vacancy_id": str(vacancy_id),
                },
            )
        return HandlerOutcome(
            result_code="completed",
            summary={
                "vacancy_id": str(vacancy_id),
                "items_count": len(outcome.result.assessments),
            },
        )

    async def _handle_draft_preparation(
        self, session: Session, task: AgentTask
    ) -> HandlerOutcome:
        raw_vacancy_id = task.payload.get("vacancy_id")
        if not raw_vacancy_id:
            raise TaskExecutionError(TaskErrorCode.INVALID_PAYLOAD, retryable=False)
        try:
            vacancy_id = UUID(str(raw_vacancy_id))
        except ValueError:
            raise TaskExecutionError(
                TaskErrorCode.INVALID_PAYLOAD, retryable=False
            ) from None
        outcome = NexusService().prepare_draft(session, task.user_id, vacancy_id)
        if not outcome.vacancy_found:
            raise TaskExecutionError(TaskErrorCode.VACANCY_NOT_FOUND, retryable=False)
        if outcome.draft is None:
            code = (
                TaskErrorCode.DRAFT_CONFLICT
                if outcome.reason_code
                and outcome.reason_code.value == "draft_conflict"
                else TaskErrorCode.DRAFT_PREPARATION_FAILED
            )
            raise TaskExecutionError(code, retryable=False)
        return HandlerOutcome(
            result_code="completed",
            summary={
                "vacancy_id": str(vacancy_id),
                "draft_id": str(outcome.draft.id),
                "items_count": len(outcome.draft.items),
            },
        )

    async def _handle_ai_summary(
        self, _session: Session, task: AgentTask
    ) -> HandlerOutcome:
        if self.ai_gateway is None or not self.ai_gateway.is_available:
            raise TaskExecutionError(
                TaskErrorCode.AI_PROVIDER_NOT_CONFIGURED,
                retryable=False,
                ai_used=False,
            )
        contents = task.payload.get("contents", "") if task.payload else ""
        if not contents or not contents.strip():
            raise TaskExecutionError(
                TaskErrorCode.INVALID_PAYLOAD,
                retryable=False,
                ai_used=False,
            )
        try:
            response = await self.ai_gateway.execute(
                AiGatewayRequest(
                    task_type=task.task_type.value,
                    correlation_id=str(task.id),
                    user_id=task.user_id,
                    contents=contents,
                )
            )
        except AiGatewayUnavailableError:
            raise TaskExecutionError(
                TaskErrorCode.AI_PROVIDER_UNAVAILABLE,
                retryable=True,
                ai_used=True,
            ) from None
        except AiGatewayPermanentError:
            raise TaskExecutionError(
                TaskErrorCode.AI_PROVIDER_NOT_CONFIGURED,
                retryable=False,
                ai_used=True,
            ) from None
        except AiGatewayError as error:
            raise TaskExecutionError(
                TaskErrorCode.AI_PROVIDER_UNAVAILABLE,
                retryable=error.retryable,
                ai_used=True,
            ) from None

        return HandlerOutcome(
            result_code=response.status_code,
            summary={"items_count": response.items_count},
            ai_used=True,
            ai_provider=response.provider_id,
        )

    async def _handle_maintenance(
        self, session: Session, _task: AgentTask
    ) -> HandlerOutcome:
        recovered = self.recover_interrupted_tasks(session)
        return HandlerOutcome(
            result_code="completed",
            summary={"recovered_count": len(recovered)},
        )
