# Nexus Career Copilot

O Nexus Career Copilot é uma plataforma multiusuário de apoio à busca de vagas e preparação de candidaturas, planejada para operar na nuvem e integrar diferentes provedores somente quando houver autorização. O LinkedIn é uma das plataformas de interesse, sem presumir acesso a APIs privadas ou permissões especiais.

## Estado do projeto

Este repositório contém uma API FastAPI com autenticação, isolamento multiusuário, persistência SQLAlchemy/Alembic, critérios de busca, perfil profissional, avaliação de compatibilidade, contratos e orquestração para busca de vagas e lista pessoal. Nenhum provedor externo está habilitado; portanto, ainda não há busca real em plataformas. A preparação de candidaturas está disponível como rascunhos determinísticos baseados no perfil e na vaga; não há envio de candidaturas, provedor de IA ou implantação em nuvem. O projeto não usa scraping, robôs de navegador ou automações que contornem proteções ou termos de plataformas.

Qualquer integração depende das permissões e dos termos aplicáveis a cada provedor e organização. Envio automático de candidaturas não está disponível; exigirá integração oficialmente autorizada e habilitação prévia pelo usuário.

## Objetivos

- Encontrar vagas em diferentes fontes autorizadas e compará-las aos critérios e ao perfil de cada usuário.
- Preparar currículos, cartas e respostas sem inventar qualificações, com revisão no modo semiautomático.
- Permitir candidaturas automáticas apenas por integrações oficialmente autorizadas, com consentimento, limites e histórico.
- Manter isolamento entre usuários, proteção de dados e credenciais fora do controle de versão.
- Executar buscas e tarefas agendadas na nuvem quando a infraestrutura estiver configurada.

Esses itens são objetivos do projeto, não funcionalidades já disponíveis.

## Arquitetura inicial

A primeira versão manterá um núcleo Python pequeno e adicionará módulos apenas quando uma funcionalidade precisar deles:

| Caminho | Responsabilidade |
| --- | --- |
| `app/main.py` | Criação da aplicação FastAPI e ciclo de vida do banco. |
| `config/settings.py` | Configurações sem dependências externas, lidas das variáveis de ambiente, com validação do nível de log e representação que não expõe segredos. |
| `requirements.txt` | Dependências de execução, incluindo FastAPI, SQLAlchemy, Alembic, psycopg e ferramentas de autenticação. |
| `requirements-dev.txt` | Dependências de desenvolvimento, incluindo Pytest. |
| `tests/test_settings.py` | Testes unitários para valores padrão, normalização, validação e proteção de segredos. |
| `app/models/search_criteria.py` | Modelo validado e independente de persistência para os critérios de busca. |
| `app/services/search_criteria_service.py` | Atualização, substituição e limpeza dos critérios em memória. |
| `tests/test_search_criteria.py` | Testes do modelo e do serviço de critérios de busca. |
| `app/models/professional_profile.py` | Modelos de domínio independentes para dados do perfil profissional. |
| `app/services/professional_profile_service.py` | Gerenciamento em memória do perfil profissional. |
| `app/models/job_vacancy.py` e `app/services/compatibility_service.py` | Modelo de vaga e avaliação de compatibilidade com o perfil. |
| `app/providers/job_search.py` | Contrato independente de plataforma para provedores de busca, capacidades, limites e falhas. Nenhum conector externo está ativo. |
| `app/providers/application_submission.py` | Contrato separado e genérico para envio futuro de candidaturas; não é implementado nem usado nesta etapa. |
| `app/services/job_search_service.py` | Orquestra provedores explicitamente injetados, atualiza o catálogo e calcula compatibilidade local. |
| `app/db/` | Base declarativa, engine, sessões e modelos ORM separados do domínio. |
| `app/repositories/` | Persistência e conversão dos critérios, perfil, catálogo compartilhado e associações pessoais de vagas salvas. |
| `app/api/routes/saved_jobs.py` | Rotas autenticadas para salvar, listar e remover vagas da lista pessoal. |
| `app/models/application_draft.py`, `app/services/application_draft_service.py` | Modelo e geração determinística de rascunhos de currículo, carta e respostas, com validação de origens. |
| `app/repositories/application_draft_repository.py`, `app/api/routes/application_drafts.py` | Persistência e API isoladas por usuário para criar/regenerar, listar, consultar, editar e excluir rascunhos. |
| `app/schemas/application_drafts.py` | Schemas estritos de entrada e saída dos rascunhos. |
| `app/api/routes/job_search.py` | Rotas autenticadas para solicitar busca e consultar o catálogo filtrado. |
| `migrations/` e `alembic.ini` | Revisões versionadas do esquema com Alembic. |
| `tests/test_database_persistence.py` | Testes dos repositórios com SQLite em memória. |
| `tests/test_database_migrations.py` | Verificação de upgrade e downgrade da migration inicial. |
| `app/security/` e `app/services/authentication_service.py` | Hash de senhas, validação de JWT e regras de sessão. |
| `app/api/` e `app/schemas/auth.py` | Rotas de autenticação, dependências e schemas HTTP. |
| `migrations/versions/` | Evolução aditiva de usuários e criação de sessões/tokens. |
| `.env.example` | Nomes das configurações locais previstas, sem credenciais. |

