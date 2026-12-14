import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';

function json(status: number, value?: unknown) {
  return new Response(value === undefined ? null : JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } });
}

describe('tela de login e cadastro - confirmação de e-mail', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/login');
  });

  it('abre a tela de login sem aviso de confirmação de e-mail', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    userEvent.setup();
    render(<App/>);
    await expect(screen.findByRole('heading', { name: 'Seu próximo passo começa aqui.' })).resolves.toBeTruthy();
    expect(screen.queryByText('Ainda não confirmou seu e-mail?')).toBeNull();
    expect(screen.queryByText('Enviamos um link de confirmação para o seu e-mail')).toBeNull();
    expect(screen.queryByRole('button', { name: 'Reenviar link de confirmação' })).toBeNull();
  });

  it('mostra aviso de confirmação após cadastro bem-sucedido', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/register') return json(202, { message: 'Cadastro processado. Verifique seu e-mail e confirme antes de entrar.' });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    const view = userEvent.setup();
    render(<App/>);

    await view.click(screen.getByRole('button', { name: /Ainda não tem conta\? Crie uma conta\./ }));

    await view.type(screen.getByLabelText('E-mail'), 'nova@example.com');
    await view.type(screen.getByLabelText('Senha'), 'senha123456');
    await view.click(screen.getByRole('button', { name: 'Criar conta' }));

    await waitFor(() => expect(screen.getByText('Se você está criando uma nova conta, enviaremos um e-mail de confirmação. Confira sua caixa de entrada e também a pasta Spam ou Lixo eletrônico. Você precisará confirmar seu e-mail antes de entrar no Nexus.')).toBeTruthy());
    expect(screen.queryByRole('button', { name: 'Reenviar link de confirmação' })).toBeNull();
  });

  it('mostra aviso de confirmação quando login retorna 428', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/login') return json(428, { detail: 'Confirme seu e-mail antes de entrar.' });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    const view = userEvent.setup();
    render(<App/>);

    await view.type(screen.getByLabelText('E-mail'), 'naoverificada@example.com');
    await view.type(screen.getByLabelText('Senha'), 'senha123456');
    await view.click(screen.getByRole('button', { name: 'Entrar' }));

    await waitFor(() => expect(screen.getAllByText('Confirme seu e-mail antes de entrar. Verifique sua caixa de entrada ou solicite um reenvio abaixo.')).toHaveLength(2));
    expect(screen.getByRole('button', { name: 'Reenviar link de confirmação' })).toBeTruthy();
  });
});
