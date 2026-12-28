# Busca Inteligente de Vagas (Issue #59)

## Arquitetura
A busca inteligente reutiliza os módulos existentes do Nexus sem duplicar responsabilidades:

- **Orquestração de provedores (#7/#43):** `JobSearchService` (`app/services/job_search_service.py`) consulta os provedores configurados (`JobSearchProvider`), incluindo Adzuna quando credenciais estão presentes.
- **Normalização:** `JobVacancy` (`app/models/job_vacancy.py`) padroniza título, empresa, localização, modalidade, salário, moeda, URL canônica (`canonicalize_job_url`), datas e requisitos.
- **Deduplicação:** `VacancyDeduplicator` (`app/services/vacancy_deduplicator.py`) elimina duplicatas entre provedores por `(provider_id, external_id)`, URL canônica, tripla `(empresa, título, localização)` e similaridade textual (`>= 0.88`) quando a empresa é idêntica, preservando rastreabilidade em `sources`.
- **Compatibilidade (#3):** `CompatibilityService` (`app/services/compatibility_service.py`) avalia requisitos tratando ausência de dados como `nao_avaliavel` (nunca incompatibilidade automática).
- **Ranking e feedback:** `VacancyRanker` (`app/services/vacancy_ranker.py`) combina compatibilidade (60%), alinhamento com critérios (#1/#40), preferências (#58) e feedback positivo/negativo registrado pelo usuário, sem modificar o perfil profissional.
- **Explicações com IA (#34):** `IntelligentSearchService` pode enriquecer até as 3 primeiras vagas usando `AIGateway.complete()`, com fallback determinístico automático quando a IA estiver indisponível.
- **Busca diária (#13):** delega diretamente ao `AgentScheduler` (`TaskType.JOB_SEARCH`), respeitando fuso horário individual e deduplicação por `window_key`.

## Endpoints (`/me/intelligent-search`)
- `POST /me/intelligent-search/run` — Executa busca sob demanda (CSRF).
- `GET /me/intelligent-search/runs` — Lista histórico de execuções.
- `GET /me/intelligent-search/runs/{run_id}` — Detalhes de uma execução.
- `GET /me/intelligent-search/feedback` — Lista feedbacks do usuário.
- `PUT /me/intelligent-search/feedback/{vacancy_id}` — Registra/atualiza feedback positivo ou negativo (CSRF).
- `DELETE /me/intelligent-search/feedback/{vacancy_id}` — Remove feedback (CSRF).
- `GET /me/intelligent-search/schedule` — Consulta agendamento diário.
- `PUT /me/intelligent-search/schedule` — Configura fuso horário e horário da busca diária (CSRF).
- `DELETE /me/intelligent-search/schedule` — Remove agendamento diário (CSRF).

## Variáveis de ambiente relevantes
- `ADZUNA_APP_ID` / `ADZUNA_APP_KEY` — Provedor autorizado de vagas (Adzuna).
- `AI_PROVIDER` / `AI_API_KEY` — AI Gateway opcional para explicações (fallback determinístico quando ausente).
- `SEARCH_RATE_LIMIT_MAXIMUM` / `SEARCH_RATE_LIMIT_WINDOW_SECONDS` — Controle de cotas de busca.

## Como executar testes
```bash
python -m pytest tests/test_intelligent_search.py -q
python -m flake8 app/ tests/ --max-line-length=100 --extend-ignore=E203,W503
```