Os modelos ORM ficam separados das dataclasses de domínio. Critérios, perfil e associações de vagas salvas pertencem a um `user_id`; o catálogo de vagas é compartilhado. Os metadados de origem, empresa, URL, modalidade, remuneração e datas são opcionais para preservar registros antigos e fontes incompletas. A tabela `users` contém e-mail normalizado, hash de senha Argon2id e estado da conta; usuários legados podem manter esses campos nulos até uma vinculação explícita.

## Configuração local

Use Python 3.11 ou mais recente. No PowerShell, ative o ambiente virtual `.venv` do projeto e instale as dependências de desenvolvimento (que também incluem as dependências de execução):

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
python -m pytest
```

O módulo de configurações lê variáveis do ambiente do processo. `APP_ENV` é obrigatório e aceita `development`, `test`, `staging` ou `production`; ausência ou valor desconhecido impede a inicialização. Use `.env.example` como referência local e disponibilize os valores ao processo pelo ambiente de desenvolvimento; a aplicação não interpreta arquivos `.env` diretamente.

Para preparar o backend e o painel juntos no Windows com PowerShell, siga [docs/ambiente-local.md](docs/ambiente-local.md). O ambiente local usa SQLite em `nexus-dev.sqlite3`, arquivo ignorado pelo Git.

## Banco de dados e migrations

PostgreSQL é o banco principal. Defina `DATABASE_URL` no ambiente local com uma URL no formato `postgresql+psycopg://...`; não grave credenciais em arquivos versionados. O repositório não cria o banco PostgreSQL nem inicia serviços automaticamente. Depois de preparar um banco e configurar a URL, aplique o esquema com:

```powershell
python -m alembic upgrade head
```

Os testes de persistência usam SQLite em memória e não exigem servidor PostgreSQL. As chaves estrangeiras do SQLite são habilitadas pelo engine de testes.

## Autenticação e sessões

A API oferece cadastro, login, renovação, logout e consulta do usuário autenticado em `/auth`. Senhas são armazenadas com Argon2id; access tokens JWT e refresh tokens não são retornados no corpo JSON. O access token e o refresh token são enviados em cookies `HttpOnly`; o cookie CSRF é acompanhado pelo cabeçalho `X-CSRF-Token` nas operações protegidas. Em produção, cookies `Secure` são obrigatórios. O refresh token é rotacionado e apenas seu hash é persistido.

Defina `APP_ENV=development` e `JWT_SECRET_KEY` no ambiente do processo. A chave deve ser Base64 URL-safe canônica de pelo menos 32 bytes gerados por um CSPRNG. Para desenvolvimento local, gere 48 bytes aleatórios com:

```powershell
$env:APP_ENV = "development"
$env:JWT_SECRET_KEY = python -c "import secrets; print(secrets.token_urlsafe(48))"
```

A validação confere o formato, o tamanho decodificado e padrões previsíveis simples, mas não consegue provar a entropia da chave. Gere-a com um gerador criptográfico e armazene-a somente em variável de ambiente ou gerenciador de segredos. A aplicação não cria uma chave padrão.

