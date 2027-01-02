"""Aplicação FastAPI e gerenciamento do ciclo de vida do banco."""


from contextlib import asynccontextmanager


import asyncio


import hashlib


import hmac


import logging


import re


import secrets


from typing import AsyncIterator, Callable, Sequence


from fastapi import FastAPI, Request


from fastapi.exceptions import RequestValidationError


from fastapi.responses import JSONResponse


from sqlalchemy import text


from starlette.types import Message, Receive, Scope, Send


from app.api.routes.agent_center import router as agent_center_router
from app.api.routes.ai_usage import router as ai_usage_router
from app.api.routes.approvals import router as approvals_router
from app.api.routes.autonomy import router as autonomy_router


from app.api.routes.auth import router as auth_router


from app.api.routes.notifications import router as notifications_router


from app.api.routes.personal_data import router as personal_data_router


from app.api.routes.saved_jobs import router as saved_jobs_router


from app.api.routes.job_search import router as job_search_router


from app.api.routes.application_drafts import router as application_drafts_router


from app.api.routes.applications import router as applications_router


from app.api.routes.conversation import router as conversation_router


from app.api.routes.documents import router as documents_router
from app.api.routes.curriculum import router as curriculum_router


from app.api.routes.nexus import router as nexus_router


from app.api.routes.preferences import router as preferences_router


from app.api.routes.search import router as intelligent_search_router


from app.api.routes.search_criteria import router as search_criteria_router


from app.api.routes.tasks import router as tasks_router


from app.db.session import create_database_engine, create_session_factory


from app.security.rate_limiting import (

    AuthRateLimitPolicy,

    AuthenticationRateLimiter,

    InMemoryRateLimitStore,

    RateLimitStore,

    SqlAlchemyRateLimitStore,

    UsageRateLimiter,

    UsageRateLimitPolicy,


)


from app.providers.adzuna import AdzunaProvider


from app.providers.ai_gateway import AiGatewayPort


from app.providers.job_search import JobSearchProvider


from app.services.agent_orchestrator import AgentOrchestrator, OrchestratorPolicy


from app.services.agent_scheduler import AgentScheduler


from app.services.job_search_service import JobSearchService


from app.services.notification_service import NotificationService


from config.settings import Settings, SettingsError


_logger = logging.getLogger(__name__)


_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9-]{1,64}\Z")


_REQUEST_ID_HEADER = "X-Request-ID"


async def _run_outbox_processor(

    session_factory, *, interval_seconds: int = 30


) -> None:

    """Processa a outbox de notificações push periodicamente.

    Roda em uma tarefa asyncio própria, fora do ciclo de requisições, para que

    entregas falhas ou lentas não bloqueiem a API. Persistência e entrega são

    desacopladas: uma falha de Web Push nunca apaga a notificação interna.

    """

    service = NotificationService(session_factory)

    while True:

        try:

            await asyncio.sleep(interval_seconds)

            await asyncio.to_thread(service.process_outbox, batch_size=50)

        except asyncio.CancelledError:

            raise

        except Exception:  # noqa: BLE001

            _logger.warning(

                "Falha no processamento da outbox de notificações.", exc_info=True

            )


class _RouteMetrics:

    """Contadores internos por rota e classe de status (2xx, 4xx, 5xx)."""

    def __init__(self) -> None:

        self._counts: dict[tuple[str, str], int] = {}

    def increment(self, route: str, status_code: int) -> None:

        key = (route, f"{status_code // 100}xx")

        self._counts[key] = self._counts.get(key, 0) + 1

    def snapshot(self) -> dict[str, int]:

        return dict(self._counts)


