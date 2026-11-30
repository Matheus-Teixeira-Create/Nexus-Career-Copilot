"""Contratos e resultados comuns para provedores autorizados de busca de vagas."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from app.models.job_vacancy import JobVacancy
from app.models.search_criteria import SearchCriteria


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """Capacidades declaradas e verificadas para um adaptador específico."""

    supports_search: bool = True
    supports_details: bool = False
    supported_filters: frozenset[str] = frozenset()
    supports_pagination: bool = False


@dataclass(frozen=True, slots=True)
class ProviderRestrictions:
    """Limites e condições conhecidos; valores desconhecidos permanecem None."""

    max_results_per_search: int | None = None
    requests_per_minute: int | None = None
    retention_hours: int | None = None
    attribution_required: bool | None = None
    notes: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in ("max_results_per_search", "requests_per_minute", "retention_hours"):
            value = getattr(self, name)
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value <= 0
            ):
                raise ValueError(f"{name} deve ser um inteiro positivo ou None.")


class JobProviderError(Exception):
    """Falha de integração que pode ser informada sem expor detalhes internos."""

    def __init__(self, provider_id: str, code: str = "provider_error") -> None:
        super().__init__(code)
        self.provider_id = provider_id
        self.code = code


class JobProviderUnavailable(JobProviderError):
    """O provedor está temporariamente indisponível."""


class JobProviderContractError(JobProviderError):
    """A resposta não pôde ser validada ou normalizada pelo adaptador."""


class JobSearchProvider(Protocol):
    """Porta para uma fonte externa, sem depender de uma plataforma específica.

    A pesquisa recebe somente critérios de busca; perfil, identidade, e-mail e
    demais dados pessoais não fazem parte do contrato. Resultados brutos devem
    ser normalizados pelo adaptador antes de serem persistidos no catálogo.
    """

    @property
    def provider_id(self) -> str: ...

    @property
    def capabilities(self) -> ProviderCapabilities: ...

    @property
    def restrictions(self) -> ProviderRestrictions: ...

    async def search(self, criteria: SearchCriteria) -> Sequence[Mapping[str, object]]: ...

    async def get_details(self, external_id: str) -> Mapping[str, object] | None: ...

    def normalize(self, record: Mapping[str, object]) -> JobVacancy: ...