Em HTTP local, mantenha a chave apenas no ambiente do terminal e use `AUTH_COOKIE_SECURE=false`; em produção mantenha `AUTH_COOKIE_SECURE=true`. `AUTH_COOKIE_SAMESITE` aceita `lax`, `strict` ou `none`; o último exige cookies `Secure`. `JWT_ISSUER`, `JWT_AUDIENCE`, `ACCESS_TOKEN_TTL_MINUTES` e `REFRESH_TOKEN_TTL_DAYS` também podem ser ajustados pelo ambiente. `SEARCH_RATE_LIMIT_MAXIMUM`, `SEARCH_RATE_LIMIT_WINDOW_SECONDS`, `DRAFT_RATE_LIMIT_MAXIMUM` e `DRAFT_RATE_LIMIT_WINDOW_SECONDS` controlam os limites de uso por usuário autenticado em buscas de vagas e geração de rascunhos (padrão: 10 por ação, janela de 1 hora). `NEXUS_CLIENT_ID`, `NEXUS_CLIENT_SECRET` e `NEXUS_REDIRECT_URI` são os nomes atuais das configurações opcionais do cliente Nexus; configurá-los não habilita um provedor automaticamente. O arquivo `.env.example` documenta os nomes, mas a aplicação não lê arquivos `.env` diretamente.
- `TRUSTED_PROXIES` lista de IPs/CIDRs separados por vírgula cujos proxies são confiáveis; quando vazio (padrão), o cabeçalho `X-Forwarded-For` enviado pelo cliente é ignorado e usa-se o peer da conexão direta.

Para iniciar a API localmente, depois de preparar o banco e aplicar as migrations:

```powershell
python -m uvicorn app.main:app --reload
```

Linhas de usuário legadas sem e-mail e senha permanecem preservadas pela migration, mas não podem autenticar até uma futura vinculação explícita. A confirmação de e-mail é obrigatória para entrar. Após o cadastro, a conta fica com o e-mail não verificado e um link de confirmação é enviado (ou escrito no terminal em desenvolvimento sem SMTP). A pessoa deve confirmar o e-mail antes de fazer login. Um endpoint de reenvio permite solicitar um novo link, com rate limiting por IP e por conta.

### Recuperação de senha (Issue #36)

A API oferece o fluxo "Esqueci minha senha" em `/auth`:

- `POST /auth/forgot-password` recebe o e-mail e responde sempre `202` com a mesma
  mensagem genérica, exista a conta ou não, sem permitir enumeração de e-mails.
  Se a conta existir, cria um token aleatório de 32 bytes (apenas o hash é
  guardado), invalida tokens anteriores da conta e envia o link de redefinição
  por e-mail. Sem SMTP, em desenvolvimento o link é escrito no terminal; em
  produção sem SMTP, o envio falha de forma segura, sem registrar o token.
- `POST /auth/reset-password` recebe o token e a nova senha, consome o token de
  forma atômica (uso único), valida a senha pela política abaixo, grava o novo
  hash Argon2id, revoga todas as sessões e refresh tokens da conta e invalida os
  demais tokens de redefinição. Não inicia sessão: a pessoa entra em seguida.
  Tokens inválidos, expirados e já usados retornam mensagens distintas e claras.
  Se o e-mail ainda não estava verificado, a redefinição bem-sucedida também o
  marca como verificado.

### Login social (Google/LinkedIn)

O login social usa OAuth/OpenID Connect com Google e LinkedIn. Não há provedor habilitado por padrão; ativar depende de definir as variáveis de ambiente correspondentes e de revisão de permissão e termos de cada provedor.

As variáveis de ambiente (apenas nomes, sem credenciais) são:

- `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET`: habilitam o provedor Google quando ambos estão preenchidos.
- `LINKEDIN_CLIENT_ID` e `LINKEDIN_CLIENT_SECRET`: habilitam o provedor LinkedIn quando ambos estão preenchidos.
- `SITE_BASE_URL`: obrigatório para login social; usado para montar o endereço de redirecionamento exato de cada provedor, no formato `{SITE_BASE_URL}/auth/oauth/{provider}/callback`.

As regras de vínculo seguem o princípio de que uma conta sem senha não pode ficar sem nenhum meio de entrada: não é possível desvincular o único provedor social de uma conta sem senha, e a exclusão de conta sem senha exige confirmação por link enviado ao e-mail.

### Política de senha (cadastro e redefinição)

Uma política única, compartilhada por cadastro e redefinição de senha, é
aplicada no backend e no frontend (valor documentado junto em
`.env.example` e `docs/ambiente-local.md`):

- constante `PASSWORD_MIN_LENGTH` (padrão 6) define o comprimento mínimo;
- mínimo de `PASSWORD_MIN_LENGTH` caracteres, 1 minúscula, 1 maiúscula, 1
  número e 1 símbolo (qualquer caractere que não seja letra, número nem
  espaço);
- limite máximo de 1024 caracteres mantido;
- o backend valida na mesma função reaproveitável e retorna mensagem clara em
  português nomeando o requisito falho, sem repetir a senha;
- o login não valida a política: contas antigas com senha curta continuam
  entrando.

