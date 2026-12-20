import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApplicationDetailPage, CriteriaPage, DashboardPage, DraftsPage, JobsPage, ProfilePage } from './pages';
import { AnimatedNumber } from './ui';
import type { Criteria, Profile } from './domain';
import { endpoints, ApiError } from './api';

vi.mock('./auth', () => ({ useAuth: () => ({ loginTransition: null }) }));

function json(status: number, value?: unknown) {
  return new Response(value === undefined ? null : JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } });
}

const emptyProfile: Profile = {
  name: null, professional_summary: null, location: null,
  technical_skills: [], behavioral_skills: [], technologies: [],
  education: [], experience: [], languages: [], projects: [],
  courses_certifications: [], links: [],
};

const contaComSenha = {
  id: 'u1', email: 'ana@example.com', created_at: '2026-01-01T00:00:00Z',
  full_name: 'Ana Silva', display_name: 'Ana', phone: '+1199995678',
  has_phone_consent: true, linked_providers: ['google'], has_password: true,
};
const contaSemSenha = {
  id: 'u2', email: 'joao@example.com', created_at: '2026-01-01T00:00:00Z',
  full_name: 'João Souza', display_name: 'João', phone: null,
  has_phone_consent: false, linked_providers: [], has_password: false,
};
const application = {
  id: 'app-1', vacancy_id: 'vacancy-1', draft_id: null, vacancy_title: 'Engenheira de software', company_name: 'Empresa', platform: null,
  status: 'preparing', applied_at: null, notes: 'nota inicial', outcome: null, version: 1,
  created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z', snapshot: [],
  history: [{ id: 'event-1', occurred_at: '2026-01-01T00:00:00Z', event_type: 'created', previous_status: null, new_status: 'preparing', changed_fields: [], origin: 'user' }],
};
const readyStatus = { profile_exists: true, criteria_exists: true, providers_enabled_count: 1, saved_vacancies_count: 2, drafts_count: 1, active_applications_count: 1, last_activity_at: null, missing_codes: [] };

describe('dashboard', () => {
  beforeEach(() => { vi.useRealTimers(); });

  it('mostra ausência de provedores e contagens fornecidas pela API', async () => {
    vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => String(input).includes('/status') ? json(200, { ...readyStatus, providers_enabled_count: 0, saved_vacancies_count: 0, drafts_count: 0, active_applications_count: 0 }) : json(200, { items: [], offset: 0, limit: 10 })));
    render(<MemoryRouter><DashboardPage/></MemoryRouter>);
    expect(await screen.findByText('Nexus em espera: nenhum provedor de vagas configurado.')).toBeTruthy();
    expect(screen.getAllByLabelText('0')).toHaveLength(3);
  });

  it('pausa o polling com a aba oculta e atualiza ao voltar', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => String(input).includes('/status') ? json(200, readyStatus) : json(200, { items: [], offset: 0, limit: 10 }));
    vi.stubGlobal('fetch', fetchMock);
    render(<MemoryRouter><DashboardPage/></MemoryRouter>);
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(fetchMock.mock.calls.filter(([path]) => String(path).includes('/status'))).toHaveLength(1);
    Object.defineProperty(document, 'hidden', { configurable: true, value: true });
    document.dispatchEvent(new Event('visibilitychange'));
    await act(async () => { await vi.advanceTimersByTimeAsync(45_000); });
    expect(fetchMock.mock.calls.filter(([path]) => String(path).includes('/status'))).toHaveLength(1);
    Object.defineProperty(document, 'hidden', { configurable: true, value: false });
    document.dispatchEvent(new Event('visibilitychange'));
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    expect(fetchMock.mock.calls.filter(([path]) => String(path).includes('/status'))).toHaveLength(2);
    vi.useRealTimers();
  });

  it('aumenta o intervalo de polling após falha', async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => String(input).includes('/status') ? json(503) : json(200, { items: [], offset: 0, limit: 10 }));
    vi.stubGlobal('fetch', fetchMock);
    render(<MemoryRouter><DashboardPage/></MemoryRouter>);
    await act(async () => { await Promise.resolve(); await Promise.resolve(); });
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(fetchMock.mock.calls.filter(([path]) => String(path).includes('/status'))).toHaveLength(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(fetchMock.mock.calls.filter(([path]) => String(path).includes('/status'))).toHaveLength(2);
    vi.useRealTimers();
  });
});

