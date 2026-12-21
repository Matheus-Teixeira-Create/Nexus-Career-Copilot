import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from 'react';
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import {
  Activity,
  ArrowRight,
  Bookmark,
  Briefcase,
  CheckCircle2,
  Circle,
  Compass,
  ExternalLink,
  FileText,
  Filter,
  Paperclip,
  RefreshCw,
  Search,
  Sparkles,
  Target,
  Trash2,
  UserCheck,
} from 'lucide-react';
import { ApiError, endpoints } from './api';
import {
  activityLabel,
  MISSING_LABELS,
  STATUS_LABELS,
  TRANSITIONS,
  type Application,
  type ApplicationItem,
  type Criteria,
  type Draft,
  type NexusActivity,
  type Profile,
  type SavedJob,
  type SearchResult,
  type User,
  type Vacancy,
} from './domain';
import { useDashboardPolling } from './polling';
import { useAuth } from './auth';
import {
  ActivityProgressChart,
  AnimatedNumber,
  PageState,
  Reveal,
  Sparkline,
  TiltCard,
  useRelativeTime,
} from './ui';

const emptyProfile: Profile = {
  name: null,
  professional_summary: null,
  location: null,
  technical_skills: [],
  behavioral_skills: [],
  technologies: [],
  education: [],
  experience: [],
  languages: [],
  projects: [],
  courses_certifications: [],
  links: [],
};

const emptyCriteria: Criteria = {
  professional_area: null,
  desired_title: null,
  work_mode: null,
  location: null,
  seniority: null,
  salary_min: null,
  salary_max: null,
  skills: [],
};

export function PageHeader({
  eyebrow,
  title,
  description,
  children,
}: {
  eyebrow: string;
  title: string;
  description: string;
  children?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div>
        <p className="eyebrow">{eyebrow}</p>
        <h1>{title}</h1>
        <p className="muted page-description">{description}</p>
      </div>
      {children && <div className="page-actions">{children}</div>}
    </header>
  );
}

function retryButton(onClick: () => void) {
  return (
    <button className="button button-quiet" onClick={onClick}>
      <RefreshCw size={14} strokeWidth={1.8} />
      Tentar novamente
    </button>
  );
}

function DashboardGlobe() {
  const { loginTransition } = useAuth();
  return (
    <div className="dashboard-globe" aria-hidden="true">
      {!loginTransition && (
        <iframe src="/assets/globo-3d-login.html" title="" sandbox="allow-scripts" tabIndex={-1} />
      )}
    </div>
  );
}

export function DashboardPage() {
  const { user } = useAuth();
  const { data, loading, error, updatedAt } = useDashboardPolling();
  const relativeUpdated = useRelativeTime(updatedAt ? new Date(updatedAt).toISOString() : null);

  const sparkSeries = useMemo(() => {
    const items = data?.activities ?? [];
    const build = (predicate: (item: NexusActivity) => boolean) => {
      const bins = [0, 0, 0, 0, 0, 0, 0];
      const today = new Date();
      today.setHours(0, 0, 0, 0);
      for (const activity of items) {
        if (!predicate(activity)) continue;
        const diffDays = Math.floor(
          (today.getTime() - new Date(activity.occurred_at).setHours(0, 0, 0, 0)) / 86_400_000,
        );
        if (diffDays >= 0 && diffDays < 7) bins[6 - diffDays] += 1;
      }
      return bins;
    };
    return {
      search: build((item) => item.activity_type === 'job_search'),
      draft: build((item) => item.activity_type === 'draft_prepared'),
      compat: build((item) => item.activity_type === 'compatibility_analysis'),
    };
  }, [data?.activities]);

  if (loading && !data) {
    return (
      <>
        <PageHeader
          eyebrow="VISÃO GERAL"
          title="Seu painel"
          description="Carregando seu espaço de trabalho."
        />
        <section className="dashboard-skeleton" aria-label="Carregando painel" role="status">
          <span className="visually-hidden">Carregando dados reais do painel…</span>
          <div className="skeleton-metrics">
            {[0, 1, 2].map((item) => (
              <div
                className="skeleton-block skeleton-metric panel"
                key={item}
                style={{ animationDelay: `${item * 120}ms` }}
              >
                <i />
                <i />
                <i />
              </div>
            ))}
          </div>
          <div className="skeleton-grid-2">
            <div className="skeleton-block skeleton-readiness panel">
              <i />
              <div>
                <i />
                <i />
                <i />
              </div>
            </div>
            <div className="skeleton-block skeleton-section panel">
              <i />
              <i />
              <i />
            </div>
          </div>
          <div className="skeleton-block skeleton-section panel">
            <i />
            <i />
            <i />
            <i />
          </div>
        </section>
      </>
    );
  }

  if (!data) {
    return (
      <>
        <PageHeader
          eyebrow="VISÃO GERAL"
          title="Seu painel"
          description="Acompanhe o que está acontecendo."
        />
        <section className="readiness readiness-loading panel">
          <DashboardGlobe />
          <div className="readiness-copy">
            <p className="eyebrow">STATUS DO NEXUS</p>
            <h2>Estado indisponível</h2>
            <p>Não foi possível consultar o Nexus agora.</p>
          </div>
        </section>
        <PageState
          kind="error"
          message={error || 'Não foi possível carregar o painel.'}
          action={retryButton(() => window.location.reload())}
        />
      </>
    );
  }

  const status = data.status;
  const displayName = user?.display_name || user?.full_name || 'usuário';
  const metrics = [
    {
      label: 'Vagas salvas',
      value: status.saved_vacancies_count,
      foot: 'Oportunidades salvas na sua conta',
      color: 'emerald' as const,
      icon: <Bookmark size={18} strokeWidth={1.8} />,
      spark: sparkSeries.search,
      to: '/vagas',
    },
    {
      label: 'Rascunhos',
      value: status.drafts_count,
      foot: 'Materiais em preparação',
      color: 'violet' as const,
      icon: <FileText size={18} strokeWidth={1.8} />,
      spark: sparkSeries.draft,
      to: '/rascunhos',
    },
    {
      label: 'Candidaturas ativas',
      value: status.active_applications_count,
      foot: 'Processos em andamento',
      color: 'blue' as const,
      icon: <Briefcase size={18} strokeWidth={1.8} />,
      spark: sparkSeries.compat,
      to: '/candidaturas',
    },
  ];

  const steps = [
    {
      label: 'Completar perfil profissional',
      detail: status.profile_exists ? 'Perfil configurado' : 'Adicione resumo e competências',
      done: status.profile_exists,
      to: '/perfil',
    },
    {
      label: 'Definir critérios de busca',
      detail: status.criteria_exists ? 'Critérios salvos' : 'Escolha área, modalidade e cargo',
      done: status.criteria_exists,
      to: '/criterios',
    },
    {
      label: 'Salvar vagas compatíveis',
      detail:
        status.saved_vacancies_count > 0
          ? `${status.saved_vacancies_count} vaga(s) salva(s)`
          : 'Explore oportunidades na aba Vagas',
      done: status.saved_vacancies_count > 0,
      to: '/vagas',
    },
    {
      label: 'Preparar rascunho de candidatura',
      detail:
        status.drafts_count > 0
          ? `${status.drafts_count} rascunho(s) criado(s)`
          : 'Gere um rascunho a partir de uma vaga',
      done: status.drafts_count > 0,
      to: '/rascunhos',
    },
    {
      label: 'Acompanhar candidaturas ativas',
      detail:
        status.active_applications_count > 0
          ? `${status.active_applications_count} candidatura(s) em andamento`
          : 'Crie sua primeira candidatura',
      done: status.active_applications_count > 0,
      to: '/candidaturas',
    },
  ];
  const completedSteps = steps.filter((step) => step.done).length;
  const readinessPercent = Math.round((completedSteps / steps.length) * 100);

  return (
    <>
      <Reveal className="dashboard-hero" revealDelay={0.04}>
        <div className="hero-copy">
          <p className="eyebrow">VISÃO GERAL</p>
          <h1>Olá, {displayName}! 👋</h1>
          <p className="muted page-description">
            {status.missing_codes.length === 0
              ? 'Continue focado nos seus objetivos. Você está indo muito bem!'
              : 'Finalize as etapas abaixo para aproveitar todo o potencial do Nexus.'}
          </p>
        </div>
        <div className="hero-actions">
          <span className="updated-label">Atualizado {relativeUpdated}</span>
          <Link to="/vagas" className="button button-primary">
            <Search size={15} strokeWidth={1.9} />
            Buscar vagas
          </Link>
        </div>
      </Reveal>

      {error && (
        <p className="inline-error" role="status">
          {error} Os dados exibidos são da última atualização concluída.
        </p>
      )}

      <Reveal revealDelay={0.12}>
        <NexusTicker activities={data.activities} />
      </Reveal>

      <section className="stat-grid" aria-label="Resumo da conta">
        {metrics.map((metric, index) => (
          <Reveal key={metric.label} revealDelay={0.18 + index * 0.1}>
            <TiltCard>
              <Link to={metric.to} className={`stat-card panel stat-${metric.color}`}>
                <div className="stat-card-top">
                  <span className={`stat-icon stat-icon-${metric.color}`} aria-hidden="true">
                    {metric.icon}
                  </span>
                  <span className="stat-spark-wrap">
                    <Sparkline values={metric.spark} color={metric.color} />
                  </span>
                </div>
                <span className="stat-label">{metric.label}</span>
                <strong className="stat-value">
                  <AnimatedNumber value={metric.value} />
                </strong>
                <span className="stat-foot">
                  {metric.foot}
                  <ArrowRight size={13} strokeWidth={1.8} aria-hidden="true" />
                </span>
              </Link>
            </TiltCard>
          </Reveal>
        ))}
      </section>

      <div className="dashboard-main-grid">
        <Reveal className="panel chart-panel" revealDelay={0.44}>
          <ActivityProgressChart activities={data.activities} />
        </Reveal>

        <Reveal className="readiness panel" revealDelay={0.56}>
          <DashboardGlobe />
          <div className="readiness-copy">
            <p className="eyebrow">ESTADO DO NEXUS</p>
            <h2>
              {status.providers_enabled_count === 0
                ? 'Nexus em espera'
                : status.missing_codes.length
                  ? 'Quase pronto para começar'
                  : 'Tudo pronto para buscar'}
            </h2>
            <p>
              {status.providers_enabled_count === 0
                ? 'Nexus em espera: nenhum provedor de vagas configurado.'
                : 'O Nexus usa somente as fontes autorizadas configuradas na API.'}
            </p>
            {!!status.missing_codes.length && (
              <ul className="missing-list">
                {status.missing_codes.map((code) => (
                  <li key={code}>
                    {MISSING_LABELS[code] ?? 'Há uma etapa de configuração pendente'}
                  </li>
                ))}
              </ul>
            )}
            <div className="readiness-meta-inline">
              <span className="mini-label">ÚLTIMA ATIVIDADE</span>
              <strong>
                {status.last_activity_at
                  ? new Date(status.last_activity_at).toLocaleString('pt-BR')
                  : 'Ainda não há atividades'}
              </strong>
            </div>
          </div>
        </Reveal>
      </div>

      <div className="dashboard-secondary-grid">
        <Reveal className="panel widget-panel" revealDelay={0.68}>
          <div className="widget-header">
            <div>
              <p className="eyebrow">JORNADA</p>
              <h2>Próximos passos</h2>
            </div>
            <span className="badge badge-accent">
              {completedSteps}/{steps.length} concluídos
            </span>
          </div>
          <ul className="steps-list">
            {steps.map((step) => (
              <li key={step.label}>
                <Link to={step.to} className={`step-row${step.done ? ' is-done' : ''}`}>
                  <span className="step-icon" aria-hidden="true">
                    {step.done ? (
                      <CheckCircle2 size={17} strokeWidth={1.9} />
                    ) : (
                      <Circle size={17} strokeWidth={1.7} />
                    )}
                  </span>
                  <div className="step-copy">
                    <strong>{step.label}</strong>
                    <span>{step.detail}</span>
                  </div>
                  <ArrowRight size={14} strokeWidth={1.7} className="step-arrow" aria-hidden="true" />
                </Link>
              </li>
            ))}
          </ul>
        </Reveal>

        <Reveal className="panel widget-panel" revealDelay={0.8}>
          <div className="widget-header">
            <div>
              <p className="eyebrow">PRONTIDÃO</p>
              <h2>Progresso do espaço</h2>
            </div>
            <strong className="readiness-percent">{readinessPercent}%</strong>
          </div>
          <div className="progress-bar-track" aria-label={`Progresso de configuração: ${readinessPercent}%`}>
            <div
              className="progress-bar-fill"
              style={{ width: `${Math.max(6, readinessPercent)}%` }}
            />
          </div>
          <p className="muted widget-note">
            Mantenha seu perfil profissional e critérios atualizados para receber análises de compatibilidade mais precisas.
          </p>
          <div className="quick-actions-grid">
            <Link to="/perfil" className="quick-action-tile">
              <UserCheck size={16} strokeWidth={1.7} />
              <span>Editar perfil</span>
            </Link>
            <Link to="/criterios" className="quick-action-tile">
              <Target size={16} strokeWidth={1.7} />
              <span>Critérios</span>
            </Link>
            <Link to="/rascunhos" className="quick-action-tile">
              <Sparkles size={16} strokeWidth={1.7} />
              <span>Rascunhos</span>
            </Link>
            <Link to="/candidaturas" className="quick-action-tile">
              <Compass size={16} strokeWidth={1.7} />
              <span>Candidaturas</span>
            </Link>
          </div>
        </Reveal>
      </div>

      <Reveal revealDelay={0.92}>
        <div className="section-title">
          <div>
            <p className="eyebrow">REGISTRO RECENTE</p>
            <h2>Atividade do Nexus</h2>
          </div>
          <Link className="text-link" to="/atividades">
            Ver todas <ArrowRight size={14} strokeWidth={1.8} aria-hidden="true" />
          </Link>
        </div>

        {data.activities.length ? (
          <ActivityList items={data.activities.slice(0, 5)} />
        ) : (
          <PageState kind="empty" message="Nenhuma atividade registrada até agora." />
        )}
      </Reveal>
    </>
  );
}