O frontend exibe, abaixo do campo de senha (cadastro e nova senha), uma lista
dos requisitos que começa vermelha com ícone de "x" e fica verde com ícone de
visto à medida que cada requisito é atendido, ao vivo e de forma independente.
O botão fica desabilitado até todos estarem verdes (acessível: ícone, texto e
`aria-live`).

## Campos de perfil e consentimento de telefone

O cadastro coleta `full_name` (nome completo) e `display_name` (como prefere ser chamado(a)), ambos obrigatórios, e `phone` (telefone, opcional). Quando um telefone é informado, o consentimento explícito é necessário; o consentimento é armazenado com data/hora UTC e versão do aviso. O telefone é devolvido apenas mascarado em `GET /auth/me` e nunca em logs.

A exclusão de conta (`DELETE /auth/me`) exige a senha atual, CSRF e rate limiting (mesmo padrão do login), e apaga o usuário e todos os dados ligados em uma única transação. Para contas futuras sem senha (login social), está previsto o caminho de confirmação por e-mail, ainda não implementado.

## Dados pessoais por usuário

Os endpoints `/me/search-criteria` e `/me/professional-profile` consultam e alteram somente os dados associados ao usuário autenticado. Ambos aceitam `GET`, `PUT`, `PATCH` e `DELETE`; operações de alteração exigem o cabeçalho CSRF. `PUT` substitui o recurso e cria quando ainda não existe; `PATCH` altera somente os campos enviados. O identificador usado pelos repositórios vem exclusivamente do principal extraído do token.

Os critérios, perfis e vagas salvas são sempre delimitados ao `user_id` extraído da identidade autenticada. A API pessoal oferece `GET /me/saved-jobs`, `PUT /me/saved-jobs` com `vacancy_id` e `DELETE /me/saved-jobs/{vacancy_id}`; alterações exigem CSRF. O corpo rejeita `user_id` e campos desconhecidos. Salvar uma vaga já salva é idempotente. A tabela associativa impede duplicatas e liga a conta à vaga compartilhada por chaves estrangeiras.

`POST /me/job-search` consulta as fontes configuradas e devolve vagas normalizadas com pontuação, cobertura e explicações de compatibilidade. A operação exige autenticação e CSRF porque atualiza o catálogo compartilhado. `GET /me/job-search/results` consulta o catálogo usando os critérios do usuário autenticado; a compatibilidade é recalculada localmente com o perfil desse usuário. O perfil, nome, e-mail e identificador do usuário não são enviados ao provedor; a porta de busca recebe somente os critérios.

Provedores são passados explicitamente a `create_app(job_search_providers=(...))`. O padrão é uma lista vazia. Cada adaptador declara `provider_id`, capacidades, restrições, métodos de busca e detalhes, e normaliza respostas para `JobVacancy`. A deduplicação usa provedor + identificador externo; URL canônica é fallback para registros sem identidade externa completa. Duas identidades fortes diferentes não são fundidas apenas por compartilharem URL. Quando nenhum provedor está configurado, a busca retorna o estado `nenhum_provedor_configurado`, sem criar vagas fictícias. O endpoint de resultados ainda pode mostrar vagas reais já existentes no catálogo local.

O contrato futuro `ApplicationSubmissionProvider` é separado: encontrar uma vaga não concede capacidade de candidatura. Não há conector de busca ou candidatura habilitado. Antes de ativar uma fonte, valide permissão, termos, limites, retenção e custos; nenhum acesso privado ou autorização especial é presumido.

## Preparação de candidaturas (Issue #24)

`POST /me/application-drafts` cria ou regenera um rascunho para uma vaga do catálogo; `GET /me/application-drafts` lista os rascunhos do usuário, `GET /me/application-drafts/{id}` consulta um rascunho, `PATCH` edita o conteúdo dos itens ou marca pendências como resolvidas, e `DELETE` remove o rascunho. Mutação exige autenticação e CSRF; o proprietário vem exclusivamente da identidade autenticada. A edição parcial exige `expected_version`; versões obsoletas resultam em conflito HTTP 409.

Currículo, carta e respostas são montados por templates determinísticos a partir dos dados informados no perfil, critérios de busca e vaga. Cada item gerado registra caminhos de origem estruturados e só é aceito se corresponder exatamente a um template conhecido com os valores dessas fontes; isso impede acrescentar números, níveis ou afirmações livres na geração automática. Informações ausentes viram pendências; disponibilidade e telefone, por exemplo, não são inventados. A validação não prova a veracidade do que o usuário informou e não substitui revisão humana. O usuário pode editar o texto; itens editados são marcados e preservados na regeneração. O conteúdo gerado não editado é substituído. Se um item novo colidir com posição ou seção editada, a edição é mantida sem duplicação e uma pendência visível pede revisão.

