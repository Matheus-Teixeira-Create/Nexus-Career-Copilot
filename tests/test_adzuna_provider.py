"""Testes do adaptador Adzuna com API simulada (sem rede externa)."""

import asyncio
from decimal import Decimal
from types import MappingProxyType

import httpx
import pytest

from app.models.professional_profile import ProfessionalProfile
from app.models.search_criteria import SearchCriteria
from app.providers.adzuna import AdzunaProvider
from app.providers.job_search import JobProviderContractError
from app.repositories.job_vacancy_repository import JobVacancyRepository
from app.services.job_search_service import JobSearchService, JobSearchStatus


class _CapturedRequest:
    def __init__(self) -> None:
        self.params: dict[str, str] = {}
        self.call_count = 0


def _make_provider(handler, *, app_id="app-id-teste", app_key="app-key-teste"):
    transport = httpx.MockTransport(handler)
    provider = AdzunaProvider(app_id=app_id, app_key=app_key)
    provider._client = httpx.AsyncClient(transport=transport, timeout=10)
    return provider, transport


def _handler_factory(captured: _CapturedRequest, *, payload=None, fail=None):
    def handler(request: httpx.Request) -> httpx.Response:
        captured.call_count += 1
        captured.params = dict(request.url.params)
        if fail is not None:
            raise fail
        body = payload if payload is not None else {"results": [], "count": 0}
        return httpx.Response(200, json=body, request=request)

    return handler


@pytest.mark.parametrize(
    "record, expected",
    [
        (
            {
                "id": "ext-123",
                "title": "Pessoa desenvolvedora Python",
                "company": "Empresa Exemplo",
                "location_display": "Campinas, SP",
                "description": "Desenvolver com Python.",
                "redirect_url": "https://adzuna.com/br/job/ext-123?utm_source=x",
                "salary_min": "6000",
                "salary_max": "9000",
                "salary_currency": "BRL",
                "created": "2026-01-15",
                "category_label": "Tecnologia",
            },
            {
                "external_id": "ext-123",
                "title": "Pessoa desenvolvedora Python",
                "company": "Empresa Exemplo",
                "location": "Campinas, SP",
                "salary_min": Decimal("6000"),
                "salary_max": Decimal("9000"),
                "salary_currency": "BRL",
                "provider_id": "adzuna",
            },
        ),
        (
            {"title": "Vaga sem dados opcionais"},
            {"external_id": None, "title": "Vaga sem dados opcionais", "provider_id": "adzuna"},
        ),
    ],
)
def test_normaliza_resultado_adzuna(record, expected) -> None:
    provider, _ = _make_provider(lambda request: httpx.Response(200, json={}, request=request))
    vacancy = provider.normalize(record)
    assert vacancy.title == expected["title"]
    assert vacancy.provider_id == expected["provider_id"]
    assert vacancy.external_id == expected["external_id"]
    assert vacancy.company == expected.get("company")
    assert vacancy.location == expected.get("location")
    assert vacancy.salary_min == expected.get("salary_min")
    assert vacancy.salary_max == expected.get("salary_max")
    assert vacancy.salary_currency == expected.get("salary_currency")


def test_normaliza_rejeita_registro_sem_titulo() -> None:
    provider, _ = _make_provider(lambda request: httpx.Response(200, json={}, request=request))
    with pytest.raises(JobProviderContractError, match="campo_obrigatorio_ausente"):
        provider.normalize({"company": "Empresa"})


