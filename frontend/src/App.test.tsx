import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';

function json(status: number, value?: unknown) {
  return new Response(value === undefined ? null : JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } });
}

const user = { id: 'user-1', email: 'pessoa@example.com', created_at: '2026-01-01T00:00:00Z' };
const status = { profile_exists: false, criteria_exists: false, providers_enabled_count: 0, saved_vacancies_count: 0, drafts_count: 0, active_applications_count: 0, last_activity_at: null, missing_codes: ['profile_missing', 'criteria_missing', 'no_providers_configured'] };

describe('sessão', () => {
  beforeEach(() => { window.history.replaceState({}, '', '/login'); });

  it('faz login e logout com cookies e cabeçalho CSRF', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      void init;
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/login') { document.cookie = 'csrf_token=issued-csrf; path=/'; return json(200, user); }
      if (path === '/auth/logout') return json(204);
      if (path === '/me/agent/status') return json(200, status);
      if (path.startsWith('/me/agent/activities')) return json(200, { items: [], offset: 0, limit: 10 });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    const storageSet = vi.spyOn(window.localStorage, 'setItem');
    const sessionSet = vi.spyOn(window.sessionStorage, 'setItem');
    const view = userEvent.setup();
    const rendered = render(<App/>);
    await view.type(screen.getByLabelText('E-mail'), 'pessoa@example.com');
    await view.type(screen.getByLabelText('Senha'), 'senha-segura-de-teste');
    await view.click(screen.getByRole('button', { name: 'Entrar' }));
    expect(await screen.findByRole('heading', { name: 'Seu painel' })).toBeTruthy();
    expect(await screen.findByText('Agente em espera: nenhum provedor de vagas configurado.')).toBeTruthy();
    expect(screen.getByText('Nenhum provedor de vagas configurado')).toBeTruthy();
    const loginCall = fetchMock.mock.calls.find(([path]) => path === '/auth/login');
    expect(loginCall).toBeTruthy();
    await view.click(screen.getByRole('button', { name: 'Sair da conta' }));
    expect(await screen.findByRole('heading', { name: 'Seu próximo passo começa aqui.' })).toBeTruthy();
    const logoutCall = fetchMock.mock.calls.find(([path]) => path === '/auth/logout');
    expect(new Headers(logoutCall?.[1]?.headers).get('X-CSRF-Token')).toBe('issued-csrf');
    expect(storageSet).not.toHaveBeenCalled();
    expect(sessionSet).not.toHaveBeenCalled();
    rendered.unmount();
  });

  it('redireciona ao login quando a sessão não pode ser renovada', async () => {
    window.history.replaceState({}, '', '/');
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(200, user);
      if (path === '/me/agent/status') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path.startsWith('/me/agent/activities')) return json(200, { items: [], offset: 0, limit: 10 });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    render(<App/>);
    expect(await screen.findByRole('heading', { name: 'Seu próximo passo começa aqui.' })).toBeTruthy();
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith('/auth/refresh', expect.any(Object)));
  });
});