function NexusTicker({ activities }: { activities: NexusActivity[] }) {
  const labels = activities.map((item) => activityLabel(item));
  return (
    <div className="ticker panel">
      <span className="ticker-mark" aria-hidden="true">
        <Activity size={14} strokeWidth={1.9} />
      </span>
      <span className="visually-hidden">
        Atividades recentes: {labels.length ? labels.join('. ') : 'ainda não há atividades registradas.'}
      </span>
      <div className="ticker-window" aria-hidden="true">
        {labels.length ? (
          <div className="ticker-track">
            {[...labels, ...labels].map((label, index) => (
              <span key={`${label}-${index}`}>
                <i /> {label}
              </span>
            ))}
          </div>
        ) : (
          <p>As atividades do Nexus aparecerão aqui quando forem registradas.</p>
        )}
      </div>
    </div>
  );
}

export function ActivityList({ items }: { items: NexusActivity[] }) {
  return (
    <div className="activity-list">
      {items.map((item, index) => (
        <Reveal className="activity-row panel" key={item.id} revealDelay={Math.min(index * 0.06, 0.36)}>
          <span className={`activity-dot dot-${item.result}`} aria-hidden="true" />
          <div className="activity-text">
            <strong>{activityLabel(item)}</strong>
            <span>
              {item.items_count === null
                ? 'Sem itens informados'
                : `${item.items_count} ${item.items_count === 1 ? 'item' : 'itens'}`}
            </span>
          </div>
          <time dateTime={item.occurred_at}>
            {new Date(item.occurred_at).toLocaleString('pt-BR')}
          </time>
          <span className="activity-number">{String(index + 1).padStart(2, '0')}</span>
        </Reveal>
      ))}
    </div>
  );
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
    endpoints
      .profile()
      .then((value) => {
        if (alive) {
          setProfile(value);
          setExists(true);
          setError('');
          setLoadFailed(false);
        }
      })
      .catch((cause: unknown) => {
        if (!alive) return;
        if (cause instanceof ApiError && cause.status === 404) {
          setProfile(emptyProfile);
          setExists(false);
          setError('');
          setLoadFailed(false);
        } else {
          setError(
            cause instanceof ApiError ? cause.message : 'Não foi possível carregar seu perfil.',
          );
          setLoadFailed(true);
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [reloadKey]);

  useEffect(() => {
    let alive = true;
    endpoints
      .user()
      .then((value) => {
        if (alive) {
          setAccount(value);
          setLinkedProviders(value.linked_providers);
          setHasPassword(value.has_password);
          setAccountError('');
        }
      })
      .catch((cause: unknown) => {
        if (!alive) return;
        setAccountError(
          cause instanceof ApiError
            ? cause.message
            : 'Não foi possível carregar os dados da sua conta.',
        );
      })
      .finally(() => {
        if (alive) setAccountLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [reloadKey]);

  useEffect(() => {
    let alive = true;
    endpoints
      .oauthProviders()
      .then((providers: unknown) => {
        if (alive) setAvailableProviders(Array.isArray(providers) ? (providers as string[]) : []);
      })
      .catch(() => {
        if (alive) setAvailableProviders([]);
      });
    return () => {
      alive = false;
    };
  }, [reloadKey]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setNotice('');
    setError('');
    try {
      const basics = {
        name: profile.name,
        professional_summary: profile.professional_summary,
        location: profile.location,
        technical_skills: profile.technical_skills,
        behavioral_skills: profile.behavioral_skills,
        technologies: profile.technologies,
      };
      setProfile(await endpoints.saveProfile(basics, exists));
      setExists(true);
      setNotice('Salvo com sucesso.');
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        setError(`${cause.message} Seus dados foram recarregados.`);
        setLoading(true);
        setReloadKey((n) => n + 1);
      } else {
        setError(cause instanceof ApiError ? cause.message : 'Não foi possível salvar o perfil.');
      }
    } finally {
      setSaving(false);
    }
  }

  async function saveAccount(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setAccountError('');
    setNotice('');
    try {
      await endpoints.updateProfile({
        full_name: account?.full_name ?? null,
        display_name: account?.display_name ?? null,
        phone: account?.phone ?? null,
        phone_consent: account?.has_phone_consent ?? false,
      });
      setNotice('Dados da conta atualizados.');
      setReloadKey((n) => n + 1);
    } catch (cause) {
      setAccountError(
        cause instanceof ApiError
          ? cause.message
          : 'Não foi possível atualizar os dados da conta.',
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleSocialLink(provider: string) {
    setError('');
    setNotice('');
    setBusy(true);
    try {
      const resultado = await endpoints.oauthStart(provider, 'link');
      window.location.href = resultado.url;
    } catch (cause) {
      setBusy(false);
      setError(
        cause instanceof ApiError
          ? cause.message
          : 'Não foi possível vincular o provedor. Tente novamente.',
      );
    }
  }

  async function handleUnlink(provider: string) {
    setError('');
    setNotice('');
    setUnlinking(provider);
    try {
      await endpoints.oauthUnlink(provider);
      setReloadKey((n) => n + 1);
      setNotice('Provedor desvinculado.');
    } catch (cause) {
      setError(
        cause instanceof ApiError ? cause.message : 'Não foi possível desvincular o provedor.',
      );
    } finally {
      setUnlinking(null);
    }
  }

  async function requestDeleteByEmail() {
    setError('');
    setDeleteError('');
    setDeleteNotice('');
    setBusy(true);
    try {
      await endpoints.oauthDeleteRequest();
      setDeleteMethod('email');
      setDeleteNotice(
        'Se a sua conta estiver sem senha, você receberá um link de confirmação de exclusão por e-mail.',
      );
    } catch (cause) {
      setDeleteError(
        cause instanceof ApiError
          ? cause.message
          : 'Não foi possível solicitar a exclusão. Tente novamente.',
      );
    } finally {
      setBusy(false);
    }
  }

  async function confirmDeleteByPassword(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setDeleteError('');
    setDeleteNotice('');
    try {
      await endpoints.deleteAccount(deletePassword);
      setDeleteNotice('Conta excluída com sucesso.');
    } catch (cause) {
      setDeleteError(
        cause instanceof ApiError
          ? cause.message
          : 'Não foi possível excluir a conta. Verifique sua senha e tente novamente.',
      );
    } finally {
      setBusy(false);
    }
  }

  if (loading) {
    return (
      <>
        <PageHeader
          eyebrow="SEU PERFIL"
          title="Perfil profissional"
          description="Reúna as informações que ajudam a orientar sua busca."
        />
        <PageState kind="loading" message="Carregando perfil…" />
      </>
    );
  }

  if (loadFailed) {
    return (
      <>
        <PageHeader
          eyebrow="SEU PERFIL"
          title="Perfil profissional"
          description="Reúna as informações que ajudam a orientar sua busca."
        />
        <PageState
          kind="error"
          message={error}
          action={retryButton(() => {
            setLoading(true);
            setReloadKey((n) => n + 1);
          })}
        />
      </>
    );
  }

  const skillText = (items: string[]) => items.join(', ');
  const splitSkills = (text: string) =>
    text
      .split(',')
      .map((part) => part.trim())
      .filter(Boolean);
  const maskPhone = (phone: string | null) => {
    if (!phone) return 'Não informado';
    const digits = phone.replace(/\D/g, '');
    if (digits.length <= 2) return phone;
    return digits.slice(0, 2) + ' ' + '*'.repeat(Math.max(0, digits.length - 6)) + digits.slice(-4);
  };

  return (
    <>
      <Reveal>
        <PageHeader
          eyebrow="SEU PERFIL"
          title="Perfil profissional"
          description="Edite os dados principais e confira seus registros profissionais."
        />
      </Reveal>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="notice" role="status" aria-live="polite">
          {notice}
        </p>
      )}

      <Reveal revealDelay={0.1}>
        <form className="panel form-panel stack" onSubmit={save}>
          <div className="form-section-title">
            <span>01</span>
            <div>
              <h2>Apresentação</h2>
              <p>Informações usadas pelo Nexus para avaliar compatibilidade.</p>
            </div>
          </div>

          <div className="field-row">
            <div className="field-group">
              <label>
                Nome
                <input
                  className="field-input"
                  value={profile?.name ?? ''}
                  onChange={(e) => setProfile({ ...(profile ?? emptyProfile), name: e.target.value || null })}
                />
              </label>
              <span className="field-help">Seu nome completo.</span>
            </div>
            <div className="field-group">
              <label>
                Localização
                <input
                  className="field-input"
                  value={profile?.location ?? ''}
                  onChange={(e) =>
                    setProfile({ ...(profile ?? emptyProfile), location: e.target.value || null })
                  }
                />
              </label>
              <span className="field-help">Cidade e estado onde você atua.</span>
            </div>
          </div>

          <div className="field-group">
            <label>
              Resumo profissional
              <textarea
                className="field-input"
                rows={5}
                value={profile?.professional_summary ?? ''}
                onChange={(e) =>
                  setProfile({
                    ...(profile ?? emptyProfile),
                    professional_summary: e.target.value || null,
                  })
                }
              />
            </label>
            <span className="field-help">Breve apresentação usada nas candidaturas.</span>
          </div>

          <div className="field-group">
            <label>
              Competências técnicas
              <span className="field-help">Separe por vírgulas</span>
              <input
                className="field-input"
                value={skillText(profile?.technical_skills ?? [])}
                onChange={(e) =>
                  setProfile({
                    ...(profile ?? emptyProfile),
                    technical_skills: splitSkills(e.target.value),
                  })
                }
              />
            </label>
          </div>

          <div className="field-group">
            <label>
              Competências comportamentais
              <span className="field-help">Separe por vírgulas</span>
              <input
                className="field-input"
                value={skillText(profile?.behavioral_skills ?? [])}
                onChange={(e) =>
                  setProfile({
                    ...(profile ?? emptyProfile),
                    behavioral_skills: splitSkills(e.target.value),
                  })
                }
              />
            </label>
          </div>

          <div className="field-group">
            <label>
              Tecnologias
              <span className="field-help">Separe por vírgulas</span>
              <input
                className="field-input"
                value={skillText(profile?.technologies ?? [])}
                onChange={(e) =>
                  setProfile({
                    ...(profile ?? emptyProfile),
                    technologies: splitSkills(e.target.value),
                  })
                }
              />
            </label>
          </div>

          <button className="button button-primary align-start" disabled={saving}>
            {saving ? 'Salvando…' : 'Salvar perfil'}
          </button>
        </form>
      </Reveal>

      <Reveal revealDelay={0.2}>
        <ReadOnlyProfile profile={profile} />
      </Reveal>

      {!accountLoading && account && (
        <Reveal revealDelay={0.3}>
          <section className="panel form-panel stack account-section">
            <div className="form-section-title">
              <span>02</span>
              <div>
                <h2>Dados da conta</h2>
                <p>Nome, apelido e telefone da sua conta Nexus.</p>
              </div>
            </div>

            {accountError && (
              <p className="error" role="alert">
                {accountError}
              </p>
            )}

            <form className="glass-inner stack" onSubmit={saveAccount}>
              <div className="field-row">
                <div className="field-group">
                  <label>
                    Nome completo
                    <input
                      className="field-input"
                      required
                      value={account.full_name ?? ''}
                      onChange={(e) =>
                        setAccount({ ...account, full_name: e.target.value || null })
                      }
                    />
                  </label>
                  <span className="field-help">Nome usado em documentos.</span>
                </div>
                <div className="field-group">
                  <label>
                    Como prefere ser chamado(a)
                    <input
                      className="field-input"
                      required
                      value={account.display_name ?? ''}
                      onChange={(e) =>
                        setAccount({ ...account, display_name: e.target.value || null })
                      }
                    />
                  </label>
                  <span className="field-help">Nome de exibição.</span>
                </div>
              </div>
              <div className="field-group">
                <label>
                  Telefone
                  <input className="field-input" disabled value={maskPhone(account.phone)} />
                </label>
                <span className="field-help">Exibido mascarado na sua conta.</span>
              </div>
              <button className="button button-primary align-start" disabled={busy}>
                {busy ? 'Salvando…' : 'Salvar dados da conta'}
              </button>
            </form>

            <section className="glass-inner stack">
              <div className="form-section-title">
                <div>
                  <h2>Formas de entrar</h2>
                  <p>Gerencie como você acessa sua conta.</p>
                </div>
              </div>

              <div className="readonly-grid">
                {linkedProviders.map((provider) => {
                  const podeDesvincular = hasPassword || linkedProviders.length > 1;
                  return (
                    <label key={provider} className="check-row panel-chip">
                      <input type="checkbox" checked disabled onChange={() => {}} />
                      {provider.charAt(0).toUpperCase() + provider.slice(1)}
                      <small style={{ marginLeft: 'auto' }}>
                        {podeDesvincular
                          ? 'Vinculado'
                          : 'Único meio de acesso — não pode desvincular'}
                      </small>
                      {podeDesvincular && (
                        <button
                          type="button"
                          className="text-button"
                          disabled={unlinking === provider}
                          onClick={() => void handleUnlink(provider)}
                        >
                          {unlinking === provider ? 'Removendo…' : 'Desvincular'}
                        </button>
                      )}
                    </label>
                  );
                })}
                {availableProviders
                  .filter((provider) => !linkedProviders.includes(provider))
                  .map((provider) => (
                    <button
                      key={provider}
                      type="button"
                      className="button button-quiet"
                      disabled={busy}
                      onClick={() => void handleSocialLink(provider)}
                    >
                      Vincular com {provider.charAt(0).toUpperCase() + provider.slice(1)}
                    </button>
                  ))}
                {availableProviders.length === 0 && linkedProviders.length === 0 && (
                  <p className="field-help">Nenhum provedor social disponível.</p>
                )}
              </div>
            </section>

            <section className="glass-inner danger-zone stack">
              <div className="form-section-title">
                <div>
                  <h2>Excluir conta</h2>
                  <p>A exclusão apaga sua conta e todos os seus dados de forma irreversível.</p>
                </div>
              </div>

              {deleteError && (
                <p className="error" role="alert">
                  {deleteError}
                </p>
              )}
              {deleteNotice && (
                <p className="notice" role="status">
                  {deleteNotice}
                </p>
              )}

              {hasPassword && deleteMethod === null && (
                <>
                  <p className="field-help">Informe sua senha atual para excluir a conta.</p>
                  <form onSubmit={confirmDeleteByPassword} className="stack">
                    <label>
                      Senha atual
                      <input
                        className="field-input"
                        type="password"
                        required
                        value={deletePassword}
                        onChange={(e) => setDeletePassword(e.target.value)}
                      />
                    </label>
                    <button className="button button-danger align-start" disabled={busy}>
                      <Trash2 size={14} strokeWidth={1.8} />
                      {busy ? 'Excluindo…' : 'Excluir minha conta'}
                    </button>
                  </form>
                  <button
                    type="button"
                    className="text-button"
                    onClick={() => setDeleteMethod('email')}
                  >
                    Não lembro da senha? Enviar link de confirmação para o meu e-mail
                  </button>
                </>
              )}

              {!hasPassword && deleteMethod === null && (
                <>
                  <p className="field-help">
                    Sua conta não tem senha. Confirme o e-mail para excluir a conta.
                  </p>
                  <button
                    className="button button-danger align-start"
                    disabled={busy}
                    onClick={requestDeleteByEmail}
                  >
                    {busy ? 'Solicitando…' : 'Enviar link de confirmação para o meu e-mail'}
                  </button>
                </>
              )}

              {deleteMethod === 'email' && (
                <>
                  <p className="notice" role="status">
                    {deleteNotice || 'Link de confirmação enviado para o seu e-mail.'}
                  </p>
                  <button className="text-button" onClick={() => setDeleteMethod(null)}>
                    Voltar
                  </button>
                </>
              )}
            </section>
          </section>
        </Reveal>
      )}
    </>
  );
}

function ReadOnlyProfile({ profile }: { profile: Profile }) {
  const period = (start: string | null, end: string | null, current = false) =>
    [start, current ? 'atual' : end].filter(Boolean).join(' — ') || 'Período não informado';

  const sections: Array<[string, string[]]> = [
    [
      'Experiência',
      (profile?.experience ?? []).map((item) =>
        [item.role, item.organization, period(item.start_date, item.end_date, item.is_current), item.description]
          .filter(Boolean)
          .join(' · '),
      ),
    ],
    [
      'Formação',
      (profile?.education ?? []).map((item) =>
        [item.degree ?? 'Formação', item.field_of_study, item.institution, period(item.start_date, item.end_date), item.description]
          .filter(Boolean)
          .join(' · '),
      ),
    ],
    ['Idiomas', (profile?.languages ?? []).map((item) => `${item.name} · ${item.proficiency}`)],
    [
      'Projetos',
      (profile?.projects ?? []).map((item) =>
        [item.name, period(item.start_date, item.end_date), item.description, item.url]
          .filter(Boolean)
          .join(' · '),
      ),
    ],
    [
      'Certificações e cursos',
      (profile?.courses_certifications ?? []).map((item) =>
        [
          item.name,
          item.issuer,
          item.issue_date ? `Emitido em ${item.issue_date}` : null,
          item.expiration_date ? `Expira em ${item.expiration_date}` : null,
          item.credential_url,
        ]
          .filter(Boolean)
          .join(' · '),
      ),
    ],
    ['Links', (profile?.links ?? []).map((item) => `${item.label} · ${item.url}`)],
  ];

  return (
    <section className="readonly-section">
      <div className="section-heading">
        <div>
          <p className="eyebrow">DADOS REGISTRADOS</p>
          <h2>Histórico profissional</h2>
        </div>
        <span className="badge">Somente leitura</span>
      </div>

      <div className="readonly-grid">
        {sections.map(([label, entries]) => (
          <details className="accordion panel" key={label}>
            <summary>
              <span>{label}</span>
              <span className="accordion-count">{entries.length}</span>
            </summary>
            {entries.length ? (
              <ul>
                {entries.map((entry) => (
                  <li key={entry}>{entry}</li>
                ))}
              </ul>
            ) : (
              <p className="muted">Nenhum registro informado.</p>
            )}
          </details>
        ))}
      </div>

      <p className="field-help">
        Experiências, formação, idiomas, projetos, certificações e links podem ser consultados aqui; a API atual não oferece edição parcial desses registros nesta tela.
      </p>
    </section>
  );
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
    endpoints
      .criteria()
      .then((value) => {
        if (alive) {
          setCriteria(value);
          setExists(true);
          setError('');
          setLoadFailed(false);
        }
      })
      .catch((cause: unknown) => {
        if (!alive) return;
        if (cause instanceof ApiError && cause.status === 404) {
          setCriteria(emptyCriteria);
          setExists(false);
          setLoadFailed(false);
        } else {
          setError(
            cause instanceof ApiError ? cause.message : 'Não foi possível carregar os critérios.',
          );
          setLoadFailed(true);
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [reloadKey]);

  async function save(event: FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError('');
    setNotice('');
    try {
      setCriteria(await endpoints.saveCriteria(criteria, exists));
      setExists(true);
      setNotice('Salvo com sucesso.');
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        setError(`${cause.message} Os critérios atuais foram recarregados.`);
        setLoading(true);
        setReloadKey((n) => n + 1);
      } else {
        setError(
          cause instanceof ApiError ? cause.message : 'Não foi possível salvar os critérios.',
        );
      }
    } finally {
      setSaving(false);
    }
  }

  if (loading) {
    return (
      <>
        <PageHeader
          eyebrow="DIREÇÃO DA BUSCA"
          title="Critérios de busca"
          description="Defina o tipo de oportunidade que faz sentido para você."
        />
        <PageState kind="loading" message="Carregando critérios…" />
      </>
    );
  }

  if (loadFailed) {
    return (
      <>
        <PageHeader
          eyebrow="DIREÇÃO DA BUSCA"
          title="Critérios de busca"
          description="Defina o tipo de oportunidade que faz sentido para você."
        />
        <PageState
          kind="error"
          message={error}
          action={retryButton(() => {
            setLoading(true);
            setReloadKey((n) => n + 1);
          })}
        />
      </>
    );
  }

  return (
    <>
      <Reveal>
        <PageHeader
          eyebrow="DIREÇÃO DA BUSCA"
          title="Critérios de busca"
          description="Essas preferências orientam a busca e a compatibilidade das vagas."
        />
      </Reveal>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="notice" role="status" aria-live="polite">
          {notice}
        </p>
      )}

      <Reveal revealDelay={0.1}>
        <form className="panel form-panel stack" onSubmit={save}>
          <div className="form-section-title">
            <span>01</span>
            <div>
              <h2>Oportunidade desejada</h2>
              <p>Campos vazios permanecem sem preferência definida.</p>
            </div>
          </div>

          <div className="field-row">
            <div className="field-group">
              <label>
                Área profissional
                <input
                  className="field-input"
                  value={criteria.professional_area ?? ''}
                  onChange={(e) =>
                    setCriteria({ ...criteria, professional_area: e.target.value || null })
                  }
                />
              </label>
              <span className="field-help">Ex.: Engenharia de software, Design, Vendas.</span>
            </div>
            <div className="field-group">
              <label>
                Cargo desejado
                <input
                  className="field-input"
                  value={criteria.desired_title ?? ''}
                  onChange={(e) =>
                    setCriteria({ ...criteria, desired_title: e.target.value || null })
                  }
                />
              </label>
              <span className="field-help">Ex.: Desenvolvedor front-end.</span>
            </div>
          </div>
          <div className="field-row">
            <div className="field-group">
              <label>
                Localização
                <input
                  className="field-input"
                  value={criteria.location ?? ''}
                  onChange={(e) => setCriteria({ ...criteria, location: e.target.value || null })}
                />
              </label>
              <span className="field-help">Cidade, estado ou remoto.</span>
            </div>
            <div className="field-group">
              <label>
                Senioridade
                <input
                  className="field-input"
                  value={criteria.seniority ?? ''}
                  onChange={(e) => setCriteria({ ...criteria, seniority: e.target.value || null })}
                />
              </label>
              <span className="field-help">Ex.: Júnior, Pleno, Sênior.</span>
            </div>
          </div>
          <div className="field-group">
            <label>
              Modalidade
              <select
                className="field-input"
                value={criteria.work_mode ?? ''}
                onChange={(e) => setCriteria({ ...criteria, work_mode: e.target.value || null })}
              >
                <option value="">Sem preferência</option>
                <option value="remoto">Remoto</option>
                <option value="híbrido">Híbrido</option>
                <option value="presencial">Presencial</option>
              </select>
            </label>
            <span className="field-help">Como você prefere trabalhar.</span>
          </div>
          <div className="field-group">
            <label>
              Competências
              <span className="field-help">Separe por vírgulas</span>
              <input
                className="field-input"
                value={criteria.skills.join(', ')}
                onChange={(e) =>
                  setCriteria({
                    ...criteria,
                    skills: e.target.value
                      .split(',')
                      .map((part) => part.trim())
                      .filter(Boolean),
                  })
                }
              />
            </label>
          </div>
          <div className="field-row">
            <div className="field-group">
              <label>
                Salário mínimo
                <input
                  className="field-input"
                  type="number"
                  min="0"
                  step="0.01"
                  value={criteria.salary_min ?? ''}
                  onChange={(e) => setCriteria({ ...criteria, salary_min: e.target.value || null })}
                />
              </label>
              <span className="field-help">Valor mensal em reais.</span>
            </div>
            <div className="field-group">
              <label>
                Salário máximo
                <input
                  className="field-input"
                  type="number"
                  min="0"
                  step="0.01"
                  value={criteria.salary_max ?? ''}
                  onChange={(e) => setCriteria({ ...criteria, salary_max: e.target.value || null })}
                />
              </label>
              <span className="field-help">Valor mensal em reais.</span>
            </div>
          </div>

          <button className="button button-primary align-start" disabled={saving}>
            {saving ? 'Salvando…' : 'Salvar critérios'}
          </button>
        </form>
      </Reveal>
    </>
  );
}

function VacancyCard({
  id,
  vacancy,
  score,
  onSave,
  saved = false,
}: {
  id: string;
  vacancy: Vacancy;
  score?: number;
  onSave?: () => void;
  saved?: boolean;
}) {
  return (
    <article className="card panel card-interactive vacancy-card fade-in">
      <div className="card-header">
        <span
          className={`badge badge-${
            vacancy.work_mode === 'remoto'
              ? 'accent'
              : vacancy.work_mode === 'híbrido'
                ? 'warning'
                : 'info'
          }`}
        >
          {vacancy.work_mode ?? 'Modalidade não informada'}
        </span>
        {score !== undefined && (
          <span className="score">
            {Math.round(score)}% <small>compatibilidade</small>
          </span>
        )}
      </div>
      <div className="card-body">
        <h3 className="card-title">
          <Link to={`/vagas/${id}`}>{vacancy.title}</Link>
        </h3>
        <p className="card-subtitle">
          {[vacancy.company, vacancy.location, vacancy.seniority].filter(Boolean).join(' · ') ||
            'Empresa e localização não informadas'}
        </p>
        <p className="vacancy-description">
          {vacancy.description || `${vacancy.requirements.length} requisito(s) listados na vaga.`}
        </p>
      </div>
      <div className="card-footer">
        <Link className="text-link" to={`/vagas/${id}`}>
          Ver detalhes <ArrowRight size={13} strokeWidth={1.8} aria-hidden="true" />
        </Link>
        {onSave && (
          <button className="button button-small button-quiet" onClick={onSave}>
            <Bookmark size={13} strokeWidth={1.8} />
            {saved ? 'Remover salva' : 'Salvar vaga'}
          </button>
        )}
      </div>
    </article>
  );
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

  useEffect(() => {
    let alive = true;
    endpoints
      .savedJobs()
      .then((value) => {
        if (alive) {
          setSavedJobs(value);
          setError('');
        }
      })
      .catch((cause: unknown) => {
        if (alive) {
          setError(
            cause instanceof ApiError ? cause.message : 'Não foi possível carregar vagas salvas.',
          );
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [reloadKey]);

  async function runSearch() {
    setSearching(true);
    setError('');
    setNotice('');
    setResults(null);
    setAttribution(null);
    try {
      const response = await endpoints.search();
      const providerFailures = response.search?.failures ?? [];
      const hasKeyOrLimitFailure = providerFailures.some(
        (f) => f.code === 'chave_invalida' || f.code === 'limite_atingido',
      );
      const hasTemporaryFailure = providerFailures.some(
        (f) => f.code === 'falha_temporaria' || f.code === 'timeout_provedor',
      );

      if (response.reason_code === 'no_providers_configured') {
        setNotice(
          'Nexus em espera: nenhum provedor de vagas configurado. Nenhuma vaga foi simulada.',
        );
      } else if (response.reason_code === 'criteria_missing') {
        setNotice('Defina seus critérios de busca antes de pesquisar.');
      } else if (hasKeyOrLimitFailure) {
        setNotice(
          'O provedor recusou a chave de acesso ou o limite de consultas foi atingido. Verifique a configuração do Adzuna.',
        );
        setResults(response.search);
      } else if (hasTemporaryFailure) {
        setNotice(
          'Falha temporária ao consultar os provedores de vagas. Tente novamente em instantes.',
        );
        setResults(response.search);
      } else if (response.reason_code === 'partial_provider_failure') {
        setNotice(MISSING_LABELS[response.reason_code]);
        setResults(response.search);
      } else if (response.reason_code) {
        setNotice(MISSING_LABELS[response.reason_code] ?? 'A busca foi bloqueada pela API.');
      } else {
        setResults(response.search);
      }

      if (response.search?.provider_ids?.includes('adzuna')) {
        setAttribution('Vagas fornecidas por Adzuna');
      }
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível buscar vagas.');
    } finally {
      setSearching(false);
    }
  }

  async function toggleSaved(id: string) {
    setError('');
    try {
      if (savedJobs.some((item) => item.vacancy_id === id)) {
        await endpoints.removeSavedJob(id);
        setSavedJobs((items) => items.filter((item) => item.vacancy_id !== id));
      } else {
        const saved = await endpoints.saveJob(id);
        setSavedJobs((items) => [saved, ...items]);
      }
    } catch (cause) {
      setError(
        cause instanceof ApiError
          ? cause.message
          : 'Não foi possível atualizar as vagas salvas.',
      );
    }
  }

  if (loading) {
    return (
      <>
        <PageHeader
          eyebrow="OPORTUNIDADES"
          title="Vagas"
          description="Vagas salvas na sua conta e buscas feitas pela API."
        />
        <PageState kind="loading" message="Carregando vagas salvas…" />
      </>
    );
  }

  return (
    <>
      <Reveal>
        <PageHeader
          eyebrow="OPORTUNIDADES"
          title="Vagas"
          description="Consulte sua lista pessoal ou solicite uma nova busca ao Nexus."
        >
          <button className="button button-primary" onClick={runSearch} disabled={searching}>
            <Search size={15} strokeWidth={1.9} />
            {searching ? 'Buscando…' : 'Buscar vagas'}
          </button>
        </PageHeader>
      </Reveal>

      {error && (
        <div className="error" role="alert">
          {error} {retryButton(() => setReloadKey((n) => n + 1))}
        </div>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}

      {results && (
        <Reveal revealDelay={0.08}>
          <section className="jobs-section">
            <div className="section-title">
              <div>
                <p className="eyebrow">RESULTADO DA API</p>
                <h2>
                  {results.items.length
                    ? `${results.items.length} vagas encontradas`
                    : 'Busca concluída'}
                </h2>
              </div>
              <div className="panel attribution-pill">
                <p className="muted">{results.message}</p>
                {attribution && <p className="tiny muted">{attribution}</p>}
              </div>
            </div>

            {results.items.length ? (
              <div className="jobs-grid">
                {results.items.map((item) => (
                  <VacancyCard
                    key={item.vacancy_id}
                    id={item.vacancy_id}
                    vacancy={item.vacancy}
                    score={item.compatibility.score}
                    onSave={() => toggleSaved(item.vacancy_id)}
                    saved={savedJobs.some((job) => job.vacancy_id === item.vacancy_id)}
                  />
                ))}
              </div>
            ) : (
              <PageState kind="empty" message="A API não retornou vagas para esta busca." />
            )}
          </section>
        </Reveal>
      )}

      <Reveal revealDelay={0.14}>
        <section className="jobs-section">
          <div className="section-title">
            <div>
              <p className="eyebrow">SUA LISTA</p>
              <h2>Vagas salvas</h2>
            </div>
            <span className="badge badge-accent">{savedJobs.length} registradas</span>
          </div>

          {savedJobs.length ? (
            <div className="jobs-grid">
              {savedJobs.map((job) => (
                <VacancyCard
                  key={job.vacancy_id}
                  id={job.vacancy_id}
                  vacancy={job.vacancy}
                  onSave={() => toggleSaved(job.vacancy_id)}
                  saved
                />
              ))}
            </div>
          ) : (
            <PageState kind="empty" message="Você ainda não salvou vagas." />
          )}
        </section>
      </Reveal>
    </>
  );
}

export function VacancyDetailPage() {
  const { id = '' } = useParams();
  const [vacancy, setVacancy] = useState<Vacancy | null>(null);
  const [compatibility, setCompatibility] = useState<{
    score: number;
    coverage: number;
    assessments: Array<{
      description: string;
      status: string;
      explanation: string;
      evidence: string[];
    }>;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [working, setWorking] = useState(false);
  const navigate = useNavigate();

  useEffect(() => {
    let alive = true;
    Promise.allSettled([
      endpoints.savedJobs(),
      endpoints.searchResults(),
      endpoints.compatibility(id),
    ])
      .then(([saved, result, compatible]) => {
        if (!alive) return;
        const savedMatch =
          saved.status === 'fulfilled'
            ? saved.value.find((item) => item.vacancy_id === id)?.vacancy
            : undefined;
        const resultMatch =
          result.status === 'fulfilled'
            ? result.value.items.find((item) => item.vacancy_id === id)?.vacancy
            : undefined;
        setVacancy(savedMatch ?? resultMatch ?? null);
        if (compatible.status === 'fulfilled') setCompatibility(compatible.value.compatibility);
        if (!savedMatch && !resultMatch) {
          setError('Não foi possível localizar esta vaga na lista da API.');
        }
      })
      .catch(() => setError('Não foi possível carregar os detalhes da vaga.'))
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [id]);

  async function prepare() {
    setWorking(true);
    setError('');
    setNotice('');
    try {
      const response = await endpoints.prepareDraft(id);
      if (response.draft) navigate(`/rascunhos?focus=${response.draft.id}`);
      else {
        setNotice(
          response.reason_code
            ? MISSING_LABELS[response.reason_code] ?? 'A API não preparou o rascunho.'
            : 'A API não preparou o rascunho.',
        );
      }
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível preparar o rascunho.');
    } finally {
      setWorking(false);
    }
  }

  if (loading) return <PageState kind="loading" message="Carregando detalhes…" />;
  if (!vacancy) {
    return (
      <>
        <PageHeader
          eyebrow="OPORTUNIDADE"
          title="Vaga indisponível"
          description="A API não retornou os dados desta vaga."
        />
        <PageState kind="error" message={error} />
        <Link className="text-link" to="/vagas">
          ← Voltar para vagas
        </Link>
      </>
    );
  }

  return (
    <>
      <Reveal>
        <PageHeader
          eyebrow="OPORTUNIDADE"
          title={vacancy.title}
          description={
            [vacancy.company, vacancy.location, vacancy.work_mode].filter(Boolean).join(' · ') ||
            'Detalhes retornados pela API'
          }
        >
          <button className="button button-primary" onClick={prepare} disabled={working}>
            <Sparkles size={15} strokeWidth={1.8} />
            {working ? 'Preparando…' : 'Preparar rascunho'}
          </button>
        </PageHeader>
      </Reveal>

      <Link className="text-link back-link" to="/vagas">
        ← Todas as vagas
      </Link>

      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}

      <div className="detail-grid">
        <Reveal className="panel detail-panel" revealDelay={0.1}>
          <div className="detail-section-header">
            <p className="eyebrow">DESCRIÇÃO</p>
            <h2>Sobre a oportunidade</h2>
          </div>
          <p className="long-copy">
            {vacancy.description || 'A API não informou uma descrição para esta vaga.'}
          </p>
          <div className="data-grid">
            <div className="data-pair">
              <dt>Área</dt>
              <dd>{vacancy.professional_area || 'Não informada'}</dd>
            </div>
            <div className="data-pair">
              <dt>Senioridade</dt>
              <dd>{vacancy.seniority || 'Não informada'}</dd>
            </div>
            <div className="data-pair">
              <dt>Faixa salarial</dt>
              <dd>
                {vacancy.salary_min || vacancy.salary_max
                  ? `${vacancy.salary_currency ?? ''} ${vacancy.salary_min ?? '—'} – ${vacancy.salary_max ?? '—'}`
                  : 'Não informada'}
              </dd>
            </div>
            <div className="data-pair">
              <dt>Publicada</dt>
              <dd>
                {vacancy.published_at
                  ? new Date(vacancy.published_at).toLocaleDateString('pt-BR')
                  : 'Data não informada'}
              </dd>
            </div>
          </div>
          {vacancy.original_url && (
            <a
              className="button button-quiet align-start original-link"
              href={vacancy.original_url}
              target="_blank"
              rel="noreferrer"
            >
              Abrir fonte original
              <ExternalLink size={14} strokeWidth={1.8} />
            </a>
          )}
        </Reveal>

        <Reveal className="panel detail-panel compatibility-panel" revealDelay={0.2}>
          <div className="detail-section-header">
            <p className="eyebrow">COMPATIBILIDADE</p>
            <h2>Compatibilidade com seu perfil</h2>
          </div>
          {compatibility ? (
            <>
              <strong className="compat-score">
                {Math.round(compatibility.score)}
                <small>%</small>
              </strong>
              <p className="muted">Cobertura de critérios: {Math.round(compatibility.coverage)}%</p>
              {compatibility.assessments.map((item, index) => (
                <details className="assessment" key={`${item.description}-${index}`}>
                  <summary>
                    <span className={`assessment-status status-${item.status}`}>
                      {item.status === 'matched'
                        ? 'Compatível'
                        : item.status === 'missing'
                          ? 'Ausente'
                          : 'Parcial'}
                    </span>
                    {item.description}
                  </summary>
                  <p>{item.explanation}</p>
                  {item.evidence.length > 0 && (
                    <p className="field-help">Evidências: {item.evidence.join(', ')}</p>
                  )}
                </details>
              ))}
            </>
          ) : (
            <PageState
              kind="empty"
              message="Compatibilidade indisponível para esta vaga ou perfil."
            />
          )}
        </Reveal>
      </div>
    </>
  );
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

  useEffect(() => {
    let alive = true;
    endpoints
      .drafts()
      .then((value) => {
        if (alive) {
          setDrafts(value);
          setError('');
        }
      })
      .catch((cause: unknown) => {
        if (alive) {
          setError(
            cause instanceof ApiError ? cause.message : 'Não foi possível carregar rascunhos.',
          );
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [reloadKey]);

  async function saveDraft(draft: Draft, element: HTMLDetailsElement) {
    setBusyId(draft.id);
    setError('');
    setNotice('');
    const edits = Array.from(element.querySelectorAll<HTMLTextAreaElement>('[data-draft-item]'))
      .filter((field) => field.dataset.original !== field.value)
      .map((field) => ({ item_id: field.dataset.draftItem ?? '', content: field.value }));
    const pending = Array.from(element.querySelectorAll<HTMLInputElement>('[data-pending]'))
      .filter((field) => field.checked && field.dataset.pendingResolved !== 'true')
      .map((field) => field.dataset.pending ?? '');
    if (!edits.length && !pending.length) {
      setBusyId('');
      setNotice('Nenhuma alteração para salvar.');
      return;
    }
    try {
      const updated = await endpoints.editDraft(draft, edits, pending);
      setDrafts((items) => items.map((item) => (item.id === updated.id ? updated : item)));
      setNotice('Rascunho atualizado.');
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        setError(`${cause.message} Recarregue a lista antes de editar novamente.`);
      } else {
        setError(
          cause instanceof ApiError ? cause.message : 'Não foi possível salvar o rascunho.',
        );
      }
    } finally {
      setBusyId('');
    }
  }

  async function removeDraft(id: string) {
    setBusyId(id);
    setError('');
    try {
      await endpoints.deleteDraft(id);
      setDrafts((items) => items.filter((item) => item.id !== id));
      setNotice('Rascunho excluído.');
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Não foi possível excluir o rascunho.');
    } finally {
      setBusyId('');
    }
  }

  async function regenerate(draft: Draft) {
    setBusyId(draft.id);
    setError('');
    try {
      const next = await endpoints.regenerateDraft(draft.vacancy_id);
      setDrafts((items) => items.map((item) => (item.id === next.id ? next : item)));
      setNotice('Rascunho regenerado com os dados atuais.');
    } catch (cause) {
      setError(
        cause instanceof ApiError ? cause.message : 'Não foi possível regenerar o rascunho.',
      );
    } finally {
      setBusyId('');
    }
  }

  async function createApplication(draft: Draft) {
    setBusyId(draft.id);
    setError('');
    try {
      const application = await endpoints.createApplication({
        vacancy_id: draft.vacancy_id,
        draft_id: draft.id,
      });
      navigate(`/candidaturas/${application.id}`);
    } catch (cause) {
      setError(
        cause instanceof ApiError ? cause.message : 'Não foi possível criar a candidatura.',
      );
    } finally {
      setBusyId('');
    }
  }

  if (loading) {
    return (
      <>
        <PageHeader
          eyebrow="PREPARAÇÃO"
          title="Rascunhos"
          description="Revise conteúdos gerados a partir das suas informações."
        />
        <PageState kind="loading" message="Carregando rascunhos…" />
      </>
    );
  }

  return (
    <>
      <Reveal>
        <PageHeader
          eyebrow="PREPARAÇÃO"
          title="Rascunhos"
          description="Revise conteúdo, fontes e pendências antes de acompanhar uma candidatura."
        />
      </Reveal>

      {error && (
        <p className="error" role="alert">
          {error} {retryButton(() => setReloadKey((n) => n + 1))}
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}

      {!drafts.length ? (
        <PageState kind="empty" message="Nenhum rascunho foi preparado ainda." />
      ) : (
        <div className="draft-list">
          {drafts.map((draft, index) => (
            <Reveal key={draft.id} revealDelay={Math.min(index * 0.08, 0.4)}>
              <details
                className="draft-card panel card"
                open={searchParams.get('focus') === draft.id}
              >
                <summary>
                  <div>
                    <p className="eyebrow">
                      ATUALIZADO {new Date(draft.updated_at).toLocaleDateString('pt-BR')}
                    </p>
                    <h2>Rascunho · {draft.items.length} itens</h2>
                    <span className="muted">
                      {draft.pending.filter((item) => !item.resolved).length} pendência(s) em aberto
                    </span>
                  </div>
                  <span className="accordion-count">v{draft.version}</span>
                </summary>

                <div className="draft-content">
                  {draft.items.map((item) => (
                    <label className="draft-item" key={item.id}>
                      <span>
                        {item.label}{' '}
                        <small>
                          {item.item_type}
                          {item.user_edited ? ' · editado' : ''}
                        </small>
                      </span>
                      <textarea
                        className="field-input"
                        rows={4}
                        defaultValue={item.content}
                        data-draft-item={item.id}
                        data-original={item.content}
                      />
                      <small>
                        Origem:{' '}
                        {item.sources.length ? item.sources.join(' · ') : 'sem origem registrada'}
                      </small>
                    </label>
                  ))}

                  <section className="pending-list">
                    <h3>Pendências</h3>
                    {draft.pending.length ? (
                      draft.pending.map((pending) => (
                        <label className="check-row" key={pending.id}>
                          <input
                            type="checkbox"
                            data-pending={pending.id}
                            data-pending-resolved={pending.resolved}
                            defaultChecked={pending.resolved}
                            disabled={pending.resolved}
                          />
                          <span>{pending.description}</span>
                          <small>{pending.key}</small>
                        </label>
                      ))
                    ) : (
                      <p className="muted">Sem pendências registradas.</p>
                    )}
                  </section>

                  <div className="button-row">
                    <button
                      className="button button-primary"
                      disabled={busyId === draft.id}
                      onClick={(event) => {
                        const details = event.currentTarget.closest('details');
                        if (details) void saveDraft(draft, details);
                      }}
                    >
                      {busyId === draft.id ? 'Salvando…' : 'Salvar alterações'}
                    </button>
                    <button
                      className="button button-quiet"
                      disabled={busyId === draft.id}
                      onClick={() => void regenerate(draft)}
                    >
                      <RefreshCw size={14} strokeWidth={1.8} />
                      Regenerar
                    </button>
                    <button
                      className="button button-quiet"
                      disabled={busyId === draft.id}
                      onClick={() => void createApplication(draft)}
                    >
                      <Paperclip size={14} strokeWidth={1.8} />
                      Criar candidatura
                    </button>
                    <button
                      className="button button-danger"
                      disabled={busyId === draft.id}
                      onClick={() => void removeDraft(draft.id)}
                    >
                      <Trash2 size={14} strokeWidth={1.8} />
                      Excluir
                    </button>
                  </div>
                </div>
              </details>
            </Reveal>
          ))}
        </div>
      )}
    </>
  );
}

export function ApplicationsPage() {
  const [items, setItems] = useState<ApplicationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let alive = true;
    endpoints
      .applications(status || undefined)
      .then((data) => {
        if (alive) {
          setItems(data.items);
          setError('');
        }
      })
      .catch((cause: unknown) => {
        if (alive) {
          setError(
            cause instanceof ApiError ? cause.message : 'Não foi possível carregar candidaturas.',
          );
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [status, reloadKey]);

  return (
    <>
      <Reveal>
        <PageHeader
          eyebrow="ACOMPANHAMENTO"
          title="Candidaturas"
          description="Acompanhe estados, observações e o histórico de cada oportunidade."
        >
          <div className="filter-group">
            <label className="field-label" htmlFor="app-status-filter">
              <Filter size={13} strokeWidth={1.8} />
              Filtrar por estado
            </label>
            <select
              id="app-status-filter"
              className="field-input"
              value={status}
              onChange={(event) => setStatus(event.target.value)}
            >
              <option value="">Todos os estados</option>
              {Object.entries(STATUS_LABELS).map(([key, label]) => (
                <option value={key} key={key}>
                  {label}
                </option>
              ))}
            </select>
          </div>
        </PageHeader>
      </Reveal>

      {error && (
        <PageState
          kind="error"
          message={error}
          action={retryButton(() => setReloadKey((n) => n + 1))}
        />
      )}
      {loading && <PageState kind="loading" message="Carregando candidaturas…" />}
      {!loading && !error && !items.length && (
        <PageState kind="empty" message="Nenhuma candidatura encontrada para este filtro." />
      )}
      {!loading && !!items.length && (
        <div className="application-list">
          {items.map((item, index) => (
            <Reveal key={item.id} revealDelay={Math.min(index * 0.06, 0.36)}>
              <Link
                className="application-row panel list-item card-interactive"
                to={`/candidaturas/${item.id}`}
              >
                <div className="list-item-content">
                  <h2 className="list-item-title">{item.vacancy_title}</h2>
                  <p className="list-item-subtitle">
                    {item.company_name || 'Empresa não informada'}
                  </p>
                </div>
                <span className={`status-pill status-${item.status}`}>
                  {STATUS_LABELS[item.status]}
                </span>
                <time>{new Date(item.updated_at).toLocaleDateString('pt-BR')}</time>
                <ArrowRight size={15} strokeWidth={1.8} aria-hidden="true" />
              </Link>
            </Reveal>
          ))}
        </div>
      )}
    </>
  );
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

  useEffect(() => {
    let alive = true;
    endpoints
      .application(id)
      .then((value) => {
        if (alive) {
          setApplication(value);
          setNotes(value.notes ?? '');
          setError('');
        }
      })
      .catch((cause: unknown) => {
        if (alive) {
          setError(
            cause instanceof ApiError ? cause.message : 'Não foi possível carregar a candidatura.',
          );
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [id, reloadKey]);

  async function action(run: () => Promise<Application>, success: string) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const updated = await run();
      setApplication(updated);
      setNotes(updated.notes ?? '');
      setNotice(success);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 409) {
        setError(`${cause.message} Recarregue o detalhe para sincronizar a versão.`);
      } else {
        setError(
          cause instanceof ApiError ? cause.message : 'Não foi possível atualizar a candidatura.',
        );
      }
    } finally {
      setBusy(false);
    }
  }

  if (loading) return <PageState kind="loading" message="Carregando candidatura…" />;
  if (!application) {
    return (
      <>
        <PageHeader
          eyebrow="CANDIDATURA"
          title="Registro indisponível"
          description="O detalhe não está disponível."
        />
        <PageState kind="error" message={error} />
      </>
    );
  }

  const transitions = TRANSITIONS[application.status];

  return (
    <>
      <Reveal>
        <PageHeader
          eyebrow="CANDIDATURA"
          title={application.vacancy_title}
          description={application.company_name || 'Empresa não informada'}
        >
          <span className={`status-pill status-${application.status}`}>
            {STATUS_LABELS[application.status]}
          </span>
        </PageHeader>
      </Reveal>

      <Link className="text-link back-link" to="/candidaturas">
        ← Todas as candidaturas
      </Link>

      {error && (
        <p className="error" role="alert">
          {error} {retryButton(() => setReloadKey((n) => n + 1))}
        </p>
      )}
      {notice && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}

      <div className="detail-grid">
        <Reveal className="panel detail-panel" revealDelay={0.1}>
          <div className="detail-section-header">
            <p className="eyebrow">SNAPSHOT DA CANDIDATURA</p>
            <h2>Conteúdo registrado</h2>
          </div>
          {application.snapshot.length ? (
            application.snapshot.map((item, index) => (
              <details
                className="snapshot-item"
                key={`${item.item_type}-${item.position}`}
                open={index === 0}
              >
                <summary>{item.label}</summary>
                <p className="long-copy">{item.content}</p>
              </details>
            ))
          ) : (
            <PageState kind="empty" message="Esta candidatura não possui snapshot de rascunho." />
          )}

          <form
            className="stack notes-form"
            onSubmit={(event) => {
              event.preventDefault();
              void action(() => endpoints.patchApplication(application, notes), 'Observações atualizadas.');
            }}
          >
            <div className="field-group">
              <label>
                Observações
                <textarea
                  className="field-input"
                  rows={4}
                  maxLength={10000}
                  value={notes}
                  onChange={(event) => setNotes(event.target.value)}
                />
              </label>
            </div>
            <button className="button button-primary align-start" disabled={busy}>
              Salvar observações
            </button>
          </form>
        </Reveal>

        <Reveal className="panel detail-panel" revealDelay={0.2}>
          <div className="detail-section-header">
            <p className="eyebrow">LINHA DO TEMPO</p>
            <h2>Histórico</h2>
          </div>
          <ol className="timeline">
            {application.history.map((event) => (
              <li key={event.id} className="timeline-item">
                <span className="timeline-point" />
                <time>{new Date(event.occurred_at).toLocaleString('pt-BR')}</time>
                <strong>
                  {event.event_type === 'created'
                    ? 'Candidatura criada'
                    : event.event_type === 'status_changed'
                      ? `Estado: ${event.previous_status ? STATUS_LABELS[event.previous_status] : '—'} → ${event.new_status ? STATUS_LABELS[event.new_status] : '—'}`
                      : `Campos atualizados: ${event.changed_fields.join(', ')}`}
                </strong>
                <small>Origem: {event.origin === 'user' ? 'usuário' : event.origin}</small>
              </li>
            ))}
          </ol>

          {!!transitions.length && (
            <div className="transition-box">
              <h3>Alterar estado</h3>
              {transitions.includes('submitted') && (
                <div className="field-group">
                  <label>
                    Data de envio
                    <input
                      className="field-input"
                      type="date"
                      value={appliedAt}
                      max={new Date().toISOString().slice(0, 10)}
                      onChange={(event) => setAppliedAt(event.target.value)}
                    />
                  </label>
                </div>
              )}
              <div className="button-row">
                {transitions.map((next) => (
                  <button
                    className="button button-small button-quiet"
                    key={next}
                    disabled={busy}
                    onClick={() =>
                      void action(
                        () =>
                          endpoints.changeApplicationStatus(
                            application,
                            next,
                            next === 'submitted' ? appliedAt : undefined,
                          ),
                        `Estado alterado para ${STATUS_LABELS[next]}.`,
                      )
                    }
                  >
                    {STATUS_LABELS[next]}
                  </button>
                ))}
              </div>
            </div>
          )}

          {transitions.includes('cancelled') && (
            <button
              className="button button-danger cancel-app-btn"
              disabled={busy}
              onClick={() =>
                void action(
                  () => endpoints.cancelApplication(application),
                  'Candidatura cancelada.',
                )
              }
            >
              Cancelar candidatura
            </button>
          )}
        </Reveal>
      </div>
    </>
  );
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
    let alive = true;
    setLoading(true);
    const query = new URLSearchParams({ offset: String(offset), limit: '20' });
    if (type) query.set('activity_type', type);
    if (result) query.set('result', result);
    endpoints
      .activities(`?${query}`)
      .then((page) => {
        if (alive) {
          setItems(page.items);
          setError('');
        }
      })
      .catch((cause: unknown) => {
        if (alive) {
          setError(
            cause instanceof ApiError ? cause.message : 'Não foi possível carregar atividades.',
          );
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [offset, type, result]);

  function update(key: string, value: string) {
    const params = new URLSearchParams(search);
    if (value) params.set(key, value);
    else params.delete(key);
    params.delete('offset');
    setSearch(params);
  }

  return (
    <>
      <Reveal>
        <PageHeader
          eyebrow="REGISTRO DO NEXUS"
          title="Atividades"
          description="Histórico paginado das ações registradas pela API."
        >
          <div className="filter-group">
            <label className="field-label" htmlFor="activity-type">
              Tipo
            </label>
            <select
              id="activity-type"
              className="field-input"
              value={type}
              onChange={(e) => update('activity_type', e.target.value)}
            >
              <option value="">Todos</option>
              <option value="job_search">Busca de vagas</option>
              <option value="compatibility_analysis">Compatibilidade</option>
              <option value="draft_prepared">Rascunho</option>
            </select>
            <label className="field-label" htmlFor="activity-result">
              Resultado
            </label>
            <select
              id="activity-result"
              className="field-input"
              value={result}
              onChange={(e) => update('result', e.target.value)}
            >
              <option value="">Todos</option>
              <option value="success">Concluída</option>
              <option value="blocked">Em espera</option>
              <option value="failed">Com falha</option>
            </select>
          </div>
        </PageHeader>
      </Reveal>

      {error && <PageState kind="error" message={error} />}
      {loading && <PageState kind="loading" message="Carregando atividades…" />}
      {!loading && !error && !items.length && (
        <PageState kind="empty" message="Nenhuma atividade encontrada para estes filtros." />
      )}
      {!loading && !!items.length && <ActivityList items={items} />}

      <nav className="pagination" aria-label="Paginação de atividades">
        <button
          className="pagination-button"
          disabled={offset === 0}
          onClick={() => update('offset', String(Math.max(0, offset - 20)))}
        >
          ← Anterior
        </button>
        <span>
          Registros {offset + 1}–{offset + items.length}
        </span>
        <button
          className="pagination-button"
          disabled={items.length < 20}
          onClick={() => update('offset', String(offset + 20))}
        >
          Próxima →
        </button>
      </nav>
    </>
  );
}