class SafeFastAPI(FastAPI):

    """Impede que exceções já convertidas em HTTP 500 cheguem ao servidor ASGI."""

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:

        if scope.get("type") != "http":

            await super().__call__(scope, receive, send)

            return

        response_started = False

        send_failed = False

        async def tracked_send(message: Message) -> None:

            nonlocal response_started, send_failed

            if message["type"] == "http.response.start":

                response_started = True

            try:

                await send(message)

            except Exception:

                send_failed = True

                raise

        try:

            await super().__call__(scope, receive, tracked_send)

        except Exception as error:

            if send_failed:

                error_id = secrets.token_hex(8)

                _logger.error(

                    "Falha de transporte ASGI (id=%s, tipo=%s).",

                    error_id,

                    type(error).__name__,

                )

                return

            if response_started:

                # O handler interno já registrou um identificador sem a exceção.

                return

            error_id = secrets.token_hex(8)

            _logger.error(

                "Falha ASGI antes da resposta (id=%s, tipo=%s).",

                error_id,

                type(error).__name__,

            )

            response = JSONResponse(

                status_code=500,

                content={

                    "detail": "Não foi possível processar a requisição.",

                    "request_id": error_id,

                },

            )

            await response(scope, receive, send)


def create_app(

    settings: Settings | None = None,

    *,

    rate_limit_store: RateLimitStore | None = None,

    rate_limit_policy: AuthRateLimitPolicy | None = None,

    job_search_providers: Sequence[JobSearchProvider] = (),

    ai_gateway: AiGatewayPort | None = None,

    ai_gateway_service: object | None = None,


) -> FastAPI:

    """Cria a aplicação; banco e segredos são configurados pelo ambiente."""

    app_settings = settings or Settings.from_env()

    app_settings.validate_environment()

    if app_settings.app_env.casefold() == "production":

        app_settings.validate_authentication()

    app_settings.validate_database(production=app_settings.app_env.casefold() == "production")

    engine = None

    session_factory = None

    if app_settings.database_url:

        engine = create_database_engine(app_settings.database_url, pool_pre_ping=True)

        session_factory = create_session_factory(engine)

    if rate_limit_store is None:

        if session_factory is not None:

            rate_limit_store = SqlAlchemyRateLimitStore(session_factory)

        else:

            rate_limit_store = InMemoryRateLimitStore()

    if app_settings.app_env.casefold() == "production":

        if rate_limit_store is not None and not isinstance(

                rate_limit_store, SqlAlchemyRateLimitStore):

            raise SettingsError(

                "Produção exige um armazenamento de rate limiting persistente no banco relacional."

            )

    fingerprint_source = (

        app_settings.jwt_secret_key.encode("utf-8")

        if app_settings.jwt_secret_key

        else secrets.token_bytes(32)

    )

    fingerprint_key = hmac.new(

        fingerprint_source, b"nexus-career-copilot:auth-rate-limit:v1", hashlib.sha256

    ).digest()

    auth_rate_limiter = AuthenticationRateLimiter(

        rate_limit_store,

        policy=rate_limit_policy,

        fingerprint_key=fingerprint_key,

        trusted_proxies=app_settings.trusted_proxies,

    )

    usage_rate_limiter = UsageRateLimiter(

        rate_limit_store,

        policy=UsageRateLimitPolicy(

            search_maximum=app_settings.search_rate_limit_maximum,

            search_window_seconds=app_settings.search_rate_limit_window_seconds,

            draft_maximum=app_settings.draft_rate_limit_maximum,

            draft_window_seconds=app_settings.draft_rate_limit_window_seconds,

        ),

        fingerprint_key=fingerprint_key,

    )

    discovered_providers: list[JobSearchProvider] = list(job_search_providers)

    if app_settings.adzuna_app_id and app_settings.adzuna_app_key:

        discovered_providers.append(

            AdzunaProvider(

                app_id=app_settings.adzuna_app_id,

                app_key=app_settings.adzuna_app_key,

            )

        )

    configured_job_providers = tuple(discovered_providers)

    # Validar a configuração no startup, sem registrar nenhum provedor implícito.

    JobSearchService(configured_job_providers)

    # --- Inicialização do AI Gateway -------------------------------------

    resolved_ai_gateway: AiGatewayPort | None = ai_gateway

    resolved_ai_gateway_service: object | None = ai_gateway_service

    if app_settings.ai_provider and resolved_ai_gateway_service is None:

        try:

            from app.providers.openrouter import OpenRouterProvider

            from app.services.llm_router import LLMRouter

            from app.services.ai_gateway import AIGateway, AIGatewayPortAdapter

            openrouter_provider = OpenRouterProvider(

                api_key=app_settings.ai_api_key,

            )

            llm_router = LLMRouter(

                providers=[openrouter_provider],

            )

            raw_gateway = AIGateway(

                router=llm_router,

                repository=None,

                daily_message_limit=app_settings.ai_daily_message_limit,

                daily_evaluation_limit=app_settings.ai_daily_evaluation_limit,

                global_limit=app_settings.ai_global_limit,

                cache_ttl_seconds=app_settings.ai_cache_ttl_seconds,

                enable_cache=app_settings.ai_cache_enabled,

            )

            if session_factory is not None:

                from app.repositories.ai_usage_repository import AIUsageRepository

                raw_gateway._repository = AIUsageRepository(session_factory)

            resolved_ai_gateway_service = raw_gateway

            if resolved_ai_gateway is None:

                # Wraps na porta exigida pelo orquestrador, preservando todo o

                # comportamento de cotas, roteamento, fallback, cache e erros do

                # AIGateway original (Issue #34).

                resolved_ai_gateway = AIGatewayPortAdapter(raw_gateway)

        except Exception as error:  # noqa: BLE001

            _logger.warning(

                "Falha ao inicializar AI Gateway (tipo=%s).",

                type(error).__name__,

            )

    ai_gateway = resolved_ai_gateway

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:

        application.state.session_factory = session_factory

        outbox_task: asyncio.Task | None = None

        if session_factory is not None and app_settings.app_env.casefold() != "test":

            outbox_task = asyncio.create_task(_run_outbox_processor(session_factory))

        try:

            yield

        finally:

            if outbox_task is not None:

                outbox_task.cancel()

                try:

                    await outbox_task

                except asyncio.CancelledError:

                    pass

            if engine is not None:

                engine.dispose()

    application = SafeFastAPI(

        title="Nexus Career Copilot",

        description="API de autenticação e gerenciamento de usuários.",

        lifespan=lifespan,

    )

    application.state.settings = app_settings

    application.state.auth_rate_limiter = auth_rate_limiter

    application.state.rate_limit_store = auth_rate_limiter.store

    application.state.usage_rate_limiter = usage_rate_limiter

    application.state.job_search_providers = configured_job_providers

    application.state.ai_gateway = ai_gateway

    application.state.ai_gateway_service = resolved_ai_gateway_service

    def _build_task_outcome_notifier() -> Callable[[object, str], None] | None:

        if session_factory is None:

            return None

        def notify(task, result_code: str) -> None:

            service = NotificationService(session_factory)

            category = "agent"

            if result_code == "failed":

                title = "Tarefa do agente falhou"

                message = f"A tarefa {task.task_type} falhou definitivamente."

            else:

                title = "Tarefa do agente concluída"

                message = f"A tarefa {task.task_type} foi concluída com êxito."

            try:

                service.create_notification(

                    user_id=task.user_id,

                    category=category,

                    title=title,

                    message=message,

                    link=f"/tarefas/{task.id}",

                    idempotency_key=f"agent-task:{task.id}:{result_code}",

                    send_push=True,

                )

            except Exception:  # noqa: BLE001

                _logger.warning(

                    "Falha ao criar notificação de resultado de tarefa (task_id=%s).",

                    task.id,

                )

        return notify

    agent_orchestrator = AgentOrchestrator(

        policy=OrchestratorPolicy(

            max_concurrent_tasks=app_settings.agent_max_concurrent_tasks,

            max_attempts=app_settings.agent_max_retry_attempts,

            base_backoff_seconds=app_settings.agent_retry_base_seconds,

            max_backoff_seconds=app_settings.agent_retry_max_seconds,

            lease_seconds=app_settings.agent_task_lease_seconds,

            max_tasks_per_user_window=app_settings.agent_task_rate_limit_maximum,

            rate_limit_window_seconds=app_settings.agent_task_rate_limit_window_seconds,

            max_ai_calls_per_task=app_settings.agent_ai_max_calls_per_task,

            max_ai_calls_per_user_window=app_settings.agent_ai_rate_limit_maximum,

        ),

        ai_gateway=ai_gateway,

        job_search_providers=configured_job_providers,

        on_task_outcome=_build_task_outcome_notifier(),

    )

    application.state.agent_orchestrator = agent_orchestrator

    application.state.agent_scheduler = AgentScheduler(agent_orchestrator)

    application.include_router(auth_router)

    application.include_router(ai_usage_router)

    application.include_router(personal_data_router)

    application.include_router(search_criteria_router)

    application.include_router(conversation_router)

    application.include_router(documents_router)
    application.include_router(curriculum_router)

    application.include_router(preferences_router)

    application.include_router(intelligent_search_router)

    application.include_router(saved_jobs_router)

    application.include_router(job_search_router)

    application.include_router(application_drafts_router)

    application.include_router(applications_router)

    application.include_router(nexus_router)

    application.include_router(tasks_router)

    application.include_router(approvals_router)

    application.include_router(autonomy_router)

    application.include_router(agent_center_router)

    application.include_router(notifications_router)

    metrics = _RouteMetrics()

    application.state.metrics = metrics

    @application.middleware("http")
    async def _request_id_and_metrics(request: Request, call_next):

        request_id = request.headers.get(_REQUEST_ID_HEADER)

        if not request_id or not _REQUEST_ID_PATTERN.fullmatch(request_id):

            request_id = secrets.token_hex(32)

        request.state.request_id = request_id

        response = await call_next(request)

        response.headers[_REQUEST_ID_HEADER] = request_id

        route = request.scope.get("route")

        route_path = route.path if route is not None else "nao-encontrada"

        metrics.increment(route_path, response.status_code)

        return response

    @application.get("/health/live", tags=["monitoramento"])
    async def health_live() -> dict[str, str]:

        """Indica que o processo está ativo."""

        return {"status": "live"}

    @application.get("/health/ready", tags=["monitoramento"])
    async def health_ready(request: Request) -> JSONResponse:

        """Indica que o processo está pronto, incluindo acesso ao banco."""

        request_id = getattr(request.state, "request_id", None) or secrets.token_hex(8)

        session_factory = getattr(application.state, "session_factory", None)

        if session_factory is None:

            return JSONResponse(

                status_code=503,

                content={

                    "detail": "Serviço indisponível.",

                    "request_id": request_id,

                },

            )

        try:

            with session_factory() as session:

                session.execute(text("SELECT 1"))

        except Exception:

            return JSONResponse(

                status_code=503,

                content={

                    "detail": "Serviço indisponível.",

                    "request_id": request_id,

                },

            )

        return {"status": "ready"}

    @application.exception_handler(RequestValidationError)
    async def sanitized_validation_error(

        _request: Request, _error: RequestValidationError

    ) -> JSONResponse:

        # Erros padrão do Pydantic podem ecoar o conteúdo enviado no corpo.

        return JSONResponse(

            status_code=422,

            content={"detail": "Os dados da requisição são inválidos."},

        )

    @application.exception_handler(Exception)
    async def sanitized_internal_error(request: Request, error: Exception) -> JSONResponse:

        # A exceção pode carregar SQL, parâmetros ou dados enviados pelo usuário.

        # O identificador correlaciona o log e a resposta sem expor a exceção.

        error_id = getattr(request.state, "request_id", None) or secrets.token_hex(8)

        _logger.error(

            "Falha interna da API (id=%s, tipo=%s, request_id=%s).",

            error_id,

            type(error).__name__,

            error_id,

        )

        return JSONResponse(

            status_code=500,

            content={

                "detail": "Não foi possível processar a requisição.",

                "request_id": error_id,

            },

        )

    return application


def _create_asgi_entrypoint() -> FastAPI:

    """Mantém importável o módulo, mas falha no startup sem configuração explícita."""

    try:

        return create_app()

    except SettingsError as configuration_error:

        startup_error = configuration_error

        @asynccontextmanager
        async def reject_startup(_application: FastAPI) -> AsyncIterator[None]:

            raise RuntimeError("Configuração obrigatória ausente ou insegura.") from startup_error

            yield

        return SafeFastAPI(lifespan=reject_startup)


app = _create_asgi_entrypoint()