def test_busca_repasse_apenas_criterios_e_limites(db_session) -> None:
    captured = _CapturedRequest()
    payload = {
        "results": [
            {
                "id": "ext-1",
                "title": "Dev Python",
                "company": "Empresa",
                "location_display": "Campinas",
                "description": "Vaga",
                "redirect_url": "https://adzuna.com/br/job/ext-1",
                "salary_min": "5000",
                "salary_max": "8000",
                "salary_currency": "BRL",
                "created": "2026-01-10",
            }
        ],
        "count": 1,
    }
    provider, _ = _make_provider(_handler_factory(captured, payload=payload))
    criteria = SearchCriteria(
        desired_title="Dev Python",
        location="Campinas",
        salary_min=Decimal("4000"),
        salary_max=Decimal("9000"),
        skills=("Python",),
    )
    result = asyncio.run(
        JobSearchService((provider,)).search(
            db_session, criteria, ProfessionalProfile(technical_skills=("Python",))
        )
    )
    assert result.status is JobSearchStatus.COMPLETED
    assert len(result.items) == 1
    assert captured.params["what"] == "Dev Python Python"
    assert captured.params["where"] == "Campinas"
    assert captured.params["salary_min"] == "4000"
    assert captured.params["salary_max"] == "9000"
    assert captured.params["app_id"] == "app-id-teste"
    assert captured.params["app_key"] == "app-key-teste"
    assert captured.params["results_per_page"] == "20"
    assert "user_id" not in captured.params
    assert "email" not in captured.params
    assert "nome" not in captured.params


def test_deduplicacao_nao_duplica_mesma_identidade(db_session) -> None:
    captured = _CapturedRequest()
    payload = {
        "results": [
            {
                "id": "ext-shared",
                "title": "Vaga A",
                "company": "Empresa",
                "redirect_url": "https://adzuna.com/br/job/ext-shared",
                "created": "2026-01-10",
            }
        ]
    }
    provider, _ = _make_provider(_handler_factory(captured, payload=payload))
    repository = JobVacancyRepository()
    repository.upsert(
        db_session,
        provider.normalize(MappingProxyType(payload["results"][0])),
    )
    db_session.commit()
    result = asyncio.run(
        JobSearchService((provider,)).search(
            db_session, SearchCriteria(), ProfessionalProfile()
        )
    )
    assert result.status is JobSearchStatus.COMPLETED
    assert len(result.items) == 1
    assert result.items[0].vacancy.title == "Vaga A"
    rows = repository.list_all(db_session)
    assert len(rows) == 1


def test_falha_parcial_presulta_resultados_validos(db_session) -> None:
    bad_captured = _CapturedRequest()
    bad, _ = _make_provider(
        _handler_factory(
            bad_captured,
            fail=httpx.HTTPStatusError(
                "erro",
                request=httpx.Request("GET", "https://x"),
                response=httpx.Response(502, request=httpx.Request("GET", "https://x")),
            ),
        )
    )
    good_payload = {
        "results": [
            {
                "id": "ext-good",
                "title": "Vaga valida",
                "redirect_url": "https://adzuna.com/br/job/ext-good",
                "created": "2026-01-10",
            }
        ]
    }
    good, _ = _make_provider(_handler_factory(bad_captured, payload=good_payload))
    good.provider_id = "adzuna-bom"

    result = asyncio.run(
        JobSearchService((bad, good)).search(
            db_session, SearchCriteria(desired_title="Vaga"), ProfessionalProfile()
        )
    )
    assert result.status is JobSearchStatus.PARTIAL_FAILURE
    assert len(result.items) == 1
    assert result.items[0].vacancy.title == "Vaga valida"
    assert any(failure.provider_id == "adzuna" for failure in result.failures)


def test_timeout_nao_trava_e_nao_fabrica_resultados(db_session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.TimeoutException("timeout", request=request)

    provider, _ = _make_provider(handler)
    result = asyncio.run(
        JobSearchService((provider,)).search(
            db_session, SearchCriteria(desired_title="X"), ProfessionalProfile()
        )
    )
    assert result.status is JobSearchStatus.ALL_PROVIDERS_FAILED
    assert result.items == ()
    assert result.failures[0].code == "falha_temporaria"


def _status_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://api.adzuna.com/v1/api/jobs/br/search/1")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError("erro", request=request, response=response)


def _make_failing_provider(status_code: int):
    def handler(request: httpx.Request) -> httpx.Response:
        raise _status_error(status_code)

    return _make_provider(handler)


@pytest.mark.parametrize(
    "status_code, expected_code",
    [
        (401, "chave_invalida"),
        (403, "chave_invalida"),
        (429, "limite_atingido"),
        (500, "falha_temporaria"),
        (502, "falha_temporaria"),
        (503, "falha_temporaria"),
    ],
)
def test_status_http_mapeia_codigo_de_falha(db_session, status_code, expected_code) -> None:
    provider, _ = _make_failing_provider(status_code)
    result = asyncio.run(
        JobSearchService((provider,)).search(
            db_session, SearchCriteria(desired_title="X"), ProfessionalProfile()
        )
    )
    assert result.status is JobSearchStatus.ALL_PROVIDERS_FAILED
    assert result.items == ()
    assert result.failures[0].code == expected_code


def test_resposta_fora_do_formato_levanta_contract_error(db_session) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"not_results": []}, request=request)

    provider, _ = _make_provider(handler)
    result = asyncio.run(
        JobSearchService((provider,)).search(
            db_session, SearchCriteria(desired_title="X"), ProfessionalProfile()
        )
    )
    assert result.status is JobSearchStatus.ALL_PROVIDERS_FAILED
    assert result.items == ()
    assert result.failures[0].code == "resposta_invalida"


