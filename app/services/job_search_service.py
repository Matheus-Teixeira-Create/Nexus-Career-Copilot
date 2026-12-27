"""Orquestra provedores configurados, catálogo comum e compatibilidade local."""

from dataclasses import dataclass, replace
from enum import Enum
import logging
import re
from collections.abc import Mapping
from typing import Sequence
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.job_vacancy import JobVacancy
from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.providers.job_search import (
    ProviderCapabilities,
    ProviderRestrictions,
    JobProviderContractError,
    JobProviderError,
    JobProviderUnavailable,
    JobSearchProvider,
)
from app.repositories.job_vacancy_repository import (
    AmbiguousVacancyIdentityError,
    JobVacancyRepository,
)
from app.services.compatibility_service import CompatibilityResult, CompatibilityService


_logger = logging.getLogger(__name__)


class JobSearchStatus(str, Enum):
    """Estados possíveis de uma busca sem simular disponibilidade de fontes."""

    COMPLETED = "concluida"
    PARTIAL_FAILURE = "falha_parcial"
    ALL_PROVIDERS_FAILED = "provedores_indisponiveis"
    NO_PROVIDERS = "nenhum_provedor_configurado"
    CATALOG_ONLY = "catalogo_local"


@dataclass(frozen=True, slots=True)
class ProviderFailure:
    provider_id: str
    code: str


@dataclass(frozen=True, slots=True)
class JobSearchItem:
    vacancy_id: UUID
    vacancy: JobVacancy
    compatibility: CompatibilityResult


@dataclass(frozen=True, slots=True)
class JobSearchResult:
    status: JobSearchStatus
    items: tuple[JobSearchItem, ...] = ()
    provider_ids: tuple[str, ...] = ()
    failures: tuple[ProviderFailure, ...] = ()