Rascunhos são dados pessoais armazenados em tabelas próprias e isolados por `user_id`. Excluir o usuário remove seus rascunhos em cascata. Excluir uma vaga referenciada é impedido pela chave estrangeira `RESTRICT`; o repositório retorna um erro controlado indicando que há rascunhos vinculados. Uma futura limpeza do catálogo deve arquivar/desativar vagas ou planejar a retenção e remoção explícita dos rascunhos, nunca contornar a restrição com exclusão em cascata. O downgrade da migration é bloqueado enquanto houver rascunhos; antes de uma remoção deliberada de dados, faça e valide backup recuperável. Não há chamadas de IA ou APIs externas, upload, arquivos, PDF/DOCX ou envio de candidaturas nesta funcionalidade.

Os testes de concorrência real dos rascunhos usam schema temporário e exigem `TEST_POSTGRESQL_URL`; sem essa variável, são ignorados. SQLite cobre a persistência local, mas não comprova o comportamento concorrente do PostgreSQL.

### Responsabilidades e limites dos provedores

O orquestrador aplica `max_results_per_search` como limite dos resultados que processa e persiste; o adaptador também deve evitar buscar mais dados do que os termos da fonte permitem. `requests_per_minute`, `retention_hours` e `attribution_required` são atualmente declarações informativas: não existe rate limiter por provedor, expurgo automático por retenção nem exibição de atribuição na API. O adaptador e a configuração operacional devem cumprir essas condições; não habilite uma fonte que dependa de controles ainda ausentes.

`supported_filters` descreve o que o adaptador afirma suportar, mas o orquestrador não traduz filtros nem rejeita critérios não suportados. O adaptador é responsável por aplicar corretamente os filtros e documentar qualquer limitação. O contrato não oferece cursor de paginação; um adaptador só deve declarar `supports_pagination` se consumir as páginas internamente e retornar resultados dentro dos limites declarados. Antes de habilitar qualquer fonte, confirme autorização, semântica dos filtros, paginação, limite de requisições, retenção, atribuição e custos. Nenhuma dessas declarações, por si só, comprova conformidade ou aplicação efetiva.

## Configuração e segurança

- Nunca versione `.env`, tokens de acesso, segredos de cliente ou chaves de API.
- `.gitignore` exclui `.env` e ambientes virtuais, permitindo que `.env.example` seja versionado.
- Use GitHub Secrets para credenciais em futuros fluxos do GitHub Actions; nunca coloque valores secretos nos arquivos de fluxo.
- Integre somente fontes e fluxos de candidatura expressamente autorizados para o uso pretendido; não presuma acesso a APIs privadas ou programas de parceiros.
- Nunca use scraping, robôs de navegador ou mecanismos para contornar limites e proteções das plataformas.
- Envio automático futuro exigirá autorização da integração, opção explícita do usuário, limites configurados e histórico auditável.

## Monitoramento e observabilidade

A API expõe dois endpoints de saúde sem autenticação:

| Endpoint | Propósito | Resposta de sucesso |
| --- | --- | --- |
| `GET /health/live` | Confirma que o processo está ativo. | `{"status": "live"}` HTTP 200 |
| `GET /health/ready` | Confirma que o processo está pronto, incluindo consulta simples ao banco. | `{"status": "ready"}` HTTP 200 |

Quando o banco está indisponível, `/health/ready` responde HTTP 503 com mensagem genérica (`"Serviço indisponível."`) e um `request_id` de correlação, sem expor versões, caminhos, nomes de tabela nem mensagens de erro internas.

### Identificador de requisição

Toda requisição recebe um identificador de correlação:

- Se o cliente enviar `X-Request-ID` com formato válido (apenas letras, números e hífen, até 64 caracteres), esse valor é usado.
- Caso contrário, um novo identificador é gerado pelo servidor.
- O identificador é devolvido no cabeçalho de resposta `X-Request-ID`.
- Ele é incluído nos logs internos de erro (exceções não tratadas, falhas do rate limiter, falhas ASGI), permitindo correlar resposta e log sem expor dados pessoais.
- Nenhum corpo de requisição, senha, token ou e-mail é gravado nos logs.

### Contadores internos

A aplicação mantém contadores simples em memória, por rota e por classe de status HTTP (2xx, 4xx, 5xx). Eles são internos e não possuem endpoint público exposto.

