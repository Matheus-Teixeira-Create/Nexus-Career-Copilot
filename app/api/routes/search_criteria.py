"""Rotas autenticadas para busca inteligente por conversa natural (Issue #40)."""

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.api.routes.job_search import _search_response
from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import (
    ConversationMessage,
    CriteriaPriority,
    CriteriaSessionStatus,
    CriteriaValidationError,
    SearchCriteria,
    SearchCriteriaSession,
    StructuredCriteriaDraft,
)
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.repositories.search_criteria_repository import (
    SearchCriteriaRepository,
    SearchCriteriaSessionRepository,
)
from app.schemas.search_criteria import (
    ClarificationQuestionResponse,
    ConfirmCriteriaResponse,
    ContradictionResponse,
    ConversationMessageResponse,
    CriterionItemResponse,
    EditCriterionRequest,
    SearchCriteriaSessionResponse,
    SearchCriteriaSessionSummaryResponse,
    SendConversationMessageRequest,
    SessionListResponse,
    SessionSearchResponse,
    StartConversationRequest,
    StructuredCriteriaDraftResponse,
)
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.job_search_service import JobSearchResult, JobSearchService
from app.services.search_criteria_interpreter import (
    SearchCriteriaInterpreter,
    apply_manual_criteria_edit,
)


router = APIRouter(
    prefix="/me/search-criteria/conversations",
    tags=["busca conversacional"],
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _get_interpreter(request: Request) -> SearchCriteriaInterpreter:
    gateway = getattr(request.app.state, "ai_gateway_service", None)
    return SearchCriteriaInterpreter(ai_gateway=gateway)


def _to_session_response(
    record: SearchCriteriaSession,
    *,
    ai_available: bool,
    ai_status: str | None = None,
) -> SearchCriteriaSessionResponse:
    return SearchCriteriaSessionResponse(
        id=record.id,
        title=record.title,
        status=record.status.value,
        version=record.version,
        messages=[
            ConversationMessageResponse(**msg.to_dict())
            for msg in record.messages
        ],
        draft=StructuredCriteriaDraftResponse(
            mandatory=dict(record.draft.mandatory),
            flexible=dict(record.draft.flexible),
            company_preferences=list(record.draft.company_preferences),
            negations={k: list(v) for k, v in record.draft.negations.items()},
            profile_reused_fields=list(record.draft.profile_reused_fields),
            contradictions=[
                ContradictionResponse(**c.to_dict())
                for c in record.draft.contradictions
            ],
            clarification_questions=[
                ClarificationQuestionResponse(**q.to_dict())
                for q in record.draft.clarification_questions
            ],
            items=[
                CriterionItemResponse(**item.to_dict())
                for item in record.draft.items
            ],
        ),
        confirmed_snapshot=dict(record.confirmed_snapshot)
        if record.confirmed_snapshot is not None
        else None,
        ai_status=ai_status,
        ai_available=ai_available,
        ai_provider_used=record.ai_provider_used,
        ai_model_used=record.ai_model_used,
        created_at=record.created_at,
        updated_at=record.updated_at,
        confirmed_at=record.confirmed_at,
    )


def _conflict_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Os dados foram alterados simultaneamente. Recarregue e tente novamente.",
    )


def _load_user_session(
    db: Session,
    user_id: UUID,
    session_id: UUID,
) -> SearchCriteriaSession:
    record = SearchCriteriaSessionRepository().get_by_id_for_user(db, user_id, session_id)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversa de critérios não encontrada.",
        )
    return record


