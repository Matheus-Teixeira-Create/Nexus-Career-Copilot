"""Rotas autenticadas de gerenciamento da memória de preferências (Issue #58)."""

from dataclasses import replace
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.api.dependencies import get_current_principal, get_db_session, require_csrf
from app.models.search_criteria import CriteriaValidationError
from app.models.user_preference import (
    PreferencePriority,
    PreferenceSource,
    PreferenceStatus,
    UserPreference,
)
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from app.repositories.user_preference_repository import UserPreferenceRepository
from app.schemas.conversation import (
    CreatePreferenceRequest,
    PreferenceListResponse,
    SyncCriteriaResponse,
    UnderstandingSummaryResponse,
    UpdatePreferenceRequest,
    UserPreferenceResponse,
)
from app.services.authentication_service import AuthenticatedPrincipal
from app.services.preference_memory import PreferenceMemoryService


router = APIRouter(prefix="/me/preferences", tags=["preferências"])


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _to_pref_response(pref: UserPreference) -> UserPreferenceResponse:
    return UserPreferenceResponse(
        id=pref.id,
        category=pref.category,
        value=pref.value,
        priority=pref.priority.value,
        source=pref.source.value,
        status=pref.status.value,
        confidence=pref.confidence,
        negated=pref.negated,
        version=pref.version,
        created_at=pref.created_at,
        updated_at=pref.updated_at,
    )


@router.get("", response_model=PreferenceListResponse)
def list_preferences(
    status_filter: str | None = Query(default=None, alias="status"),
    principal: AuthenticatedPrincipal = Depends(get_current_principal),
    db: Session = Depends(get_db_session),
) -> PreferenceListResponse:
    user_id = principal.user.id
    profile = ProfessionalProfileRepository().get_by_user_id(db, user_id)
    criteria = SearchCriteriaRepository().get_by_user_id(db, user_id)
    memory = PreferenceMemoryService()
    memory.seed_from_existing_context(db, user_id, profile, criteria)

    parsed_status: PreferenceStatus | None = None
    if status_filter:
        try:
            parsed_status = PreferenceStatus(status_filter.strip().casefold())
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Status de preferência inválido.",
            ) from None

    repo = UserPreferenceRepository()
    all_active_and_pending = repo.list_by_user(db, user_id)
    filtered = (
        [p for p in all_active_and_pending if p.status is parsed_status]
        if parsed_status is not None
        else all_active_and_pending
    )
    summary = memory.build_understanding_summary(all_active_and_pending)
    return PreferenceListResponse(
        items=[_to_pref_response(p) for p in filtered],
        summary=UnderstandingSummaryResponse(**summary),
    )


@router.post("", response_model=UserPreferenceResponse, status_code=status.HTTP_201_CREATED)
def upsert_preference(
    payload: CreatePreferenceRequest,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> UserPreferenceResponse:
    user_id = principal.user.id
    try:
        priority = PreferencePriority(payload.priority.strip().casefold())
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="priority deve ser 'obrigatorio' ou 'flexivel'.",
        ) from None

    repo = UserPreferenceRepository()
    existing = repo.get_by_category_for_user(
        db, user_id, payload.category.strip(), negated=payload.negated
    )
    now = _utc_now()
    history = list(existing.change_history) if existing else []
    history.append({"event": "manual_upsert", "priority": priority.value, "at": now.isoformat()})
    try:
        pref = UserPreference(
            id=existing.id if existing else uuid4(),
            user_id=user_id,
            category=payload.category.strip(),
            value=payload.value,
            priority=priority,
            source=PreferenceSource.MANUAL_EDIT,
            status=PreferenceStatus.ACTIVE,
            confidence=1.0,
            negated=payload.negated,
            change_history=tuple(history[-50:]),
            created_at=existing.created_at if existing else now,
            updated_at=now,
        )
    except CriteriaValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    saved = repo.upsert(db, pref)
    return _to_pref_response(saved)


@router.patch("/{preference_id}", response_model=UserPreferenceResponse)
def update_preference(
    preference_id: UUID,
    payload: UpdatePreferenceRequest,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> UserPreferenceResponse:
    user_id = principal.user.id
    repo = UserPreferenceRepository()
    existing = repo.get_by_id_for_user(db, user_id, preference_id)
    if existing is None or existing.status is PreferenceStatus.REMOVED:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Preferência não encontrada.",
        )

    new_priority = existing.priority
    if payload.priority is not None:
        try:
            new_priority = PreferencePriority(payload.priority.strip().casefold())
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="priority deve ser 'obrigatorio' ou 'flexivel'.",
            ) from None

    new_status = existing.status
    if payload.status is not None:
        try:
            new_status = PreferenceStatus(payload.status.strip().casefold())
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="status inválido.",
            ) from None

    fields_set = payload.model_fields_set
    new_value = payload.value if "value" in fields_set else existing.value
    now = _utc_now()
    history = list(existing.change_history) + [
        {"event": "updated", "status": new_status.value, "at": now.isoformat()}
    ]
    try:
        updated = replace(
            existing,
            value=new_value,
            priority=new_priority,
            source=PreferenceSource.MANUAL_EDIT,
            status=new_status,
            confidence=1.0 if new_status is PreferenceStatus.ACTIVE else existing.confidence,
            change_history=tuple(history[-50:]),
            updated_at=now,
        )
        # Revalida via construtor.
        updated = UserPreference(
            id=updated.id,
            user_id=updated.user_id,
            category=updated.category,
            value=updated.value,
            priority=updated.priority,
            source=updated.source,
            status=updated.status,
            confidence=updated.confidence,
            negated=updated.negated,
            change_history=updated.change_history,
            version=updated.version,
            created_at=updated.created_at,
            updated_at=updated.updated_at,
        )
    except CriteriaValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None

    try:
        saved = repo.save(db, updated, expected_version=existing.version)
    except (IntegrityError, StaleDataError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A preferência foi alterada simultaneamente. Recarregue e tente novamente.",
        ) from None
    return _to_pref_response(saved)


@router.delete("/{preference_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_preference(
    preference_id: UUID,
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> Response:
    deleted = UserPreferenceRepository().soft_delete_for_user(
        db, principal.user.id, preference_id
    )
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Preferência não encontrada.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/sync-criteria", response_model=SyncCriteriaResponse)
def sync_preferences_to_criteria(
    principal: AuthenticatedPrincipal = Depends(require_csrf),
    db: Session = Depends(get_db_session),
) -> SyncCriteriaResponse:
    try:
        saved, synced = PreferenceMemoryService().sync_to_search_criteria(db, principal.user.id)
    except CriteriaValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from None
    except (IntegrityError, StaleDataError):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Os critérios foram alterados simultaneamente. Recarregue e tente novamente.",
        ) from None
    return SyncCriteriaResponse(
        synced_fields=synced,
        saved_criteria=saved.to_dict(),
    )
