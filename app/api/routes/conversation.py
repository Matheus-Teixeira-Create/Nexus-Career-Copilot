"""Rotas autenticadas do assistente conversacional central (Issue #58)."""

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.search_criteria import CriteriaValidationError
from app.models.user_preference import AssistantConversation, AssistantMessage
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from app.repositories.user_preference_repository import AssistantConversationRepository
from app.schemas.conversation import (
    AssistantContradictionResponse,
    AssistantConversationListResponse,
    AssistantConversationResponse,
    AssistantConversationSummaryResponse,
    AssistantMessageResponse,
    AssistantQuestionResponse,
    AssistantSummaryEndpointResponse,
    SendAssistantMessageRequest,
    StartAssistantConversationRequest,
    UnderstandingSummaryResponse,
)
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.conversational_assistant import ConversationalAssistantService
from app.services.preference_memory import PreferenceMemoryService


router = APIRouter(
    prefix="/me/assistant/conversations",
    tags=["assistente conversacional"],
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _get_assistant(request: Request) -> ConversationalAssistantService:
    gateway = getattr(request.app.state, "ai_gateway_service", None)
    return ConversationalAssistantService(ai_gateway=gateway)


def _to_response(
    record: AssistantConversation,
    *,
    ai_available: bool,
    ai_status: str | None = None,
) -> AssistantConversationResponse:
    return AssistantConversationResponse(
        id=record.id,
        title=record.title,
        version=record.version,
        messages=[AssistantMessageResponse(**m.to_dict()) for m in record.messages],
        summary=record.summary,
        detected_intent=record.detected_intent,
        contradictions=[
            AssistantContradictionResponse(**c.to_dict()) for c in record.contradictions
        ],
        questions=[AssistantQuestionResponse(**q.to_dict()) for q in record.questions],
        synced_criteria_fields=list(record.synced_criteria_fields),
        ai_status=ai_status,
        ai_available=ai_available,
        ai_provider_used=record.ai_provider_used,
        ai_model_used=record.ai_model_used,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _load_conversation(
    db: Session, user_id: UUID, conversation_id: UUID
) -> AssistantConversation:
    record = AssistantConversationRepository().get_by_id_for_user(
        db, user_id, conversation_id
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversa não encontrada.",
        )
    return record


@router.post(
    "",
    response_model=AssistantConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_assistant_conversation(
    payload: StartAssistantConversationRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> AssistantConversationResponse:
    now = _utc_now()
    user_id = principal.user.id
    profile = ProfessionalProfileRepository().get_by_user_id(db, user_id)
    criteria = SearchCriteriaRepository().get_by_user_id(db, user_id)
    memory = PreferenceMemoryService()
    prefs = memory.seed_from_existing_context(db, user_id, profile, criteria)

    assistant = _get_assistant(request)
    messages: list[AssistantMessage] = []
    title = payload.title.strip() if payload.title and payload.title.strip() else "Nova conversa"
    summary = None
    detected_intent = None
    contradictions = ()
    questions = ()
    synced_fields: list[str] = []
    ai_status = None
    ai_provider = None
    ai_model = None

    if payload.message and payload.message.strip():
        try:
            user_msg = AssistantMessage(role="user", content=payload.message)
        except CriteriaValidationError as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=str(error),
            ) from None
        messages.append(user_msg)
        outcome = await assistant.process_message(
            user_id=user_id,
            user_message=user_msg.content,
            existing_preferences=prefs,
            profile=profile,
            criteria=criteria,
            history=tuple(messages),
        )
        detected_intent = outcome.detected_intent
        summary = outcome.summary
        contradictions = outcome.contradictions
        questions = outcome.questions
        ai_status = outcome.ai_status
        ai_provider = outcome.ai_provider_used
        ai_model = outcome.ai_model_used
        if title == "Nova conversa" and outcome.suggested_title:
            title = outcome.suggested_title
        if outcome.extracted_preferences:
            synced_fields = memory.apply_extracted_preferences(
                db,
                user_id,
                list(outcome.extracted_preferences),
                contradictions=list(contradictions),
            )
        messages.append(
            AssistantMessage(
                role="assistant",
                content=outcome.assistant_message,
                intent=detected_intent,
            )
        )

    record = AssistantConversation(
        id=uuid4(),
        user_id=user_id,
        title=title,
        messages=tuple(messages),
        summary=summary,
        detected_intent=detected_intent,
        contradictions=contradictions,
        questions=questions,
        synced_criteria_fields=tuple(synced_fields),
        ai_provider_used=ai_provider,
        ai_model_used=ai_model,
        created_at=now,
        updated_at=now,
    )
    saved = AssistantConversationRepository().create(db, record)
    return _to_response(saved, ai_available=assistant.is_ai_available, ai_status=ai_status)


@router.get("", response_model=AssistantConversationListResponse)
def list_assistant_conversations(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> AssistantConversationListResponse:
    rows = AssistantConversationRepository().list_by_user(
        db, principal.user.id, limit=limit, offset=offset
    )
    return AssistantConversationListResponse(
        items=[
            AssistantConversationSummaryResponse(
                id=row.id,
                title=row.title,
                version=row.version,
                messages_count=len(row.messages),
                detected_intent=row.detected_intent,
                updated_at=row.updated_at,
            )
            for row in rows
        ]
    )


@router.get("/{conversation_id}", response_model=AssistantConversationResponse)
def get_assistant_conversation(
    conversation_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> AssistantConversationResponse:
    record = _load_conversation(db, principal.user.id, conversation_id)
    assistant = _get_assistant(request)
    return _to_response(record, ai_available=assistant.is_ai_available)


@router.post("/{conversation_id}/messages", response_model=AssistantConversationResponse)
async def send_assistant_message(
    conversation_id: UUID,
    payload: SendAssistantMessageRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> AssistantConversationResponse:
    user_id = principal.user.id
    repo = AssistantConversationRepository()
    record = _load_conversation(db, user_id, conversation_id)

    try:
        user_msg = AssistantMessage(role="user", content=payload.message)
    except CriteriaValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None

    profile = ProfessionalProfileRepository().get_by_user_id(db, user_id)
    criteria = SearchCriteriaRepository().get_by_user_id(db, user_id)
    memory = PreferenceMemoryService()
    prefs = memory.seed_from_existing_context(db, user_id, profile, criteria)

    assistant = _get_assistant(request)
    history = record.messages + (user_msg,)
    outcome = await assistant.process_message(
        user_id=user_id,
        user_message=user_msg.content,
        existing_preferences=prefs,
        profile=profile,
        criteria=criteria,
        history=history,
    )

    synced = list(record.synced_criteria_fields)
    if outcome.extracted_preferences:
        newly_updated = memory.apply_extracted_preferences(
            db,
            user_id,
            list(outcome.extracted_preferences),
            contradictions=list(outcome.contradictions),
        )
        for cat in newly_updated:
            if cat not in synced:
                synced.append(cat)

    assistant_msg = AssistantMessage(
        role="assistant",
        content=outcome.assistant_message,
        intent=outcome.detected_intent,
    )
    now = _utc_now()
    title = record.title
    if title == "Nova conversa" and outcome.suggested_title:
        title = outcome.suggested_title

    updated = replace(
        record,
        title=title,
        messages=history + (assistant_msg,),
        summary=outcome.summary or record.summary,
        detected_intent=outcome.detected_intent or record.detected_intent,
        contradictions=outcome.contradictions,
        questions=outcome.questions,
        synced_criteria_fields=tuple(synced),
        ai_provider_used=outcome.ai_provider_used or record.ai_provider_used,
        ai_model_used=outcome.ai_model_used or record.ai_model_used,
        updated_at=now,
    )
    try:
        saved = repo.save(db, updated, expected_version=record.version)
    except (IntegrityError, StaleDataError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A conversa foi alterada simultaneamente. Recarregue e tente novamente.",
        ) from None
    return _to_response(saved, ai_available=assistant.is_ai_available, ai_status=outcome.ai_status)


@router.get("/{conversation_id}/summary", response_model=AssistantSummaryEndpointResponse)
def get_conversation_summary(
    conversation_id: UUID,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> AssistantSummaryEndpointResponse:
    user_id = principal.user.id
    record = _load_conversation(db, user_id, conversation_id)
    profile = ProfessionalProfileRepository().get_by_user_id(db, user_id)
    criteria = SearchCriteriaRepository().get_by_user_id(db, user_id)
    memory = PreferenceMemoryService()
    prefs = memory.seed_from_existing_context(db, user_id, profile, criteria)
    summary = memory.build_understanding_summary(prefs)
    return AssistantSummaryEndpointResponse(
        conversation_id=record.id,
        detected_intent=record.detected_intent,
        conversation_summary=record.summary,
        contradictions=[
            AssistantContradictionResponse(**c.to_dict()) for c in record.contradictions
        ],
        questions=[AssistantQuestionResponse(**q.to_dict()) for q in record.questions],
        memory=UnderstandingSummaryResponse(**summary),
    )


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_assistant_conversation(
    conversation_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> Response:
    deleted = AssistantConversationRepository().delete_for_user(
        db, principal.user.id, conversation_id
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversa não encontrada.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