### Rate limiting e IP do cliente

O IP do cliente vem do peer da conexão ASGI. O cabeçalho `X-Forwarded-For` enviado pelo cliente só é considerado quando o peer direto está em `TRUSTED_PROXIES`. Nesse caso, percorre-se a lista de IPs do cabeçalho da direita para a esquerda, ignorando proxies confiáveis, e usa-se o último IP que não é de proxy confiável. Nunca se usa o primeiro IP da lista.

Falhas no armazenamento de rate limiting fazem a autenticação falhar fechada (HTTP 503 genérico), sem expor detalhes internos.

## Desenvolvimento

Execute os testes unitários com `python -m pytest`. Pytest é uma dependência exclusiva de desenvolvimento, declarada em `requirements-dev.txt`; as dependências de execução permanecem separadas em `requirements.txt`.

Use Conventional Commits nas próximas alterações, por exemplo, `feat: adicionar gerador de rascunhos` ou `docs: documentar configuração local`. Não faça commit ou push sem autorização explícita.

## Painel web

O frontend em `frontend/` oferece um painel para perfil, critérios de busca, vagas, rascunhos, candidaturas e atividades. Ele usa a API existente e autenticação por cookies HttpOnly. Esta versão não oferece configurações do Nexus, atualizações em tempo real por WebSocket/SSE nem notificações. Consulte `frontend/README.md` para instalação, execução e limites do painel.

Em produção, configure explicitamente `APP_ENV=production`, `AUTH_COOKIE_SECURE=true`, `JWT_SECRET_KEY` como Base64 URL-safe canônica de ao menos 32 bytes aleatórios e `DATABASE_URL` com PostgreSQL (`postgresql+psycopg://...`). Gere o segredo com CSPRNG (por exemplo, `secrets.token_urlsafe(48)`) e armazene-o em variável de ambiente ou gerenciador de segredos. A validação recusa formatos inválidos e padrões previsíveis conhecidos, mas não consegue provar a aleatoriedade ou entropia de um valor arbitrário. Não use credenciais no código nem em arquivos versionados.

Cadastro e login têm limites independentes por endereço IP e por conta: login permite até 30 tentativas por IP e 10 por e-mail a cada 15 minutos; cadastro permite até 20 por IP e 5 por e-mail a cada hora. A resposta `429` é genérica e inclui `Retry-After`. O IP vem do peer da conexão ASGI; cabeçalhos encaminhados fornecidos pelo cliente não são usados diretamente. Se houver proxy reverso, configure no servidor ASGI somente os endereços de proxy confiáveis.

O armazenamento em memória dos limites é aceito somente em desenvolvimento, testes e execução de instância única. Ele não compartilha contadores entre processos ou instâncias e não é proteção produtiva adequada. **A inicialização em produção está bloqueada:** não existe adaptador de armazenamento compartilhado concreto e validado neste projeto. Declarar `is_shared = True` ou implementar um método com a assinatura esperada não comprova compartilhamento, atomicidade, expiração ou persistência. A produção só poderá ser habilitada após implementar e validar um backend real que cumpra essas propriedades e falhe fechada. Não há adaptador Redis nem serviço externo nesta etapa.

Use `create_app` para construir a aplicação do projeto ou o ponto de entrada oficial `app.main:app`, que valida as configurações no fluxo de inicialização. Instanciar `SafeFastAPI` diretamente cria apenas um app ASGI vazio, sem as rotas e dependências do projeto, e não é um caminho de inicialização suportado.

## Concorrência e migrations

Critérios e perfis usam controle otimista de versão. Se duas gravações partirem da mesma versão, somente uma é aceita; a outra recebe HTTP `409` e deve recarregar os dados antes de tentar novamente. Corridas de criação protegidas pelas constraints também retornam conflito. SQLite permite testar a detecção de versão obsoleta, mas não reproduz os bloqueios e a concorrência de escrita do PostgreSQL; a validação final em PostgreSQL ainda depende de uma instância de teste.

Antes de aplicar migrations em produção, faça e valide um backup recuperável. O downgrade da migration de autenticação remove e-mails, hashes de senha, flags de conta e tabelas de sessões/refresh tokens; isso destrói dados de autenticação. Execute downgrade somente com plano de recuperação aprovado e backup verificado. As migrations já aplicadas não devem ser editadas; a correção de concorrência foi adicionada em uma migration nova e aditiva.

