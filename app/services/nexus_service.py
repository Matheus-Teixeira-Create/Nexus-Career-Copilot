"""Orquestra ações do Nexus sem repetir regras dos serviços de domínio existentes."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models.nexus_activity import (
    NexusActivity,
    NexusActivityReason,
    NexusActivityResult,
    NexusActivityType,
)
from app.models.application_draft import ApplicationDraft, DraftValidationError
from app.models.professional_profile import ProfessionalProfile
from app.providers.job_search import JobSearchProvider
from app.repositories.nexus_activity_repository import NexusActivityRepository
from app.repositories.application_draft_repository import ApplicationDraftRepository
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.repositories.professional_profile_repository import ProfessionalProfileRepository
from app.repositories.search_criteria_repository import SearchCriteriaRepository
from app.services.application_draft_service import ApplicationDraftService, DraftFactValidationError
from app.services.compatibility_service import CompatibilityResult, CompatibilityService
from app.services.job_search_service import JobSearchResult, JobSearchService, JobSearchStatus


@dataclass(frozen=True, slots=True)
class NexusReadiness:
    profile_exists: bool
    criteria_exists: bool
    providers_enabled_count: int
    saved_vacancies_count: int
    drafts_count: int
    active_applications_count: int
    last_activity_at: datetime | None
    missing_codes: tuple[NexusActivityReason, ...]


@dataclass(frozen=True, slots=True)
class NexusSearchOutcome:
    result: JobSearchResult | None
    state: NexusActivityResult
    reason_code: NexusActivityReason | None


@dataclass(frozen=True, slots=True)
class NexusCompatibilityOutcome:
    result: CompatibilityResult | None
    reason_code: NexusActivityReason | None
    vacancy_found: bool


@dataclass(frozen=True, slots=True)
class NexusDraftOutcome:
    draft: ApplicationDraft | None
    state: NexusActivityResult
    reason_code: NexusActivityReason | None
    vacancy_found: bool


class NexusService:
    def __init__(self, activity_repository: NexusActivityRepository | None = None) -> None:
        self.activities = activity_repository or NexusActivityRepository()

    def readiness(self, session: Session, user_id: UUID,
                  providers_enabled_count: int) -> NexusReadiness:
        counts = self.activities.readiness_counts(session, user_id)
        missing: list[NexusActivityReason] = []
        if not counts["profile_exists"]:
            missing.append(NexusActivityReason.PROFILE_MISSING)
        if not counts["criteria_exists"]:
            missing.append(NexusActivityReason.CRITERIA_MISSING)
        if providers_enabled_count == 0:
            missing.append(NexusActivityReason.NO_PROVIDERS_CONFIGURED)
        return NexusReadiness(
            profile_exists=bool(counts["profile_exists"]),
            criteria_exists=bool(counts["criteria_exists"]),
            providers_enabled_count=providers_enabled_count,
            saved_vacancies_count=int(counts["saved_vacancies_count"]),
            drafts_count=int(counts["drafts_count"]),
            active_applications_count=int(counts["active_applications_count"]),
            last_activity_at=self.activities.latest_at(session, user_id),
            missing_codes=tuple(missing),
        )

    async def search(
        self, session: Session, user_id: UUID, providers: tuple[JobSearchProvider, ...]
    ) -> NexusSearchOutcome:
        criteria = SearchCriteriaRepository().get_by_user_id(session, user_id)
        if criteria is None:
            self.activities.add(session, NexusActivity(
                user_id=user_id, activity_type=NexusActivityType.JOB_SEARCH,
                result=NexusActivityResult.BLOCKED,
                reason_code=NexusActivityReason.CRITERIA_MISSING, items_count=0,
            ))
            return NexusSearchOutcome(None, NexusActivityResult.BLOCKED,
                                      NexusActivityReason.CRITERIA_MISSING)

        profile = (
            ProfessionalProfileRepository().get_by_user_id(session, user_id)
            or ProfessionalProfile()
        )
        result = await JobSearchService(providers).search(session, criteria, profile)
        state = NexusActivityResult.SUCCESS
        reason = None
        if result.status is JobSearchStatus.NO_PROVIDERS:
            state, reason = NexusActivityResult.BLOCKED, NexusActivityReason.NO_PROVIDERS_CONFIGURED
        elif result.status is JobSearchStatus.ALL_PROVIDERS_FAILED:
            state, reason = NexusActivityResult.FAILED, NexusActivityReason.PROVIDERS_UNAVAILABLE
        elif result.status is JobSearchStatus.PARTIAL_FAILURE:
            reason = NexusActivityReason.PARTIAL_PROVIDER_FAILURE
        self.activities.add(session, NexusActivity(
            user_id=user_id, activity_type=NexusActivityType.JOB_SEARCH,
            result=state, reason_code=reason, items_count=len(result.items),
        ))
        return NexusSearchOutcome(result, state, reason)

    def compatibility(
        self, session: Session, user_id: UUID, vacancy_id: UUID
    ) -> NexusCompatibilityOutcome:
        vacancy = JobVacancyRepository().get_by_id(session, vacancy_id)
        if vacancy is None:
            return NexusCompatibilityOutcome(None, NexusActivityReason.VACANCY_NOT_FOUND, False)
        profile = ProfessionalProfileRepository().get_by_user_id(session, user_id)
        if profile is None:
            return NexusCompatibilityOutcome(None, NexusActivityReason.PROFILE_MISSING, True)
        return NexusCompatibilityOutcome(
            CompatibilityService().evaluate(profile, vacancy), None, True)

    def prepare_draft(self, session: Session, user_id: UUID, vacancy_id: UUID) -> NexusDraftOutcome:
        vacancy = JobVacancyRepository().get_by_id(session, vacancy_id)
        if vacancy is None:
            return NexusDraftOutcome(None, NexusActivityResult.FAILED,
                                     NexusActivityReason.VACANCY_NOT_FOUND, False)
        profile = (
            ProfessionalProfileRepository().get_by_user_id(session, user_id)
            or ProfessionalProfile()
        )
        criteria = SearchCriteriaRepository().get_by_user_id(session, user_id)
        repository = ApplicationDraftRepository()
        existing = repository.get_by_user_vacancy(session, user_id, vacancy_id)
        try:
            # Savepoint permite gravar a atividade de falha na transação externa
            # sem deixar persistência parcial do rascunho.
            with session.begin_nested():
                generated = ApplicationDraftService().generate(
                    user_id, vacancy_id, profile, vacancy, criteria, existing
                )
                saved = repository.save(session, generated.draft)
        except (DraftFactValidationError, DraftValidationError):
            self.activities.add(session, NexusActivity(
                user_id=user_id, activity_type=NexusActivityType.DRAFT_PREPARED,
                result=NexusActivityResult.FAILED,
                reason_code=NexusActivityReason.DRAFT_PREPARATION_FAILED,
                vacancy_id=vacancy_id,
            ))
            return NexusDraftOutcome(None, NexusActivityResult.FAILED,
                                     NexusActivityReason.DRAFT_PREPARATION_FAILED, True)
        except (IntegrityError, StaleDataError):
            self.activities.add(session, NexusActivity(
                user_id=user_id, activity_type=NexusActivityType.DRAFT_PREPARED,
                result=NexusActivityResult.FAILED,
                reason_code=NexusActivityReason.DRAFT_CONFLICT, vacancy_id=vacancy_id,
            ))
            return NexusDraftOutcome(None, NexusActivityResult.FAILED,
                                     NexusActivityReason.DRAFT_CONFLICT, True)

        self.activities.add(session, NexusActivity(
            user_id=user_id, activity_type=NexusActivityType.DRAFT_PREPARED,
            result=NexusActivityResult.SUCCESS, vacancy_id=vacancy_id,
            draft_id=saved.id, items_count=len(saved.items),
        ))
        return NexusDraftOutcome(saved, NexusActivityResult.SUCCESS, None, True)