describe('vagas e rascunhos', () => {
  it('mostra estados vazio para vagas e rascunhos', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(200, [])));
    const jobs = render(<MemoryRouter><JobsPage/></MemoryRouter>);
    expect(await screen.findByText('Você ainda não salvou vagas.')).toBeTruthy();
    jobs.unmount();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(200, [])));
    render(<MemoryRouter><DraftsPage/></MemoryRouter>);
    expect(await screen.findByText('Nenhum rascunho foi preparado ainda.')).toBeTruthy();
  });

  it('mostra estados de carregamento para vagas e rascunhos', () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(() => undefined)));
    const jobs = render(<MemoryRouter><JobsPage/></MemoryRouter>);
    expect(screen.getByText('Carregando vagas salvas…')).toBeTruthy();
    jobs.unmount();
    render(<MemoryRouter><DraftsPage/></MemoryRouter>);
    expect(screen.getByText('Carregando rascunhos…')).toBeTruthy();
  });

  it('mostra erros para vagas e rascunhos', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(500, { detail: 'falha' })));
    const jobs = render(<MemoryRouter><JobsPage/></MemoryRouter>);
    expect(await screen.findByText('A API está temporariamente indisponível. Tente novamente mais tarde.')).toBeTruthy();
    jobs.unmount();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json(500, { detail: 'falha' })));
    render(<MemoryRouter><DraftsPage/></MemoryRouter>);
    expect(await screen.findByRole('alert')).toBeTruthy();
  });
});

describe('candidaturas', () => {
  it('exibe apenas transições permitidas e informa conflito 409', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      if (String(input) === '/me/applications/app-1' && init?.method === 'PATCH') return json(409, { detail: 'conflict' });
      return json(200, application);
    });
    vi.stubGlobal('fetch', fetchMock);
    const view = userEvent.setup();
    render(<MemoryRouter initialEntries={['/candidaturas/app-1']}><Routes><Route path="/candidaturas/:id" element={<ApplicationDetailPage/>}/></Routes></MemoryRouter>);
    expect(await screen.findByRole('button', { name: 'Pronta para envio' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Enviada' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Cancelar candidatura' })).toBeTruthy();
    await view.click(screen.getByRole('button', { name: 'Salvar observações' }));
    expect(await screen.findByRole('alert')).toBeTruthy();
    expect(screen.getByText(/mudou em outra sessão/)).toBeTruthy();
  });
});

describe('perfil', () => {
  it('mostra dados da conta, formas de entrar e exclusão com senha', async () => {
    endpoints.user = async () => contaComSenha;
    endpoints.profile = async () => emptyProfile;
    render(<MemoryRouter initialEntries={['/perfil']}><ProfilePage/></MemoryRouter>);
    expect(await screen.findByDisplayValue('Ana Silva')).toBeTruthy();
    expect(await screen.findByDisplayValue('Ana')).toBeTruthy();
    expect(await screen.findByDisplayValue('11 ****5678')).toBeTruthy();
    expect(await screen.findByText('Formas de entrar')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Desvincular' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Enviar link de confirmação para o meu e-mail' })).toBeNull();
  });

  it('mostra botão de confirmação por e-mail para conta sem senha', async () => {
    endpoints.user = async () => contaSemSenha;
    endpoints.profile = async () => emptyProfile;
    render(<MemoryRouter initialEntries={['/perfil']}><ProfilePage/></MemoryRouter>);
    expect(await screen.findByDisplayValue('João Souza')).toBeTruthy();
    expect(await screen.findByDisplayValue('Não informado')).toBeTruthy();
    expect(await screen.findByText('Enviar link de confirmação para o meu e-mail')).toBeTruthy();
  });
});

