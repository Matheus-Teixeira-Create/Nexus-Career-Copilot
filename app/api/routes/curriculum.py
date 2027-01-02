"""Rotas autenticadas para criação conversacional de currículo (Issue #38)."""

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.curriculum import (
    CurriculumConversation,
    CurriculumValidationError,
    CurriculumVersionRecord,
)
from app.models.search_criteria import CriteriaValidationError
from app.models.user_preference import AssistantMessage
from app.repositories.curriculum_repository import (
    CurriculumConversationRepository,
    CurriculumVersionRepository,
)
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.schemas.curriculum import (
    CurriculumConversationListResponse,
    CurriculumConversationResponse,
    CurriculumConversationSummaryResponse,
    CurriculumDraftPayload,
    CurriculumGapQuestionResponse,
    CurriculumMessageResponse,
    CurriculumVersionListResponse,
    CurriculumVersionResponse,
    SaveCurriculumRequest,
    SaveCurriculumResult,
    SendCurriculumMessageRequest,
    StartCurriculumConversationRequest,
    UpdateCurriculumDraftRequest,
)
from app.security.file_validation import FileValidationError
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.curriculum_builder import (
    CurriculumBuilderService,
    CurriculumConcurrencyError,
    CurriculumConfirmationRequiredError,
)
from app.services.document_service import DocumentService, DocumentServiceError


