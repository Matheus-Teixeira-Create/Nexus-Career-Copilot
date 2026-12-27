import { useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, endpoints } from './api';
import {
  PREFERENCE_CATEGORY_LABELS,
  type AssistantConversation,
  type AssistantConversationSummary,
  type UnderstandingSummary,
} from './domain';
import { PageHeader } from './pages';

const MAX_MESSAGE_LENGTH = 2000;

function labelFor(category: string): string {
  return PREFERENCE_CATEGORY_LABELS[category] ?? category;
}

export function AssistantPage() {
  const [conversations, setConversations] = useState<AssistantConversationSummary[]>([]);
  const [active, setActive] = useState<AssistantConversation | null>(null);
  const [summary, setSummary] = useState<UnderstandingSummary | null>(null);
  const [input, setInput] = useState('');
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function refreshMemory() {
    try {
      const data = await endpoints.preferences();
      setSummary(data.summary);
    } catch {
      // Silencioso se a memória não estiver disponível.
    }
  }

  useEffect(() => {
    let alive = true;
    Promise.all([
      endpoints.assistantConversations().catch(() => ({ items: [] })),
      endpoints.preferences().catch(() => null),
    ])
      .then(([convRes, prefRes]) => {
        if (!alive) return;
        setConversations(Array.isArray(convRes?.items) ? convRes.items : []);
        if (prefRes?.summary) setSummary(prefRes.summary);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => { alive = false; };
  }, []);

  async function openConversation(id: string) {
    setError('');
    setNotice('');
    try {
      const loaded = await endpoints.assistantConversation(id);
      setActive(loaded);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível abrir a conversa.');
    }
  }

  function startNew() {
    setActive(null);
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
        ? await endpoints.sendAssistantMessage(active.id, text)
        : await endpoints.startAssistantConversation({ message: text });
      setActive(updated);
      setInput('');
      setConversations((prev) => {
        const entry: AssistantConversationSummary = {
          id: updated.id,
          title: updated.title,
          version: updated.version,
          messages_count: updated.messages.length,
          detected_intent: updated.detected_intent,
          updated_at: updated.updated_at,
        };
        return [entry, ...prev.filter((c) => c.id !== updated.id)];
      });
      await refreshMemory();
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

  async function handleDelete(id: string) {
    setError('');
    try {
      await endpoints.deleteAssistantConversation(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (active?.id === id) startNew();
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível excluir a conversa.');
    }
  }

  return (
    <>
      <PageHeader
        eyebrow="ASSISTENTE CENTRAL"
        title="Assistente Nexus"
        description="Converse naturalmente para definir preferências, objetivos e critérios. O Nexus memoriza o que importa e evita perguntar o que já sabe."
      >
        <Link className="button button-quiet" to="/preferencias">Gerenciar preferências</Link>
        <Link className="button button-quiet" to="/criterios">Critérios de busca</Link>
      </PageHeader>

      <div className="assistant-layout">
        <section className="panel stack assistant-chat-panel" aria-label="Central de conversas">
          {!loading && conversations.length > 0 && (
            <div className="criteria-sessions-bar">
              <span className="field-help">Histórico:</span>
              {conversations.slice(0, 6).map((item) => (
                <span key={item.id} className="criteria-session-pill">
                  <button
                    type="button"
                    className={`button button-small ${active?.id === item.id ? 'button-primary' : 'button-quiet'}`}
                    onClick={() => void openConversation(item.id)}
                  >
                    {item.title}
                  </button>
                  <button
                    type="button"
                    className="button button-small button-quiet"
                    aria-label={`Excluir conversa ${item.title}`}
                    onClick={() => void handleDelete(item.id)}
                  >
                    ×
                  </button>
                </span>
              ))}
              <button type="button" className="button button-small button-quiet" onClick={startNew}>
                + Nova conversa
              </button>
            </div>
          )}

          {error && <p className="error" role="alert">{error}</p>}
          {notice && <p className="notice" role="status" aria-live="polite">{notice}</p>}

          <div className="criteria-messages assistant-messages" aria-live="polite">
            {(!active || active.messages.length === 0) ? (
              <p className="muted">
                Conte o que você procura profissionalmente, preferências de empresa, cultura,
                modalidade ou objetivos de carreira.
              </p>
            ) : (
              active.messages.map((msg) => (
                <div key={msg.id} className={`criteria-bubble criteria-bubble--${msg.role}`}>
                  <small>
                    {msg.role === 'user' ? 'Você' : 'Nexus'}
                    {msg.intent && ` · ${msg.intent}`}
                  </small>
                  <p>{msg.content}</p>
                </div>
              ))
            )}
          </div>

          <form className="criteria-composer" onSubmit={handleSend}>
            <label className="visually-hidden" htmlFor="assistant-chat-input">
              Enviar mensagem para o assistente Nexus
            </label>
            <textarea
              id="assistant-chat-input"
              rows={3}
              maxLength={MAX_MESSAGE_LENGTH}
              placeholder="Ex.: Estou buscando transição para backend sênior remoto, priorizando cultura de autonomia e empresas de tecnologia financeira."
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={sending}
            />
            <div className="criteria-composer-footer">
              <span className="field-help">{input.length}/{MAX_MESSAGE_LENGTH}</span>
              <button type="submit" className="button button-primary" disabled={sending || !input.trim()}>
                {sending ? 'Processando…' : 'Enviar mensagem'}
              </button>
            </div>
          </form>

          {active && active.contradictions.length > 0 && (
            <div className="criteria-alert" role="alert">
              <strong>Contradições detectadas</strong>
              <ul>
                {active.contradictions.map((c, idx) => (
                  <li key={`${c.category}-${idx}`}>{c.message}</li>
                ))}
              </ul>
            </div>
          )}

          {active && active.questions.length > 0 && (
            <div className="criteria-questions">
              <strong>Perguntas para esclarecer</strong>
              <ul>
                {active.questions.map((q, idx) => (
                  <li key={`${q.category}-${idx}`}>
                    <span>{q.question}</span>
                    <button
                      type="button"
                      className="button button-small button-quiet"
                      onClick={() => setInput(`${labelFor(q.category)}: `)}
                    >
                      Responder
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>

        <aside className="panel stack assistant-summary-panel" aria-label="Resumo do entendimento">
          <h2>O que o Nexus entendeu</h2>
          {active?.summary && <p className="muted">{active.summary}</p>}
          {!summary ? (
            <p className="muted">Suas preferências memorizadas aparecerão aqui.</p>
          ) : (
            <>
              <div>
                <h3>Obrigatórias ({summary.mandatory.length})</h3>
                {summary.mandatory.length === 0 ? (
                  <p className="field-help">Nenhuma restrição obrigatória definida.</p>
                ) : (
                  <ul className="pref-mini-list">
                    {summary.mandatory.map((p) => (
                      <li key={p.id}>
                        <strong>{labelFor(p.category)}:</strong>{' '}
                        {Array.isArray(p.value) ? p.value.join(', ') : String(p.value ?? '')}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              <div>
                <h3>Flexíveis ({summary.flexible.length})</h3>
                {summary.flexible.length === 0 ? (
                  <p className="field-help">Nenhuma preferência flexível registrada.</p>
                ) : (
                  <ul className="pref-mini-list">
                    {summary.flexible.map((p) => (
                      <li key={p.id}>
                        <strong>{labelFor(p.category)}:</strong>{' '}
                        {Array.isArray(p.value) ? p.value.join(', ') : String(p.value ?? '')}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
              {summary.pending_confirmation.length > 0 && (
                <div className="criteria-alert">
                  <strong>Sugestões não confirmadas ({summary.pending_confirmation.length})</strong>
                  <p className="field-help">
                    Revise em <Link to="/preferencias">Preferências</Link> para confirmar ou rejeitar.
                  </p>
                </div>
              )}
              {summary.profile_reused_categories.length > 0 && (
                <p className="field-help">
                  Reaproveitado do perfil: {summary.profile_reused_categories.map(labelFor).join(', ')}.
                </p>
              )}
            </>
          )}
        </aside>
      </div>
    </>
  );
}
