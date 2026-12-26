# Ambiente local no Windows

Este guia inicia a API e o painel no seu computador. O banco local usa SQLite em arquivo; não é necessário instalar PostgreSQL ou Docker. Nenhum usuário, vaga ou perfil de exemplo é criado.

## Pré-requisitos

- Windows e PowerShell.
- Python 3.11 ou mais recente.
- Node.js 22.12 ou mais recente e npm (requisito do Vite usado pelo painel).
- Uma cópia deste repositório.

Confira as versões:

```powershell
python --version
node --version
npm --version
```

## Preparar uma vez

Abra o PowerShell na raiz do repositório. Se `.venv` ainda não existir, crie o ambiente virtual; em seguida, ative-o e instale somente as dependências declaradas pelo projeto:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
```

Se `.venv` já existir, pule o primeiro comando.

Se ainda não houver `.env`, crie a configuração local a partir do modelo e gere a chave JWT diretamente nesse arquivo. O comando não imprime a chave:

```powershell
Copy-Item .env.example .env
python -c "from pathlib import Path; import secrets; p=Path('.env'); s=p.read_text(encoding='utf-8').replace('DATABASE_URL=', 'DATABASE_URL=sqlite:///./nexus-dev.sqlite3').replace('JWT_SECRET_KEY=', 'JWT_SECRET_KEY='+secrets.token_urlsafe(48)); p.write_text(s, encoding='utf-8')"
```

Não execute esses comandos se `.env` já existir; preserve o arquivo e confira nele `APP_ENV=development`, `AUTH_COOKIE_SECURE=false`, `AUTH_COOKIE_SAMESITE=lax`, `DATABASE_URL=sqlite:///./nexus-dev.sqlite3` e uma `JWT_SECRET_KEY` válida. O `.env` é ignorado pelo Git. Não copie valores de segredo para o README ou para arquivos rastreados.

## Subir o backend

Use um terminal PowerShell na raiz do repositório. O backend não carrega `.env` automaticamente; carregue as variáveis no processo antes de executar migrations e Uvicorn:

```powershell
Get-Content .env | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') {
        [Environment]::SetEnvironmentVariable($matches[1], $matches[2], 'Process')
    }
}
..venv\Scripts\Activate.ps1
python -m alembic upgrade head
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

As migrations são aplicadas ao SQLite configurado em `DATABASE_URL`. O arquivo `nexus-dev.sqlite3` fica na raiz do repositório e é ignorado pelo Git. O banco PostgreSQL é exigido para produção; além disso, o próprio backend bloqueia inicialização em produção até haver rate limiting compartilhado validado.

Deixe este terminal aberto. Para parar a API, pressione `Ctrl+C`.

## Subir o painel

Abra outro terminal PowerShell e execute:

```powershell
Set-Location frontend
npm ci
npm run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

O proxy do Vite encaminha `/auth` e `/me` para `http://127.0.0.1:8000`. No navegador, abra **http://127.0.0.1:5173** e cadastre sua própria conta pela tela do painel. Não há conta de demonstração. Para parar o Vite, pressione `Ctrl+C` no segundo terminal.

## Variáveis do backend

