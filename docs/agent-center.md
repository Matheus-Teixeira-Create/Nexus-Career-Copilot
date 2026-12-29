# Nexus Agent Center (Issue #60)

## Visão Geral
O Nexus Agent Center centraliza o acompanhamento e controle do agente em um único painel autenticado, reutilizando os módulos já existentes do sistema:

- **Conversas:** `/me/assistant/conversations` (Issue #58)
- **Tarefas e estados:** `/me/tasks` (`pending`, `running`, `completed`, `failed`, `paused`, `cancelled`) (Issue #13)
- **Buscas inteligentes:** `/me/intelligent-search/runs` (Issue #59)
- **Automações:** `/me/tasks/schedules` (Issue #13) e `/me/intelligent-search/schedule` (Issue #59)
- **Preferências e memória:** `/me/preferences` (Issue #58)
- **Consumo de IA e cotas:** `/me/agent-center/ai-usage` (Issue #34)
- **Aprovações explícitas:** `/me/approvals` (novo — Issue #60)
- **Autonomia do agente:** `/me/autonomy` (novo — Issue #60)
- **Resumo consolidado:** `/me/agent-center/overview` (novo — Issue #60)

## Segurança das Aprovações
Ações externas sensíveis (`application_submission`, `document_sharing`, `external_message`, `ai_external_processing`) **exigem aprovação explícita do usuário**:

- Estados: `pending` → `approved` → `executed` ou `pending` → `rejected`.
- Cada aprovação registra `decided_by_user_id`, `decided_at`, `decision_note` e `executed_at`.
- `idempotency_key` por usuário evita solicitações duplicadas.
- `assert_and_mark_executed()` bloqueia execução sem aprovação (HTTP 403) e impede execução repetida (HTTP 409).
- Na configuração de autonomia (`/me/autonomy`), `require_approval_for_external_actions` é uma invariante sempre `true` — tentar desativá-la retorna HTTP 422.

## Modelos e Migrations
- `agent_action_approvals` (`ActionApprovalORM`)
- `agent_autonomy_configs` (`AutonomyConfigORM`)
- Migration: `h60a1b2c3d4e_agent_center_approvals_autonomy.py` (`down_revision = "g59a1b2c3d4e"`).
