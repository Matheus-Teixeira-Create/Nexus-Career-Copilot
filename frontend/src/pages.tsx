import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { CriteriaConversation } from './CriteriaConversation';

import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';

import { ApiError, endpoints } from './api';

import { activityLabel, MISSING_LABELS, STATUS_LABELS, TRANSITIONS, type NexusActivity, type Application, type ApplicationItem, type Criteria, type Draft, type Profile, type User, type SavedJob, type SearchResult, type Vacancy } from './domain';

import { useDashboardPolling } from './polling';
import { useAuth } from './auth';


import { AnimatedNumber, PageState, Reveal, TiltCard, useRelativeTime } from './ui';



const emptyProfile: Profile = { name: null, professional_summary: null, location: null, technical_skills: [], behavioral_skills: [], technologies: [], education: [], experience: [], languages: [], projects: [], courses_certifications: [], links: [] };

const emptyCriteria: Criteria = { professional_area: null, desired_title: null, work_mode: null, location: null, seniority: null, salary_min: null, salary_max: null, skills: [] };



export function PageHeader({ eyebrow, title, description, children }: { eyebrow: string; title: string; description: string; children?: ReactNode }) {

  return <header className="page-header"><div><p className="eyebrow">{eyebrow}</p><h1>{title}</h1><p className="muted page-description">{description}</p></div>{children && <div className="page-actions">{children}</div>}</header>;

}



function retryButton(onClick: () => void) { return <button className="button button-quiet" onClick={onClick}>Tentar novamente</button>; }



function DashboardGlobe() {
  const { loginTransition } = useAuth();
  return <div className="dashboard-globe" aria-hidden="true">
    {!loginTransition && <iframe src="/assets/globo-3d-login.html" title="" sandbox="allow-scripts" tabIndex={-1} />}
  </div>;
}

export function DashboardPage() {

  const { user } = useAuth();

  const { data, loading, error, updatedAt } = useDashboardPolling();

  const relativeUpdated = useRelativeTime(updatedAt ? new Date(updatedAt).toISOString() : null);

  if (loading && !data) return <>
    <PageHeader eyebrow="VISÃO GERAL" title="Seu painel" description="Carregando seu espaço de trabalho."/>
    <section className="readiness readiness-loading panel"><DashboardGlobe/><div className="readiness-copy"><p className="eyebrow">STATUS DO NEXUS</p><h2>Conectando ao seu espaço</h2><p>Carregando o estado do Nexus…</p></div></section>
  </>;
  if (!data) return <>
    <PageHeader eyebrow="VISÃO GERAL" title="Seu painel" description="Acompanhe o que está acontecendo."/>
    <section className="readiness readiness-loading panel"><DashboardGlobe/><div className="readiness-copy"><p className="eyebrow">STATUS DO NEXUS</p><h2>Estado indisponível</h2><p>Não foi possível consultar o Nexus agora.</p></div></section>
    <PageState kind="error" message={error || 'Não foi possível carregar o painel.'} action={retryButton(() => window.location.reload())}/>
  </>;
  const status = data.status;

  const metrics = [

    { label: 'Vagas salvas', value: status.saved_vacancies_count, color: 'green' },

    { label: 'Rascunhos', value: status.drafts_count, color: 'violet' },

    { label: 'Candidaturas ativas', value: status.active_applications_count, color: 'blue' },

  ];

  return <>

    <PageHeader eyebrow="VISÃO GERAL" title={`Olá, ${user?.display_name || user?.full_name || 'usuário'}`} description="Um olhar claro sobre seu próximo movimento."><span className="updated-label">Atualizado {relativeUpdated}</span></PageHeader>

    {error && <p className="inline-error" role="status">{error} Os dados exibidos são da última atualização concluída.</p>}

    <NexusTicker activities={data.activities}/>

    <Reveal className="readiness panel">

      <DashboardGlobe/>

      <div className="readiness-copy"><p className="eyebrow">ESTADO DO NEXUS</p>

        <h2>{status.providers_enabled_count === 0 ? 'Nexus em espera' : status.missing_codes.length ? 'Quase pronto para começar' : 'Tudo pronto para buscar'}</h2>

        <p>{status.providers_enabled_count === 0 ? 'Nexus em espera: nenhum provedor de vagas configurado.' : 'O Nexus usa somente as fontes autorizadas configuradas na API.'}</p>

        {!!status.missing_codes.length && <ul className="missing-list">{status.missing_codes.map((code) => <li key={code}>{MISSING_LABELS[code] ?? 'Há uma etapa de configuração pendente'}</li>)}</ul>}

      </div>

      <div className="readiness-meta"><span className="mini-label">ÚLTIMA ATIVIDADE</span><strong>{status.last_activity_at ? new Date(status.last_activity_at).toLocaleString('pt-BR') : 'Ainda não há atividades'}</strong></div>

    </Reveal>

    <section className="metric-grid" aria-label="Resumo da conta">

      {metrics.map((metric, index) => <Reveal key={metric.label} style={{ animationDelay: `${index * 80}ms` }}><TiltCard className={`metric panel metric-${metric.color}`}><span className="metric-index">0{index + 1}</span><span className="metric-label">{metric.label}</span><strong className="metric-value"><AnimatedNumber value={metric.value}/></strong><span className="metric-foot">Total na sua conta</span></TiltCard></Reveal>)}

    </section>

    <div className="section-heading"><div><p className="eyebrow">REGISTRO RECENTE</p><h2>Atividade do Nexus</h2></div><Link className="text-link" to="/atividades">Ver todas <span aria-hidden="true">↗</span></Link></div>

    {data.activities.length ? <ActivityList items={data.activities.slice(0, 5)}/> : <PageState kind="empty" message="Nenhuma atividade registrada até agora."/>}

  </>;

}



function NexusTicker({ activities }: { activities: NexusActivity[] }) {

  const labels = activities.map((item) => activityLabel(item));

  return <div className="ticker panel"><span className="ticker-mark" aria-hidden="true">◌</span><span className="visually-hidden">Atividades recentes: {labels.length ? labels.join('. ') : 'ainda não há atividades registradas.'}</span><div className="ticker-window" aria-hidden="true">{labels.length ? <div className="ticker-track">{[...labels, ...labels].map((label, index) => <span key={`${label}-${index}`}><i/> {label}</span>)}</div> : <p>As atividades do Nexus aparecerão aqui quando forem registradas.</p>}</div></div>;

}



