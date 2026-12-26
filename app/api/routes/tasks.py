"""Rotas autenticadas para controle de tarefas persistentes e agendamentos."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.task import (
    AgentTask,
    InvalidTaskTransitionError,
    TaskAuthorizationError,
    TaskStatus,
    TaskType,
    TaskValidationError,
)
from app.models.task_activity import TaskActivity, TaskActivityType
from app.models.task_schedule import TaskSchedule
from app.schemas.tasks import (
    TaskActivityListResponse,
    TaskActivityResponse,
    TaskCreateRequest,
    TaskListResponse,
    TaskResponse,
    TaskScheduleListResponse,
    TaskScheduleResponse,
    TaskScheduleUpsertRequest,
)
from app.services.agent_orchestrator import AgentOrchestrator, TaskRateLimitError
from app.services.agent_scheduler import AgentScheduler
from app.services.authentication_service import AuthenticatedPrincipal


router = APIRouter(prefix="/me/tasks", tags=["tasks"])


def _reject_user_id(request: Request) -> None:
    if "user_id" in request.query_params:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="O parâmetro user_id não é aceito.",
        )


def _get_orchestrator(request: Request) -> AgentOrchestrator:
    orchestrator = getattr(request.app.state, "agent_orchestrator", None)
    if orchestrator is None:
        orchestrator = AgentOrchestrator(
            job_search_providers=tuple(
                getattr(request.app.state, "job_search_providers", ())
            )
        )
        request.app.state.agent_orchestrator = orchestrator
    return orchestrator


def _get_scheduler(request: Request) -> AgentScheduler:
    scheduler = getattr(request.app.state, "agent_scheduler", None)
    if scheduler is None:
        scheduler = AgentScheduler(_get_orchestrator(request))
        request.app.state.agent_scheduler = scheduler
    return scheduler


def _task_response(task: AgentTask) -> TaskResponse:
    return TaskResponse(
        id=task.id,
        task_type=task.task_type,
        status=task.status,
        idempotency_key=task.idempotency_key,
        payload=task.payload,
        result_summary=task.result_summary,
        error_code=task.error_code,
        attempt_count=task.attempt_count,
        max_attempts=task.max_attempts,
        next_run_at=task.next_run_at,
        lease_expires_at=task.lease_expires_at,
        approved_by_user=task.approved_by_user,
        requires_ai=task.requires_ai,
        ai_calls_count=task.ai_calls_count,
        version=task.version,
        created_at=task.created_at,
        started_at=task.started_at,
        completed_at=task.completed_at,
        updated_at=task.updated_at,
    )


def _activity_response(activity: TaskActivity) -> TaskActivityResponse:
    return TaskActivityResponse(
        id=activity.id,
        task_id=activity.task_id,
        activity_type=activity.activity_type,
        previous_status=activity.previous_status,
        new_status=activity.new_status,
        result_code=activity.result_code,
        error_code=activity.error_code,
        attempt_number=activity.attempt_number,
        metadata=activity.metadata,
        occurred_at=activity.occurred_at,
    )


def _schedule_response(schedule: TaskSchedule) -> TaskScheduleResponse:
    return TaskScheduleResponse(
        id=schedule.id,
        task_type=schedule.task_type,
        timezone=schedule.timezone,
        run_hour=schedule.run_hour,
        run_minute=schedule.run_minute,
        enabled=schedule.enabled,
        last_window_key=schedule.last_window_key,
        last_run_at=schedule.last_run_at,
        next_run_at=schedule.next_run_at,
        created_at=schedule.created_at,
        updated_at=schedule.updated_at,
    )


@router.post(
    "",
    response_model=TaskResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(_reject_user_id)],
)
def create_task(
    request: Request,
    payload: TaskCreateRequest,
    response: Response,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> TaskResponse:
    orchestrator = _get_orchestrator(request)
    try:
        result = orchestrator.enqueue_task(
            session,
            user_id=principal.user.id,
            task_type=payload.task_type,
            payload=payload.payload,
            idempotency_key=payload.idempotency_key,
            max_attempts=payload.max_attempts,
            approved_by_user=payload.approved_by_user,
            requires_ai=payload.requires_ai,
        )
    except TaskAuthorizationError:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="A tarefa solicitada exige aprovação explícita do usuário.",
        ) from None
    except TaskValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    except TaskRateLimitError:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Limite de criação de tarefas atingido. Tente novamente mais tarde.",
        ) from None
    except SQLAlchemyError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Serviço indisponível.",
        ) from None

    if not result.created:
        response.status_code = status.HTTP_200_OK
    return _task_response(result.task)


@router.get(
    "",
    response_model=TaskListResponse,
    dependencies=[Depends(_reject_user_id)],
)
def list_tasks(
    request: Request,
    task_status: TaskStatus | None = Query(default=None, alias="status"),
    task_type: TaskType | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> TaskListResponse:
    orchestrator = _get_orchestrator(request)
    tasks = orchestrator.list_tasks(
        session,
        principal.user.id,
        status=task_status,
        task_type=task_type,
        offset=offset,
        limit=limit,
    )
    return TaskListResponse(
        items=tuple(_task_response(item) for item in tasks),
        offset=offset,
        limit=limit,
    )


@router.get(
    "/activities",
    response_model=TaskActivityListResponse,
    dependencies=[Depends(_reject_user_id)],
)
def list_user_task_activities(
    request: Request,
    activity_type: TaskActivityType | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> TaskActivityListResponse:
    orchestrator = _get_orchestrator(request)
    activities = orchestrator.list_user_activities(
        session,
        principal.user.id,
        activity_type=activity_type,
        offset=offset,
        limit=limit,
    )
    return TaskActivityListResponse(
        items=tuple(_activity_response(item) for item in activities),
        offset=offset,
        limit=limit,
    )


@router.get(
    "/schedules",
    response_model=TaskScheduleListResponse,
    dependencies=[Depends(_reject_user_id)],
)
def list_task_schedules(
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> TaskScheduleListResponse:
    scheduler = _get_scheduler(request)
    schedules = scheduler.list_user_schedules(session, principal.user.id)
    return TaskScheduleListResponse(
        items=tuple(_schedule_response(item) for item in schedules)
    )


@router.put(
    "/schedules/{task_type}",
    response_model=TaskScheduleResponse,
    dependencies=[Depends(_reject_user_id)],
)
def upsert_task_schedule(
    request: Request,
    task_type: TaskType,
    payload: TaskScheduleUpsertRequest,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> TaskScheduleResponse:
    scheduler = _get_scheduler(request)
    try:
        schedule = scheduler.configure_schedule(
            session,
            user_id=principal.user.id,
            task_type=task_type,
            tz_name=payload.timezone,
            run_hour=payload.run_hour,
            run_minute=payload.run_minute,
            enabled=payload.enabled,
        )
    except TaskValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    return _schedule_response(schedule)


@router.delete(
    "/schedules/{task_type}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(_reject_user_id)],
)
def delete_task_schedule(
    request: Request,
    task_type: TaskType,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> Response:
    scheduler = _get_scheduler(request)
    deleted = scheduler.delete_user_schedule(session, principal.user.id, task_type)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Agendamento não encontrado.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/{task_id}",
    response_model=TaskResponse,
    dependencies=[Depends(_reject_user_id)],
)
def get_task(
    request: Request,
    task_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> TaskResponse:
    task = _get_orchestrator(request).get_task(session, principal.user.id, task_id)
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tarefa não encontrada.",
        )
    return _task_response(task)


@router.get(
    "/{task_id}/activities",
    response_model=TaskActivityListResponse,
    dependencies=[Depends(_reject_user_id)],
)
def list_task_activities(
    request: Request,
    task_id: UUID,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    session: Session = Depends(get_db_session),
) -> TaskActivityListResponse:
    activities = _get_orchestrator(request).list_task_activities(
        session, principal.user.id, task_id, offset=offset, limit=limit
    )
    if activities is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tarefa não encontrada.",
        )
    return TaskActivityListResponse(
        items=tuple(_activity_response(item) for item in activities),
        offset=offset,
        limit=limit,
    )


@router.post(
    "/{task_id}/pause",
    response_model=TaskResponse,
    dependencies=[Depends(_reject_user_id)],
)
def pause_task(
    request: Request,
    task_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> TaskResponse:
    try:
        task = _get_orchestrator(request).pause_task(
            session, principal.user.id, task_id
        )
    except InvalidTaskTransitionError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from None
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tarefa não encontrada.",
        )
    return _task_response(task)


@router.post(
    "/{task_id}/resume",
    response_model=TaskResponse,
    dependencies=[Depends(_reject_user_id)],
)
def resume_task(
    request: Request,
    task_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> TaskResponse:
    try:
        task = _get_orchestrator(request).resume_task(
            session, principal.user.id, task_id
        )
    except InvalidTaskTransitionError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from None
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tarefa não encontrada.",
        )
    return _task_response(task)


@router.post(
    "/{task_id}/cancel",
    response_model=TaskResponse,
    dependencies=[Depends(_reject_user_id)],
)
def cancel_task(
    request: Request,
    task_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    session: Session = Depends(get_db_session),
) -> TaskResponse:
    try:
        task = _get_orchestrator(request).cancel_task(
            session, principal.user.id, task_id
        )
    except InvalidTaskTransitionError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(error)
        ) from None
    if task is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Tarefa não encontrada.",
        )
    return _task_response(task)