Falhas internas são respondidas com mensagem genérica e identificador de correlação. O wrapper ASGI impede que exceções HTTP já respondidas sejam relançadas ao servidor, evitando que o Uvicorn grave seus tracebacks. Os logs da aplicação registram somente o identificador e o tipo da falha, nunca corpos, senhas, tokens, cookies ou mensagens/tracebacks de exceções de banco. Cancelamentos e erros de inicialização do lifespan continuam sendo propagados.

## Execução na nuvem

GitHub Actions é a primeira opção a avaliar para verificações leves e tarefas iniciadas manualmente ou de forma periódica. Ele pode executar sem que o computador de desenvolvimento esteja ligado, mas os agendamentos são de melhor esforço: o GitHub informa que podem ocorrer atrasos e execuções descartadas em períodos de alta demanda. As cotas e cobranças dependem da visibilidade do repositório e do plano da conta; confira os limites atuais antes de habilitar tarefas recorrentes. GitHub Actions não é um agendador em tempo real.

- [Eventos de fluxos agendados](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows)
- [Faturamento do GitHub Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions)

## Próximas etapas

1. Validar fontes autorizadas de vagas e implementar adaptadores específicos somente após revisão de permissão e custo.
2. Preparar candidaturas com informações comprovadas pelo perfil e revisão do usuário.
3. Registrar candidaturas e seus estados sem afirmar submissão sem confirmação do provedor.
4. Desenvolver integrações de candidatura apenas para plataformas e organizações que autorizem esse uso.
5. Habilitar automação e implantação em nuvem após controles de consentimento, rate limiting compartilhado, privacidade e observabilidade.

## Provedor de busca de vagas (Adzuna — Issue #43)