class JobSearchService:
    """Busca apenas nas fontes injetadas explicitamente e calcula compatibilidade local."""

    def __init__(
        self,
        providers: Sequence[JobSearchProvider] = (),
        *,
        vacancy_repository: JobVacancyRepository | None = None,
        compatibility_service: CompatibilityService | None = None,
    ) -> None:
        self.providers = tuple(providers)
        self.vacancy_repository = vacancy_repository or JobVacancyRepository()
        self.compatibility_service = compatibility_service or CompatibilityService()
        provider_ids: set[str] = set()
        for provider in self.providers:
            provider_id = self._validate_provider(provider)
            if provider_id in provider_ids:
                raise ValueError("Os identificadores dos provedores devem ser únicos.")
            provider_ids.add(provider_id)

    async def search(
        self,
        session: Session,
        criteria: SearchCriteria,
        profile: ProfessionalProfile,
    ) -> JobSearchResult:
        if not isinstance(criteria, SearchCriteria):
            raise TypeError("criteria deve ser SearchCriteria.")
        if not isinstance(profile, ProfessionalProfile):
            raise TypeError("profile deve ser ProfessionalProfile.")
        if not self.providers:
            return JobSearchResult(JobSearchStatus.NO_PROVIDERS)

        items: dict[UUID, JobSearchItem] = {}
        failures: list[ProviderFailure] = []
        successful_providers = 0
        configured_ids: list[str] = []

        for provider in self.providers:
            provider_id = provider.provider_id.casefold()
            configured_ids.append(provider_id)
            if not provider.capabilities.supports_search:
                failures.append(ProviderFailure(provider_id, "busca_nao_suportada"))
                continue
            try:
                records = await provider.search(criteria)
                successful_providers += 1
            except JobProviderError as error:
                failures.append(ProviderFailure(provider_id, error.code))
                self._log_provider_failure(provider_id, error)
                continue
            except Exception as error:
                failures.append(ProviderFailure(provider_id, "falha_no_provedor"))
                self._log_provider_failure(provider_id, error)
                continue

            if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
                failures.append(ProviderFailure(provider_id, "resposta_invalida"))
                continue
            maximum = provider.restrictions.max_results_per_search
            if maximum is not None:
                records = records[:maximum]
            for record in records:
                try:
                    vacancy = self._normalize(provider, record)
                except Exception as error:
                    failures.append(ProviderFailure(provider_id, "resultado_invalido"))
                    self._log_provider_failure(provider_id, error)
                    continue
                try:
                    vacancy_id, stored, _created = self.vacancy_repository.upsert(
                        session, vacancy
                    )
                except AmbiguousVacancyIdentityError:
                    failures.append(
                        ProviderFailure(provider_id, "identidade_de_vaga_ambigua")
                    )
                    _logger.warning(
                        "Resultado ignorado por identidade ambígua (provedor=%s).",
                        provider_id,
                    )
                    continue
                items[vacancy_id] = JobSearchItem(
                    vacancy_id=vacancy_id,
                    vacancy=stored,
                    compatibility=self.compatibility_service.evaluate(profile, stored),
                )

        if successful_providers == 0:
            status = JobSearchStatus.ALL_PROVIDERS_FAILED
        elif failures:
            status = JobSearchStatus.PARTIAL_FAILURE
        else:
            status = JobSearchStatus.COMPLETED
        return JobSearchResult(
            status=status,
            items=tuple(items.values()),
            provider_ids=tuple(configured_ids),
            failures=tuple(failures),
        )

    def list_catalog(
        self,
        session: Session,
        criteria: SearchCriteria,
        profile: ProfessionalProfile,
    ) -> JobSearchResult:
        """Consulta o catálogo compartilhado com filtros locais do usuário atual."""
        if not isinstance(criteria, SearchCriteria):
            raise TypeError("criteria deve ser SearchCriteria.")
        if not isinstance(profile, ProfessionalProfile):
            raise TypeError("profile deve ser ProfessionalProfile.")
        rows = self.vacancy_repository.list_all(session)
        matches = [
            JobSearchItem(
                vacancy_id=vacancy_id,
                vacancy=vacancy,
                compatibility=self.compatibility_service.evaluate(profile, vacancy),
            )
            for vacancy_id, vacancy in rows
            if self._matches_criteria(vacancy, criteria)
        ]
        status = JobSearchStatus.CATALOG_ONLY if not self.providers else JobSearchStatus.COMPLETED
        return JobSearchResult(status=status, items=tuple(matches))

    async def get_details(
        self,
        session: Session,
        provider_id: str,
        external_id: str,
    ) -> tuple[UUID, JobVacancy] | None:
        """Consulta detalhes somente em um provedor injetado com essa capacidade."""
        normalized_id = provider_id.strip().casefold()
        provider = next(
            (
                item
                for item in self.providers
                if item.provider_id.strip().casefold()
                == normalized_id
            ),
            None,
        )
        if provider is None:
            raise JobProviderUnavailable(normalized_id, "provedor_nao_configurado")
        if not provider.capabilities.supports_details:
            raise JobProviderContractError(normalized_id, "detalhes_nao_suportados")
        try:
            record = await provider.get_details(external_id)
        except JobProviderError:
            raise
        except Exception as error:
            self._log_provider_failure(normalized_id, error)
            raise JobProviderUnavailable(normalized_id) from None
        if record is None:
            return None
        vacancy = self._normalize(provider, record)
        if vacancy.external_id is not None and vacancy.external_id != external_id:
            raise JobProviderContractError(normalized_id, "identificador_externo_inconsistente")
        vacancy = replace(vacancy, external_id=external_id)
        vacancy_id, stored, _created = self.vacancy_repository.upsert(session, vacancy)
        return vacancy_id, stored

    @classmethod
    def _validate_provider(cls, provider: JobSearchProvider) -> str:
        provider_id = getattr(provider, "provider_id", None)
        if not isinstance(provider_id, str):
            raise ValueError("O provedor deve declarar provider_id.")
        normalized = provider_id.strip().casefold()
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,79}", normalized):
            raise ValueError("provider_id contém caracteres inválidos.")
        if not isinstance(getattr(provider, "capabilities", None), ProviderCapabilities):
            raise ValueError("O provedor deve declarar capacidades válidas.")
        if not isinstance(getattr(provider, "restrictions", None), ProviderRestrictions):
            raise ValueError("O provedor deve declarar capacidades e restrições.")
        return normalized

    @staticmethod
    def _normalize(provider: JobSearchProvider, record: object) -> JobVacancy:
        if not isinstance(record, Mapping):
            raise JobProviderContractError(provider.provider_id, "registro_bruto_invalido")
        vacancy = provider.normalize(record)
        if not isinstance(vacancy, JobVacancy):
            raise JobProviderContractError(provider.provider_id, "resultado_normalizado_invalido")
        provider_id = provider.provider_id.strip().casefold()
        if vacancy.provider_id not in (None, provider_id):
            raise JobProviderContractError(provider_id, "provider_id_inconsistente")
        return replace(vacancy, provider_id=provider_id)

    @staticmethod
    def _matches_criteria(vacancy: JobVacancy, criteria: SearchCriteria) -> bool:
        def normalize(value: str) -> str:
            return " ".join(value.casefold().split())

        text_filters = (
            (criteria.desired_title, vacancy.title),
            (criteria.professional_area, vacancy.professional_area),
            (criteria.location, vacancy.location),
            (criteria.seniority, vacancy.seniority),
        )
        for expected, actual in text_filters:
            if expected and actual and normalize(expected) not in normalize(actual):
                return False
        if criteria.work_mode and vacancy.work_mode and criteria.work_mode != vacancy.work_mode:
            return False
        if criteria.salary_min is not None and vacancy.salary_max is not None:
            if vacancy.salary_max < criteria.salary_min:
                return False
        if criteria.salary_max is not None and vacancy.salary_min is not None:
            if vacancy.salary_min > criteria.salary_max:
                return False
        if criteria.skills and vacancy.requirements:
            requirement_names = {
                normalize(item.description)
                for item in vacancy.requirements
                if item.category.value == "competencia"
            }
            if requirement_names and not any(
                    normalize(skill) in requirement_names for skill in criteria.skills):
                return False
        return True

    @staticmethod
    def prioritize_by_preferences(
        items: Sequence[JobSearchItem],
        flexible: Mapping[str, object] | None,
    ) -> tuple[JobSearchItem, ...]:
        """Reordena resultados por preferências flexíveis sem eliminar vagas."""
        if not flexible or not items:
            return tuple(items)

        def normalize(value: str) -> str:
            return " ".join(value.casefold().split())

        def pref_bonus(item: JobSearchItem) -> float:
            vacancy = item.vacancy
            bonus = 0.0
            companies = flexible.get("desired_companies")
            if isinstance(companies, (list, tuple)) and vacancy.company:
                company_norm = normalize(vacancy.company)
                if any(isinstance(c, str) and normalize(c) in company_norm for c in companies):
                    bonus += 20.0
            pref_mode = flexible.get("work_mode")
            if isinstance(pref_mode, str) and vacancy.work_mode:
                if normalize(pref_mode) == normalize(vacancy.work_mode.value):
                    bonus += 10.0
            pref_location = flexible.get("location")
            if isinstance(pref_location, str) and vacancy.location:
                if normalize(pref_location) in normalize(vacancy.location):
                    bonus += 8.0
            pref_skills = flexible.get("skills")
            if isinstance(pref_skills, (list, tuple)) and vacancy.requirements:
                req_text = " ".join(normalize(r.description) for r in vacancy.requirements)
                matched = sum(
                    1 for s in pref_skills
                    if isinstance(s, str) and normalize(s) in req_text
                )
                bonus += min(matched * 3.0, 15.0)
            pref_benefits = flexible.get("benefits")
            if isinstance(pref_benefits, (list, tuple)) and vacancy.description:
                desc_norm = normalize(vacancy.description)
                matched_b = sum(
                    1 for b in pref_benefits
                    if isinstance(b, str) and normalize(b) in desc_norm
                )
                bonus += min(matched_b * 2.0, 8.0)
            return bonus

        return tuple(
            sorted(
                items,
                key=lambda item: (pref_bonus(item), item.compatibility.score),
                reverse=True,
            )
        )

    @staticmethod
    def _log_provider_failure(provider_id: str, error: Exception) -> None:
        # Não registrar texto da exceção, resposta bruta, critérios nem perfil.
        _logger.warning(
            "Falha de busca externa (provedor=%s, tipo=%s).",
            provider_id,
            type(error).__name__,
        )
