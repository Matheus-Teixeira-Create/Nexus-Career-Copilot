# AI Gateway — Documentação (Issue #34)

## Visão Geral

O AI Gateway é a infraestrutura central de inteligência artificial do Nexus Career Copilot. Ele fornece uma interface única para todas as chamadas de IA, com:

- Seleção automática de modelos com base na complexidade da tarefa.
- Roteamento gratuito (apenas modelos verificados como gratuitos).
- Fallback automático entre provedores e modelos.
- Controle de cotas individuais e globais.
- Cache inteligente de respostas.
- Observabilidade (latência, erros, disponibilidade).
- Bloqueio técnico de modelos e provedores pagos.
## Arquitetura

```

## Provedores Integrados

### OpenRouter (integrado)

| Item | Detalhe |
|------|---------|
| Fonte oficial | https://openrouter.ai |
| Data da verificação | 22/12/2026 |
| Modelos gratuitos | Sufixo `:free`, preço $0 para input e output |
| Autenticação | API Key via `AI_API_KEY` |
| ZDR (Zero Data Retention) | Suportado via cabeçalho `X-OpenRouter-ZDR` |
| Rate limits | Variam por modelo; HTTP 429 é tratado com fallback |

**Modelos gratuitos conhecidos** (sucesso verificado na API):
- `meta-llama/llama-3.2-3b-instruct:free`
- `meta-llama/llama-3.1-8b-instruct:free`
- `google/gemini-2.0-flash-exp:free`
- `microsoft/phi-4-mini:free`
- `qwen/qwen3-8b:free`
- `deepseek/deepseek-chat:free`
- `mistralai/mistral-7b-instruct:free`
- `nousresearch/hermes-3-llama-3.1-8b:free`

O adaptador consulta dinamicamente a API do OpenRouter (`GET /api/v1/models`) para confirmar quais modelos têm preço zero antes de usá-los.

## Configuração de Variáveis de Ambiente

Adicione ao `.env` (não versionar):

```env
# Provedor de IA gratuito (apenas openrouter suportado atualmente)
AI_PROVIDER=openrouter
AI_API_KEY=sua_chave_openrouter_aqui

# Provedores gratuitos alternativos (separados por vírgula)
AI_FREE_PROVIDERS=openrouter

# Limites de cota por usuário (por dia UTC)
AI_DAILY_MESSAGE_LIMIT=20
AI_DAILY_EVALUATION_LIMIT=1

# Cota global compartilhada entre todos os usuários
AI_GLOBAL_LIMIT=100

# Cache inteligente
AI_CACHE_ENABLED=true
AI_CACHE_TTL_SECONDS=3600

