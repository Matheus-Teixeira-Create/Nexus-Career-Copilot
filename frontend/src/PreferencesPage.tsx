import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, endpoints } from './api';
import {
  PREFERENCE_CATEGORY_LABELS,
  PREFERENCE_SOURCE_LABELS,
  type CriteriaPriority,
  type UserPreferenceItem,
} from './domain';
import { PageHeader } from './pages';

const LIST_CATEGORIES = new Set([
  'skills', 'desired_companies', 'benefits', 'additional_preferences', 'company_culture', 'industry',
]);

function formatValue(value: unknown): string {
  if (Array.isArray(value)) return value.join(', ');
  if (value === null || value === undefined) return '';
  return String(value);
}

function labelFor(category: string): string {
  return PREFERENCE_CATEGORY_LABELS[category] ?? category;
}

export function PreferencesPage() {
  const [items, setItems] = useState<UserPreferenceItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editValue, setEditValue] = useState('');
  const [editPriority, setEditPriority] = useState<CriteriaPriority>('flexivel');
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function load() {
    setError('');
    try {
      const data = await endpoints.preferences();
      setItems(Array.isArray(data?.items) ? data.items : []);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar preferências.');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  function startEdit(item: UserPreferenceItem) {
    setEditingId(item.id);
    setEditValue(formatValue(item.value));
    setEditPriority(item.priority);
    setError('');
  }

  async function saveEdit(item: UserPreferenceItem) {
    setError('');
    setNotice('');
    const value = LIST_CATEGORIES.has(item.category)
      ? editValue.split(',').map((p) => p.trim()).filter(Boolean)
      : editValue.trim() || null;
    try {
      const updated = await endpoints.updatePreference(item.id, {
        value,
        priority: editPriority,
        status: 'ativo',
      });
      setItems((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      setEditingId(null);
      setNotice(`Preferência "${labelFor(item.category)}" atualizada.`);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível atualizar a preferência.');
    }
  }

  async function confirmSuggestion(item: UserPreferenceItem) {
    setError('');
    setNotice('');
    try {
      const updated = await endpoints.updatePreference(item.id, { status: 'ativo' });
      setItems((prev) => prev.map((p) => (p.id === updated.id ? updated : p)));
      setNotice(`Sugestão "${labelFor(item.category)}" confirmada.`);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível confirmar a sugestão.');
    }
  }

  async function removePreference(item: UserPreferenceItem) {
    setError('');
    setNotice('');
    try {
      await endpoints.deletePreference(item.id);
      setItems((prev) => prev.filter((p) => p.id !== item.id));
      setNotice(`Preferência "${labelFor(item.category)}" removida.`);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível remover a preferência.');
    }
  }

  async function syncToCriteria() {
    setSyncing(true);
    setError('');
    setNotice('');
    try {
      const res = await endpoints.syncPreferencesToCriteria();
      setNotice(
        res.synced_fields.length > 0
          ? `Critérios sincronizados: ${res.synced_fields.map(labelFor).join(', ')}.`
          : 'Nenhum critério novo para sincronizar.',
      );
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível sincronizar critérios.');
    } finally {
      setSyncing(false);
    }
  }

  const activeItems = items.filter((p) => p.status === 'ativo');
  const pendingItems = items.filter((p) => p.status === 'pendente_confirmacao');

  function renderCard(item: UserPreferenceItem, isPending = false) {
    const isEditing = editingId === item.id;
    return (
      <li key={item.id} className="criteria-chip-item">
        {isEditing ? (
          <div className="criteria-edit-row">
            <label>
              <span>{labelFor(item.category)}</span>
              <input value={editValue} onChange={(e) => setEditValue(e.target.value)} />
            </label>
            <select
              aria-label={`Prioridade de ${labelFor(item.category)}`}
              value={editPriority}
              onChange={(e) => setEditPriority(e.target.value as CriteriaPriority)}
            >
              <option value="obrigatorio">Obrigatório</option>
              <option value="flexivel">Flexível</option>
            </select>
            <button type="button" className="button button-small button-primary" onClick={() => void saveEdit(item)}>
              Salvar
            </button>
            <button type="button" className="button button-small button-quiet" onClick={() => setEditingId(null)}>
              Cancelar
            </button>
          </div>
        ) : (
          <div className="criteria-chip-content">
            <div>
              <strong>{labelFor(item.category)}:</strong>{' '}
              <span>{formatValue(item.value)}</span>
              <small className="badge badge-subtle">
                {item.priority === 'obrigatorio' ? 'Obrigatório' : 'Flexível'}
              </small>
              <small className="badge badge-subtle">
                {PREFERENCE_SOURCE_LABELS[item.source]}
              </small>
            </div>
            <div className="criteria-chip-actions">
              {isPending && (
                <button type="button" className="button button-small button-primary" onClick={() => void confirmSuggestion(item)}>
                  Confirmar
                </button>
              )}
              <button type="button" className="button button-small button-quiet" onClick={() => startEdit(item)}>
                Editar
              </button>
              <button type="button" className="button button-small button-quiet" onClick={() => void removePreference(item)}>
                {isPending ? 'Rejeitar' : 'Excluir'}
              </button>
            </div>
          </div>
        )}
      </li>
    );
  }

  return (
    <>
      <PageHeader
        eyebrow="MEMÓRIA DO USUÁRIO"
        title="Preferências memorizadas"
        description="Gerencie tudo o que o Nexus memorizou sobre você. Informações sugeridas pela IA só se tornam ativas após sua confirmação."
      >
        <Link className="button button-quiet" to="/assistente">Abrir assistente</Link>
        <button type="button" className="button button-primary" disabled={syncing} onClick={() => void syncToCriteria()}>
          {syncing ? 'Sincronizando…' : 'Sincronizar com critérios'}
        </button>
      </PageHeader>

      {error && <p className="error" role="alert">{error}</p>}
      {notice && <p className="notice" role="status" aria-live="polite">{notice}</p>}

      {loading ? (
        <section className="panel"><p className="muted">Carregando preferências…</p></section>
      ) : (
        <div className="stack">
          {pendingItems.length > 0 && (
            <section className="panel stack">
              <h2>Sugestões aguardando confirmação ({pendingItems.length})</h2>
              <ul className="criteria-chip-list">
                {pendingItems.map((item) => renderCard(item, true))}
              </ul>
            </section>
          )}

          <section className="panel stack">
            <h2>Preferências ativas ({activeItems.length})</h2>
            {activeItems.length === 0 ? (
              <p className="muted">
                Nenhuma preferência memorizada ainda. Converse com o{' '}
                <Link to="/assistente">Assistente Nexus</Link> para começar.
              </p>
            ) : (
              <ul className="criteria-chip-list">
                {activeItems.map((item) => renderCard(item, false))}
              </ul>
            )}
          </section>
        </div>
      )}
    </>
  );
}
