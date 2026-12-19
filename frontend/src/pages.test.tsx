import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ApplicationDetailPage, DashboardPage, DraftsPage, JobsPage, ProfilePage } from './pages';
import { AnimatedNumber } from './ui';
import type { Profile } from './domain';
import { endpoints } from './api';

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