O primeiro provedor autorizado de busca de vagas é a [Adzuna](https://developer.adzuna.com/), fonte gratuita com API oficial REST, sem scraping nem automação de navegador. A decisão de fonte, autorização, custos e retenção foi registrada antes de qualquer ativação (veja a tabela comparativa e os termos da fonte no cadastro).

### Por que a Adzuna
- API oficial e gratuita, cadastro mediante `app_id` e `app_key`.
- Respostas JSON, busca por país (inclui Brasil, endpoint `br`), paginação por página.
- Filtros por cargo, localização, salário mínimo/máximo e tempo integral.
- Custo zero; nenhum provedor pago é ativado.

Antes de ativar, revise os termos da Adzuna (atribuição, limites de requisição e retenção de dados). O adaptador declara `attribution_required=True`, mas o cumprimento operacional (exibir atribuição, respeitar taxa e retenção) é de responsabilidade de quem habilita a fonte.

### Ativação
1. Cadastre-se em https://developer.adzuna.com/ e obtenha `app_id` e `app_key` (gratuito).
2. Defina `ADZUNA_APP_ID` e `ADZUNA_APP_KEY` no ambiente do processo (carregue o `.env` local antes de iniciar o backend; veja `docs/ambiente-local.md`). Nunca versione esses valores.
3. Reinicie a API. Com as chaves, o provedor é injetado automaticamente e o painel passa a mostrar "Tudo pronto para buscar" quando perfil e critérios também estiverem OK. Nos resultados da Adzuna, o painel exibe a atribuição "Vagas fornecidas por Adzuna".

Sem as chaves, a lista de provedores fica vazia (`providers_enabled_count=0`): o painel mostra "Nexus em espera: nenhum provedor de vagas configurado", a API responde `nenhum_provedor_configurado` com "nenhuma vaga foi simulada" e não cria vagas fictícias. O endpoint de resultados ainda pode mostrar vagas reais já existentes no catálogo local.

Em falha de provedor, os resultados válidos de outras fontes são preservados (estado `falha_parcial`) e nenhuma vaga fictícia é criada. Em timeout ou indisponibilidade total, o estado é `provedores_indisponíveis` sem inventar resultados.

## Licença

Ainda não foi escolhida uma licença. Adicione uma antes de distribuir o projeto ou aceitar contribuições.


## Gerenciamento de candidaturas (Issue #9)

O m?dulo `/me/applications` registra e acompanha candidaturas que o pr?prio usu?rio informa. Ele n?o envia candidaturas a plataformas, n?o confirma submiss?es automaticamente e n?o implementa notifica??es. Todas as rotas exigem autentica??o; muta??es tamb?m exigem CSRF. O propriet?rio sempre vem da identidade autenticada, e recursos de outro usu?rio retornam `404`.

Uma candidatura ? criada em `preparing`, com uma c?pia do t?tulo e da empresa da vaga. Se um rascunho do mesmo usu?rio e da mesma vaga for informado, seus itens s?o copiados para um snapshot ordenado. Esse snapshot n?o acompanha edi??es, regenera??es ou exclus?o posterior do rascunho. A exclus?o do rascunho apenas define `draft_id` como nulo; o snapshot permanece.

Os estados e transi??es aceitos s?o:

| Estado atual | Pr?ximos estados |
| --- | --- |
| `preparing` | `ready_to_submit`, `cancelled` |
| `ready_to_submit` | `submitted`, `preparing`, `cancelled`, `submission_error` |
| `submission_error` | `ready_to_submit`, `cancelled` |
| `submitted` | `under_review`, `interview`, `rejected`, `cancelled` |
| `under_review` | `interview`, `rejected`, `cancelled` |
| `interview` | `under_review`, `rejected`, `cancelled` |
| `rejected` | estado final |
| `cancelled` | estado final |

Ao registrar `submitted`, o usu?rio deve informar `applied_at`, que n?o pode estar no futuro. Essa data n?o pode ser alterada depois. Uma candidatura ativa (qualquer estado exceto `rejected` e `cancelled`) ? ?nica por usu?rio e vaga, com valida??o no servi?o e ?ndice ?nico parcial no banco. Ap?s `rejected` ou `cancelled`, outra candidatura para a mesma vaga pode ser criada.

O hist?rico ? append-only no servi?o e registra cria??o, transi??es e quais campos foram editados, sem copiar o texto das observa??es ou do resultado. A lista aceita filtro por estado e pagina??o (`offset`, `limit`, m?ximo 100). Vers?es obsoletas e conflitos de unicidade retornam `409`. N?o existe opera??o para apagar uma candidatura ou seu hist?rico; cancelamento ? uma transi??o de estado. O conte?do do snapshot, as observa??es e os resultados s?o dados pessoais no banco, isolados pelo usu?rio autenticado; n?o s?o inclu?dos em logs. Esta etapa n?o define prazo de reten??o ou exporta??o, que dever?o ser tratados em uma pol?tica de privacidade e ciclo de vida de dados.

Excluir uma vaga referenciada ? bloqueado por `RESTRICT`, com erro controlado compartilhado com a prote??o dos rascunhos. Uma futura limpeza do cat?logo dever? arquivar vagas ou tratar candidaturas e rascunhos por pol?tica expl?cita. O downgrade da migration de candidaturas recusa remover tabelas quando houver registros; fa?a e valide backup recuper?vel antes de qualquer manuten??o destrutiva.


## API do Nexus (Issue #10)

A camada `/me/nexus` consulta o estado de prontidão, executa sob demanda a busca configurada, avalia compatibilidade no catálogo e prepara rascunhos. Ela reutiliza os serviços existentes de busca, compatibilidade e rascunhos; não mantém identidade nem sessão próprias. Todas as ações usam a identidade autenticada da pessoa, e qualquer `user_id` enviado pelo cliente é rejeitado.

`GET /me/nexus/status` informa se há perfil e critérios, contagens pessoais de vagas salvas, rascunhos e candidaturas ativas, provedores habilitados, última atividade e códigos fixos do que falta. Atualmente não há provedor configurado: `/me/nexus/search` responde `blocked` com `no_providers_configured`, não cria vagas e não simula resultados. Sem critérios, informa `criteria_missing`.

`GET /me/nexus/vacancies/{vacancy_id}/compatibility` usa o perfil da pessoa autenticada e o `CompatibilityService`. Sem perfil, responde `blocked` com `profile_missing`; vaga inexistente retorna `404`. O GET é somente leitura e não grava atividade, preservando a idempotência.

`POST /me/nexus/vacancies/{vacancy_id}/draft` chama o serviço existente de preparação, com validação de fatos e regras de regeneração. Busca e preparação exigem CSRF. Essas rotas não enviam candidaturas, não executam tarefas automáticas, não iniciam workers e não agem em nome de outra pessoa.

As atividades armazenam apenas tipo, resultado, código de motivo fixo, IDs opcionais e contadores. Não armazenam termos de busca, perfil, textos de rascunhos ou observações. A lista `GET /me/nexus/activities` é isolada por usuário, aceita filtros e paginação; o limite é 100 itens por página, com padrão de 50.

**Limitação de uso:** ainda não há rate limit por usuário nas rotas de busca e preparação de rascunhos. O rate limiter atual protege cadastro e login. Antes de habilitar provedores ou operar com tráfego público, implemente limites por usuário e armazenamento compartilhado apropriado. Nenhum provedor está habilitado nesta etapa.