- `APP_ENV` é obrigatória; valores aceitos: `development`, `test`, `staging`, `production`. Use `development` localmente.
- `DATABASE_URL` pode usar `sqlite:///...`, `sqlite+pysqlite:///...` ou `postgresql+psycopg://...`. Em produção, somente PostgreSQL é aceito. SQLite em arquivo funciona para o desenvolvimento local e as migrations completas; ele não reproduz a concorrência de escrita e os bloqueios de um PostgreSQL. Testes de concorrência que dependem de PostgreSQL podem ficar ignorados.
- `JWT_SECRET_KEY` é necessária para login e emissão de sessão. Gere-a com CSPRNG; o projeto valida Base64 URL-safe canônico e pelo menos 32 bytes. O modelo usa 48 bytes.
- `AUTH_COOKIE_SECURE=false` permite que os cookies de sessão sejam enviados por HTTP local. Mantenha HTTPS e `AUTH_COOKIE_SECURE=true` em produção; esta configuração local não altera produção.
- `AUTH_COOKIE_SAMESITE` aceita `lax`, `strict` ou `none`; `none` exige cookie seguro. Use `lax` localmente.
- `LOG_LEVEL` aceita `DEBUG`, `INFO`, `WARNING`, `ERROR` ou `CRITICAL` e usa `INFO` por padrão. `JWT_ISSUER` e `JWT_AUDIENCE` têm padrões do projeto; `ACCESS_TOKEN_TTL_MINUTES` e `REFRESH_TOKEN_TTL_DAYS` precisam ser inteiros positivos e usam 15 e 14 como padrões.
- `SEARCH_RATE_LIMIT_MAXIMUM` e `SEARCH_RATE_LIMIT_WINDOW_SECONDS` definem o número máximo de buscas de vagas e a janela em segundos (padrão: 10 buscas por hora). `DRAFT_RATE_LIMIT_MAXIMUM` e `DRAFT_RATE_LIMIT_WINDOW_SECONDS` fazem o mesmo para geração de rascunhos de candidatura.
- `AI_PROVIDER`, `AI_API_KEY` e `NEXUS_*` são opcionais para esta configuração; nenhum provedor é ativado por este guia.
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL` e `SMTP_FROM_NAME` configuram o envio de e-mail de confirmação via SMTP. Quando `SMTP_HOST` não está definido, em desenvolvimento o link de confirmação é escrito no terminal; em produção, o envio falha de forma segura.
- `SITE_BASE_URL` é o endereço base do site usado para montar o link de confirmação de e-mail e o endereço de redirecionamento do login social (por exemplo, `http://127.0.0.1:5173`). Para login social, o callback fica em `{SITE_BASE_URL}/auth/oauth/{provider}/callback`.
- `GOOGLE_CLIENT_ID` e `GOOGLE_CLIENT_SECRET`: habilitam o provedor Google no login social quando ambos estão preenchidos.
- `LINKEDIN_CLIENT_ID` e `LINKEDIN_CLIENT_SECRET`: habilitam o provedor LinkedIn no login social quando ambos estão preenchidos.
- `PASSWORD_MIN_LENGTH` define o comprimento mínimo da senha (padrão: 6). É a mesma constante usada no backend e no frontend; veja `app/security/password_policy.py`.
- `PASSWORD_RESET_TOKEN_TTL_HOURS` define a validade em horas do token de redefinição de senha (padrão: 1).
- `ADZUNA_APP_ID` e `ADZUNA_APP_KEY`: credenciais gratuitas do provedor de busca de vagas Adzuna (cadastre em https://developer.adzuna.com/). O provedor só é injetado quando ambas estão definidas no ambiente do processo; sem elas, o painel informa que não há provedor de vagas configurado e não busca nem simula vagas. Revise termos, limites de uso e atribuição da fonte antes de preencher e ativar. Nunca versione esses valores.

## Campos de perfil e consentimento de telefone

O cadastro agora coleta `full_name` (nome completo) e `display_name` (como prefere ser chamado(a)), ambos obrigatórios, e `phone` (telefone, opcional). Quando um telefone é informado, o consentimento explícito é necessário; a versão do aviso de consentimento é controlada pelo backend (`PHONE_CONSENT_VERSION`).

A exclusão de conta está disponível em `DELETE /auth/me` e exige a senha atual, CSRF e rate limiting. Todos os dados do usuário são apagados em uma única transação.
- Após o cadastro, a conta é criada com o e-mail não verificado. Um link de confirmação é enviado por e-mail (ou escrito no terminal quando SMTP não está configurado). A pessoa precisa confirmar o e-mail antes de entrar. Nenhum serviço de e-mail é necessário para testar o fluxo local: em desenvolvimento, o link aparece no terminal.
- Para recuperação de senha ("Esqueci minha senha"), em desenvolvimento sem SMTP o link de redefinição também é escrito no terminal (`LINK DE REDEFINIÇÃO DE SENHA`); em produção sem SMTP, o envio falha de forma segura, sem registrar o token.

## Problemas comuns

- **Porta 8000 ou 5173 ocupada:** consulte o processo que está ouvindo antes de fechá-lo:

  ```powershell
  Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object LocalAddress, LocalPort, OwningProcess
  Get-NetTCPConnection -LocalPort 5173 -State Listen | Select-Object LocalAddress, LocalPort, OwningProcess
  Get-Process -Id <PID>
  ```

  Feche pelo terminal que iniciou o processo. O comando do Vite usa `--strictPort`, então ele informa o conflito em vez de escolher outra porta que não corresponda ao proxy/endereço documentado.

- **Cookie não aparece no navegador:** abra o endereço `http://127.0.0.1:5173`, confirme `AUTH_COOKIE_SECURE=false` no `.env`, carregue o `.env` no terminal do backend e reinicie o Uvicorn. Cookies `Secure` não são enviados por HTTP local.
- **Resposta 401:** entre pela própria interface. Confirme que a API continua rodando e que o terminal do backend recebeu as variáveis do `.env`; uma sessão expirada exige novo login.
- **Resposta 403 de CSRF:** atualize a página e entre novamente. Use o painel pela origem `127.0.0.1:5173`, que passa pelo proxy; não misture acesso direto à API em `127.0.0.1:8000` com a sessão do painel.
- **PowerShell bloqueia `Activate.ps1`:** nesta janela, aplique uma política apenas ao processo atual e tente ativar novamente:

  ```powershell
  Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
  .\.venv\Scripts\Activate.ps1
  ```

  Isso não altera a política global do computador. Como alternativa, use `\.venv\Scripts\python.exe -m ...` sem ativar o ambiente.

## Notificações e Web Push

O sistema de notificações permite que o usuário receba avisos por categoria (vagas, candidaturas, entrevistas, agente, automações, sistema) via Web Push no navegador.

### Variáveis de ambiente VAPID

As notificações Web Push usam o protocolo VAPID para autenticar o servidor junto ao navegador. Defina as seguintes variáveis de ambiente:

- VAPID_PRIVATE_KEY_PEM: chave privada VAPID (Base64 URL-safe, sem padding). Gere com:
  python -c "from app.services.push_delivery import generate_vapid_keypair; print(generate_vapid_keypair()[0])"
  Nunca versionar o valor real.
- VAPID_PUBLIC_KEY_PEM: chave pública VAPID (Base64 URL-safe, sem padding). É disponibilizada ao frontend pelo endpoint GET /me/notifications/vapid-public-key.
  Gere com: python -c "from app.services.push_delivery import generate_vapid_keypair; print(generate_vapid_keypair()[1])"
- VAPID_SUBJECT: assunto (mailto ou URL) usado nas claims VAPID. Padrão: mailto:nexus@career-copilot.local.

Sem as chaves VAPID configuradas, as notificações internas continuam sendo criadas e exibidas na central, mas a entrega por push não ocorre (a entrada da outbox é marcada como superseded). Isso não afeta a persistência da notificação interna.

### Como habilitar notificações no navegador

1. Acesse a central de notificações (/notificacoes).
2. Nas preferências, ative as categorias desejadas.
3. Na tela de dispositivos, registre a inscrição push do navegador (o navegador solicitará permissão para exibir notificações).
4. Permita as notificações quando o navegador solicitar.

### Requisitos de HTTPS

As inscrições push do WebPush exigem que o endpoint da inscrição use https:// (validadado pelo schema PushSubscriptionRequest). Em produção, sirva o frontend e o backend por HTTPS e defina AUTH_COOKIE_SECURE=true e AUTH_COOKIE_SAMESITE adequadamente.

### Funcionamento do worker e da outbox

As notificações são gravadas imediatamente na tabela 
otifications (status delivered) e, quando o envio push está habilitado, uma entrada é criada na tabela 
otification_outbox (status pending).

Um processador de outbox roda periodicamente (a cada 30 segundos) em segundo plano, exceto em ambiente de teste (APP_ENV=test), para não afetar os testes automatizados. Ele:

- Processa entradas com status = 'pending' e 
ext_attempt_at no passado.
- Tenta entregar via Web Push para cada inscrição ativa do usuário.
- Em falha temporária, reagenda com backoff exponencial (1, 5, 30, 120, 720 minutos), até o limite de tentativas (max_attempts = 5), após o qual marca como ailed.
- Em falha permanente (HTTP 404/410 — inscrição expirada), desativa a inscrição push.
- Em qualquer caso, a notificação interna **não é apagada nem alterada**: falhas de entrega Web Push nunca impedem a persistência da notificação interna.

### Limitações conhecidas

- Não há envio por WhatsApp ou e-mail; apenas notificações Web Push no navegador.
- Sem chaves VAPID configuradas, a entrega push não ocorre (a notificação interna continua sendo criada normalmente).
- Em produção, provedores de busca e automações podem não estar habilitados; categorias sem evento real vinculado (ex.: jobs, utomations, system) não geram notificações automáticas até que haja um evento real associado.
- O processador de outbox roda em segundo plano apenas quando APP_ENV é diferente de 	est.

### Como executar os testes

Backend:
`
python -m pytest
python -m flake8 app/ tests/ --max-line-length=100 --extend-ignore=E203,W503
python -m alembic upgrade head
`

Frontend:
`
cd frontend
npm ci
npm run build        # tsc --noEmit && vite build
npx eslint src --ext .ts,.tsx --max-warnings 0
npm test             # vitest run
npm run e2e          # playwright test (requer backend rodando na porta 8000)
`

O E2E exige o backend rodando em http://127.0.0.1:8000 e o Chromium disponível para o Playwright.