**`AI_PROVIDER`:** somente o valor `openrouter` é permitido; qualquer outro
valor é rejeitado na inicialização (validação explícita de provedores
autorizados, apenas custo zero). Nunca configure provedores pagos nesta
variável.
```

## Classificação de Complexidade

O gateway classifica cada tarefa em três níveis:

| Complexidade | Uso típico | Modelos preferidos |
|-------------|------------|-------------------|
| `simples` | Chat de critérios, perguntas diretas | `llama-3.2-3b-instruct:free` |
| `media` | Avaliação de compatibilidade, preparação de rascunho | `llama-3.1-8b-instruct:free` |
| `complexa` | Análise de currículo completo | `gemini-2.0-flash-exp:free` (com ZDR) |

## Controle de Cotas

### Cotas individuais (por usuário, por dia UTC)

| Tipo | Limite padrão | Mensagem ao exceder |
|------|--------------|---------------------|
| Mensagens de chat (`simples`) | 20/dia | "A IA volta amanhã" |
| Avaliações (`media`, `complexa`) | 1/dia | "A IA volta amanhã" |

### Cota global (compartilhada)

| Tipo | Limite padrão | Mensagem ao exceder |
|------|--------------|---------------------|
| Todas as requisições (todos usuários) | 100/dia | "A IA volta amanhã" |

O consumo de cota e o registro de uso são feitos como uma única operação
atômica dentro de uma transação:

- SQLite: inicia-se `BEGIN IMMEDIATE` para obter um bloqueio de escrita
  imediatamente, serializando escritores e impedindo corridas de cota.
- PostgreSQL: usa-se `SELECT ... FOR UPDATE` nas linhas de contador da cota
  dentro da transação, bloqueando-as até o commit/rollback.

Dessa forma, requisições simultâneas disputando a última unidade da cota
individual ou global nunca a ultrapassam: a segunda requisição enxerga o
contador já incrementado e é rejeitada antes de gravar o uso. Falhas revertem
a transação (rollback), evitando contabilização duplicada em retries.

### Gerenciamento de transações

O repositório de uso de IA controla sua própria transação: abre a sessão,
inicia a transação com o isolamento adequado ao dialeto, confirma
(`commit`) somente após verificar e gravar o consumo, e desfaz
(`rollback`) em caso de exceção. Isso garante que o consumo seja persistido
corretamente sem commits prematuros e sem depender do escopo da requisição HTTP.

## Estratégia de Fallback

1. O roteador ordena provedores por saúde (menos falhas primeiro).
2. Se um provedor falha (indisponível, auth error, rate limit), tenta o próximo.
3. Se todos falham após 3 tentativas com backoff exponencial, retorna erro.
4. Modelos pagos são bloqueados tecnicamente antes de qualquer chamada de rede.

## Cache Inteligente

- A chave do cache é um SHA-256 do conteúdo da requisição (nunca armazena o conteúdo original).
- TTL configurável (padrão: 1 hora).
- Usuários diferentes têm chaves de cache distintas (isolamento).
- Limpeza automática de entradas expiradas quando o cache excede 10.000 itens.

## Privacidade

### Currículos completos

- O envio de currículos completos a provedores externos está **bloqueado por
  padrão** (`requires_no_training=True`) enquanto não houver evidência
  suficiente de que o processamento atenda aos requisitos de privacidade do
  projeto.
- O cabeçalho `X-OpenRouter-ZDR` (Zero Data Retention) é um cabeçalho de
  melhor-esforço e **não é garantia contratual** de ausência de treinamento;
  por si só, não autoriza o envio de currículos.
- O consentimento explícito (`consent_for_external_processing=True`) é
  obrigatório, mas **não substitui** as garantias de privacidade.
- Conteúdo nunca é registrado em logs.
- Prompts completos não são armazenados para diagnóstico.
- Apenas metadados mínimos são persistidos (provedor, modelo, tokens, status).

#### Investigação de privacidade (OpenRouter / modelos gratuitos)

- Fonte oficial: https://openrouter.ai (verificado em 22/12/2026).
- Condições aplicáveis aos modelos gratuitos: preço $0 para input e output no
  catálogo oficial; sem SLA de uptime garantido para modelos gratuitos.
- Política de treinamento: o cabeçalho `X-OpenRouter-ZDR` solicita não
  retenção de dados quando suportado pelo modelo, mas não constitui garantia
  contratual de ausência de treinamento nem de não compartilhamento com o
  provedor do modelo.
- Retenção de dados: não há evidência suficiente de que o processamento de
  currículos completos atenda aos requisitos de privacidade do projeto.
- Possíveis exceções: provedores/modelos podem reter dados para operação,
  moderação ou melhoria do modelo, conforme seus próprios termos.
- Garantias efetivamente disponíveis: nenhuma garantia contratual comprovada
  de ausência de treinamento ou eliminação de dados para currículos enviados.
  Por isso, o envio de currículos completos permanece bloqueado até que tal
  evidência exista.

### API Keys

- Nunca exibidas em erros ou respostas HTTP.
- Não aparecem nas métricas.
- Armazenadas apenas em variáveis de ambiente.

## Garantia de Custo Zero

O custo total da IA é mantido **tecnicamente zero** por defesa em profundidade.
Nenhuma garantia é baseada apenas no sufixo `:free`; a gratuidade é sempre
comprovada dinamicamente no catálogo oficial do provedor.

1. **Apenas modelos verificados como gratuitos**: o adaptador OpenRouter consulta
   a API do catálogo (`GET /api/v1/models`) e aceita somente modelos com sufixo
   `:free` **e** preço $0 para input e output.
2. **Preços desconhecidos são rejeitados**: modelos sem preço informado, com
   preço diferente de zero ou cuja gratuidade não puder ser verificada são
   rejeitados antes de qualquer chamada de rede.
3. **Indisponibilidade do catálogo falha de forma segura**: se a API do
   catálogo estiver indisponível e não houver cache de consulta anterior
   bem-sucedida, nenhum modelo é autorizado (a lista estática de modelos
   conhecidos NÃO é usada como garantia de gratuidade).
4. **Sem fallback para pagos**: o roteador nunca tenta provedores pagos como
   alternativa, e provedores que rejeitem modelos pagos são pulados.
5. **Nenhuma configuração habilita cobrança**: `AI_PROVIDER` é restrito aos
   valores explicitamente autorizados (apenas `openrouter`).
6. **Defesa em profundidade**: o bloqueio existe no provedor, no roteador e no
   gateway.

## Endpoints da API

### `POST /me/ai/complete`

Executa uma conclusão de IA através do gateway.

**Corpo da requisição:**
```json
{
  "contents": "texto da requisição",
  "task_complexity": "simples",
  "requires_no_training": false,
  "consent_for_external_processing": false,
  "max_tokens": 500,
  "temperature": 0.7,
  "use_cache": true
}
```

**Segurança:** esta rota usa autenticação baseada em cookies (`access_token`),
portanto está protegida por CSRF (mesmo padrão de `require_csrf` usado nas
demais rotas de escrita). A requisição deve enviar o cookie `csrf_token` e o
cabeçalho `X-CSRF-Token` com o mesmo valor.

### `GET /me/ai/quota`

Retorna o status de cota do usuário autenticado.

### `GET /me/ai/metrics`

Retorna métricas de observabilidade do gateway.

## Como Cadastrar Novos Provedores

1. Crie uma classe implementando o protocolo `AIProvider` (`app/providers/ai_provider.py`).
2. Implemente `is_model_allowed()` para aceitar apenas modelos gratuitos verificados.
3. Implemente `complete()` com tratamento de erros (401, 429, 5xx, timeout).
4. Registre o provedor no `LLMRouter` em `app/main.py`.
5. Adicione testes para o novo provedor.

## Migrações

A tabela `ai_usage` é criada via Alembic:

```bash
python -m alembic upgrade head
```

## Testes

Executar todos os testes:

```bash
python -m pytest
```

Lint:

```bash
python -m flake8 app/ tests/ --max-line-length=100 --extend-ignore=E203,W503
```

## Limitações Conhecidas

1. O cache é em memória (não compartilhado entre instâncias).
2. O OpenRouterProvider requer uma API Key válida para funcionar.
3. Sem `AI_PROVIDER` configurado (ou com valor inválido), o gateway não está disponível (funcionalidades manuais continuam funcionando).
4. Os limites de taxa do OpenRouter variam por modelo e podem mudar sem aviso.
5. Se a API do catálogo do OpenRouter estiver indisponível e não houver cache de consulta anterior, nenhum modelo é autorizado (falha segura; não há fallback automático).
6. O envio de currículos completos (`requires_no_training=True`) está bloqueado por padrão enquanto não houver evidência suficiente de privacidade (o cabeçalho ZDR não é garantia contratual).
7. A atomicidade de cota foi validada com SQLite; a validação em PostgreSQL depende de uma instância de teste (o código usa `SELECT ... FOR UPDATE` compatível com PostgreSQL).
┌─────────────────────────────────────────────────────────────┐
│                      API Routes (/me/ai)                    │
│  POST /complete   GET /quota      GET /metrics              │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    AI Gateway (ai_gateway.py)               │
│  • Interface única de comunicação com IA                    │
│  • Controle de cotas (usuário/dia, global)                  │
│  • Cache inteligente (hash do conteúdo, nunca o conteúdo)   │
│  • Métricas de observabilidade                              │
│  • Bloqueio de modelos pagos                                │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│                    LLM Router (llm_router.py)               │
│  • Seleção automática por complexidade                      │
│  • Fallback entre provedores                                │
│  • Rotação round-robin                                      │
│  • Backoff exponencial                                      │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│              Provedores (openrouter.py, ...)                │
│  • OpenRouter: modelos gratuitos (:free)                    │
│  • Verificação de preço zero na API                           │
│  • ZDR (Zero Data Retention)                                │
└─────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────┐
│              Repositório (ai_usage_repository.py)           │
│  • Tabela ai_usage: metadados técnicos                      │
│  • Isolamento por usuário                                   │
│  • Consultas de cota                                        │
└─────────────────────────────────────────────────────────────┘