export function ActivityList({ items }: { items: NexusActivity[] }) {

  return <div className="activity-list">{items.map((item, index) => <Reveal className="activity-row panel" key={item.id}><span className={`activity-dot dot-${item.result}`} aria-hidden="true"/><div className="activity-text"><strong>{activityLabel(item)}</strong><span>{item.items_count === null ? 'Sem itens informados' : `${item.items_count} ${item.items_count === 1 ? 'item' : 'itens'}`}</span></div><time dateTime={item.occurred_at}>{new Date(item.occurred_at).toLocaleString('pt-BR')}</time><span className="activity-number">{String(index + 1).padStart(2, '0')}</span></Reveal>)}</div>;

}



export function ProfilePage() {

  const [profile, setProfile] = useState<Profile>(emptyProfile);

  const [exists, setExists] = useState(true);

  const [loading, setLoading] = useState(true);

  const [error, setError] = useState('');

  const [loadFailed, setLoadFailed] = useState(false);

  const [notice, setNotice] = useState('');

  const [saving, setSaving] = useState(false);

  const [reloadKey, setReloadKey] = useState(0);
  const [busy, setBusy] = useState(false);
  const [linkedProviders, setLinkedProviders] = useState<string[]>([]);
  const [availableProviders, setAvailableProviders] = useState<string[]>([]);
  const [hasPassword, setHasPassword] = useState(false);
  const [unlinking, setUnlinking] = useState<string | null>(null);

  const [account, setAccount] = useState<User | null>(null);
  const [accountLoading, setAccountLoading] = useState(true);
  const [accountError, setAccountError] = useState('');

  const [deleteMethod, setDeleteMethod] = useState<'senha' | 'email' | null>(null);
  const [deletePassword, setDeletePassword] = useState('');
  const [deleteError, setDeleteError] = useState('');
  const [deleteNotice, setDeleteNotice] = useState('');

  useEffect(() => {

    let alive = true;

    endpoints.profile().then((value) => { if (alive) { setProfile(value); setExists(true); setError(''); setLoadFailed(false); } }).catch((cause: unknown) => {

      if (!alive) return;

      if (cause instanceof ApiError && cause.status === 404) { setProfile(emptyProfile); setExists(false); setError(''); setLoadFailed(false); }

      else { setError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar seu perfil.'); setLoadFailed(true); }

    }).finally(() => { if (alive) setLoading(false); });

    return () => { alive = false; };

  }, [reloadKey]);

  useEffect(() => {

    let alive = true;

    endpoints.user().then((value) => { if (alive) { setAccount(value); setLinkedProviders(value.linked_providers); setHasPassword(value.has_password); setAccountError(''); } }).catch((cause: unknown) => {

      if (!alive) return;

      setAccountError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar os dados da sua conta.');

    }).finally(() => { if (alive) setAccountLoading(false); });

    return () => { alive = false; };

  }, [reloadKey]);

  useEffect(() => {
    let alive = true;
    endpoints.oauthProviders().then((providers: unknown) => {
      if (alive) setAvailableProviders(Array.isArray(providers) ? (providers as string[]) : []);
    }).catch(() => { if (alive) setAvailableProviders([]); });
    return () => { alive = false; };
  }, [reloadKey]);

  async function save(event: FormEvent) {

    event.preventDefault(); setSaving(true); setNotice(''); setError('');

    try {

      const basics = { name: profile.name, professional_summary: profile.professional_summary, location: profile.location, technical_skills: profile.technical_skills, behavioral_skills: profile.behavioral_skills, technologies: profile.technologies };

      setProfile(await endpoints.saveProfile(basics, exists)); setExists(true); setNotice('Salvo com sucesso.');

    }

    catch (cause) {

      if (cause instanceof ApiError && cause.status === 409) { setError(`${cause.message} Seus dados foram recarregados.`); setLoading(true); setReloadKey((n) => n + 1); }

      else setError(cause instanceof ApiError ? cause.message : 'Não foi possível salvar o perfil.');

    } finally { setSaving(false); }

  }

  async function saveAccount(event: FormEvent) {

    event.preventDefault(); setBusy(true); setAccountError(''); setNotice('');

    try {

      await endpoints.updateProfile({
        full_name: account?.full_name ?? null,
        display_name: account?.display_name ?? null,
        phone: account?.phone ?? null,
        phone_consent: account?.has_phone_consent ?? false,
      });

      setNotice('Dados da conta atualizados.');
      void setReloadKey((n) => n + 1);

    } catch (cause) {

      setAccountError(cause instanceof ApiError ? cause.message : 'Não foi possível atualizar os dados da conta.');

    } finally { setBusy(false); }

  }

  async function handleSocialLink(provider: string) {
    setError(''); setNotice(''); setBusy(true);
    try {
      const resultado = await endpoints.oauthStart(provider, 'link');
      window.location.href = resultado.url;
    } catch (cause) {
      setBusy(false);
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível vincular o provedor. Tente novamente.');
    }
  }

  async function handleUnlink(provider: string) {
    setError(''); setNotice('');
    setUnlinking(provider);
    try {
      await endpoints.oauthUnlink(provider);
      setReloadKey((n) => n + 1);
      setNotice('Provedor desvinculado.');
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível desvincular o provedor.');
    } finally {
      setUnlinking(null);
    }

  }

  async function requestDeleteByEmail() {
    setError(''); setDeleteError(''); setDeleteNotice(''); setBusy(true);
    try {
      await endpoints.oauthDeleteRequest();
      setDeleteMethod('email');
      setDeleteNotice('Se a sua conta estiver sem senha, você receberá um link de confirmação de exclusão por e-mail.');
    } catch (cause) {
      setDeleteError(cause instanceof ApiError ? cause.message : 'Não foi possível solicitar a exclusão. Tente novamente.');
    } finally { setBusy(false); }
  }

  async function confirmDeleteByPassword(event: FormEvent) {
    event.preventDefault(); setBusy(true); setDeleteError(''); setDeleteNotice('');
    try {
      await endpoints.deleteAccount(deletePassword);
      setDeleteNotice('Conta excluída com sucesso.');
    } catch (cause) {
      setDeleteError(cause instanceof ApiError ? cause.message : 'Não foi possível excluir a conta. Verifique sua senha e tente novamente.');
    } finally { setBusy(false); }
  }

  if (loading) return <><PageHeader eyebrow="SEU PERFIL" title="Perfil profissional" description="Reúna as informações que ajudam a orientar sua busca."/><PageState kind="loading" message="Carregando perfil…"/></>;

  if (loadFailed) return <><PageHeader eyebrow="SEU PERFIL" title="Perfil profissional" description="Reúna as informações que ajudam a orientar sua busca."/><PageState kind="error" message={error} action={retryButton(() => { setLoading(true); setReloadKey((n) => n + 1); })}/></>;

  const skillText = (items: string[]) => items.join(', ');

  const splitSkills = (text: string) => text.split(',').map((part) => part.trim()).filter(Boolean);

  const maskPhone = (phone: string | null) => {
    if (!phone) return 'Não informado';
    const digits = phone.replace(/\D/g, '');
    if (digits.length <= 2) return phone;
    return digits.slice(0, 2) + ' ' + '*'.repeat(Math.max(0, digits.length - 6)) + digits.slice(-4);
  };

  return <>

    <PageHeader eyebrow="SEU PERFIL" title="Perfil profissional" description="Edite os dados principais e confira seus registros profissionais."/>

    {error && <p className="error" role="alert">{error}</p>}{notice && <p className="notice" role="status" aria-live="polite">{notice}</p>}

    <form className="panel form-panel stack" onSubmit={save}>

      <div className="form-section-title"><span>01</span><div><h2>Apresentação</h2><p>Informações usadas pelo Nexus para avaliar compatibilidade.</p></div></div>

      <div className="form-grid"><label>Nome<input value={profile?.name ?? ''} onChange={(e) => setProfile({ ...(profile ?? emptyProfile), name: e.target.value || null })}/></label><label>Localização<input value={profile?.location ?? ''} onChange={(e) => setProfile({ ...(profile ?? emptyProfile), location: e.target.value || null })}/></label></div>

      <label>Resumo profissional<textarea rows={5} value={profile?.professional_summary ?? ''} onChange={(e) => setProfile({ ...(profile ?? emptyProfile), professional_summary: e.target.value || null })}/></label>

      <label>Competências técnicas <span className="field-help">Separe por vírgulas</span><input value={skillText(profile?.technical_skills ?? [])} onChange={(e) => setProfile({ ...(profile ?? emptyProfile), technical_skills: splitSkills(e.target.value) })}/></label>

      <label>Competências comportamentais <span className="field-help">Separe por vírgulas</span><input value={skillText(profile?.behavioral_skills ?? [])} onChange={(e) => setProfile({ ...(profile ?? emptyProfile), behavioral_skills: splitSkills(e.target.value) })}/></label>

      <label>Tecnologias <span className="field-help">Separe por vírgulas</span><input value={skillText(profile?.technologies ?? [])} onChange={(e) => setProfile({ ...(profile ?? emptyProfile), technologies: splitSkills(e.target.value) })}/></label>

      <button className="button button-primary align-start" disabled={saving}>{saving ? 'Salvando…' : 'Salvar perfil'}</button>

    </form>

    <ReadOnlyProfile profile={profile}/>

    {!accountLoading && account && <section className="panel form-panel stack">
      <div className="form-section-title"><span>02</span><div><h2>Dados da conta</h2><p>Nome, apelido e telefone da sua conta Nexus.</p></div></div>

      {accountError && <p className="error" role="alert">{accountError}</p>}

      <form className="panel form-panel stack" onSubmit={saveAccount}>
        <div className="form-grid">
          <label>Nome completo<input required value={account.full_name ?? ''} onChange={(e) => setAccount({ ...account, full_name: e.target.value || null })}/></label>
          <label>Como prefere ser chamado(a)<input required value={account.display_name ?? ''} onChange={(e) => setAccount({ ...account, display_name: e.target.value || null })}/></label>
        </div>
        <label>Telefone<span className="field-help"> Exibido mascarado na sua conta.</span><input disabled value={maskPhone(account.phone)}/></label>
        <button className="button button-primary align-start" disabled={busy}>{busy ? 'Salvando…' : 'Salvar dados da conta'}</button>
      </form>

      <section className="panel form-panel stack">
        <div className="form-section-title"><div><h2>Formas de entrar</h2><p>Gerencie como você acessa sua conta.</p></div></div>

        <div className="readonly-grid">
          {linkedProviders.map((provider) => {
            const podeDesvincular = hasPassword || linkedProviders.length > 1;
            return (
              <label key={provider} className="check-row">
                <input type="checkbox" checked disabled onChange={() => {}} />
                {provider.charAt(0).toUpperCase() + provider.slice(1)}
                <small style={{ marginLeft: 'auto' }}>{podeDesvincular ? 'Vinculado' : 'Único meio de acesso — não pode desvincular'}</small>
                {podeDesvincular && (
                  <button type="button" className="text-button" disabled={unlinking === provider} onClick={() => void handleUnlink(provider)}>
                    {unlinking === provider ? 'Removendo…' : 'Desvincular'}
                  </button>
                )}
              </label>
            );
          })}
          {availableProviders.filter((provider) => !linkedProviders.includes(provider)).map((provider) => (
            <button key={provider} type="button" className="button button-quiet" disabled={busy} onClick={() => void handleSocialLink(provider)}>
              Vincular com {provider.charAt(0).toUpperCase() + provider.slice(1)}
            </button>
          ))}
          {availableProviders.length === 0 && linkedProviders.length === 0 && (
            <p className="field-help">Nenhum provedor social disponível.</p>
          )}
        </div>
      </section>

      <section className="panel form-panel stack">
        <div className="form-section-title"><div><h2>Excluir conta</h2><p>A exclusão apaga sua conta e todos os seus dados de forma irreversível.</p></div></div>

        {deleteError && <p className="error" role="alert">{deleteError}</p>}
        {deleteNotice && <p className="notice" role="status">{deleteNotice}</p>}

        {hasPassword && deleteMethod === null && <>
          <p className="field-help">Informe sua senha atual para excluir a conta.</p>
          <form onSubmit={confirmDeleteByPassword} className="stack">
            <label>Senha atual<input type="password" required value={deletePassword} onChange={(e) => setDeletePassword(e.target.value)}/></label>
            <button className="button button-danger" disabled={busy}>{busy ? 'Excluindo…' : 'Excluir minha conta'}</button>
          </form>
          <button type="button" className="text-button" onClick={() => setDeleteMethod('email')}>Não lembro da senha? Enviar link de confirmação para o meu e-mail</button>
        </>}

        {!hasPassword && deleteMethod === null && <>
          <p className="field-help">Sua conta não tem senha. Confirme o e-mail para excluir a conta.</p>
          <button className="button button-danger" disabled={busy} onClick={requestDeleteByEmail}>
            {busy ? 'Solicitando…' : 'Enviar link de confirmação para o meu e-mail'}
          </button>
        </>}

        {deleteMethod === 'email' && <>
          <p className="notice" role="status">{deleteNotice || 'Link de confirmação enviado para o seu e-mail.'}</p>
          <button className="text-button" onClick={() => setDeleteMethod(null)}>Voltar</button>
        </>}

      </section>
    </section>}

  </>;

}



function ReadOnlyProfile({ profile }: { profile: Profile }) {

  const period = (start: string | null, end: string | null, current = false) => [start, current ? 'atual' : end].filter(Boolean).join(' — ') || 'Período não informado';

  const sections: Array<[string, string[]]> = [

    ['Experiência', (profile?.experience ?? []).map((item) => [item.role, item.organization, period(item.start_date, item.end_date, item.is_current), item.description].filter(Boolean).join(' · '))],

    ['Formação', (profile?.education ?? []).map((item) => [item.degree ?? 'Formação', item.field_of_study, item.institution, period(item.start_date, item.end_date), item.description].filter(Boolean).join(' · '))],

    ['Idiomas', (profile?.languages ?? []).map((item) => `${item.name} · ${item.proficiency}`)],

    ['Projetos', (profile?.projects ?? []).map((item) => [item.name, period(item.start_date, item.end_date), item.description, item.url].filter(Boolean).join(' · '))],

    ['Certificações e cursos', (profile?.courses_certifications ?? []).map((item) => [item.name, item.issuer, item.issue_date ? `Emitido em ${item.issue_date}` : null, item.expiration_date ? `Expira em ${item.expiration_date}` : null, item.credential_url].filter(Boolean).join(' · '))],

    ['Links', (profile?.links ?? []).map((item) => `${item.label} · ${item.url}`)],

  ];

  return <section className="readonly-section"><div className="section-heading"><div><p className="eyebrow">DADOS REGISTRADOS</p><h2>Histórico profissional</h2></div><span className="badge">Somente leitura</span></div>

    <div className="readonly-grid">{sections.map(([label, entries]) => <details className="accordion panel" key={label}><summary><span>{label}</span><span className="accordion-count">{entries.length}</span></summary>{entries.length ? <ul>{entries.map((entry) => <li key={entry}>{entry}</li>)}</ul> : <p className="muted">Nenhum registro informado.</p>}</details>)}</div>

    <p className="field-help">Experiências, formação, idiomas, projetos, certificações e links podem ser consultados aqui; a API atual não oferece edição parcial desses registros nesta tela.</p>

  </section>;

}



export function CriteriaPage() {

  const [criteria, setCriteria] = useState<Criteria>(emptyCriteria);

  const [exists, setExists] = useState(true);

  const [loading, setLoading] = useState(true);

  const [saving, setSaving] = useState(false);

  const [error, setError] = useState('');

  const [loadFailed, setLoadFailed] = useState(false);

  const [notice, setNotice] = useState('');

  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {

    let alive = true;

    endpoints.criteria().then((value) => { if (alive) { setCriteria(value); setExists(true); setError(''); setLoadFailed(false); } }).catch((cause: unknown) => {

      if (!alive) return;

      if (cause instanceof ApiError && cause.status === 404) { setCriteria(emptyCriteria); setExists(false); setLoadFailed(false); }

      else { setError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar os critérios.'); setLoadFailed(true); }

    }).finally(() => { if (alive) setLoading(false); });

    return () => { alive = false; };

  }, [reloadKey]);

  async function save(event: FormEvent) {

    event.preventDefault(); setSaving(true); setError(''); setNotice('');

    try { setCriteria(await endpoints.saveCriteria(criteria, exists)); setExists(true); setNotice('Salvo com sucesso.'); }

    catch (cause) {

      if (cause instanceof ApiError && cause.status === 409) { setError(`${cause.message} Os critérios atuais foram recarregados.`); setLoading(true); setReloadKey((n) => n + 1); }

      else setError(cause instanceof ApiError ? cause.message : 'Não foi possível salvar os critérios.');

    } finally { setSaving(false); }

  }

  if (loading) return <><PageHeader eyebrow="DIREÇÃO DA BUSCA" title="Critérios de busca" description="Defina o tipo de oportunidade que faz sentido para você."/><PageState kind="loading" message="Carregando critérios…"/></>;

  if (loadFailed) return <><PageHeader eyebrow="DIREÇÃO DA BUSCA" title="Critérios de busca" description="Defina o tipo de oportunidade que faz sentido para você."/><PageState kind="error" message={error} action={retryButton(() => { setLoading(true); setReloadKey((n) => n + 1); })}/></>;

  return <>

    <PageHeader eyebrow="DIREÇÃO DA BUSCA" title="Critérios de busca" description="Essas preferências orientam a busca e a compatibilidade das vagas."/>

    <CriteriaConversation onCriteriaConfirmed={(saved) => { setCriteria(saved); setExists(true); }} />

    {error && <p className="error" role="alert">{error}</p>}{notice && <p className="notice" role="status" aria-live="polite">{notice}</p>}

    <form className="panel form-panel stack" onSubmit={save}>

      <div className="form-section-title"><span>01</span><div><h2>Oportunidade desejada</h2><p>Campos vazios permanecem sem preferência definida.</p></div></div>

      <div className="form-grid"><label>Área profissional<input value={criteria.professional_area ?? ''} onChange={(e) => setCriteria({ ...criteria, professional_area: e.target.value || null })}/></label><label>Cargo desejado<input value={criteria.desired_title ?? ''} onChange={(e) => setCriteria({ ...criteria, desired_title: e.target.value || null })}/></label><label>Localização<input value={criteria.location ?? ''} onChange={(e) => setCriteria({ ...criteria, location: e.target.value || null })}/></label><label>Senioridade<input value={criteria.seniority ?? ''} onChange={(e) => setCriteria({ ...criteria, seniority: e.target.value || null })}/></label><label>Modalidade<select value={criteria.work_mode ?? ''} onChange={(e) => setCriteria({ ...criteria, work_mode: e.target.value || null })}><option value="">Sem preferência</option><option value="remoto">Remoto</option><option value="híbrido">Híbrido</option><option value="presencial">Presencial</option></select></label><label>Competências <span className="field-help">Separe por vírgulas</span><input value={criteria.skills.join(', ')} onChange={(e) => setCriteria({ ...criteria, skills: e.target.value.split(',').map((part) => part.trim()).filter(Boolean) })}/></label><label>Salário mínimo<input type="number" min="0" step="0.01" value={criteria.salary_min ?? ''} onChange={(e) => setCriteria({ ...criteria, salary_min: e.target.value || null })}/></label><label>Salário máximo<input type="number" min="0" step="0.01" value={criteria.salary_max ?? ''} onChange={(e) => setCriteria({ ...criteria, salary_max: e.target.value || null })}/></label></div>

      <button className="button button-primary align-start" disabled={saving}>{saving ? 'Salvando…' : 'Salvar critérios'}</button>

    </form>

  </>;

}



function VacancyCard({ id, vacancy, score, onSave, saved = false }: { id: string; vacancy: Vacancy; score?: number; onSave?: () => void; saved?: boolean }) {

  return <article className="vacancy-card panel"><div className="vacancy-topline"><span className="badge">{vacancy.work_mode ?? 'Modalidade não informada'}</span>{score !== undefined && <span className="score">{Math.round(score)}% <small>compatibilidade</small></span>}</div><h3><Link to={`/vagas/${id}`}>{vacancy.title}</Link></h3><p className="muted">{[vacancy.company, vacancy.location, vacancy.seniority].filter(Boolean).join(' · ') || 'Empresa e localização não informadas'}</p><p className="vacancy-description">{vacancy.description || `${vacancy.requirements.length} requisito(s) listados na vaga.`}</p><div className="vacancy-footer"><Link className="text-link" to={`/vagas/${id}`}>Ver detalhes <span aria-hidden="true">→</span></Link>{onSave && <button className="button button-small button-quiet" onClick={onSave}>{saved ? 'Remover salva' : 'Salvar vaga'}</button>}</div></article>;

}



export function JobsPage() {

  const [savedJobs, setSavedJobs] = useState<SavedJob[]>([]);

  const [results, setResults] = useState<SearchResult | null>(null);

  const [loading, setLoading] = useState(true);

  const [searching, setSearching] = useState(false);

  const [error, setError] = useState('');

  const [notice, setNotice] = useState('');

  const [reloadKey, setReloadKey] = useState(0);
  const [attribution, setAttribution] = useState<string | null>(null);

  useEffect(() => { let alive = true; endpoints.savedJobs().then((value) => { if (alive) { setSavedJobs(value); setError(''); } }).catch((cause: unknown) => { if (alive) setError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar vagas salvas.'); }).finally(() => { if (alive) setLoading(false); }); return () => { alive = false; }; }, [reloadKey]);

  async function runSearch() {

    setSearching(true); setError(''); setNotice(''); setResults(null); setAttribution(null);

    try {

      const response = await endpoints.search();

      const providerFailures = response.search?.failures ?? [];
      const hasKeyOrLimitFailure = providerFailures.some(
        (f) => f.code === 'chave_invalida' || f.code === 'limite_atingido'
      );
      const hasTemporaryFailure = providerFailures.some(
        (f) => f.code === 'falha_temporaria' || f.code === 'timeout_provedor'
      );

      if (response.reason_code === 'no_providers_configured') {
        setNotice('Nexus em espera: nenhum provedor de vagas configurado. Nenhuma vaga foi simulada.');
      } else if (response.reason_code === 'criteria_missing') {
        setNotice('Defina seus critérios de busca antes de pesquisar.');
      } else if (hasKeyOrLimitFailure) {
        setNotice('O provedor recusou a chave de acesso ou o limite de consultas foi atingido. Verifique a configuração do Adzuna.');
        setResults(response.search);
      } else if (hasTemporaryFailure) {
        setNotice('Falha temporária ao consultar os provedores de vagas. Tente novamente em instantes.');
        setResults(response.search);
      } else if (response.reason_code === 'partial_provider_failure') {
        setNotice(MISSING_LABELS[response.reason_code]);
        setResults(response.search);
      } else if (response.reason_code) {
        setNotice(MISSING_LABELS[response.reason_code] ?? 'A busca foi bloqueada pela API.');
      } else {
        setResults(response.search);
      }

      if (response.search?.provider_ids?.includes('adzuna')) setAttribution('Vagas fornecidas por Adzuna');

    } catch (cause) { setError(cause instanceof ApiError ? cause.message : 'Não foi possível buscar vagas.'); }

    finally { setSearching(false); }

  }

  async function toggleSaved(id: string) {

    setError('');

    try {

      if (savedJobs.some((item) => item.vacancy_id === id)) { await endpoints.removeSavedJob(id); setSavedJobs((items) => items.filter((item) => item.vacancy_id !== id)); }

      else { const saved = await endpoints.saveJob(id); setSavedJobs((items) => [saved, ...items]); }

    } catch (cause) { setError(cause instanceof ApiError ? cause.message : 'Não foi possível atualizar as vagas salvas.'); }

  }

  if (loading) return <><PageHeader eyebrow="OPORTUNIDADES" title="Vagas" description="Vagas salvas na sua conta e buscas feitas pela API."/><PageState kind="loading" message="Carregando vagas salvas…"/></>;

  return <>

    <PageHeader eyebrow="OPORTUNIDADES" title="Vagas" description="Consulte sua lista pessoal ou solicite uma nova busca ao Nexus."><button className="button button-primary" onClick={runSearch} disabled={searching}>{searching ? 'Buscando…' : '↗ Buscar vagas'}</button></PageHeader>

    {error && <div className="error" role="alert">{error} {retryButton(() => setReloadKey((n) => n + 1))}</div>}{notice && <p className="notice" role="status">{notice}</p>}

    {results && <section className="jobs-section"><div className="section-heading"><div><p className="eyebrow">RESULTADO DA API</p><h2>{results.items.length ? `${results.items.length} vagas encontradas` : 'Busca concluída'}</h2><p className="muted">{results.message}</p>{attribution && <p className="muted">{attribution}</p>}</div></div>

      {results.items.length ? <div className="jobs-grid">{results.items.map((item) => <VacancyCard key={item.vacancy_id} id={item.vacancy_id} vacancy={item.vacancy} score={item.compatibility.score} onSave={() => toggleSaved(item.vacancy_id)} saved={savedJobs.some((job) => job.vacancy_id === item.vacancy_id)}/>)}</div> : <PageState kind="empty" message="A API não retornou vagas para esta busca."/>}

    </section>}

    <section className="jobs-section"><div className="section-heading"><div><p className="eyebrow">SUA LISTA</p><h2>Vagas salvas</h2></div><span className="badge">{savedJobs.length} registradas</span></div>

      {savedJobs.length ? <div className="jobs-grid">{savedJobs.map((job) => <VacancyCard key={job.vacancy_id} id={job.vacancy_id} vacancy={job.vacancy} onSave={() => toggleSaved(job.vacancy_id)} saved/>)}</div> : <PageState kind="empty" message="Você ainda não salvou vagas."/>}

    </section>

  </>;

}



export function VacancyDetailPage() {

  const { id = '' } = useParams();

  const [vacancy, setVacancy] = useState<Vacancy | null>(null);

  const [compatibility, setCompatibility] = useState<{ score: number; coverage: number; assessments: Array<{ description: string; status: string; explanation: string; evidence: string[] }> } | null>(null);

  const [loading, setLoading] = useState(true);

  const [error, setError] = useState('');

  const [notice, setNotice] = useState('');

  const [working, setWorking] = useState(false);

  const navigate = useNavigate();

  useEffect(() => {

    let alive = true;

    Promise.allSettled([endpoints.savedJobs(), endpoints.searchResults(), endpoints.compatibility(id)]).then(([saved, result, compatible]) => {

      if (!alive) return;

      const savedMatch = saved.status === 'fulfilled' ? saved.value.find((item) => item.vacancy_id === id)?.vacancy : undefined;

      const resultMatch = result.status === 'fulfilled' ? result.value.items.find((item) => item.vacancy_id === id)?.vacancy : undefined;

      setVacancy(savedMatch ?? resultMatch ?? null);

      if (compatible.status === 'fulfilled') setCompatibility(compatible.value.compatibility);

      if (!savedMatch && !resultMatch) setError('Não foi possível localizar esta vaga na lista da API.');

    }).catch(() => setError('Não foi possível carregar os detalhes da vaga.')).finally(() => { if (alive) setLoading(false); });

    return () => { alive = false; };

  }, [id]);

  async function prepare() {

    setWorking(true); setError(''); setNotice('');

    try {

      const response = await endpoints.prepareDraft(id);

      if (response.draft) navigate(`/rascunhos?focus=${response.draft.id}`);

      else setNotice(response.reason_code ? MISSING_LABELS[response.reason_code] ?? 'A API não preparou o rascunho.' : 'A API não preparou o rascunho.');

    } catch (cause) { setError(cause instanceof ApiError ? cause.message : 'Não foi possível preparar o rascunho.'); }

    finally { setWorking(false); }

  }

  if (loading) return <PageState kind="loading" message="Carregando detalhes…"/>;

  if (!vacancy) return <><PageHeader eyebrow="OPORTUNIDADE" title="Vaga indisponível" description="A API não retornou os dados desta vaga."/><PageState kind="error" message={error}/><Link className="text-link" to="/vagas">← Voltar para vagas</Link></>;

  return <>

    <PageHeader eyebrow="OPORTUNIDADE" title={vacancy.title} description={[vacancy.company, vacancy.location, vacancy.work_mode].filter(Boolean).join(' · ') || 'Detalhes retornados pela API'}><button className="button button-primary" onClick={prepare} disabled={working}>{working ? 'Preparando…' : 'Preparar rascunho'}</button></PageHeader>

    <Link className="text-link back-link" to="/vagas">← Todas as vagas</Link>

    {error && <p className="error" role="alert">{error}</p>}{notice && <p className="notice" role="status">{notice}</p>}

    <div className="detail-grid"><section className="panel detail-panel"><p className="eyebrow">DESCRIÇÃO</p><h2>Sobre a oportunidade</h2><p className="long-copy">{vacancy.description || 'A API não informou uma descrição para esta vaga.'}</p><dl className="data-list"><dt>Área</dt><dd>{vacancy.professional_area || 'Não informada'}</dd><dt>Senioridade</dt><dd>{vacancy.seniority || 'Não informada'}</dd><dt>Faixa salarial</dt><dd>{vacancy.salary_min || vacancy.salary_max ? `${vacancy.salary_currency ?? ''} ${vacancy.salary_min ?? '—'} – ${vacancy.salary_max ?? '—'}` : 'Não informada'}</dd><dt>Publicada</dt><dd>{vacancy.published_at ? new Date(vacancy.published_at).toLocaleDateString('pt-BR') : 'Data não informada'}</dd></dl>{vacancy.original_url && <a className="text-link" href={vacancy.original_url} target="_blank" rel="noreferrer">Abrir fonte original ↗</a>}</section>

      <aside className="panel detail-panel compatibility-panel"><p className="eyebrow">COMPATIBILIDADE</p>{compatibility ? <><strong className="compat-score">{Math.round(compatibility.score)}<small>%</small></strong><p className="muted">Cobertura de critérios: {Math.round(compatibility.coverage)}%</p>{compatibility.assessments.map((item, index) => <details className="assessment" key={`${item.description}-${index}`}><summary><span className={`assessment-status status-${item.status}`}>{item.status === 'matched' ? 'Compatível' : item.status === 'missing' ? 'Ausente' : 'Parcial'}</span>{item.description}</summary><p>{item.explanation}</p>{item.evidence.length > 0 && <p className="field-help">Evidências: {item.evidence.join(', ')}</p>}</details>)}</> : <PageState kind="empty" message="Compatibilidade indisponível para esta vaga ou perfil."/>}</aside>

    </div>

  </>;

}



export function DraftsPage() {

  const [drafts, setDrafts] = useState<Draft[]>([]);

  const [loading, setLoading] = useState(true);

  const [error, setError] = useState('');

  const [notice, setNotice] = useState('');

  const [busyId, setBusyId] = useState('');

  const [reloadKey, setReloadKey] = useState(0);

  const [searchParams] = useSearchParams();

  const navigate = useNavigate();

  useEffect(() => { let alive = true; endpoints.drafts().then((value) => { if (alive) { setDrafts(value); setError(''); } }).catch((cause: unknown) => { if (alive) setError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar rascunhos.'); }).finally(() => { if (alive) setLoading(false); }); return () => { alive = false; }; }, [reloadKey]);

  async function saveDraft(draft: Draft, element: HTMLDetailsElement) {

    setBusyId(draft.id); setError(''); setNotice('');

    const edits = Array.from(element.querySelectorAll<HTMLTextAreaElement>('[data-draft-item]')).filter((field) => field.dataset.original !== field.value).map((field) => ({ item_id: field.dataset.draftItem ?? '', content: field.value }));

    const pending = Array.from(element.querySelectorAll<HTMLInputElement>('[data-pending]')).filter((field) => field.checked && field.dataset.pendingResolved !== 'true').map((field) => field.dataset.pending ?? '');

    if (!edits.length && !pending.length) { setBusyId(''); setNotice('Nenhuma alteração para salvar.'); return; }

    try { const updated = await endpoints.editDraft(draft, edits, pending); setDrafts((items) => items.map((item) => item.id === updated.id ? updated : item)); setNotice('Rascunho atualizado.'); }

    catch (cause) { if (cause instanceof ApiError && cause.status === 409) setError(`${cause.message} Recarregue a lista antes de editar novamente.`); else setError(cause instanceof ApiError ? cause.message : 'Não foi possível salvar o rascunho.'); }

    finally { setBusyId(''); }

  }

  async function removeDraft(id: string) {

    setBusyId(id); setError('');

    try { await endpoints.deleteDraft(id); setDrafts((items) => items.filter((item) => item.id !== id)); setNotice('Rascunho excluído.'); }

    catch (cause) { setError(cause instanceof ApiError ? cause.message : 'Não foi possível excluir o rascunho.'); }

    finally { setBusyId(''); }

  }

  async function regenerate(draft: Draft) {

    setBusyId(draft.id); setError('');

    try { const next = await endpoints.regenerateDraft(draft.vacancy_id); setDrafts((items) => items.map((item) => item.id === next.id ? next : item)); setNotice('Rascunho regenerado com os dados atuais.'); }

    catch (cause) { setError(cause instanceof ApiError ? cause.message : 'Não foi possível regenerar o rascunho.'); }

    finally { setBusyId(''); }

  }

  async function createApplication(draft: Draft) {

    setBusyId(draft.id); setError('');

    try { const application = await endpoints.createApplication({ vacancy_id: draft.vacancy_id, draft_id: draft.id }); navigate(`/candidaturas/${application.id}`); }

    catch (cause) { setError(cause instanceof ApiError ? cause.message : 'Não foi possível criar a candidatura.'); }

    finally { setBusyId(''); }

  }

  if (loading) return <><PageHeader eyebrow="PREPARAÇÃO" title="Rascunhos" description="Revise conteúdos gerados a partir das suas informações."/><PageState kind="loading" message="Carregando rascunhos…"/></>;

  return <>

    <PageHeader eyebrow="PREPARAÇÃO" title="Rascunhos" description="Revise conteúdo, fontes e pendências antes de acompanhar uma candidatura."/>

    {error && <p className="error" role="alert">{error} {retryButton(() => setReloadKey((n) => n + 1))}</p>}{notice && <p className="notice" role="status">{notice}</p>}

    {!drafts.length ? <PageState kind="empty" message="Nenhum rascunho foi preparado ainda."/> : <div className="draft-list">{drafts.map((draft) => <details className="draft-card panel" key={draft.id} open={searchParams.get('focus') === draft.id}><summary><div><p className="eyebrow">ATUALIZADO {new Date(draft.updated_at).toLocaleDateString('pt-BR')}</p><h2>Rascunho · {draft.items.length} itens</h2><span className="muted">{draft.pending.filter((item) => !item.resolved).length} pendência(s) em aberto</span></div><span className="accordion-count">v{draft.version}</span></summary>

      <div className="draft-content">{draft.items.map((item) => <label className="draft-item" key={item.id}><span>{item.label} <small>{item.item_type}{item.user_edited ? ' · editado' : ''}</small></span><textarea rows={4} defaultValue={item.content} data-draft-item={item.id} data-original={item.content}/><small>Origem: {item.sources.length ? item.sources.join(' · ') : 'sem origem registrada'}</small></label>)}

        <section className="pending-list"><h3>Pendências</h3>{draft.pending.length ? draft.pending.map((pending) => <label className="check-row" key={pending.id}><input type="checkbox" data-pending={pending.id} data-pending-resolved={pending.resolved} defaultChecked={pending.resolved} disabled={pending.resolved}/><span>{pending.description}</span><small>{pending.key}</small></label>) : <p className="muted">Sem pendências registradas.</p>}</section>

        <div className="button-row"><button className="button button-primary" disabled={busyId === draft.id} onClick={(event) => { const details = event.currentTarget.closest('details'); if (details) void saveDraft(draft, details); }}>{busyId === draft.id ? 'Salvando…' : 'Salvar alterações'}</button><button className="button button-quiet" disabled={busyId === draft.id} onClick={() => void regenerate(draft)}>Regenerar</button><button className="button button-quiet" disabled={busyId === draft.id} onClick={() => void createApplication(draft)}>Criar candidatura</button><button className="button button-danger" disabled={busyId === draft.id} onClick={() => void removeDraft(draft.id)}>Excluir</button></div>

      </div>

    </details>)}</div>}

  </>;

}



export function ApplicationsPage() {

  const [items, setItems] = useState<ApplicationItem[]>([]);

  const [loading, setLoading] = useState(true);

  const [error, setError] = useState('');

  const [status, setStatus] = useState('');

  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => { let alive = true; endpoints.applications(status || undefined).then((data) => { if (alive) { setItems(data.items); setError(''); } }).catch((cause: unknown) => { if (alive) setError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar candidaturas.'); }).finally(() => { if (alive) setLoading(false); }); return () => { alive = false; }; }, [status, reloadKey]);

  return <>

    <PageHeader eyebrow="ACOMPANHAMENTO" title="Candidaturas" description="Acompanhe estados, observações e o histórico de cada oportunidade."><label className="filter-select">Filtrar por estado<select value={status} onChange={(event) => setStatus(event.target.value)}><option value="">Todos os estados</option>{Object.entries(STATUS_LABELS).map(([key, label]) => <option value={key} key={key}>{label}</option>)}</select></label></PageHeader>

    {error && <PageState kind="error" message={error} action={retryButton(() => setReloadKey((n) => n + 1))}/>} {loading && <PageState kind="loading" message="Carregando candidaturas…"/>}

    {!loading && !error && !items.length && <PageState kind="empty" message="Nenhuma candidatura encontrada para este filtro."/>}

    {!loading && !!items.length && <div className="application-list">{items.map((item) => <Link className="application-row panel" to={`/candidaturas/${item.id}`} key={item.id}><div><h2>{item.vacancy_title}</h2><p className="muted">{item.company_name || 'Empresa não informada'}</p></div><span className={`status-pill status-${item.status}`}>{STATUS_LABELS[item.status]}</span><time>{new Date(item.updated_at).toLocaleDateString('pt-BR')}</time><span aria-hidden="true">↗</span></Link>)}</div>}

  </>;

}



export function ApplicationDetailPage() {

  const { id = '' } = useParams();

  const [application, setApplication] = useState<Application | null>(null);

  const [loading, setLoading] = useState(true);

  const [error, setError] = useState('');

  const [notes, setNotes] = useState('');

  const [appliedAt, setAppliedAt] = useState(new Date().toISOString().slice(0, 10));

  const [busy, setBusy] = useState(false);

  const [notice, setNotice] = useState('');

  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => { let alive = true; endpoints.application(id).then((value) => { if (alive) { setApplication(value); setNotes(value.notes ?? ''); setError(''); } }).catch((cause: unknown) => { if (alive) setError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar a candidatura.'); }).finally(() => { if (alive) setLoading(false); }); return () => { alive = false; }; }, [id, reloadKey]);

  async function action(run: () => Promise<Application>, success: string) {

    setBusy(true); setError(''); setNotice('');

    try { const updated = await run(); setApplication(updated); setNotes(updated.notes ?? ''); setNotice(success); }

    catch (cause) { if (cause instanceof ApiError && cause.status === 409) setError(`${cause.message} Recarregue o detalhe para sincronizar a versão.`); else setError(cause instanceof ApiError ? cause.message : 'Não foi possível atualizar a candidatura.'); }

    finally { setBusy(false); }

  }

  if (loading) return <PageState kind="loading" message="Carregando candidatura…"/>;

  if (!application) return <><PageHeader eyebrow="CANDIDATURA" title="Registro indisponível" description="O detalhe não está disponível."/><PageState kind="error" message={error}/></>;

  const transitions = TRANSITIONS[application.status];

  return <>

    <PageHeader eyebrow="CANDIDATURA" title={application.vacancy_title} description={application.company_name || 'Empresa não informada'}><span className={`status-pill status-${application.status}`}>{STATUS_LABELS[application.status]}</span></PageHeader>

    <Link className="text-link back-link" to="/candidaturas">← Todas as candidaturas</Link>

    {error && <p className="error" role="alert">{error} {retryButton(() => setReloadKey((n) => n + 1))}</p>}{notice && <p className="notice" role="status">{notice}</p>}

    <div className="detail-grid"><section className="panel detail-panel"><p className="eyebrow">SNAPSHOT DA CANDIDATURA</p><h2>Conteúdo registrado</h2>{application.snapshot.length ? application.snapshot.map((item, index) => <details className="snapshot-item" key={`${item.item_type}-${item.position}`} open={index === 0}><summary>{item.label}</summary><p className="long-copy">{item.content}</p></details>) : <PageState kind="empty" message="Esta candidatura não possui snapshot de rascunho."/>}

      <form className="stack notes-form" onSubmit={(event) => { event.preventDefault(); void action(() => endpoints.patchApplication(application, notes), 'Observações atualizadas.'); }}><label>Observações<textarea rows={4} maxLength={10000} value={notes} onChange={(event) => setNotes(event.target.value)}/></label><button className="button button-primary align-start" disabled={busy}>Salvar observações</button></form>

    </section><aside className="panel detail-panel"><p className="eyebrow">LINHA DO TEMPO</p><h2>Histórico</h2><ol className="timeline">{application.history.map((event) => <li key={event.id}><span className="timeline-point"/><time>{new Date(event.occurred_at).toLocaleString('pt-BR')}</time><strong>{event.event_type === 'created' ? 'Candidatura criada' : event.event_type === 'status_changed' ? `Estado: ${event.previous_status ? STATUS_LABELS[event.previous_status] : '—'} → ${event.new_status ? STATUS_LABELS[event.new_status] : '—'}` : `Campos atualizados: ${event.changed_fields.join(', ')}`}</strong><small>Origem: {event.origin === 'user' ? 'usuário' : event.origin}</small></li>)}</ol>

      {!!transitions.length && <div className="transition-box"><h3>Alterar estado</h3>{transitions.includes('submitted') && <label>Data de envio<input type="date" value={appliedAt} max={new Date().toISOString().slice(0, 10)} onChange={(event) => setAppliedAt(event.target.value)}/></label>}<div className="button-row">{transitions.map((next) => <button className="button button-small button-quiet" key={next} disabled={busy} onClick={() => void action(() => endpoints.changeApplicationStatus(application, next, next === 'submitted' ? appliedAt : undefined), `Estado alterado para ${STATUS_LABELS[next]}.`)}>{STATUS_LABELS[next]}</button>)}</div></div>}

      {transitions.includes('cancelled') && <button className="button button-danger" disabled={busy} onClick={() => void action(() => endpoints.cancelApplication(application), 'Candidatura cancelada.')}>Cancelar candidatura</button>}

    </aside></div>

  </>;

}



export function ActivitiesPage() {

  const [search, setSearch] = useSearchParams();

  const [items, setItems] = useState<NexusActivity[]>([]);

  const [loading, setLoading] = useState(true);

  const [error, setError] = useState('');

  const offset = Number(search.get('offset') ?? 0);

  const type = search.get('activity_type') ?? '';

  const result = search.get('result') ?? '';

  useEffect(() => {

    let alive = true; setLoading(true);

    const query = new URLSearchParams({ offset: String(offset), limit: '20' });

    if (type) query.set('activity_type', type); if (result) query.set('result', result);

    endpoints.activities(`?${query}`).then((page) => { if (alive) { setItems(page.items); setError(''); } }).catch((cause: unknown) => { if (alive) setError(cause instanceof ApiError ? cause.message : 'Não foi possível carregar atividades.'); }).finally(() => { if (alive) setLoading(false); });

    return () => { alive = false; };

  }, [offset, type, result]);

  function update(key: string, value: string) { const params = new URLSearchParams(search); if (value) params.set(key, value); else params.delete(key); params.delete('offset'); setSearch(params); }

  return <>

    <PageHeader eyebrow="REGISTRO DO NEXUS" title="Atividades" description="Histórico paginado das ações registradas pela API."><div className="filter-row"><label>Tipo<select value={type} onChange={(e) => update('activity_type', e.target.value)}><option value="">Todos</option><option value="job_search">Busca de vagas</option><option value="compatibility_analysis">Compatibilidade</option><option value="draft_prepared">Rascunho</option></select></label><label>Resultado<select value={result} onChange={(e) => update('result', e.target.value)}><option value="">Todos</option><option value="success">Concluída</option><option value="blocked">Em espera</option><option value="failed">Com falha</option></select></label></div></PageHeader>

    {error && <PageState kind="error" message={error}/>} {loading && <PageState kind="loading" message="Carregando atividades…"/>}{!loading && !error && !items.length && <PageState kind="empty" message="Nenhuma atividade encontrada para estes filtros."/>}{!loading && !!items.length && <ActivityList items={items}/>}

    <nav className="pagination" aria-label="Paginação de atividades"><button className="button button-quiet" disabled={offset === 0} onClick={() => update('offset', String(Math.max(0, offset - 20)))}>← Anterior</button><span>Registros {offset + 1}–{offset + items.length}</span><button className="button button-quiet" disabled={items.length < 20} onClick={() => update('offset', String(offset + 20))}>Próxima →</button></nav>

  </>;

}





// Re-exportar páginas de notificação
export { NotificationCenterPage } from './notification-pages';
export { NotificationPreferencesPage } from './notification-pages';
export { NotificationDevicesPage } from './notification-pages';
