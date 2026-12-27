import { useEffect, useState, type FormEvent } from 'react';
import { ApiError, endpoints } from './api';
import {
  CRITERIA_FIELD_LABELS,
  CRITERIA_SESSION_STATUS_LABELS,
  type Criteria,
  type CriteriaConversationSession,
  type CriteriaConversationSummary,
  type CriteriaPriority,
  type CriterionItem,
  type SearchResult,
} from './domain';

const LIST_FIELDS = new Set(['skills', 'desired_companies', 'benefits', 'additional_preferences']);
const MAX_MESSAGE_LENGTH = 2000;

function formatValue(value: unknown): string {
  if (Array.isArray(value)) return value.join(', ');
  if (value === null || value === undefined) return '';
  return String(value);
}

function fieldLabel(key: string): string {
  return CRITERIA_FIELD_LABELS[key] ?? key;
}

export function CriteriaConversation({
  onCriteriaConfirmed,
}: {
  onCriteriaConfirmed?: (criteria: Criteria) => void;
}) {
  const [summaries, setSummaries] = useState<CriteriaConversationSummary[]>([]);
  const [active, setActive] = useState<CriteriaConversationSession | null>(null);
  const [input, setInput] = useState('');
  const [loadingList, setLoadingList] = useState(true);
  const [sending, setSending] = useState(false);
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [editValue, setEditValue] = useState('');
  const [editPriority, setEditPriority] = useState<CriteriaPriority>('flexivel');
  const [confirming, setConfirming] = useState(false);
  const [searching, setSearching] = useState(false);
  const [searchResult, setSearchResult] = useState<SearchResult | null>(null);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    let alive = true;
    const request = endpoints.criteriaConversations?.();
    if (!request) {
      setLoadingList(false);
      return () => { alive = false; };
    }
    request
      .then((data) => {
        if (!alive) return;
        setSummaries(Array.isArray(data?.items) ? data.items : []);
      })
      .catch(() => {
        // Silencioso no carregamento inicial caso o serviço ainda não tenha conversas.
      })
      .finally(() => {
        if (alive) setLoadingList(false);
      });
    return () => { alive = false; };
  }, []);

  async function openSession(sessionId: string) {
    setError('');
    setNotice('');
    setSearchResult(null);
    try {
      const loaded = await endpoints.criteriaConversation(sessionId);
      setActive(loaded);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível abrir a conversa.');
    }
  }

  function startNewDraft() {
    setActive(null);
    setSearchResult(null);
    setEditingKey(null);
    setError('');
    setNotice('');
  }

  async function handleSend(event: FormEvent) {
    event.preventDefault();
    const text = input.trim();
    if (!text) return;
    setSending(true);
    setError('');
    setNotice('');
    try {
      const updated = active
        ? await endpoints.sendCriteriaMessage(active.id, text)
        : await endpoints.startCriteriaConversation({ message: text });
      setActive(updated);
      setInput('');
      setSummaries((prev) => {
        const entry: CriteriaConversationSummary = {
          id: updated.id,
          title: updated.title,
          status: updated.status,
          version: updated.version,
          messages_count: updated.messages.length,
          mandatory_count: Object.keys(updated.draft.mandatory).length,
          flexible_count: Object.keys(updated.draft.flexible).length,
          updated_at: updated.updated_at,
          confirmed_at: updated.confirmed_at,
        };
        return [entry, ...prev.filter((item) => item.id !== updated.id)];
      });
      if (updated.ai_status === 'indisponivel') {
        setNotice('Mensagem salva. O serviço de IA está indisponível no momento.');
      } else if (updated.ai_status === 'cota_excedida') {
        setNotice('Mensagem salva. A cota diária de IA foi atingida.');
      }
    } catch (cause) {
      // Preserva o texto digitado em caso de falha.
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível enviar a mensagem.');
    } finally {
      setSending(false);
    }
  }

  function beginEdit(item: CriterionItem) {
    setEditingKey(item.key);
    setEditValue(formatValue(item.value));
    setEditPriority(item.priority);
    setError('');
  }

  async function saveEdit(item: CriterionItem) {
    if (!active) return;
    setError('');
    setNotice('');
    const parsedValue = LIST_FIELDS.has(item.key)
      ? editValue.split(',').map((part) => part.trim()).filter(Boolean)
      : editValue.trim() || null;
    try {
      const updated = await endpoints.editConversationCriterion(active.id, {
        key: item.key,
        value: parsedValue,
        priority: editPriority,
        negated: item.negated,
      });
      setActive(updated);
      setEditingKey(null);
      setNotice(`Critério "${fieldLabel(item.key)}" atualizado. Confirme para salvar.`);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível editar o critério.');
    }
  }

  async function togglePriority(item: CriterionItem) {
    if (!active) return;
    setError('');
    const nextPriority: CriteriaPriority =
      item.priority === 'obrigatorio' ? 'flexivel' : 'obrigatorio';
    try {
      const updated = await endpoints.editConversationCriterion(active.id, {
        key: item.key,
        value: item.value,
        priority: nextPriority,
        negated: item.negated,
      });
      setActive(updated);
      setNotice(`"${fieldLabel(item.key)}" movido para ${nextPriority === 'obrigatorio' ? 'obrigatório' : 'flexível'}.`);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível alterar a prioridade.');
    }
  }

  async function removeItem(item: CriterionItem) {
    if (!active) return;
    setError('');
    try {
      const updated = await endpoints.editConversationCriterion(active.id, {
        key: item.key,
        value: null,
        priority: item.priority,
        negated: item.negated,
        remove: true,
      });
      setActive(updated);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível remover o critério.');
    }
  }

  async function handleConfirm() {
    if (!active) return;
    setConfirming(true);
    setError('');
    setNotice('');
    try {
      const result = await endpoints.confirmConversationCriteria(active.id);
      setActive(result.session);
      setNotice('Critérios confirmados e salvos com sucesso.');
      onCriteriaConfirmed?.(result.saved_criteria);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível confirmar os critérios.');
    } finally {
      setConfirming(false);
    }
  }

  async function handleSearch() {
    if (!active) return;
    setSearching(true);
    setError('');
    setNotice('');
    try {
      const res = await endpoints.searchWithConversationCriteria(active.id);
      setSearchResult(res.search);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível executar a busca.');
    } finally {
      setSearching(false);
    }
  }

  async function handleDelete(sessionId: string) {
    setError('');
    try {
      await endpoints.deleteCriteriaConversation(sessionId);
      setSummaries((prev) => prev.filter((item) => item.id !== sessionId));
      if (active?.id === sessionId) startNewDraft();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível excluir a conversa.');
    }
  }

  const mandatoryItems = active?.draft.items.filter((i) => i.priority === 'obrigatorio' && !i.negated) ?? [];
  const flexibleItems = active?.draft.items.filter((i) => i.priority === 'flexivel' && !i.negated) ?? [];
  const negatedItems = active?.draft.items.filter((i) => i.negated) ?? [];

  function renderItem(item: CriterionItem) {
    const isEditing = editingKey === item.key;
    return (
      <li key={`${item.key}-${item.negated ? 'neg' : 'pos'}-${item.priority}`} className="criteria-chip-item">
        {isEditing ? (
          <div className="criteria-edit-row">
            <label>
              <span>{fieldLabel(item.key)}</span>
              <input value={editValue} onChange={(e) => setEditValue(e.target.value)} />
            </label>
            <select
              aria-label={`Prioridade de ${fieldLabel(item.key)}`}
              value={editPriority}
              onChange={(e) => setEditPriority(e.target.value as CriteriaPriority)}
            >
              <option value="obrigatorio">Obrigatório</option>
              <option value="flexivel">Flexível</option>
            </select>
            <button type="button" className="button button-small button-primary" onClick={() => void saveEdit(item)}>
              Salvar
            </button>
            <button type="button" className="button button-small button-quiet" onClick={() => setEditingKey(null)}>
              Cancelar
            </button>
          </div>
        ) : (
          <div className="criteria-chip-content">
            <div>
              <strong>{fieldLabel(item.key)}:</strong>{' '}
              <span>{formatValue(item.value)}</span>
              {item.source === 'perfil' && <small className="badge badge-subtle">perfil</small>}
            </div>
            <div className="criteria-chip-actions">
              <button type="button" className="button button-small button-quiet" onClick={() => beginEdit(item)}>
                Editar
              </button>
              {!item.negated && (
                <button type="button" className="button button-small button-quiet" onClick={() => void togglePriority(item)}>
                  {item.priority === 'obrigatorio' ? 'Tornar flexível' : 'Tornar obrigatório'}
                </button>
              )}
              <button type="button" className="button button-small button-quiet" onClick={() => void removeItem(item)}>
                Remover
              </button>
            </div>
          </div>
        )}
      </li>
    );
  }

  return (
    <section className="panel stack criteria-chat-panel" aria-label="Busca inteligente por conversa">
      <div className="form-section-title">
        <span>IA</span>
        <div>
          <h2>Descreva o que você procura</h2>
          <p>Converse naturalmente com o Nexus. Ele separa requisitos obrigatórios de preferências flexíveis para sua revisão antes de salvar.</p>
        </div>
        {active && (
          <span className={`badge ${active.status === 'confirmado' ? 'badge-success' : 'badge-warning'}`}>
            {CRITERIA_SESSION_STATUS_LABELS[active.status]}
          </span>
        )}
      </div>

      {!loadingList && summaries.length > 0 && (
        <div className="criteria-sessions-bar">
          <span className="field-help">Conversas salvas:</span>
          {summaries.slice(0, 6).map((item) => (
            <span key={item.id} className="criteria-session-pill">
              <button
                type="button"
                className={`button button-small ${active?.id === item.id ? 'button-primary' : 'button-quiet'}`}
                onClick={() => void openSession(item.id)}
              >
                {item.title || 'Conversa sem título'}
              </button>
              <button
                type="button"
                className="button button-small button-quiet"
                aria-label={`Excluir conversa ${item.title || 'sem título'}`}
                onClick={() => void handleDelete(item.id)}
              >
                ×
              </button>
            </span>
          ))}
          <button type="button" className="button button-small button-quiet" onClick={startNewDraft}>
            + Nova conversa
          </button>
        </div>
      )}

      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status" aria-live="polite">{notice}</p>}

      {active && active.messages.length > 0 && (
        <div className="criteria-messages" aria-live="polite">
          {active.messages.map((msg) => (
            <div key={msg.id} className={`criteria-bubble criteria-bubble--${msg.role}`}>
              <small>{msg.role === 'user' ? 'Você' : 'Nexus'}</small>
              <p>{msg.content}</p>
            </div>
          ))}
        </div>
      )}

      <form className="criteria-composer" onSubmit={handleSend}>
        <label className="visually-hidden" htmlFor="criteria-chat-input">
          Descreva a vaga desejada
        </label>
        <textarea
          id="criteria-chat-input"
          rows={3}
          maxLength={MAX_MESSAGE_LENGTH}
          placeholder="Ex.: Busco vaga sênior de Python backend, somente remoto, salário mínimo de R$ 15.000, preferencialmente em fintechs com plano de saúde."
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={sending}
        />
        <div className="criteria-composer-footer">
          <span className="field-help">{input.length}/{MAX_MESSAGE_LENGTH}</span>
          <button type="submit" className="button button-primary" disabled={sending || !input.trim()}>
            {sending ? 'Interpretando…' : active ? 'Enviar mensagem' : 'Interpretar critérios'}
          </button>
        </div>
      </form>

      {active && active.draft.contradictions.length > 0 && (
        <div className="criteria-alert" role="alert">
          <strong>Contradições detectadas</strong>
          <ul>
            {active.draft.contradictions.map((c, idx) => (
              <li key={`${c.field}-${idx}`}>{c.message}</li>
            ))}
          </ul>
        </div>
      )}

      {active && active.draft.clarification_questions.length > 0 && (
        <div className="criteria-questions">
          <strong>Perguntas para esclarecer</strong>
          <ul>
            {active.draft.clarification_questions.map((q, idx) => (
              <li key={`${q.field}-${idx}`}>
                <span>{q.question}</span>
                <button
                  type="button"
                  className="button button-small button-quiet"
                  onClick={() => setInput(`${fieldLabel(q.field)}: `)}
                >
                  Responder
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {active && active.draft.profile_reused_fields.length > 0 && (
        <p className="field-help">
          Reaproveitado do seu perfil: {active.draft.profile_reused_fields.map(fieldLabel).join(', ')}.
        </p>
      )}

      {active && active.draft.items.length > 0 && (
        <div className="criteria-review-grid">
          <div className="criteria-group">
            <h3>Obrigatórios ({mandatoryItems.length})</h3>
            <p className="field-help">Filtros eliminatórios na busca.</p>
            {mandatoryItems.length === 0 ? (
              <p className="muted">Nenhum critério obrigatório definido.</p>
            ) : (
              <ul className="criteria-chip-list">{mandatoryItems.map(renderItem)}</ul>
            )}
          </div>

          <div className="criteria-group">
            <h3>Flexíveis ({flexibleItems.length})</h3>
            <p className="field-help">Ajudam a priorizar sem eliminar vagas.</p>
            {flexibleItems.length === 0 ? (
              <p className="muted">Nenhuma preferência flexível definida.</p>
            ) : (
              <ul className="criteria-chip-list">{flexibleItems.map(renderItem)}</ul>
            )}
          </div>

          {negatedItems.length > 0 && (
            <div className="criteria-group">
              <h3>Exclusões explícitas ({negatedItems.length})</h3>
              <ul className="criteria-chip-list">{negatedItems.map(renderItem)}</ul>
            </div>
          )}
        </div>
      )}

      {active && (
        <div className="criteria-confirm-bar">
          <button
            type="button"
            className="button button-primary"
            disabled={confirming || active.draft.items.length === 0}
            onClick={() => void handleConfirm()}
          >
            {confirming ? 'Confirmando…' : 'Confirmar e salvar critérios'}
          </button>
          <button
            type="button"
            className="button button-quiet"
            disabled={searching || active.status !== 'confirmado'}
            onClick={() => void handleSearch()}
          >
            {searching ? 'Buscando vagas…' : 'Buscar com critérios confirmados'}
          </button>
        </div>
      )}

      {searchResult && (
        <div className="criteria-search-feedback" role="status" aria-live="polite">
          <strong>{searchResult.message}</strong>
          {searchResult.status !== 'nenhum_provedor_configurado' && (
            <p className="muted">{searchResult.items.length} vaga(s) encontrada(s).</p>
          )}
        </div>
      )}
    </section>
  );
}