@router.post("", response_model=SearchCriteriaSessionResponse, status_code=status.HTTP_201_CREATED)
async def start_conversation(
    payload: StartConversationRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> SearchCriteriaSessionResponse:
    now = _utc_now()
    user_id = principal.user.id
    profile = ProfessionalProfileRepository().get_by_user_id(db, user_id)
    existing_criteria = SearchCriteriaRepository().get_by_user_id(db, user_id)
    confirmed_snapshot = existing_criteria.to_dict() if existing_criteria else None

    interpreter = _get_interpreter(request)
    messages: list[ConversationMessage] = []
    draft = StructuredCriteriaDraft()
    session_status = CriteriaSessionStatus.DRAFT
    ai_status: str | None = None
    ai_provider: str | None = None
    ai_model: str | None = None
    title = payload.title.strip() if payload.title and payload.title.strip() else None

    if payload.message and payload.message.strip():
        try:
            user_msg = ConversationMessage(role="user", content=payload.message)
        except CriteriaValidationError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(error),
            ) from None
        messages.append(user_msg)
        outcome = await interpreter.interpret_message(
            user_id=user_id,
            user_message=user_msg.content,
            current_draft=draft,
            profile=profile,
            history=tuple(messages),
            confirmed_snapshot=confirmed_snapshot,
        )
        draft = outcome.draft
        session_status = outcome.next_status
        ai_status = outcome.ai_status
        ai_provider = outcome.ai_provider_used
        ai_model = outcome.ai_model_used
        if not title and outcome.suggested_title:
            title = outcome.suggested_title
        messages.append(ConversationMessage(role="assistant", content=outcome.assistant_message))
    else:
        # Mesmo sem mensagem inicial, reaproveita o perfil para não perguntar o óbvio.
        from app.services.search_criteria_interpreter import _seed_from_profile
        from app.models.search_criteria import rebuild_draft_maps_from_items

        seeded_items, reused = _seed_from_profile(profile, draft)
        draft = rebuild_draft_maps_from_items(seeded_items, profile_reused_fields=reused)

    record = SearchCriteriaSession(
        id=uuid4(),
        user_id=user_id,
        title=title or "Nova busca de vagas",
        status=session_status,
        messages=tuple(messages),
        draft=draft,
        confirmed_snapshot=confirmed_snapshot,
        change_history=({"event": "created", "at": now.isoformat()},),
        ai_provider_used=ai_provider,
        ai_model_used=ai_model,
        created_at=now,
        updated_at=now,
    )
    saved = SearchCriteriaSessionRepository().create(db, record)
    return _to_session_response(
        saved,
        ai_available=interpreter.is_ai_available,
        ai_status=ai_status,
    )