router = APIRouter(
    prefix="/me/curriculum-builder",
    tags=["criação de currículo"],
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _get_builder(request: Request) -> CurriculumBuilderService:
    gateway = getattr(request.app.state, "ai_gateway_service", None)
    return CurriculumBuilderService(ai_gateway=gateway)


def _get_document_service(request: Request) -> DocumentService:
    return DocumentService(request.app.state.settings)


def _to_response(
    record: CurriculumConversation,
    *,
    ai_available: bool,
    ai_status: str | None = None,
) -> CurriculumConversationResponse:
    return CurriculumConversationResponse(
        id=record.id,
        title=record.title,
        version=record.version,
        messages=[CurriculumMessageResponse(**m.to_dict()) for m in record.messages],
        draft=CurriculumDraftPayload.model_validate(record.draft.to_dict()),
        questions=[CurriculumGapQuestionResponse(**q.to_dict()) for q in record.questions],
        summary=record.summary,
        ai_status=ai_status,
        ai_available=ai_available,
        ai_provider_used=record.ai_provider_used,
        ai_model_used=record.ai_model_used,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _to_version_response(record: CurriculumVersionRecord) -> CurriculumVersionResponse:
    return CurriculumVersionResponse(
        id=record.id,
        conversation_id=record.conversation_id,
        document_id=record.document_id,
        version_number=record.version_number,
        filename=record.filename,
        target_role=record.target_role,
        snapshot=record.snapshot.to_dict(),
        created_at=record.created_at,
    )


def _load_conversation(
    db: Session, user_id: UUID, conversation_id: UUID
) -> CurriculumConversation:
    record = CurriculumConversationRepository().get_by_id_for_user(
        db, user_id, conversation_id
    )
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversa de currículo não encontrada.",
        )
    return record


@router.post(
    "/conversations",
    response_model=CurriculumConversationResponse,
    status_code=status.HTTP_201_CREATED,
)
async def start_curriculum_conversation(
    payload: StartCurriculumConversationRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> CurriculumConversationResponse:
    now = _utc_now()
    user_id = principal.user.id
    profile = ProfessionalProfileRepository().get_by_user_id(db, user_id)
    builder = _get_builder(request)

    draft, questions, summary, welcome_msg = builder.build_initial_state(
        profile, target_role=payload.target_role
    )
    messages: list[AssistantMessage] = [welcome_msg]
    title = (
        payload.title.strip()
        if payload.title and payload.title.strip()
        else (f"Currículo — {draft.target_role}" if draft.target_role else "Novo currículo")
    )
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
        outcome = await builder.process_message(
            user_id=user_id,
            user_message=user_msg.content,
            current_draft=draft,
            history=tuple(messages),
        )
        draft = outcome.draft
        questions = outcome.questions
        summary = outcome.summary or summary
        ai_status = outcome.ai_status
        ai_provider = outcome.ai_provider_used
        ai_model = outcome.ai_model_used
        messages.append(AssistantMessage(role="assistant", content=outcome.assistant_message))

    record = CurriculumConversation(
        id=uuid4(),
        user_id=user_id,
        title=title,
        version=1,
        messages=tuple(messages),
        draft=draft,
        questions=questions,
        summary=summary,
        ai_provider_used=ai_provider,
        ai_model_used=ai_model,
        created_at=now,
        updated_at=now,
    )
    saved = CurriculumConversationRepository().save(db, record)
    return _to_response(saved, ai_available=builder.is_ai_available, ai_status=ai_status)


@router.get("/conversations", response_model=CurriculumConversationListResponse)
def list_curriculum_conversations(
    limit: int = Query(default=30, ge=1, le=50),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> CurriculumConversationListResponse:
    items = CurriculumConversationRepository().list_for_user(
        db, principal.user.id, limit=limit
    )
    return CurriculumConversationListResponse(
        items=[
            CurriculumConversationSummaryResponse(
                id=item.id,
                title=item.title,
                version=item.version,
                target_role=item.draft.target_role,
                pending_count=len(item.draft.pending_items),
                messages_count=len(item.messages),
                updated_at=item.updated_at,
            )
            for item in items
        ]
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=CurriculumConversationResponse,
)
def get_curriculum_conversation(
    conversation_id: UUID,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> CurriculumConversationResponse:
    record = _load_conversation(db, principal.user.id, conversation_id)
    builder = _get_builder(request)
    return _to_response(record, ai_available=builder.is_ai_available)


@router.post(
    "/conversations/{conversation_id}/messages",
    response_model=CurriculumConversationResponse,
)
async def send_curriculum_message(
    conversation_id: UUID,
    payload: SendCurriculumMessageRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> CurriculumConversationResponse:
    user_id = principal.user.id
    record = _load_conversation(db, user_id, conversation_id)
    if payload.expected_version is not None and record.version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A conversa foi atualizada simultaneamente. Recarregue e tente novamente.",
        )

    try:
        user_msg = AssistantMessage(role="user", content=payload.message)
    except CriteriaValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None

    builder = _get_builder(request)
    history = tuple([*record.messages, user_msg])
    outcome = await builder.process_message(
        user_id=user_id,
        user_message=user_msg.content,
        current_draft=record.draft,
        history=history,
    )
    updated_messages = (*history, AssistantMessage(role="assistant", content=outcome.assistant_message))
    updated_record = replace(
        record,
        messages=updated_messages,
        draft=outcome.draft,
        questions=outcome.questions,
        summary=outcome.summary or record.summary,
        ai_provider_used=outcome.ai_provider_used or record.ai_provider_used,
        ai_model_used=outcome.ai_model_used or record.ai_model_used,
    )
    try:
        saved = CurriculumConversationRepository().save(
            db, updated_record, expected_version=payload.expected_version or record.version
        )
    except (IntegrityError, StaleDataError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A conversa foi atualizada simultaneamente. Recarregue e tente novamente.",
        ) from None

    return _to_response(
        saved, ai_available=builder.is_ai_available, ai_status=outcome.ai_status
    )


@router.patch(
    "/conversations/{conversation_id}/draft",
    response_model=CurriculumConversationResponse,
)
def update_curriculum_draft(
    conversation_id: UUID,
    payload: UpdateCurriculumDraftRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> CurriculumConversationResponse:
    user_id = principal.user.id
    record = _load_conversation(db, user_id, conversation_id)
    if payload.expected_version is not None and record.version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A prévia foi alterada simultaneamente. Recarregue antes de salvar.",
        )

    builder = _get_builder(request)
    try:
        new_draft = builder.apply_manual_draft_edit(payload.draft)
    except CurriculumValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None

    updated_record = replace(record, draft=new_draft)
    try:
        saved = CurriculumConversationRepository().save(
            db, updated_record, expected_version=payload.expected_version or record.version
        )
    except (IntegrityError, StaleDataError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A prévia foi alterada simultaneamente. Recarregue antes de salvar.",
        ) from None

    return _to_response(saved, ai_available=builder.is_ai_available)


@router.post(
    "/conversations/{conversation_id}/save",
    response_model=SaveCurriculumResult,
    status_code=status.HTTP_201_CREATED,
)
def save_curriculum_version(
    conversation_id: UUID,
    payload: SaveCurriculumRequest,
    request: Request,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> SaveCurriculumResult:
    if not payload.confirm:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Confirmação explícita obrigatória antes de salvar nova versão do currículo.",
        )

    user_id = principal.user.id
    record = _load_conversation(db, user_id, conversation_id)
    if payload.expected_version is not None and record.version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Salvamento concorrente ou duplicado detectado. Recarregue a conversa.",
        )

    builder = _get_builder(request)
    document_service = _get_document_service(request)

    try:
        # Incrementa versão da conversa atomicamente para impedir salvamento duplicado concorrente.
        CurriculumConversationRepository().save(
            db, record, expected_version=payload.expected_version or record.version
        )
        version_record, doc_version = builder.save_curriculum_version(
            session=db,
            document_service=document_service,
            user_id=user_id,
            conversation_id=record.id,
            draft=record.draft,
            confirm=payload.confirm,
            filename=payload.filename,
            target_document_id=payload.target_document_id,
        )
    except CurriculumConfirmationRequiredError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from None
    except (CurriculumConcurrencyError, StaleDataError, IntegrityError) as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                str(error)
                if isinstance(error, CurriculumConcurrencyError)
                else "Conflito ao salvar versão."
            ),
        ) from None
    except (CurriculumValidationError, FileValidationError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    except DocumentServiceError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(error),
        ) from None

    return SaveCurriculumResult(
        version=_to_version_response(version_record),
        document_id=version_record.document_id,
        document_version=doc_version,
        filename=version_record.filename,
    )


@router.get("/versions", response_model=CurriculumVersionListResponse)
def list_curriculum_versions(
    conversation_id: UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> CurriculumVersionListResponse:
    items = CurriculumVersionRepository().list_for_user(
        db, principal.user.id, conversation_id=conversation_id, limit=limit
    )
    return CurriculumVersionListResponse(
        items=[_to_version_response(item) for item in items]
    )


@router.delete(
    "/conversations/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def delete_curriculum_conversation(
    conversation_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> Response:
    deleted = CurriculumConversationRepository().delete_for_user(
        db, principal.user.id, conversation_id
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversa de currículo não encontrada.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