def test_sucesso_retorna_resultados_normalizados(db_session) -> None:
    captured = _CapturedRequest()
    payload = {
        "results": [
            {
                "id": "ext-1",
                "title": "Dev Python",
                "company": "Empresa",
                "location_display": "Campinas",
                "description": "Vaga",
                "redirect_url": "https://adzuna.com/br/job/ext-1",
                "salary_min": "5000",
                "salary_max": "8000",
                "salary_currency": "BRL",
                "created": "2026-01-10",
            }
        ],
        "count": 1,
    }
    provider, _ = _make_provider(_handler_factory(captured, payload=payload))
    criteria = SearchCriteria(desired_title="Dev Python", location="Campinas")
    result = asyncio.run(
        JobSearchService((provider,)).search(db_session, criteria, ProfessionalProfile())
    )
    assert result.status is JobSearchStatus.COMPLETED
    assert len(result.items) == 1
    assert captured.params["app_id"] == "app-id-teste"
    assert captured.params["app_key"] == "app-key-teste"
    assert captured.params["results_per_page"] == "20"


def test_logs_nao_expõem_chave_nem_url_com_caplog(db_session, caplog) -> None:
    captured = _CapturedRequest()
    payload = {"results": [], "count": 0}
    provider, _ = _make_provider(_handler_factory(captured, payload=payload))
    asyncio.run(
        JobSearchService((provider,)).search(
            db_session, SearchCriteria(desired_title="X"), ProfessionalProfile()
        )
    )
    texto = caplog.text
    assert "app-id-teste" not in texto
    assert "app-key-teste" not in texto
    assert "adzuna.com" not in texto


def test_limite_maximo_resultados_respeitado(db_session) -> None:
    captured = _CapturedRequest()
    resultados = [
        {
            "id": f"ext-{index}",
            "title": f"Vaga {index}",
            "company": "Empresa",
            "redirect_url": f"https://adzuna.com/br/job/ext-{index}",
            "created": "2026-01-10",
        }
        for index in range(25)
    ]
    provider, _ = _make_provider(
        _handler_factory(
            captured, payload={
                "results": resultados, "count": 25}))
    result = asyncio.run(
        JobSearchService((provider,)).search(
            db_session, SearchCriteria(desired_title="Vaga"), ProfessionalProfile()
        )
    )
    # O orquestrador aplica max_results_per_search (20) antes de normalizar/persistir.
    assert len(result.items) <= provider.restrictions.max_results_per_search


def test_ausencia_de_dados_pessoais_em_logs(db_session, caplog) -> None:
    captured = _CapturedRequest()
    payload = {
        "results": [
            {
                "id": "ext-1",
                "title": "Vaga",
                "redirect_url": "https://adzuna.com/br/job/ext-1",
                "created": "2026-01-10",
            }
        ]
    }
    provider, _ = _make_provider(_handler_factory(captured, payload=payload))
    asyncio.run(
        JobSearchService((provider,)).search(
            db_session,
            SearchCriteria(desired_title="dado pessoal secreto"),
            ProfessionalProfile(name="Nome privado do usuario"),
        )
    )
    texto = caplog.text
    assert "dado pessoal secreto" not in texto
    assert "Nome privado do usuario" not in texto
    assert "secreto@example.com" not in texto
    assert "app-key-teste" not in texto
    assert "app-id-teste" not in texto