describe('perfil - salvamento', () => {
  it('mostra "Salvo com sucesso" com aria-live ao salvar perfil', async () => {
    const savedProfile = { ...emptyProfile, name: 'Ana Silva Atualizada' };
    endpoints.profile = async () => emptyProfile;
    endpoints.saveProfile = async () => savedProfile;
    render(<MemoryRouter initialEntries={['/perfil']}><ProfilePage/></MemoryRouter>);
    await screen.findByLabelText('Nome');
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Salvar perfil' }));
    await screen.findByText('Salvo com sucesso.');
    expect(screen.getByRole('status').getAttribute('aria-live')).toBe('polite');
  });

  it('mostra erro visível ao falhar ao salvar perfil', async () => {
    endpoints.profile = async () => emptyProfile;
    endpoints.saveProfile = async () => { throw new ApiError(500, 'Falha no servidor'); };
    render(<MemoryRouter initialEntries={['/perfil']}><ProfilePage/></MemoryRouter>);
    await screen.findByLabelText('Nome');
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Salvar perfil' }));
    await screen.findByRole('alert');
    expect(screen.getByText('Falha no servidor')).toBeTruthy();
  });
});


describe('critérios', () => {
  const emptyCriteria: Criteria = {
    professional_area: null, desired_title: null, work_mode: null,
    location: null, seniority: null, salary_min: null, salary_max: null, skills: [],
  };

  it('carrega critérios existentes e mostra formulário preenchido', async () => {
    const criterios = { ...emptyCriteria, desired_title: 'Dev Python', work_mode: 'remoto' };
    endpoints.criteria = async () => criterios;
    render(<MemoryRouter initialEntries={['/criterios']}><CriteriaPage/></MemoryRouter>);
    expect(await screen.findByDisplayValue('Dev Python')).toBeTruthy();
    const select = screen.getByLabelText('Modalidade') as HTMLSelectElement;
    expect(select.value).toBe('remoto');
  });

  it('mostra "Salvo com sucesso" com aria-live ao salvar critérios', async () => {
    const salvos = { ...emptyCriteria, desired_title: 'Dev Python' };
    endpoints.criteria = async () => emptyCriteria;
    endpoints.saveCriteria = async () => salvos;
    render(<MemoryRouter initialEntries={['/criterios']}><CriteriaPage/></MemoryRouter>);
    await screen.findByLabelText('Salário mínimo');
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Salvar critérios' }));
    await screen.findByText('Salvo com sucesso.');
    expect(screen.getByRole('status').getAttribute('aria-live')).toBe('polite');
  });

  it('mostra erro visível ao falhar ao salvar critérios', async () => {
    endpoints.criteria = async () => emptyCriteria;
    endpoints.saveCriteria = async () => { throw new ApiError(500, 'Falha no servidor'); };
    render(<MemoryRouter initialEntries={['/criterios']}><CriteriaPage/></MemoryRouter>);
    await screen.findByLabelText('Salário mínimo');
    const user = userEvent.setup();
    await user.click(screen.getByRole('button', { name: 'Salvar critérios' }));
    await screen.findByRole('alert');
    expect(screen.getByText('Falha no servidor')).toBeTruthy();
  });
});


