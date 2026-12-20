"""Adaptador da Adzuna para o contrato ``JobSearchProvider``.

Fonte gratuita com API oficial REST (https://developer.adzuna.com/).
Requer cadastro para obter ``app_id`` e ``app_key``. Sem scraping nem
automação de navegador. Os limites exatos do plano gratuito e a exigência
de atribuição devem ser revisados nos termos da fonte antes da ativação;
por isso o adaptador declara ``attribution_required=True`` e não expõe a
chave nem o corpo da resposta em logs.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import logging
from typing import Any

from httpx import AsyncClient, HTTPStatusError, RequestError, TimeoutException

from app.models.job_vacancy import JobVacancy, VacancyValidationError
from app.models.search_criteria import SearchCriteria
from app.providers.job_search import (
    JobProviderContractError,
    JobProviderUnavailable,
    ProviderCapabilities,
    ProviderRestrictions,
    JobSearchProvider,
)

_logger = logging.getLogger(__name__)

_ADZUNA_BASE = "https://api.adzuna.com/v1/api/jobs/br/search/{page}"
_TIMEOUT_SECONDS = 10
_RESULTS_PER_PAGE = 20

_PROVIDER_ID = "adzuna"


class AdzunaProvider:
    """Busca vagas na Adzuna e normaliza para ``JobVacancy``."""

    provider_id = _PROVIDER_ID

    def __init__(self, *, app_id: str | None = None, app_key: str | None = None) -> None:
        self._app_id = app_id
        self._app_key = app_key
        self._client = AsyncClient(timeout=_TIMEOUT_SECONDS)

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_search=True,
            supports_details=False,
            supported_filters=frozenset(
                {
                    "desired_title",
                    "professional_area",
                    "location",
                    "salary_min",
                    "salary_max",
                    "work_mode",
                    "seniority",
                }
            ),
            supports_pagination=False,
        )

    @property
    def restrictions(self) -> ProviderRestrictions:
        return ProviderRestrictions(
            max_results_per_search=_RESULTS_PER_PAGE,
            requests_per_minute=None,
            retention_hours=None,
            attribution_required=True,
            notes=(
                "Fonte gratuita com cadastro (app_id/app_key). Limites de taxa e "
                "resultados por dia devem ser confirmados nos termos da Adzuna. "
                "Retenção e atribuição são de responsabilidade operacional antes "
                "de ativar a fonte.",
            ),
        )

    async def search(self, criteria: SearchCriteria) -> Sequence[Mapping[str, object]]:
        if not isinstance(criteria, SearchCriteria):
            raise TypeError("criteria deve ser SearchCriteria.")
        params = self._build_params(criteria)
        url = _ADZUNA_BASE.format(page=params.pop("page"))
        try:
            response = await self._client.get(url, params=params)
            response.raise_for_status()
        except TimeoutException as error:
            _logger.warning(
                "Falha de busca externa (provedor=%s, tipo=%s).",
                self.provider_id,
                type(error).__name__,
            )
            raise JobProviderUnavailable(self.provider_id, "falha_temporaria") from None
        except HTTPStatusError as error:
            status_code = error.response.status_code if error.response is not None else 0
            _logger.warning(
                "Falha de busca externa (provedor=%s, tipo=%s, status=%s).",
                self.provider_id,
                type(error).__name__,
                status_code,
            )
            if status_code in (401, 403):
                raise JobProviderUnavailable(self.provider_id, "chave_invalida") from None
            if status_code == 429:
                raise JobProviderUnavailable(self.provider_id, "limite_atingido") from None
            if 500 <= status_code < 600:
                raise JobProviderUnavailable(self.provider_id, "falha_temporaria") from None
            raise JobProviderUnavailable(self.provider_id, "resposta_invalida") from None
        except RequestError as error:
            _logger.warning(
                "Falha de busca externa (provedor=%s, tipo=%s).",
                self.provider_id,
                type(error).__name__,
            )
            raise JobProviderUnavailable(self.provider_id, "falha_temporaria") from None
        try:
            payload = response.json()
        except ValueError as error:
            _logger.warning(
                "Falha de busca externa (provedor=%s, tipo=%s).",
                self.provider_id,
                type(error).__name__,
            )
            raise JobProviderContractError(self.provider_id, "resposta_invalida") from None
        if not isinstance(payload, Mapping) or not isinstance(
            payload.get("results"), list
        ):
            raise JobProviderContractError(self.provider_id, "resposta_invalida")
        return list(payload["results"])

    async def get_details(self, external_id: str) -> Mapping[str, object] | None:
        raise JobProviderContractError(self.provider_id, "detalhes_nao_suportados")

    def normalize(self, record: Mapping[str, object]) -> JobVacancy:
        if not isinstance(record, Mapping):
            raise JobProviderContractError(self.provider_id, "registro_bruto_invalido")
        try:
            vacancy = JobVacancy(
                title=self._required_text(record.get("title"), "title"),
                professional_area=self._optional_text(record.get("category_label")),
                company=self._optional_text(record.get("company")),
                location=self._optional_text(record.get("location_display")),
                description=self._optional_text(record.get("description")),
                original_url=self._optional_text(record.get("redirect_url")),
                salary_min=self._optional_decimal(record.get("salary_min")),
                salary_max=self._optional_decimal(record.get("salary_max")),
                salary_currency=self._optional_text(record.get("salary_currency")),
                published_at=self._optional_date(record.get("created")),
                external_id=self._optional_text(record.get("id")),
                provider_id=self.provider_id,
            )
        except VacancyValidationError as error:
            raise JobProviderContractError(self.provider_id, str(error)) from error
        return vacancy

    def close(self) -> None:
        self._client.aclose()

    # --- mapeamento de parâmetros da busca (somente critérios) -----------------

    def _build_params(self, criteria: SearchCriteria) -> dict[str, object]:
        query_parts: list[str] = []
        if criteria.desired_title:
            query_parts.append(criteria.desired_title)
        elif criteria.professional_area:
            query_parts.append(criteria.professional_area)
        if criteria.skills:
            query_parts.extend(criteria.skills)
        params: dict[str, object] = {
            "page": 1,
            "results_per_page": _RESULTS_PER_PAGE,
        }
        if query_parts:
            params["what"] = " ".join(query_parts)
        if criteria.location:
            params["where"] = criteria.location
        if criteria.salary_min is not None:
            params["salary_min"] = criteria.salary_min
        if criteria.salary_max is not None:
            params["salary_max"] = criteria.salary_max
        if self._app_id:
            params["app_id"] = self._app_id
        if self._app_key:
            params["app_key"] = self._app_key
        return params

    @staticmethod
    def _required_text(value: Any, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise JobProviderContractError(
                "adzuna", f"campo_obrigatorio_ausente:{field}"
            )
        return value.strip()

    @staticmethod
    def _optional_text(value: Any) -> str | None:
        if value is None:
            return None
        if not isinstance(value, str):
            return None
        normalized = value.strip()
        return normalized or None

    @staticmethod
    def _optional_decimal(value: Any):
        if value is None:
            return None
        try:
            from decimal import Decimal, InvalidOperation

            amount = Decimal(str(value))
        except (InvalidOperation, ValueError, TypeError):
            return None
        if not amount.is_finite() or amount < 0:
            return None
        return amount

    @staticmethod
    def _optional_date(value: Any):
        if value is None:
            return None
        if isinstance(value, str):
            return value.strip() or None
        return None
