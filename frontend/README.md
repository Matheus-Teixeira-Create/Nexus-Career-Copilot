# Painel web

Frontend Vite + React + TypeScript para a API FastAPI existente. As telas usam os contratos `/auth`, `/me/agent`, `/me/search-criteria`, `/me/professional-profile`, `/me/saved-jobs`, `/me/job-search`, `/me/application-drafts` e `/me/applications` descritos abaixo. O painel não inclui dados de demonstração: cartões e listas mostram apenas valores recebidos da API.

## Instalar e executar

Requisitos: Node.js 22.12 ou mais recente e npm. Inicie a API local na porta `8000` com banco configurado antes de abrir o painel. Na raiz do repositório:

```powershell
cd frontend
npm ci
npm run dev
```

O Vite serve a interface em `http://localhost:5173` e encaminha `/auth` e `/me` para `http://127.0.0.1:8000`. Assim, navegador e API usam a mesma origem. Não habilite CORS no backend para este fluxo.

## Verificações

```powershell
npm run build
npm test
npm run lint
npm audit
```

`npm run lint` executa a checagem de tipos TypeScript (`tsc --noEmit`).

## Estrutura

- `src/api.ts`: cliente HTTP same-origin, cookies, CSRF, refresh e contratos de endpoint.
- `src/auth.tsx`: cadastro, login, sessão e logout.
- `src/App.tsx`: rotas protegidas, navegação e paleta de comandos.
- `src/pages.tsx`: dashboard e telas de perfil, critérios, vagas, rascunhos, candidaturas e atividades.
- `src/polling.ts`: atualização periódica do dashboard, pausada quando a aba fica oculta.
- `src/domain.ts`: tipos e traduções de estados do contrato da API.
- `src/styles.css`: tema escuro e claro, layout responsivo e movimento reduzido.
- `src/test/`: testes de cliente HTTP e fluxos de interface.

## API, autenticação e segurança

Todas as chamadas são relativas à origem atual e usam `credentials: "include"`. O painel não lê nem guarda tokens em `localStorage`, `sessionStorage` ou estado React. `access_token` e `refresh_token` são cookies `HttpOnly`, `Path=/`, com `SameSite` definido no backend (padrão `lax`); `csrf_token` é o cookie legível necessário para enviar o mesmo valor em `X-CSRF-Token` nas mutações protegidas. Login cria os cookies; refresh valida o cookie e o cabeçalho CSRF, revoga/rotaciona refresh e CSRF e emite um novo access token. O cliente tenta `POST /auth/refresh` uma vez após 401 de uma rota protegida, com CSRF, e repete a chamada original se o refresh funcionar. Uma sessão inválida leva ao login. Erros 403 mostram uma orientação de validação CSRF; 409 pedem recarga/sincronização.

### Rotas consumidas

| Método e rota | Uso no painel |
| --- | --- |
| `POST /auth/register` | Solicitar cadastro (`email`, `password`; resposta genérica 202). |
| `POST /auth/login` | Entrar (`email`, `password`; usuário JSON e cookies de sessão). |
| `POST /auth/refresh` | Rotacionar cookies de sessão usando o refresh cookie e CSRF. |
| `POST /auth/logout` | Revogar sessão e limpar cookies (204). |
| `GET /auth/me` | Confirmar o usuário autenticado. |
| `GET /me/agent/status` | Prontidão, totais e última atividade. |
| `POST /me/agent/search` | Pedir busca à API; o corpo é vazio. |
| `GET /me/agent/activities` | Atividades com `activity_type`, `result`, `offset`, `limit`. |
| `GET /me/agent/vacancies/{vacancy_id}/compatibility` | Compatibilidade de uma vaga. |
| `POST /me/agent/vacancies/{vacancy_id}/draft` | Preparar rascunho com origem rastreada; corpo vazio. |
| `GET`, `PUT`, `PATCH`, `DELETE /me/search-criteria` | Ler, criar, editar ou remover critérios. Entrada: `professional_area`, `desired_title`, `work_mode`, `location`, `seniority`, `salary_min`, `salary_max`, `skills`; resposta contém os mesmos campos. O painel usa GET/PUT/PATCH. |
| `GET`, `PUT`, `PATCH`, `DELETE /me/professional-profile` | Ler, criar, editar ou remover perfil. Entrada/resposta: `name`, `professional_summary`, `location`, `technical_skills`, `behavioral_skills`, `technologies`, `education`, `experience`, `languages`, `projects`, `courses_certifications`, `links`. O painel usa GET/PUT/PATCH. |
| `GET`, `PUT /me/saved-jobs`; `DELETE /me/saved-jobs/{vacancy_id}` | GET retorna lista `{vacancy_id, saved_at, vacancy}`; PUT recebe `{vacancy_id}` e retorna uma associação; DELETE retorna 204. |
| `POST /me/job-search`; `GET /me/job-search/results` | Busca pela API ou consulta do catálogo. Resposta: `{status, message, provider_ids, failures, items}`; cada item contém `vacancy_id`, `vacancy` e `compatibility`. Busca POST exige CSRF. |
| `POST`, `GET /me/application-drafts`; `GET`, `PATCH`, `DELETE /me/application-drafts/{draft_id}` | POST recebe `{vacancy_id}` e cria/regenera; GET de coleção retorna lista e GET de ID retorna `{id, vacancy_id, version, created_at, updated_at, items, pending}`. PATCH recebe `{expected_version, edits: [{item_id, content}], resolve_pending: [id]}`; DELETE retorna 204. |
| `POST`, `GET /me/applications`; `GET`, `PATCH /me/applications/{application_id}`; `POST /me/applications/{application_id}/status`; `POST /me/applications/{application_id}/cancel` | GET coleção aceita `status`, `offset`, `limit` e retorna `{items, offset, limit}`; POST recebe `{vacancy_id, draft_id, platform, notes}`; detalhe inclui snapshot/histórico; PATCH recebe `version` e `notes`, `outcome` e/ou `platform`; mudança de estado recebe `version`, `status` e opcionalmente `applied_at`; cancelamento recebe `version`. |
| `GET /me/agent/status`; `POST /me/agent/search` | Status retorna `{profile_exists, criteria_exists, providers_enabled_count, saved_vacancies_count, drafts_count, active_applications_count, last_activity_at, missing_codes}`. Busca aceita corpo vazio e retorna `{result, reason_code, search}`. |
| `GET /me/agent/vacancies/{vacancy_id}/compatibility`; `POST /me/agent/vacancies/{vacancy_id}/draft` | Compatibilidade retorna `{result, reason_code, compatibility}`; preparar rascunho aceita corpo vazio e retorna `{result, reason_code, draft}`. |
| `GET /me/agent/activities` | Aceita `activity_type`, `result`, `offset` (padrão 0) e `limit` (padrão 50, máximo 100); retorna `{items, offset, limit}`. Atividades incluem tipo, resultado, código de motivo, IDs associados e contagem quando disponíveis. |

