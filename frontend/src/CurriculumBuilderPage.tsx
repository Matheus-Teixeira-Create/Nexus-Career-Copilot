import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { ApiError, endpoints } from './api';
import type {
  CurriculumConversation,
  CurriculumConversationSummary,
  CurriculumDraft,
  CurriculumVersion,
} from './domain';
import { PageHeader } from './pages';
import { PageState } from './ui';

const MAX_MESSAGE_LENGTH = 2000;

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('pt-BR', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function emptyDraft(): CurriculumDraft {
  return {
    target_role: null,
    name: null,
    location: null,
    professional_summary: null,
    technical_skills: [],
    behavioral_skills: [],
    technologies: [],
    experiences: [],
    education: [],
    languages: [],
    projects: [],
    certifications: [],
    links: [],
    pending_items: [],
  };
}

export function CurriculumBuilderPage() {
  const [conversations, setConversations] = useState<CurriculumConversationSummary[]>([]);
  const [active, setActive] = useState<CurriculumConversation | null>(null);
  const [draft, setDraft] = useState<CurriculumDraft>(emptyDraft());
  const [versions, setVersions] = useState<CurriculumVersion[]>([]);
  const [targetRoleInput, setTargetRoleInput] = useState('');
  const [messageInput, setMessageInput] = useState('');
  const [skillsText, setSkillsText] = useState('');
  const [filenameInput, setFilenameInput] = useState('');
  const [targetDocId, setTargetDocId] = useState<string>('');
  const [confirmSaveOpen, setConfirmSaveOpen] = useState(false);

  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [savingDraft, setSavingDraft] = useState(false);
  const [savingVersion, setSavingVersion] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  const syncDraftFields = useCallback((conv: CurriculumConversation) => {
    setActive(conv);
    setDraft(conv.draft);
    setSkillsText(conv.draft.technical_skills.join(', '));
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError('');
    try {
      const [convRes, verRes] = await Promise.all([
        endpoints.curriculumConversations(),
        endpoints.curriculumVersions(),
      ]);
      const items = Array.isArray(convRes?.items) ? convRes.items : [];
      setConversations(items);
      setVersions(Array.isArray(verRes?.items) ? verRes.items : []);
      if (items.length > 0 && !active) {
        const first = await endpoints.curriculumConversation(items[0].id);
        syncDraftFields(first);
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Não foi possível carregar as conversas de currículo.',
      );
    } finally {
      setLoading(false);
    }
  }, [active, syncDraftFields]);

  useEffect(() => {
    void loadAll();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function openConversation(id: string) {
    setError('');
    setNotice('');
    setConfirmSaveOpen(false);
    try {
      const loaded = await endpoints.curriculumConversation(id);
      syncDraftFields(loaded);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Não foi possível abrir a conversa.');
    }
  }

  async function handleStartNew(event?: FormEvent) {
    if (event) event.preventDefault();
    setSending(true);
    setError('');
    setNotice('');
    setConfirmSaveOpen(false);
    try {
      const created = await endpoints.startCurriculumConversation({
        target_role: targetRoleInput.trim() || undefined,
      });
      syncDraftFields(created);
      setTargetRoleInput('');
      setConversations((prev) => [
        {
          id: created.id,
          title: created.title,
          version: created.version,
          target_role: created.draft.target_role,
          pending_count: created.draft.pending_items.length,
          messages_count: created.messages.length,
          updated_at: created.updated_at,
        },
        ...prev.filter((c) => c.id !== created.id),
      ]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Falha ao iniciar criação de currículo.');
    } finally {
      setSending(false);
    }
  }

  async function handleSendMessage(event: FormEvent) {
    event.preventDefault();
    const text = messageInput.trim();
    if (!text) return;
    setSending(true);
    setError('');
    setNotice('');
    try {
      const updated = active
        ? await endpoints.sendCurriculumMessage(active.id, {
            message: text,
            expected_version: active.version,
          })
        : await endpoints.startCurriculumConversation({
            target_role: targetRoleInput.trim() || undefined,
            message: text,
          });
      syncDraftFields(updated);
      setMessageInput('');
      setConversations((prev) => [
        {
          id: updated.id,
          title: updated.title,
          version: updated.version,
          target_role: updated.draft.target_role,
          pending_count: updated.draft.pending_items.length,
          messages_count: updated.messages.length,
          updated_at: updated.updated_at,
        },
        ...prev.filter((c) => c.id !== updated.id),
      ]);
      if (updated.ai_status === 'indisponivel') {
        setNotice(
          'Sua mensagem foi preservada. O provedor de IA está indisponível; você pode editar a prévia manualmente.',
        );
      } else if (updated.ai_status === 'cota_excedida') {
        setNotice(
          'Sua mensagem foi preservada. A cota diária de IA foi atingida; você pode editar a prévia manualmente.',
        );
      }
    } catch (err) {
      // Preserva o texto digitado pelo usuário em caso de falha.
      setError(
        err instanceof ApiError
          ? err.message
          : 'Não foi possível enviar a mensagem. Seu texto foi mantido.',
      );
    } finally {
      setSending(false);
    }
  }

  async function handleSaveDraftEdits(event: FormEvent) {
    event.preventDefault();
    if (!active) return;
    setSavingDraft(true);
    setError('');
    setNotice('');
    const parsedSkills = skillsText
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
    const nextDraft: CurriculumDraft = {
      ...draft,
      technical_skills: parsedSkills,
    };
    try {
      const updated = await endpoints.updateCurriculumDraft(active.id, {
        draft: nextDraft,
        expected_version: active.version,
      });
      syncDraftFields(updated);
      setNotice('Prévia estruturada atualizada.');
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Erro ao atualizar a prévia.');
    } finally {
      setSavingDraft(false);
    }
  }

  async function handleConfirmSaveVersion() {
    if (!active || savingVersion) return;
    setSavingVersion(true);
    setError('');
    setNotice('');
    try {
      const result = await endpoints.saveCurriculumVersion(active.id, {
        confirm: true,
        filename: filenameInput.trim() || undefined,
        target_document_id: targetDocId || null,
        expected_version: active.version,
      });
      setConfirmSaveOpen(false);
      setFilenameInput('');
      setNotice(
        `Versão v${result.version.version_number} (${result.filename}) salva com segurança no Document Center.`,
      );
      const [reloaded, verRes] = await Promise.all([
        endpoints.curriculumConversation(active.id),
        endpoints.curriculumVersions(),
      ]);
      syncDraftFields(reloaded);
      setVersions(Array.isArray(verRes?.items) ? verRes.items : []);
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : 'Não foi possível salvar a nova versão.',
      );
    } finally {
      setSavingVersion(false);
    }
  }

  if (loading) {
    return (
      <div className="page-shell">
        <PageHeader
          eyebrow="CRIAÇÃO DE CURRÍCULO"
          title="Currículo em conversa com a IA"
          description="Reutiliza seus dados do perfil profissional sem inventar experiências."
        />
        <PageState kind="loading" message="Carregando criador de currículo…" />
      </div>
    );
  }

  return (
    <div className="page-shell">
      <PageHeader
        eyebrow="CRIAÇÃO DE CURRÍCULO"
        title="Currículo em conversa com a IA"
        description="Reutilizamos apenas dados reais do seu perfil. Lacunas viram perguntas objetivas e nada é salvo sem sua confirmação."
      />

      {error && (
        <div className="alert alert-error" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="alert alert-success" role="status">
          {notice}
        </div>
      )}

      <div className="assistant-layout" style={{ display: 'grid', gridTemplateColumns: 'minmax(280px, 1.1fr) minmax(300px, 1fr)', gap: 18 }}>
        <section className="panel stack" aria-label="Conversa guiada de currículo">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <div>
              <p className="eyebrow">CONVERSA GUIADA</p>
              <h3>{active ? active.title : 'Iniciar novo currículo'}</h3>
            </div>
            <button
              type="button"
              className="button button-small button-primary"
              onClick={() => void handleStartNew()}
              disabled={sending}
            >
              Nova conversa do perfil
            </button>
          </div>

          {conversations.length > 0 && (
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {conversations.slice(0, 6).map((c) => (
                <button
                  key={c.id}
                  type="button"
                  className={`button button-small ${active?.id === c.id ? 'button-primary' : 'button-quiet'}`}
                  onClick={() => void openConversation(c.id)}
                >
                  {c.title} (v{c.version})
                </button>
              ))}
            </div>
          )}

          {!active && (
            <form onSubmit={handleStartNew} className="stack">
              <label className="field">
                <span>Cargo ou objetivo desejado (opcional)</span>
                <input
                  value={targetRoleInput}
                  onChange={(e) => setTargetRoleInput(e.target.value)}
                  placeholder="Ex.: Pessoa Desenvolvedora Backend Python"
                  maxLength={160}
                />
              </label>
              <button type="submit" className="button button-primary" disabled={sending}>
                {sending ? 'Preparando do perfil…' : 'Iniciar com dados do perfil'}
              </button>
            </form>
          )}

          {active && (
            <>
              <div
                className="stack"
                style={{
                  maxHeight: 340,
                  overflowY: 'auto',
                  padding: '8px 4px',
                  borderTop: '1px solid var(--border)',
                  borderBottom: '1px solid var(--border)',
                }}
              >
                {active.messages.map((msg, idx) => (
                  <div
                    key={`${msg.created_at}-${idx}`}
                    className={`message-bubble ${msg.role === 'user' ? 'message-user' : 'message-assistant'}`}
                  >
                    <span className="eyebrow">{msg.role === 'user' ? 'Você' : 'Nexus IA'}</span>
                    <p style={{ margin: '4px 0 0', whiteSpace: 'pre-wrap' }}>{msg.content}</p>
                  </div>
                ))}
              </div>

              {active.questions.length > 0 && (
                <div className="criteria-questions">
                  <p className="eyebrow">PERGUNTAS PARA COMPLETAR LACUNAS</p>
                  <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>
                    {active.questions.map((q, i) => (
                      <li key={`${q.field}-${i}`}>
                        <strong>{q.question}</strong>{' '}
                        <span className="muted">({q.reason})</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <form onSubmit={handleSendMessage} className="stack">
                <label className="field">
                  <span>Responder ou pedir ajuste no currículo</span>
                  <textarea
                    rows={3}
                    value={messageInput}
                    maxLength={MAX_MESSAGE_LENGTH}
                    onChange={(e) => setMessageInput(e.target.value)}
                    placeholder="Informe seu cargo-alvo, experiências reais ou resumo profissional…"
                  />
                </label>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <span className="muted" style={{ fontSize: 12 }}>
                    {active.ai_available ? 'AI Gateway ativo' : 'Modo local (sem provedor de IA)'}
                  </span>
                  <button
                    type="submit"
                    className="button button-primary"
                    disabled={sending || !messageInput.trim()}
                  >
                    {sending ? 'Processando…' : 'Enviar'}
                  </button>
                </div>
              </form>
            </>
          )}
        </section>

        <section className="panel stack" aria-label="Prévia editável e versões">
          <p className="eyebrow">PRÉVIA ESTRUTURADA E EDITÁVEL</p>
          {!active ? (
            <PageState
              kind="empty"
              message="Nenhuma conversa selecionada. Inicie uma nova conversa para carregar automaticamente seus dados do perfil profissional."
            />
          ) : (
            <>
              {draft.pending_items.length > 0 && (
                <div className="criteria-questions" role="status">
                  <strong>Lacunas identificadas ({draft.pending_items.length})</strong>
                  <ul style={{ margin: '6px 0 0', paddingLeft: 18 }}>
                    {draft.pending_items.map((item) => (
                      <li key={item}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}

              <form onSubmit={handleSaveDraftEdits} className="stack">
                <label className="field">
                  <span>Cargo / Objetivo</span>
                  <input
                    value={draft.target_role ?? ''}
                    onChange={(e) => setDraft({ ...draft, target_role: e.target.value || null })}
                    placeholder="Ex.: Engenheira de Software"
                  />
                </label>
                <label className="field">
                  <span>Nome completo</span>
                  <input
                    value={draft.name ?? ''}
                    onChange={(e) => setDraft({ ...draft, name: e.target.value || null })}
                    placeholder="Seu nome"
                  />
                </label>
                <label className="field">
                  <span>Localização</span>
                  <input
                    value={draft.location ?? ''}
                    onChange={(e) => setDraft({ ...draft, location: e.target.value || null })}
                    placeholder="Cidade, Estado"
                  />
                </label>
                <label className="field">
                  <span>Resumo profissional</span>
                  <textarea
                    rows={3}
                    value={draft.professional_summary ?? ''}
                    onChange={(e) =>
                      setDraft({ ...draft, professional_summary: e.target.value || null })
                    }
                    placeholder="Resumo baseado apenas em fatos reais"
                  />
                </label>
                <label className="field">
                  <span>Competências técnicas (separadas por vírgula)</span>
                  <input
                    value={skillsText}
                    onChange={(e) => setSkillsText(e.target.value)}
                    placeholder="Python, FastAPI, PostgreSQL"
                  />
                </label>

                <div className="muted" style={{ fontSize: 13 }}>
                  Experiências do perfil: {draft.experiences.length} · Formação: {draft.education.length} ·
                  Projetos: {draft.projects.length} · Certificações: {draft.certifications.length}
                </div>

                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                  <button type="submit" className="button button-quiet" disabled={savingDraft}>
                    {savingDraft ? 'Aplicando…' : 'Aplicar edições na prévia'}
                  </button>
                  <button
                    type="button"
                    className="button button-primary"
                    onClick={() => setConfirmSaveOpen((v) => !v)}
                  >
                    Salvar nova versão no Document Center
                  </button>
                </div>
              </form>

              {confirmSaveOpen && (
                <div className="criteria-questions stack" role="dialog" aria-label="Confirmar nova versão">
                  <strong>Confirmar criação de nova versão</strong>
                  <p className="muted" style={{ margin: 0 }}>
                    Nenhuma versão anterior é sobrescrita silenciosamente. Um novo arquivo DOCX será
                    gravado na sua área privada do Document Center.
                  </p>
                  <label className="field">
                    <span>Nome do arquivo (opcional)</span>
                    <input
                      value={filenameInput}
                      onChange={(e) => setFilenameInput(e.target.value)}
                      placeholder="Ex.: curriculo-backend-v1.docx"
                    />
                  </label>
                  {versions.length > 0 && (
                    <label className="field">
                      <span>Vincular como nova revisão de documento existente (opcional)</span>
                      <select
                        value={targetDocId}
                        onChange={(e) => setTargetDocId(e.target.value)}
                      >
                        <option value="">Criar novo documento no Document Center</option>
                        {versions.map((v) => (
                          <option key={v.id} value={v.document_id}>
                            {v.filename} (v{v.version_number})
                          </option>
                        ))}
                      </select>
                    </label>
                  )}
                  <div style={{ display: 'flex', gap: 8 }}>
                    <button
                      type="button"
                      className="button button-primary"
                      disabled={savingVersion}
                      onClick={() => void handleConfirmSaveVersion()}
                    >
                      {savingVersion ? 'Salvando…' : 'Confirmar e salvar versão'}
                    </button>
                    <button
                      type="button"
                      className="button button-quiet"
                      onClick={() => setConfirmSaveOpen(false)}
                    >
                      Cancelar
                    </button>
                  </div>
                </div>
              )}
            </>
          )}

          <div className="stack" style={{ marginTop: 12 }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
              <p className="eyebrow" style={{ margin: 0 }}>HISTÓRICO DE VERSÕES</p>
              <Link className="button button-small button-quiet" to="/documentos">
                Ir para Document Center
              </Link>
            </div>
            {versions.length === 0 ? (
              <p className="muted" style={{ margin: 0 }}>
                Nenhuma versão salva ainda.
              </p>
            ) : (
              <ul style={{ margin: 0, paddingLeft: 18 }}>
                {versions.map((ver) => (
                  <li key={ver.id}>
                    <strong>v{ver.version_number}</strong> — {ver.filename}{' '}
                    {ver.target_role ? `(${ver.target_role})` : ''} ·{' '}
                    <span className="muted">{formatDate(ver.created_at)}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
