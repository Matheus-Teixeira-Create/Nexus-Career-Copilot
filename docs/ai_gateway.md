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
AI_DAILY_EVALUATION_LIMIT=10

# Cota global compartilhada entre todos os usuários
AI_GLOBAL_LIMIT=100

# Cache inteligente
AI_CACHE_ENABLED=true
AI_CACHE_TTL_SECONDS=3600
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
| Avaliações (`media`, `complexa`) | 10/dia | "A IA volta amanhã" |

### Cota global (compartilhada)

| Tipo | Limite padrão | Mensagem ao exceder |
|------|--------------|---------------------|
| Todas as requisições (todos usuários) | 100/dia | "A IA volta amanhã" |

A cota global usa bloqueio atômico no banco de dados, garantindo segurança em requisições simultâneas e múltiplas instâncias.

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

- Só enviados a provedores com `no_training_opt_out=True` (OpenRouter com ZDR).
- Exige consentimento explícito (`consent_for_external_processing=True`).
- Conteúdo nunca é registrado em logs.
- Prompts completos não são armazenados para diagnóstico.
- Apenas metadados mínimos são persistidos (provedor, modelo, tokens, status).

### API Keys

- Nunca exibidas em erros ou respostas HTTP.
- Não aparecem nas métricas.
- Armazenadas apenas em variáveis de ambiente.

## Garantia de Custo Zero

O custo total da IA é **tecnicamente zero** porque:

1. **Apenas modelos gratuitos**: O adaptador OpenRouter só aceita modelos com sufixo `:free` e preço $0 verificado na API.
2. **Bloqueio de modelos pagos**: `is_model_allowed()` rejeita qualquer modelo que não termine em `:free`.
3. **Sem fallback para pagos**: O roteador nunca tenta provedores pagos como alternativa.
4. **Verificação dinâmica**: Antes de cada chamada, o provedor consulta a API para confirmar preço zero.
5. **Defesa em profundidade**: Bloqueio existe tanto no provedor quanto no roteador e gateway.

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
3. Sem `AI_PROVIDER` configurado, o gateway não está disponível (funcionalidades manuais continuam funcionando).
4. Os limites de taxa do OpenRouter variam por modelo e podem mudar sem aviso.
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