As rotas de autenticação recebem `email` e `password`; cadastro retorna 202 com `{message}`, login retorna `{id, email, created_at}` e define cookies, refresh retorna `{message}` e logout retorna 204. As rotas de leitura retornam JSON de recurso, listas ou páginas `{items, offset, limit}` conforme os schemas atuais. Estados de candidatura são `preparing`, `ready_to_submit`, `submitted`, `under_review`, `interview`, `rejected`, `cancelled` e `submission_error`. A API responde erros sanitizados: 401 para autenticação/sessão inválida, 403 para CSRF, 404 para registro ausente, 409 para versão obsoleta ou duplicidade, 422 para entrada inválida, 429 para limite de tentativas (`Retry-After`), 500 com `request_id` e 503 para dependência/configuração indisponível. Os detalhes são tratados com mensagens seguras no cliente.

## Limitações desta versão

- Experiências, formação, idiomas, projetos, certificações e links do perfil são somente leitura nesta tela. O perfil e os critérios não expõem uma versão no JSON; o backend verifica concorrência e devolve 409. A interface recarrega os dados após conflito.
- A API não oferece uma rota independente para buscar uma vaga por identificador. O detalhe é montado a partir de vagas salvas e resultados do catálogo retornados pela API; um identificador fora dessas listas não tem detalhe exibível.
- Sem provedores configurados, o painel informa que o agente está em espera e não inventa vagas ou contagens.
- O dashboard consulta status e atividades a cada 15 segundos, pausa com a aba oculta e aumenta o intervalo após erros. Não usa WebSocket, SSE, notificações ou configurações do agente.
- Não há envio de candidatura, upload, geração de PDF/DOCX, integração de IA ou chamadas a domínios externos.

## Deploy

Sirva `frontend/dist` e configure um proxy reverso da **mesma origem** para encaminhar `/auth` e `/me` à API. Use HTTPS e cookies `Secure` no backend. Configure cabeçalhos de segurança, incluindo uma CSP restritiva (`default-src 'self'`, `object-src 'none'`, `base-uri 'self'`, `frame-ancestors 'none'`, `form-action 'self'` e `connect-src 'self'`); valide as diretivas de estilo com a política de animação usada no deploy. Não permita fontes, scripts, analytics ou conexões externas. Nenhuma infraestrutura de produção é criada por este frontend.

## Decisões de dependências

O movimento usa o pacote `motion` e sua API `motion/react` para transições declarativas; escolhi essa API unificada no lugar do pacote legado `framer-motion`. Um hook próprio lê `prefers-reduced-motion` antes do primeiro desenho para evitar iniciar contadores/transições quando o usuário pediu menos movimento, e o CSS também desativa animações. Estilos são CSS próprio, sem Tailwind nem biblioteca de componentes. `@vitejs/plugin-react` habilita JSX e transformação React no Vite; `@types/react` e `@types/react-dom` fornecem tipos ao TypeScript; `@testing-library/dom` é peer dependency exigida pelo Testing Library React. Todas as versões diretas estão fixadas no `package.json` e registradas no lockfile.
