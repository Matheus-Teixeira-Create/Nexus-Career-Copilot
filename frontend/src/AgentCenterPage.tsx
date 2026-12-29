import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, endpoints } from './api';
import {
  APPROVAL_STATUS_LABELS,
  SENSITIVE_ACTION_LABELS,
  TASK_STATUS_LABELS,
  type AgentCenterOverview,
} from './domain';
import { PageHeader } from './pages';

type TabKey =
  | 'overview'
  | 'conversations'
  | 'tasks'
  | 'searches'
  | 'approvals'
  | 'autonomy'
  | 'ai'
  | 'automations'
  | 'activities';

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: 'overview', label: 'Visão geral' },
  { key: 'conversations', label: 'Conversas' },
  { key: 'tasks', label: 'Tarefas' },
  { key: 'searches', label: 'Buscas' },
  { key: 'approvals', label: 'Aprovações' },
  { key: 'autonomy', label: 'Autonomia' },
  { key: 'ai', label: 'Consumo de IA' },
  { key: 'automations', label: 'Automações' },
  { key: 'activities', label: 'Atividades' },
];

export function AgentCenterPage() {
  const [tab, setTab] = useState<TabKey>('overview');
  const [data, setData] = useState<AgentCenterOverview | null>(null);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function reload() {
    setError('');
    try {
      const overview = await endpoints.agentCenterOverview();
      setData(overview);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar o Agent Center.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void reload();
  }, []);

  async function handleApprovalDecision(approvalId: string, action: 'approve' | 'reject') {
    setBusyId(approvalId);
    setError('');
    setNotice('');
    try {
      if (action === 'approve') {
        await endpoints.approveAction(approvalId);
        setNotice('Ação aprovada com sucesso.');
      } else {
        await endpoints.rejectAction(approvalId);
        setNotice('Ação rejeitada.');
      }
      await reload();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Falha ao registrar decisão.');
    } finally {
      setBusyId(null);
    }
  }

  async function handleTaskAction(taskId: string, action: 'pause' | 'resume' | 'cancel') {
    setBusyId(taskId);
    setError('');
    setNotice('');
    try {
      if (action === 'pause') await endpoints.pauseTask(taskId);
      else if (action === 'resume') await endpoints.resumeTask(taskId);
      else await endpoints.cancelTask(taskId);
      setNotice('Tarefa atualizada.');
      await reload();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível atualizar a tarefa.');
    } finally {
      setBusyId(null);
    }
  }

  async function toggleAutonomy(
    field: 'auto_job_search' | 'auto_compatibility_analysis' | 'auto_draft_preparation',
  ) {
    if (!data) return;
    setBusyId(field);
    setError('');
    setNotice('');
    try {
      await endpoints.updateAutonomyConfig({ [field]: !data.autonomy[field] });
      setNotice('Configuração de autonomia atualizada.');
      await reload();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Falha ao atualizar autonomia.');
    } finally {
      setBusyId(null);
    }
  }

  async function toggleAutomation(item: AgentCenterOverview['automations'][number]) {
    setBusyId(item.id);
    setError('');
    setNotice('');
    try {
      await endpoints.upsertTaskSchedule(item.task_type, {
        timezone: item.timezone,
        run_hour: item.run_hour,
        run_minute: item.run_minute,
        enabled: !item.enabled,
      });
      setNotice(`Automação ${item.enabled ? 'desativada' : 'ativada'}.`);
      await reload();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Falha ao atualizar automação.');
    } finally {
      setBusyId(null);
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="CONTROLE DO AGENTE"
        title="Nexus Agent Center"
        description="Acompanhe conversas, tarefas, buscas, aprovações de ações sensíveis, autonomia, consumo de IA e automações."
      >
        <Link className="button button-quiet" to="/assistente">Assistente</Link>
        <Link className="button button-quiet" to="/preferencias">Preferências</Link>
        <button type="button" className="button button-quiet" onClick={() => void reload()}>
          Atualizar
        </button>
      </PageHeader>

      <div className="agent-tabs" role="tablist" aria-label="Seções do Agent Center">
        {TABS.map((t) => (
          <button
            key={t.key}
            role="tab"
            type="button"
            aria-selected={tab === t.key}
            className={`button button-small ${tab === t.key ? 'button-primary' : 'button-quiet'}`}
            onClick={() => setTab(t.key)}
          >
            {t.label}
            {t.key === 'approvals' && data && data.counts.pending_approvals > 0 && (
              <span className="badge badge-warning badge-subtle">
                {data.counts.pending_approvals}
              </span>
            )}
          </button>
        ))}
      </div>

      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status" aria-live="polite">{notice}</p>}

      {loading || !data ? (
        <section className="panel"><p className="muted">Carregando Agent Center…</p></section>
      ) : (
        <div className="stack">
          {tab === 'overview' && (
            <>
              <div className="agent-metrics-grid">
                <div className="panel metric-card"><small>Conversas</small><strong>{data.counts.conversations}</strong></div>
                <div className="panel metric-card"><small>Tarefas</small><strong>{data.counts.tasks}</strong></div>
                <div className="panel metric-card"><small>Buscas</small><strong>{data.counts.search_runs}</strong></div>
                <div className="panel metric-card"><small>Aprovações pendentes</small><strong>{data.counts.pending_approvals}</strong></div>
                <div className="panel metric-card"><small>Automações ativas</small><strong>{data.counts.active_automations}</strong></div>
                <div className="panel metric-card"><small>Tokens de IA</small><strong>{data.ai_usage.total_tokens}</strong></div>
              </div>
              <section className="panel stack">
                <h2>Resumo de memória e segurança</h2>
                <p className="muted">
                  Preferências ativas: {data.counts.active_preferences} · Pendentes de confirmação:{' '}
                  {data.counts.pending_preferences}. Ações externas sensíveis sempre exigem
                  aprovação explícita.
                </p>
              </section>
            </>
          )}

          {tab === 'conversations' && (
            <section className="panel stack">
              <h2>Conversas recentes</h2>
              {data.conversations.length === 0 ? (
                <p className="muted">Nenhuma conversa ainda. <Link to="/assistente">Iniciar conversa</Link>.</p>
              ) : (
                <ul className="criteria-chip-list">
                  {data.conversations.map((c) => (
                    <li key={c.id} className="criteria-chip-item criteria-chip-content">
                      <div>
                        <strong>{c.title}</strong>
                        <small className="badge badge-subtle">{c.messages_count} msg(s)</small>
                      </div>
                      <Link className="button button-small button-quiet" to="/assistente">Continuar</Link>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {tab === 'tasks' && (
            <section className="panel stack">
              <h2>Histórico de tarefas</h2>
              {data.tasks.length === 0 ? (
                <p className="muted">Nenhuma tarefa registrada até o momento.</p>
              ) : (
                <ul className="criteria-chip-list">
                  {data.tasks.map((t) => (
                    <li key={t.id} className="criteria-chip-item criteria-chip-content">
                      <div>
                        <strong>{t.task_type}</strong>
                        <span className="badge badge-subtle">{TASK_STATUS_LABELS[t.status] ?? t.status}</span>
                        <small className="field-help">Tentativas: {t.attempt_count}/{t.max_attempts}</small>
                      </div>
                      <div className="criteria-chip-actions">
                        {(t.status === 'pending' || t.status === 'running') && (
                          <button type="button" className="button button-small button-quiet" disabled={busyId === t.id} onClick={() => void handleTaskAction(t.id, 'pause')}>
                            Pausar
                          </button>
                        )}
                        {t.status === 'paused' && (
                          <button type="button" className="button button-small button-primary" disabled={busyId === t.id} onClick={() => void handleTaskAction(t.id, 'resume')}>
                            Retomar
                          </button>
                        )}
                        {(t.status === 'pending' || t.status === 'running' || t.status === 'paused') && (
                          <button type="button" className="button button-small button-quiet" disabled={busyId === t.id} onClick={() => void handleTaskAction(t.id, 'cancel')}>
                            Cancelar
                          </button>
                        )}
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {tab === 'searches' && (
            <section className="panel stack">
              <h2>Status das buscas (diárias e sob demanda)</h2>
              {data.search_runs.length === 0 ? (
                <p className="muted">Nenhuma busca registrada. <Link to="/busca-inteligente">Executar busca</Link>.</p>
              ) : (
                <ul className="criteria-chip-list">
                  {data.search_runs.map((r) => (
                    <li key={r.id} className="criteria-chip-item criteria-chip-content">
                      <div>
                        <strong>{r.trigger === 'diaria' ? 'Busca diária' : 'Busca sob demanda'}</strong>
                        <small className="badge badge-subtle">{r.status}</small>
                      </div>
                      <span className="field-help">
                        {r.total_unique} vaga(s) única(s) · {r.deduplicated_count} duplicada(s) removida(s)
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {tab === 'approvals' && (
            <section className="panel stack">
              <h2>Central de aprovações</h2>
              <p className="field-help">
                Nenhuma candidatura ou compartilhamento de documento é executado sem sua aprovação explícita.
              </p>
              {data.approvals.length === 0 ? (
                <p className="muted">Nenhuma solicitação de aprovação registrada.</p>
              ) : (
                <ul className="criteria-chip-list">
                  {data.approvals.map((a) => (
                    <li key={a.id} className="criteria-chip-item criteria-chip-content">
                      <div>
                        <strong>{SENSITIVE_ACTION_LABELS[a.action_type] ?? a.action_type}</strong>
                        <span className={`badge badge-subtle ${a.status === 'pending' ? 'badge-warning' : a.status === 'approved' || a.status === 'executed' ? 'badge-success' : ''}`}>
                          {APPROVAL_STATUS_LABELS[a.status]}
                        </span>
                        <p className="muted">{a.summary}</p>
                      </div>
                      {a.status === 'pending' && (
                        <div className="criteria-chip-actions">
                          <button type="button" className="button button-small button-primary" disabled={busyId === a.id} onClick={() => void handleApprovalDecision(a.id, 'approve')}>
                            Aprovar
                          </button>
                          <button type="button" className="button button-small button-quiet" disabled={busyId === a.id} onClick={() => void handleApprovalDecision(a.id, 'reject')}>
                            Rejeitar
                          </button>
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {tab === 'autonomy' && (
            <section className="panel stack">
              <h2>Configurações de autonomia</h2>
              <p className="field-help">
                Defina apenas ações internas seguras. Ações externas sensíveis permanecem sempre bloqueadas sem aprovação.
              </p>
              <label className="autonomy-row">
                <input type="checkbox" checked={data.autonomy.auto_job_search} disabled={busyId === 'auto_job_search'} onChange={() => void toggleAutonomy('auto_job_search')} />
                <span>Permitir busca diária automática de vagas</span>
              </label>
              <label className="autonomy-row">
                <input type="checkbox" checked={data.autonomy.auto_compatibility_analysis} disabled={busyId === 'auto_compatibility_analysis'} onChange={() => void toggleAutonomy('auto_compatibility_analysis')} />
                <span>Permitir análise automática de compatibilidade</span>
              </label>
              <label className="autonomy-row">
                <input type="checkbox" checked={data.autonomy.auto_draft_preparation} disabled={busyId === 'auto_draft_preparation'} onChange={() => void toggleAutonomy('auto_draft_preparation')} />
                <span>Permitir preparação automática de rascunhos</span>
              </label>
              <label className="autonomy-row">
                <input type="checkbox" checked={true} disabled={true} readOnly />
                <span>Exigir aprovação explícita para ações externas sensíveis (obrigatório)</span>
              </label>
            </section>
          )}

          {tab === 'ai' && (
            <section className="panel stack">
              <h2>Consumo de IA e cotas</h2>
              <p className="muted">
                Status do gateway: {data.ai_usage.ai_configured ? 'Configurado' : 'Não configurado'} ·
                Requisições: {data.ai_usage.total_requests} · Tokens totais: {data.ai_usage.total_tokens}
              </p>
              <div className="agent-metrics-grid">
                <div className="panel metric-card">
                  <small>Mensagens hoje</small>
                  <strong>{data.ai_usage.quota.daily_messages_used}/{data.ai_usage.quota.daily_messages_limit}</strong>
                </div>
                <div className="panel metric-card">
                  <small>Avaliações hoje</small>
                  <strong>{data.ai_usage.quota.daily_evaluations_used}/{data.ai_usage.quota.daily_evaluations_limit}</strong>
                </div>
              </div>
              {data.ai_usage.by_provider.length === 0 ? (
                <p className="muted">Nenhum consumo registrado por provedor.</p>
              ) : (
                <ul className="criteria-chip-list">
                  {data.ai_usage.by_provider.map((p) => (
                    <li key={p.provider} className="criteria-chip-item criteria-chip-content">
                      <strong>{p.provider}</strong>
                      <span className="field-help">{p.requests} req · {p.total_tokens} tokens</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {tab === 'automations' && (
            <section className="panel stack">
              <h2>Automações agendadas</h2>
              {data.automations.length === 0 ? (
                <p className="muted">Nenhuma automação configurada. <Link to="/busca-inteligente">Configurar busca diária</Link>.</p>
              ) : (
                <ul className="criteria-chip-list">
                  {data.automations.map((s) => (
                    <li key={s.id} className="criteria-chip-item criteria-chip-content">
                      <div>
                        <strong>{s.task_type}</strong>
                        <small className="field-help">
                          {String(s.run_hour).padStart(2, '0')}:{String(s.run_minute).padStart(2, '0')} ({s.timezone})
                        </small>
                      </div>
                      <button type="button" className="button button-small button-quiet" disabled={busyId === s.id} onClick={() => void toggleAutomation(s)}>
                        {s.enabled ? 'Desativar' : 'Ativar'}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {tab === 'activities' && (
            <section className="panel stack">
              <h2>Atividades auditáveis</h2>
              {data.activities.length === 0 ? (
                <p className="muted">Nenhuma atividade do agente registrada ainda.</p>
              ) : (
                <ul className="criteria-chip-list">
                  {data.activities.map((a) => (
                    <li key={a.id} className="criteria-chip-item criteria-chip-content">
                      <div>
                        <strong>{a.activity_type}</strong>
                        {a.new_status && <small className="badge badge-subtle">{TASK_STATUS_LABELS[a.new_status] ?? a.new_status}</small>}
                      </div>
                      <small className="field-help">{new Date(a.occurred_at).toLocaleString('pt-BR')}</small>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}
        </div>
      )}
    </>
  );
}