describe('busca - mensagens distintas por falha do provedor', () => {
  const statusComProvedores = { profile_exists: true, criteria_exists: true, providers_enabled_count: 1, saved_vacancies_count: 0, drafts_count: 0, active_applications_count: 0, last_activity_at: null, missing_codes: [] };

  it('mostra "nenhum provedor configurado" quando não há provedor', async () => {
    endpoints.savedJobs = async () => [];
    endpoints.status = async () => ({ ...statusComProvedores, providers_enabled_count: 0, missing_codes: ['no_providers_configured'] });
    endpoints.search = async () => ({
      result: 'blocked', reason_code: 'no_providers_configured',
      search: { status: 'nenhum_provedor_configurado', message: 'Nenhuma fonte autorizada está configurada; nenhuma vaga foi simulada.', provider_ids: [], failures: [], items: [] },
    });
    render(<MemoryRouter initialEntries={['/vagas']}><JobsPage/></MemoryRouter>);
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: /Buscar vagas/ }));
    await screen.findByText('Nexus em espera: nenhum provedor de vagas configurado. Nenhuma vaga foi simulada.');
  });

  it('mostra "provedor recusou a chave ou limite" quando falha é chave_invalida', async () => {
    endpoints.savedJobs = async () => [];
    endpoints.status = async () => statusComProvedores;
    endpoints.search = async () => ({
      result: 'failed', reason_code: 'providers_unavailable',
      search: {
        status: 'provedores_indisponiveis', message: 'Os provedores configurados estão indisponíveis.',
        provider_ids: ['adzuna'],
        failures: [{ provider_id: 'adzuna', code: 'chave_invalida' }],
        items: [],
      },
    });
    render(<MemoryRouter initialEntries={['/vagas']}><JobsPage/></MemoryRouter>);
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: /Buscar vagas/ }));
    await screen.findByText(/provedor recusou a chave de acesso ou o limite de consultas foi atingido/);
  });

  it('mostra "provedor recusou a chave ou limite" quando falha é limite_atingido', async () => {
    endpoints.savedJobs = async () => [];
    endpoints.status = async () => statusComProvedores;
    endpoints.search = async () => ({
      result: 'failed', reason_code: 'providers_unavailable',
      search: {
        status: 'provedores_indisponiveis', message: 'Os provedores configurados estão indisponíveis.',
        provider_ids: ['adzuna'],
        failures: [{ provider_id: 'adzuna', code: 'limite_atingido' }],
        items: [],
      },
    });
    render(<MemoryRouter initialEntries={['/vagas']}><JobsPage/></MemoryRouter>);
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: /Buscar vagas/ }));
    await screen.findByText(/provedor recusou a chave de acesso ou o limite de consultas foi atingido/);
  });

  it('mostra "falha temporária" quando provedor tem falha_temporaria', async () => {
    endpoints.savedJobs = async () => [];
    endpoints.status = async () => statusComProvedores;
    endpoints.search = async () => ({
      result: 'failed', reason_code: 'providers_unavailable',
      search: {
        status: 'provedores_indisponiveis', message: 'Os provedores configurados estão indisponíveis.',
        provider_ids: ['adzuna'],
        failures: [{ provider_id: 'adzuna', code: 'falha_temporaria' }],
        items: [],
      },
    });
    render(<MemoryRouter initialEntries={['/vagas']}><JobsPage/></MemoryRouter>);
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: /Buscar vagas/ }));
    await screen.findByText(/Falha temporária ao consultar os provedores de vagas/);
  });
});


describe('movimento reduzido', () => {
  it('desativa a animação do contador quando prefers-reduced-motion está ativo', async () => {
    Object.defineProperty(window, 'matchMedia', { configurable: true, value: vi.fn((query: string) => ({ matches: query.includes('prefers-reduced-motion'), media: query, onchange: null, addListener: vi.fn(), removeListener: vi.fn(), addEventListener: vi.fn(), removeEventListener: vi.fn(), dispatchEvent: vi.fn() })) });
    const raf = vi.spyOn(window, 'requestAnimationFrame');
    render(<AnimatedNumber value={9}/>);
    expect(await screen.findByLabelText('9')).toBeTruthy();
    expect(raf).not.toHaveBeenCalled();
    expect(document.querySelector('.page-state')).toBeNull();
  });
});