@router.get("", response_model=SessionListResponse)
def list_conversations(
    request: Request,
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> SessionListResponse:
    rows = SearchCriteriaSessionRepository().list_by_user(
        db, principal.user.id, limit=limit, offset=offset
    )
    return SessionListResponse(
        items=[
            SearchCriteriaSessionSummaryResponse(
                id=row.id,
                title=row.title,
                status=row.status.value,
                version=row.version,
                messages_count=len(row.messages),
                mandatory_count=len(row.draft.mandatory),
                flexible_count=len(row.draft.flexible),
                updated_at=row.updated_at,
                confirmed_at=row.confirmed_at,
            )
            for row in rows
        ]
    )


@router.get("/{session_id}", response_model=SearchCriteriaSessionResponse)
def get_conversation(
    session_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> SearchCriteriaSessionResponse:
    record = _load_user_session(db, principal.user.id, session_id)
    interpreter = _get_interpreter(request)
    return _to_session_response(record, ai_available=interpreter.is_ai_available)


@router.post("/{session_id}/messages", response_model=SearchCriteriaSessionResponse)
async def send_conversation_message(
    session_id: UUID,
    payload: SendConversationMessageRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> SearchCriteriaSessionResponse:
    user_id = principal.user.id
    repo = SearchCriteriaSessionRepository()
    record = _load_user_session(db, user_id, session_id)

    try:
        user_msg = ConversationMessage(role="user", content=payload.message)
    except CriteriaValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None

    profile = ProfessionalProfileRepository().get_by_user_id(db, user_id)
    interpreter = _get_interpreter(request)
    history = record.messages + (user_msg,)

    outcome = await interpreter.interpret_message(
        user_id=user_id,
        user_message=user_msg.content,
        current_draft=record.draft,
        profile=profile,
        history=history,
        confirmed_snapshot=record.confirmed_snapshot,
    )

    assistant_msg = ConversationMessage(role="assistant", content=outcome.assistant_message)
    now = _utc_now()
    history_events = list(record.change_history) + [
        {"event": "message_interpreted", "ai_status": outcome.ai_status, "at": now.isoformat()}
    ]
    new_title = record.title
    if (not new_title or new_title == "Nova busca de vagas") and outcome.suggested_title:
        new_title = outcome.suggested_title

    updated = replace(
        record,
        title=new_title,
        status=outcome.next_status,
        messages=history + (assistant_msg,),
        draft=outcome.draft,
        change_history=tuple(history_events[-50:]),
        ai_provider_used=outcome.ai_provider_used or record.ai_provider_used,
        ai_model_used=outcome.ai_model_used or record.ai_model_used,
        updated_at=now,
    )
    try:
        saved = repo.save(db, updated, expected_version=record.version)
    except (IntegrityError, StaleDataError):
        raise _conflict_error() from None
    return _to_session_response(
        saved,
        ai_available=interpreter.is_ai_available,
        ai_status=outcome.ai_status,
    )


@router.patch("/{session_id}/criteria", response_model=SearchCriteriaSessionResponse)
def edit_criterion(
    session_id: UUID,
    payload: EditCriterionRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> SearchCriteriaSessionResponse:
    user_id = principal.user.id
    repo = SearchCriteriaSessionRepository()
    record = _load_user_session(db, user_id, session_id)

    try:
        priority = CriteriaPriority(payload.priority.strip().casefold())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="priority deve ser 'obrigatorio' ou 'flexivel'.",
        ) from None

    try:
        new_draft = apply_manual_criteria_edit(
            record.draft,
            key=payload.key.strip(),
            value=payload.value,
            priority=priority,
            negated=payload.negated,
            remove=payload.remove,
        )
    except CriteriaValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None

    now = _utc_now()
    history_events = list(record.change_history) + [
        {
            "event": "criterion_removed" if payload.remove else "criterion_edited",
            "field": payload.key.strip(),
            "priority": priority.value,
            "at": now.isoformat(),
        }
    ]
    next_status = (
        CriteriaSessionStatus.AWAITING_CLARIFICATION
        if (new_draft.contradictions or new_draft.clarification_questions)
        else (
            CriteriaSessionStatus.READY_TO_CONFIRM
            if new_draft.items
            else CriteriaSessionStatus.DRAFT
        )
    )
    updated = replace(
        record,
        status=next_status,
        draft=new_draft,
        change_history=tuple(history_events[-50:]),
        updated_at=now,
    )
    try:
        saved = repo.save(db, updated, expected_version=record.version)
    except (IntegrityError, StaleDataError):
        raise _conflict_error() from None
    interpreter = _get_interpreter(request)
    return _to_session_response(saved, ai_available=interpreter.is_ai_available)


@router.post("/{session_id}/confirm", response_model=ConfirmCriteriaResponse)
def confirm_conversation_criteria(
    session_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> ConfirmCriteriaResponse:
    user_id = principal.user.id
    session_repo = SearchCriteriaSessionRepository()
    criteria_repo = SearchCriteriaRepository()
    record = _load_user_session(db, user_id, session_id)

    try:
        criteria = record.draft.to_search_criteria()
    except CriteriaValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None

    # Carrega versão atual de SearchCriteria para controle otimista.
    criteria_repo.get_by_user_id(db, user_id)
    now = _utc_now()
    history_events = list(record.change_history) + [
        {"event": "confirmed", "at": now.isoformat()}
    ]
    try:
        saved_criteria = criteria_repo.save(db, user_id, criteria)
        snapshot = saved_criteria.to_dict()
        updated = replace(
            record,
            status=CriteriaSessionStatus.CONFIRMED,
            confirmed_snapshot=snapshot,
            change_history=tuple(history_events[-50:]),
            updated_at=now,
            confirmed_at=now,
        )
        saved_session = session_repo.save(db, updated, expected_version=record.version)
    except (IntegrityError, StaleDataError):
        raise _conflict_error() from None

    interpreter = _get_interpreter(request)
    return ConfirmCriteriaResponse(
        session=_to_session_response(saved_session, ai_available=interpreter.is_ai_available),
        saved_criteria=snapshot,
    )


@router.post("/{session_id}/search", response_model=SessionSearchResponse)
async def search_with_confirmed_criteria(
    session_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> SessionSearchResponse:
    user_id = principal.user.id
    record = _load_user_session(db, user_id, session_id)

    # Critérios ainda não confirmados nunca são tratados como definitivos.
    if record.status is not CriteriaSessionStatus.CONFIRMED or record.confirmed_snapshot is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Confirme os critérios revisados antes de executar a busca.",
        )

    confirmed_criteria = SearchCriteria.from_dict(record.confirmed_snapshot)
    profile = ProfessionalProfileRepository().get_by_user_id(db, user_id) or ProfessionalProfile()
    providers = request.app.state.job_search_providers
    service = JobSearchService(providers)
    raw_result = await service.search(db, confirmed_criteria, profile)

    ranked_items = service.prioritize_by_preferences(raw_result.items, record.draft.flexible)
    final_result = JobSearchResult(
        status=raw_result.status,
        items=ranked_items,
        provider_ids=raw_result.provider_ids,
        failures=raw_result.failures,
    )
    return SessionSearchResponse(
        session_id=record.id,
        used_confirmed_criteria=True,
        search=_search_response(final_result),
    )


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    session_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> Response:
    deleted = SearchCriteriaSessionRepository().delete_for_user(
        db, principal.user.id, session_id
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversa de critérios não encontrada.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
