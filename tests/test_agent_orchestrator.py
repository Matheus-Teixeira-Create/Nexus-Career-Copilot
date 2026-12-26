"""Testes do Agent Orchestrator: estados, retry, backoff, IA, concorrência e isolamento."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
from uuid import UUID, uuid4

import pytest
from sqlalchemy.exc import OperationalError

from app.db.models import AgentTaskORM, UserORM
from app.models.task import (
    InvalidTaskTransitionError,
    TaskAuthorizationError,
    TaskErrorCode,
    TaskStatus,
    TaskType,
    TaskValidationError,
    validate_task_transition,
)
from app.models.task_activity import TaskActivityType
from app.providers.ai_gateway import (
    AiGatewayPermanentError,
    AiGatewayRequest,
    AiGatewayResponse,
    AiGatewayUnavailableError,
)
from app.services.agent_orchestrator import (
    AgentOrchestrator,
    HandlerOutcome,
    OrchestratorPolicy,
    TaskExecutionError,
    TaskRateLimitError,
    compute_backoff_seconds,
)


def _create_user(session) -> UUID:
    user = UserORM(id=uuid4(), is_active=True, email_verified=True)
    session.add(user)
    session.commit()
    return user.id


class _FakeClock:
    def __init__(self, start: datetime | None = None) -> None:
        self.current = start or datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.current

    def advance(self, seconds: int) -> None:
        self.current = self.current + timedelta(seconds=seconds)


class _FakeAiGateway:
    def __init__(
        self,
        *,
        available: bool = True,
        error: Exception | None = None,
        provider_id: str = "fake-free-llm",
    ) -> None:
        self.provider_id = provider_id
        self.is_available = available
        self._error = error
        self.calls: list[AiGatewayRequest] = []

    async def execute(self, request: AiGatewayRequest) -> AiGatewayResponse:
        self.calls.append(request)
        if self._error is not None:
            raise self._error
        return AiGatewayResponse(
            provider_id=self.provider_id, status_code="ok", items_count=1
        )


def test_valid_and_invalid_state_transitions() -> None:
    validate_task_transition(TaskStatus.PENDING, TaskStatus.RUNNING)
    validate_task_transition(TaskStatus.PENDING, TaskStatus.PAUSED)
    validate_task_transition(TaskStatus.PENDING, TaskStatus.CANCELLED)
    validate_task_transition(TaskStatus.RUNNING, TaskStatus.COMPLETED)
    validate_task_transition(TaskStatus.RUNNING, TaskStatus.PENDING)
    validate_task_transition(TaskStatus.PAUSED, TaskStatus.PENDING)
    validate_task_transition(TaskStatus.PAUSED, TaskStatus.CANCELLED)

    with pytest.raises(InvalidTaskTransitionError):
        validate_task_transition(TaskStatus.COMPLETED, TaskStatus.RUNNING)
    with pytest.raises(InvalidTaskTransitionError):
        validate_task_transition(TaskStatus.FAILED, TaskStatus.PENDING)
    with pytest.raises(InvalidTaskTransitionError):
        validate_task_transition(TaskStatus.CANCELLED, TaskStatus.PENDING)
    with pytest.raises(InvalidTaskTransitionError):
        validate_task_transition(TaskStatus.PAUSED, TaskStatus.COMPLETED)


def test_backoff_exponential_and_capped() -> None:
    assert compute_backoff_seconds(1, base_seconds=5, max_seconds=60) == 5
    assert compute_backoff_seconds(2, base_seconds=5, max_seconds=60) == 10
    assert compute_backoff_seconds(3, base_seconds=5, max_seconds=60) == 20
    assert compute_backoff_seconds(10, base_seconds=5, max_seconds=60) == 60


def test_enqueue_and_dispatch_persists_state_and_skips_unnecessary_ai(db_session) -> None:
    user_id = _create_user(db_session)
    gateway = _FakeAiGateway()
    orchestrator = AgentOrchestrator(ai_gateway=gateway)

    result = orchestrator.enqueue_task(
        db_session,
        user_id=user_id,
        task_type=TaskType.JOB_SEARCH,
        payload={"trigger": "manual"},
    )
    assert result.created is True
    assert result.task.status is TaskStatus.PENDING

    completed = asyncio.run(orchestrator.dispatch_next(db_session))
    assert completed is not None
    assert completed.id == result.task.id
    assert completed.status is TaskStatus.COMPLETED
    assert completed.attempt_count == 1
    assert completed.started_at is not None
    assert completed.completed_at is not None
    assert completed.result_summary is not None
    assert completed.result_summary["ai_used"] is False
    assert gateway.calls == []

    activities = orchestrator.list_task_activities(db_session, user_id, completed.id)
    assert activities is not None
    types = [item.activity_type for item in activities]
    assert TaskActivityType.CREATED in types
    assert TaskActivityType.STARTED in types
    assert TaskActivityType.AI_SKIPPED in types
    assert TaskActivityType.COMPLETED in types


def test_enqueue_rejects_sensitive_task_without_explicit_approval(db_session) -> None:
    user_id = _create_user(db_session)
    orchestrator = AgentOrchestrator()
    with pytest.raises(TaskAuthorizationError):
        orchestrator.enqueue_task(
            db_session,
            user_id=user_id,
            task_type=TaskType.AI_SUMMARY,
            payload={"contents": "conteúdo de teste"},
            approved_by_user=False,
        )


def test_enqueue_rejects_pii_or_prompt_keys_in_payload(db_session) -> None:
    user_id = _create_user(db_session)
    orchestrator = AgentOrchestrator()
    with pytest.raises(TaskValidationError):
        orchestrator.enqueue_task(
            db_session,
            user_id=user_id,
            task_type=TaskType.JOB_SEARCH,
            payload={"prompt": "meu curriculo completo"},
        )


def test_idempotency_prevents_duplicate_tasks_per_user(db_session) -> None:
    user_a = _create_user(db_session)
    user_b = _create_user(db_session)
    orchestrator = AgentOrchestrator()

    first = orchestrator.enqueue_task(
        db_session,
        user_id=user_a,
        task_type=TaskType.JOB_SEARCH,
        idempotency_key="daily-2026-12-24",
    )
    second = orchestrator.enqueue_task(
        db_session,
        user_id=user_a,
        task_type=TaskType.JOB_SEARCH,
        idempotency_key="daily-2026-12-24",
    )
    other_user = orchestrator.enqueue_task(
        db_session,
        user_id=user_b,
        task_type=TaskType.JOB_SEARCH,
        idempotency_key="daily-2026-12-24",
    )

    assert first.created is True
    assert second.created is False
    assert second.task.id == first.task.id
    assert other_user.created is True
    assert other_user.task.id != first.task.id

    activities = orchestrator.list_task_activities(db_session, user_a, first.task.id)
    assert activities is not None
    assert any(a.activity_type is TaskActivityType.DEDUPLICATED for a in activities)


def test_retry_with_exponential_backoff_and_final_failure(db_session) -> None:
    user_id = _create_user(db_session)
    clock = _FakeClock()
    orchestrator = AgentOrchestrator(
        policy=OrchestratorPolicy(
            max_attempts=3, base_backoff_seconds=10, max_backoff_seconds=60
        ),
        clock=clock,
    )

    async def always_transient_error(_session, _task) -> HandlerOutcome:
        raise TaskExecutionError(
            TaskErrorCode.PROVIDERS_UNAVAILABLE, retryable=True
        )

    orchestrator.register_handler(TaskType.JOB_SEARCH, always_transient_error)
    task = orchestrator.enqueue_task(
        db_session, user_id=user_id, task_type=TaskType.JOB_SEARCH
    ).task

    attempt1 = asyncio.run(orchestrator.dispatch_next(db_session))
    assert attempt1 is not None
    assert attempt1.status is TaskStatus.PENDING
    assert attempt1.attempt_count == 1
    assert attempt1.error_code is TaskErrorCode.PROVIDERS_UNAVAILABLE
    assert attempt1.next_run_at == clock.current + timedelta(seconds=10)

    # Não deve despachar antes do backoff expirar.
    assert asyncio.run(orchestrator.dispatch_next(db_session)) is None

    clock.advance(10)
    attempt2 = asyncio.run(orchestrator.dispatch_next(db_session))
    assert attempt2 is not None
    assert attempt2.status is TaskStatus.PENDING
    assert attempt2.attempt_count == 2
    assert attempt2.next_run_at == clock.current + timedelta(seconds=20)

    clock.advance(20)
    attempt3 = asyncio.run(orchestrator.dispatch_next(db_session))
    assert attempt3 is not None
    assert attempt3.status is TaskStatus.FAILED
    assert attempt3.attempt_count == 3
    assert attempt3.completed_at is not None

    activities = orchestrator.list_task_activities(db_session, user_id, task.id)
    assert activities is not None
    activity_types = [a.activity_type for a in activities]
    assert activity_types.count(TaskActivityType.RETRY_SCHEDULED) == 2
    assert activity_types.count(TaskActivityType.FAILED) == 1


def test_permanent_failure_does_not_retry(db_session) -> None:
    user_id = _create_user(db_session)
    orchestrator = AgentOrchestrator(policy=OrchestratorPolicy(max_attempts=3))

    async def permanent_fail(_session, _task) -> HandlerOutcome:
        raise TaskExecutionError(TaskErrorCode.INVALID_PAYLOAD, retryable=False)

    orchestrator.register_handler(TaskType.JOB_SEARCH, permanent_fail)
    orchestrator.enqueue_task(
        db_session, user_id=user_id, task_type=TaskType.JOB_SEARCH
    )

    result = asyncio.run(orchestrator.dispatch_next(db_session))
    assert result is not None
    assert result.status is TaskStatus.FAILED
    assert result.attempt_count == 1
    assert result.error_code is TaskErrorCode.INVALID_PAYLOAD


def test_recover_interrupted_tasks_requeues_or_fails_when_exhausted(db_session) -> None:
    user_id = _create_user(db_session)
    clock = _FakeClock()
    orchestrator = AgentOrchestrator(
        policy=OrchestratorPolicy(max_attempts=2, base_backoff_seconds=5),
        clock=clock,
    )

    t1 = orchestrator.enqueue_task(
        db_session, user_id=user_id, task_type=TaskType.JOB_SEARCH
    ).task
    t2 = orchestrator.enqueue_task(
        db_session, user_id=user_id, task_type=TaskType.JOB_SEARCH
    ).task

    row1 = db_session.get(AgentTaskORM, t1.id)
    row1.status = TaskStatus.RUNNING.value
    row1.attempt_count = 1
    row1.lease_expires_at = clock.current - timedelta(seconds=1)
    row1.worker_id = "crashed-worker"

    row2 = db_session.get(AgentTaskORM, t2.id)
    row2.status = TaskStatus.RUNNING.value
    row2.attempt_count = 2
    row2.lease_expires_at = clock.current - timedelta(seconds=1)
    row2.worker_id = "crashed-worker"
    db_session.flush()

    recovered = orchestrator.recover_interrupted_tasks(db_session)
    assert len(recovered) == 2
    by_id = {item.id: item for item in recovered}
    assert by_id[t1.id].status is TaskStatus.PENDING
    assert by_id[t1.id].error_code is TaskErrorCode.LEASE_EXPIRED
    assert by_id[t2.id].status is TaskStatus.FAILED
    assert by_id[t2.id].error_code is TaskErrorCode.LEASE_EXPIRED


def test_pause_resume_and_cancel_controls_and_isolation(db_session) -> None:
    user_a = _create_user(db_session)
    user_b = _create_user(db_session)
    orchestrator = AgentOrchestrator()
    task = orchestrator.enqueue_task(
        db_session, user_id=user_a, task_type=TaskType.JOB_SEARCH
    ).task

    # Outro usuário não pode consultar nem controlar.
    assert orchestrator.get_task(db_session, user_b, task.id) is None
    assert orchestrator.pause_task(db_session, user_b, task.id) is None
    assert orchestrator.list_task_activities(db_session, user_b, task.id) is None

    paused = orchestrator.pause_task(db_session, user_a, task.id)
    assert paused is not None and paused.status is TaskStatus.PAUSED

    resumed = orchestrator.resume_task(db_session, user_a, task.id)
    assert resumed is not None and resumed.status is TaskStatus.PENDING

    cancelled = orchestrator.cancel_task(db_session, user_a, task.id)
    assert cancelled is not None and cancelled.status is TaskStatus.CANCELLED

    with pytest.raises(InvalidTaskTransitionError):
        orchestrator.resume_task(db_session, user_a, task.id)


def test_concurrency_limit_blocks_excess_dispatch(db_session) -> None:
    user_id = _create_user(db_session)
    orchestrator = AgentOrchestrator(
        policy=OrchestratorPolicy(max_concurrent_tasks=1)
    )
    running_task = orchestrator.enqueue_task(
        db_session, user_id=user_id, task_type=TaskType.JOB_SEARCH
    ).task
    orchestrator.enqueue_task(
        db_session, user_id=user_id, task_type=TaskType.JOB_SEARCH
    )

    row = db_session.get(AgentTaskORM, running_task.id)
    row.status = TaskStatus.RUNNING.value
    row.lease_expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    db_session.flush()

    assert asyncio.run(orchestrator.dispatch_next(db_session)) is None


def test_rate_limit_enforced_per_user(db_session) -> None:
    user_a = _create_user(db_session)
    user_b = _create_user(db_session)
    orchestrator = AgentOrchestrator(
        policy=OrchestratorPolicy(max_tasks_per_user_window=2)
    )
    orchestrator.enqueue_task(db_session, user_id=user_a, task_type=TaskType.JOB_SEARCH)
    orchestrator.enqueue_task(db_session, user_id=user_a, task_type=TaskType.JOB_SEARCH)
    with pytest.raises(TaskRateLimitError):
        orchestrator.enqueue_task(
            db_session, user_id=user_a, task_type=TaskType.JOB_SEARCH
        )
    # Usuário B tem sua própria cota.
    other = orchestrator.enqueue_task(
        db_session, user_id=user_b, task_type=TaskType.JOB_SEARCH
    )
    assert other.created is True


def test_ai_gateway_success_unavailable_and_permanent_failure(db_session) -> None:
    user_id = _create_user(db_session)

    # 1. Sucesso
    gateway_ok = _FakeAiGateway(available=True)
    orch_ok = AgentOrchestrator(ai_gateway=gateway_ok)
    t_ok = orch_ok.enqueue_task(
        db_session,
        user_id=user_id,
        task_type=TaskType.AI_SUMMARY,
        payload={"contents": "conteúdo de teste"},
        approved_by_user=True,
    ).task
    res_ok = asyncio.run(orch_ok.execute_task(db_session, user_id=user_id, task_id=t_ok.id))
    assert res_ok is not None and res_ok.status is TaskStatus.COMPLETED
    assert res_ok.ai_calls_count == 1
    assert len(gateway_ok.calls) == 1

    # 2. Indisponibilidade transitória -> retry
    gateway_down = _FakeAiGateway(available=True, error=AiGatewayUnavailableError())
    orch_down = AgentOrchestrator(
        ai_gateway=gateway_down,
        policy=OrchestratorPolicy(max_attempts=2, base_backoff_seconds=5),
    )
    t_down = orch_down.enqueue_task(
        db_session,
        user_id=user_id,
        task_type=TaskType.AI_SUMMARY,
        payload={"contents": "conteúdo de teste"},
        approved_by_user=True,
    ).task
    res_down = asyncio.run(
        orch_down.execute_task(db_session, user_id=user_id, task_id=t_down.id)
    )
    assert res_down is not None and res_down.status is TaskStatus.PENDING
    assert res_down.error_code is TaskErrorCode.AI_PROVIDER_UNAVAILABLE

    # 3. Falha permanente / provedor não configurado -> failed
    gateway_perm = _FakeAiGateway(available=True, error=AiGatewayPermanentError())
    orch_perm = AgentOrchestrator(ai_gateway=gateway_perm)
    t_perm = orch_perm.enqueue_task(
        db_session,
        user_id=user_id,
        task_type=TaskType.AI_SUMMARY,
        payload={"contents": "conteúdo de teste"},
        approved_by_user=True,
    ).task
    res_perm = asyncio.run(
        orch_perm.execute_task(db_session, user_id=user_id, task_id=t_perm.id)
    )
    assert res_perm is not None and res_perm.status is TaskStatus.FAILED
    assert res_perm.error_code is TaskErrorCode.AI_PROVIDER_NOT_CONFIGURED


def test_database_error_during_handler_schedules_retry_without_leaking_details(
    db_session, caplog
) -> None:
    user_id = _create_user(db_session)
    orchestrator = AgentOrchestrator(policy=OrchestratorPolicy(max_attempts=3))

    async def db_unavailable(_session, _task) -> HandlerOutcome:
        raise OperationalError("SELECT 1", {}, Exception("secret-dsn-password"))

    orchestrator.register_handler(TaskType.JOB_SEARCH, db_unavailable)
    orchestrator.enqueue_task(
        db_session, user_id=user_id, task_type=TaskType.JOB_SEARCH
    )

    with caplog.at_level(logging.WARNING):
        result = asyncio.run(orchestrator.dispatch_next(db_session))
    assert result is not None
    assert result.status is TaskStatus.PENDING
    assert result.error_code is TaskErrorCode.DATABASE_UNAVAILABLE
    assert "secret-dsn-password" not in caplog.text


def test_activity_repository_is_append_only() -> None:
    from app.repositories.task_activity_repository import TaskActivityRepository

    repo = TaskActivityRepository()
    assert not hasattr(repo, "update")
    assert not hasattr(repo, "delete")


def test_ai_summary_with_valid_content_passes_through(db_session) -> None:
    """AI_SUMMARY com conteúdo válido é enfileirado e executado."""
    user_id = _create_user(db_session)
    gateway = _FakeAiGateway(available=True)
    orchestrator = AgentOrchestrator(ai_gateway=gateway)

    task = orchestrator.enqueue_task(
        db_session,
        user_id=user_id,
        task_type=TaskType.AI_SUMMARY,
        payload={"contents": "Resumir este documento de exemplo."},
        approved_by_user=True,
    ).task

    result = asyncio.run(
        orchestrator.execute_task(db_session, user_id=user_id, task_id=task.id)
    )
    assert result is not None
    assert result.status is TaskStatus.COMPLETED
    assert len(gateway.calls) == 1
    assert gateway.calls[0].contents == "Resumir este documento de exemplo."
    assert gateway.calls[0].user_id == user_id
    assert gateway.calls[0].correlation_id == str(task.id)


def test_ai_summary_without_contents_is_rejected(db_session) -> None:
    """AI_SUMMARY sem contents no payload é rejeitado no enfileiramento."""
    user_id = _create_user(db_session)
    orchestrator = AgentOrchestrator()

    with pytest.raises(TaskValidationError):
        orchestrator.enqueue_task(
            db_session,
            user_id=user_id,
            task_type=TaskType.AI_SUMMARY,
            payload={},
            approved_by_user=True,
        )


def test_ai_summary_with_empty_contents_is_rejected(db_session) -> None:
    """AI_SUMMARY com contents vazio é rejeitado no enfileiramento."""
    user_id = _create_user(db_session)
    orchestrator = AgentOrchestrator()

    with pytest.raises(TaskValidationError):
        orchestrator.enqueue_task(
            db_session,
            user_id=user_id,
            task_type=TaskType.AI_SUMMARY,
            payload={"contents": "   "},
            approved_by_user=True,
        )


def test_ai_summary_with_contents_too_long_is_rejected(db_session) -> None:
    """AI_SUMMARY com contents excedendo o limite é rejeitado."""
    user_id = _create_user(db_session)
    orchestrator = AgentOrchestrator()
    long_content = "x" * 4001

    with pytest.raises(TaskValidationError):
        orchestrator.enqueue_task(
            db_session,
            user_id=user_id,
            task_type=TaskType.AI_SUMMARY,
            payload={"contents": long_content},
            approved_by_user=True,
        )


def test_contents_rejected_for_non_ai_summary_task(db_session) -> None:
    """contents em payload de tarefa não-AI_SUMMARY é rejeitado."""
    user_id = _create_user(db_session)
    orchestrator = AgentOrchestrator()

    with pytest.raises(TaskValidationError):
        orchestrator.enqueue_task(
            db_session,
            user_id=user_id,
            task_type=TaskType.JOB_SEARCH,
            payload={"contents": "conteúdo arbitrário"},
        )


def test_ai_summary_content_reaches_gateway(db_session) -> None:
    """O conteúdo validado chega ao AI Gateway via adaptador."""
    user_id = _create_user(db_session)
    gateway = _FakeAiGateway(available=True)
    orchestrator = AgentOrchestrator(ai_gateway=gateway)

    content = "Texto real da tarefa para resumo por IA."
    task = orchestrator.enqueue_task(
        db_session,
        user_id=user_id,
        task_type=TaskType.AI_SUMMARY,
        payload={"contents": content},
        approved_by_user=True,
    ).task

    result = asyncio.run(
        orchestrator.execute_task(db_session, user_id=user_id, task_id=task.id)
    )
    assert result is not None
    assert result.status is TaskStatus.COMPLETED
    assert len(gateway.calls) == 1
    assert gateway.calls[0].contents == content
    assert gateway.calls[0].user_id == user_id


def test_ai_summary_same_user_shares_cota(db_session) -> None:
    """Duas tarefas AI_SUMMARY do mesmo usuário chamam o gateway separadamente."""
    user_id = _create_user(db_session)
    gateway = _FakeAiGateway(available=True)
    orchestrator = AgentOrchestrator(ai_gateway=gateway)

    task_a = orchestrator.enqueue_task(
        db_session,
        user_id=user_id,
        task_type=TaskType.AI_SUMMARY,
        payload={"contents": "conteúdo da tarefa A"},
        approved_by_user=True,
    ).task
    task_b = orchestrator.enqueue_task(
        db_session,
        user_id=user_id,
        task_type=TaskType.AI_SUMMARY,
        payload={"contents": "conteúdo da tarefa B"},
        approved_by_user=True,
    ).task

    assert task_a.id != task_b.id

    res_a = asyncio.run(
        orchestrator.execute_task(db_session, user_id=user_id, task_id=task_a.id)
    )
    res_b = asyncio.run(
        orchestrator.execute_task(db_session, user_id=user_id, task_id=task_b.id)
    )

    assert res_a.status is TaskStatus.COMPLETED
    assert res_b.status is TaskStatus.COMPLETED
    assert len(gateway.calls) == 2
    assert gateway.calls[0].contents == "conteúdo da tarefa A"
    assert gateway.calls[1].contents == "conteúdo da tarefa B"
    assert gateway.calls[0].user_id == user_id
    assert gateway.calls[1].user_id == user_id


def test_ai_summary_different_users_isolated(db_session) -> None:
    """Usuários diferentes mantêm isolamento de conteúdo e identidade."""
    user_a = _create_user(db_session)
    user_b = _create_user(db_session)
    gateway = _FakeAiGateway(available=True)
    orchestrator = AgentOrchestrator(ai_gateway=gateway)

    task_a = orchestrator.enqueue_task(
        db_session,
        user_id=user_a,
        task_type=TaskType.AI_SUMMARY,
        payload={"contents": "conteúdo do usuário A"},
        approved_by_user=True,
    ).task
    task_b = orchestrator.enqueue_task(
        db_session,
        user_id=user_b,
        task_type=TaskType.AI_SUMMARY,
        payload={"contents": "conteúdo do usuário B"},
        approved_by_user=True,
    ).task

    res_a = asyncio.run(
        orchestrator.execute_task(db_session, user_id=user_a, task_id=task_a.id)
    )
    res_b = asyncio.run(
        orchestrator.execute_task(db_session, user_id=user_b, task_id=task_b.id)
    )

    assert res_a.status is TaskStatus.COMPLETED
    assert res_b.status is TaskStatus.COMPLETED
    assert len(gateway.calls) == 2
    assert gateway.calls[0].user_id == user_a
    assert gateway.calls[0].contents == "conteúdo do usuário A"
    assert gateway.calls[1].user_id == user_b
    assert gateway.calls[1].contents == "conteúdo do usuário B"


def test_sanitize_task_payload_allows_contents_for_ai_summary() -> None:
    """sanitize_task_payload aceita 'contents' quando presente e válido."""
    from app.models.task import sanitize_task_payload

    result = sanitize_task_payload({"contents": "texto válido"})
    assert result == {"contents": "texto válido"}


def test_sanitize_task_payload_rejects_empty_contents() -> None:
    """sanitize_task_payload rejeita 'contents' vazio ou apenas espaços."""
    from app.models.task import sanitize_task_payload, TaskValidationError

    with pytest.raises(TaskValidationError):
        sanitize_task_payload({"contents": ""})
    with pytest.raises(TaskValidationError):
        sanitize_task_payload({"contents": "   "})


def test_sanitize_task_payload_rejects_contents_too_long() -> None:
    """sanitize_task_payload rejeita 'contents' acima do limite."""
    from app.models.task import (
        MAX_CONTENTS_LENGTH,
        sanitize_task_payload,
        TaskValidationError,
    )

    with pytest.raises(TaskValidationError):
        sanitize_task_payload({"contents": "x" * (MAX_CONTENTS_LENGTH + 1)})


def test_sanitize_task_payload_rejects_non_string_contents() -> None:
    """sanitize_task_payload rejeita 'contents' que não é string."""
    from app.models.task import sanitize_task_payload, TaskValidationError

    with pytest.raises(TaskValidationError):
        sanitize_task_payload({"contents": 123})
