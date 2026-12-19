import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import App from './App';

function json(status: number, value?: unknown) {
  return new Response(value === undefined ? null : JSON.stringify(value), { status, headers: { 'Content-Type': 'application/json' } });
}

const SENHA_FORTE = 'Senha123456!';

function renderApp() {
  return render(<App />);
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
    renderApp();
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
    renderApp();

    const botoesCadastrar = screen.getAllByRole('button', {
      name: /Ainda não tem conta\? Crie uma conta\./,
    });
    expect(botoesCadastrar.length).toBeGreaterThan(0);
    await view.click(botoesCadastrar[0]);

    await view.type(screen.getByLabelText('E-mail'), 'nova@example.com');
    await view.type(screen.getByLabelText('Nome completo'), 'Nova Usuario');
    await view.type(screen.getByLabelText('Como prefere ser chamado(a)'), 'Nova');
    await view.type(screen.getByLabelText('Senha'), SENHA_FORTE);
    await view.click(screen.getByRole('button', { name: 'Criar conta' }));

    await waitFor(() => expect(screen.getByText('Se você está criando uma nova conta, enviaremos um e-mail de confirmação. Confira sua caixa de entrada e também a pasta Spam ou Lixo eletrônico. Você precisará confirmar seu e-mail antes de entrar no Nexus.')).toBeTruthy());
    expect(screen.queryByRole('button', { name: 'Reenviar link de confirmação' })).toBeNull();
  });

  it('cadastra com telefone e consentimento marcado, enviando dados corretos', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(_input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/register') {
        const body = init?.body ? JSON.parse(init.body as string) : undefined;
        expect(body?.phone).toBe('+5511999995678');
        expect(body?.phone_consent).toBe(true);
        return json(202, { message: 'Cadastro processado. Verifique seu e-mail e confirme antes de entrar.' });
      }
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    const view = userEvent.setup();
    renderApp();

    await view.click(screen.getByRole('button', { name: /Ainda não tem conta\? Crie uma conta\./ }));

    await view.type(screen.getByLabelText('E-mail'), 'nova@example.com');
    await view.type(screen.getByLabelText('Nome completo'), 'Nova Usuario');
    await view.type(screen.getByLabelText('Como prefere ser chamado(a)'), 'Nova');
    await view.type(screen.getByLabelText('Telefone (opcional)'), '11999995678');
    
    // A caixa de consentimento aparece apenas quando há telefone
    await view.click(screen.getByRole('checkbox', { name: /Autorizo o Nexus a usar este número/ }));
    
    await view.type(screen.getByLabelText('Senha'), SENHA_FORTE);
    await view.click(screen.getByRole('button', { name: 'Criar conta' }));

    await waitFor(() => expect(screen.getByText('Se você está criando uma nova conta, enviaremos um e-mail de confirmação. Confira sua caixa de entrada e também a pasta Spam ou Lixo eletrônico. Você precisará confirmar seu e-mail antes de entrar no Nexus.')).toBeTruthy());
    
    // Verifica que a requisição foi feita para /auth/register
    const registerCalls = (fetchMock.mock.calls as unknown as Array<{ 0: RequestInfo | URL }>).filter(
      (call) => String(call[0]) === '/auth/register'
    );
    expect(registerCalls).toHaveLength(1);
  });

  it('cadastro com telefone mas sem consentimento nao envia a requisicao (bloqueado pelo form)', async () => {
    const fetchMock = vi.fn(async () => json(202, { message: 'ok' }));
    vi.stubGlobal('fetch', fetchMock);
    const view = userEvent.setup();
    renderApp();

    await view.click(screen.getByRole('button', { name: /Ainda não tem conta\? Crie uma conta\./ }));

    await view.type(screen.getByLabelText('E-mail'), 'nova@example.com');
    await view.type(screen.getByLabelText('Nome completo'), 'Nova Usuario');
    await view.type(screen.getByLabelText('Como prefere ser chamado(a)'), 'Nova');
    await view.type(screen.getByLabelText('Telefone (opcional)'), '11999995678');
    // Nao marca o checkbox de consentimento
    
    await view.type(screen.getByLabelText('Senha'), SENHA_FORTE);
    
    // O botao deve ficar desabilitado porque telefone esta preenchido mas consentimento nao
    const criarConta = screen.getByRole('button', { name: 'Criar conta' });
    expect((criarConta as HTMLButtonElement).disabled).toBe(true);
    
    // Nao deve haver chamada ao register
    const registerCalls = (fetchMock.mock.calls as unknown as Array<{ 0: RequestInfo | URL }>).filter(
      (call) => String(call[0]) === '/auth/register'
    );
    expect(registerCalls).toHaveLength(0);
  });

  it('telefone inválido impede o envio do cadastro (register não é chamado)', async () => {
    const fetchMock = vi.fn(async () => json(202, { message: 'ok' }));
    vi.stubGlobal('fetch', fetchMock);
    const view = userEvent.setup();
    renderApp();

    const botoesCadastrar = screen.getAllByRole('button', {
      name: /Ainda não tem conta\? Crie uma conta\./,
    });
    expect(botoesCadastrar.length).toBeGreaterThan(0);
    await view.click(botoesCadastrar[0]);

    await view.type(screen.getByLabelText('E-mail'), 'nova@example.com');
    await view.type(screen.getByLabelText('Nome completo'), 'Nova Usuario');
    await view.type(screen.getByLabelText('Como prefere ser chamado(a)'), 'Nova');
    await view.type(screen.getByLabelText('Senha'), SENHA_FORTE);

    // Telefone inválido (letras) com Brasil selecionado
    await view.type(screen.getByLabelText('Telefone (opcional)'), 'abc');

    // O botão deve ficar desabilitado porque o telefone é inválido
    const criarConta = screen.getByRole('button', { name: 'Criar conta' });
    expect((criarConta as HTMLButtonElement).disabled).toBe(true);

    // Mesmo forçando o clique (defesa em profundidade), o submit não deve chamar register
    await view.click(criarConta);

    const registerCalls = (fetchMock.mock.calls as unknown as Array<{ 0: RequestInfo | URL }>).filter(
      (call) => String(call[0]) === '/auth/register',
    );
    expect(registerCalls).toHaveLength(0);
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
    renderApp();

    await view.type(screen.getByLabelText('E-mail'), 'naoverificada@example.com');
    await view.type(screen.getByLabelText('Senha'), SENHA_FORTE);
    await view.click(screen.getByRole('button', { name: 'Entrar' }));

    await waitFor(() => expect(screen.getAllByText('Confirme seu e-mail antes de entrar. Verifique sua caixa de entrada ou solicite um reenvio abaixo.')).toHaveLength(2));
    expect(screen.getByRole('button', { name: 'Reenviar link de confirmação' })).toBeTruthy();
  });
});

describe('requisitos de senha (cadastro e nova senha)', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/login');
  });

  it('inicia todos os requisitos vermelhos e marca cada um ao vivo e de forma independente', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    const view = userEvent.setup();
    renderApp();

    await view.click(screen.getByRole('button', { name: /Ainda não tem conta\? Crie uma conta\./ }));

    const itens = screen.getAllByRole('listitem');
    expect(itens).toHaveLength(5);
    itens.forEach((item) => expect(item.className).toContain('pendente'));
    expect(itens[0].getAttribute('aria-label')).toBe('Pelo menos 6 caracteres, não atendido');
    expect(itens[1].getAttribute('aria-label')).toBe('Uma letra minúscula, não atendido');
    expect(itens[2].getAttribute('aria-label')).toBe('Uma letra maiúscula, não atendido');
    expect(itens[3].getAttribute('aria-label')).toBe('Um número, não atendido');
    expect(itens[4].getAttribute('aria-label')).toBe('Um símbolo (não letra, número nem espaço), não atendido');
    const criarConta = screen.getByRole('button', { name: 'Criar conta' });
    expect((criarConta as HTMLButtonElement).disabled).toBe(true);

    const senha = screen.getByLabelText('Senha');
    await view.type(senha, 'abc');
    const atendidos = screen.getAllByRole('listitem').filter((item) => item.className.includes('atendido'));
    expect(atendidos).toHaveLength(1);
    expect(atendidos[0].getAttribute('aria-label')).toBe('Uma letra minúscula, atendido');
    expect((screen.getByRole('button', { name: 'Criar conta' }) as HTMLButtonElement).disabled).toBe(true);

    await view.clear(senha);
    await view.type(senha, SENHA_FORTE);
    await view.type(screen.getByLabelText('Nome completo'), 'Teste');
    await view.type(screen.getByLabelText('Como prefere ser chamado(a)'), 'Teste');
    await waitFor(() => expect((screen.getByRole('button', { name: 'Criar conta' }) as HTMLButtonElement).disabled).toBe(false));
    screen.getAllByRole('listitem').forEach((item) => expect(item.className).toContain('atendido'));
  });
});

describe('recuperação de senha', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/login');
  });

  it('abre o fluxo de esqueci minha senha e mostra aviso genérico após enviar', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/forgot-password') return json(202, { message: 'Se existir uma conta com este e-mail, você receberá um link para redefinir a senha. Verifique sua caixa de entrada.' });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    const view = userEvent.setup();
    renderApp();

    await view.click(screen.getByRole('button', { name: 'Esqueci minha senha' }));
    expect(screen.queryByText('A recuperação de senha ainda não está configurada neste ambiente.')).toBeNull();

    await view.type(screen.getByLabelText('E-mail'), 'qualquer@example.com');
    await view.click(screen.getByRole('button', { name: 'Enviar link de redefinição' }));

    await waitFor(() =>
      expect(screen.getByText(/Se existir uma conta com este e-mail/)).toBeTruthy(),
    );
  });

  it('responde igual para e-mail existente e inexistente', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/forgot-password') return json(202, { message: 'Se existir uma conta com este e-mail, você receberá um link para redefinir a senha. Verifique sua caixa de entrada.' });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    const view = userEvent.setup();
    renderApp();

    await view.click(screen.getByRole('button', { name: 'Esqueci minha senha' }));

    const enviar = async (email: string) => {
      await view.type(screen.getByLabelText('E-mail'), email);
      await view.click(screen.getByRole('button', { name: 'Enviar link de redefinição' }));
      const aviso = await screen.findByText(/Se existir uma conta com este e-mail/);
      view.clear(screen.getByLabelText('E-mail'));
      return aviso.textContent;
    };

    const avisoExistente = await enviar('ana@example.com');
    const avisoInexistente = await enviar('naoexiste@example.com');
    expect(avisoExistente).toBe(avisoInexistente);
  });

  function mockValidacaoReset(status: 'valido' | 'invalido' | 'expirado' | 'ja-usado') {
    const mensagens = {
      valido: 'Token de redefinição válido.',
      invalido: 'Este token de redefinição é inválido. Solicite um novo link.',
      expirado: 'Este token de redefinição expirou. Solicite um novo link.',
      'ja-usado': 'Este token de redefinição já foi utilizado. Solicite um novo link.',
    };
    return json(200, { status, message: mensagens[status] });
  }

  it('nova senha mostra aviso de token inválido ao abrir', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path.startsWith('/auth/validate-reset-token')) return mockValidacaoReset('invalido');
      if (path === '/auth/reset-password') return json(400, { status: 'invalid', message: 'Este token de redefinição é inválido. Solicite um novo link.' });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);

    window.history.pushState({}, '', '/nova-senha?token=qualquer-token');
    userEvent.setup();
    renderApp();

    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toContain('Este link de redefinição é inválido. Solicite um novo link.'),
    );
    expect(screen.queryByLabelText('Senha')).toBeNull();
    expect(screen.getByRole('button', { name: 'Pedir novo link de redefinição' })).toBeTruthy();
  });

  it('nova senha token expirado ao abrir mostra erro e botão de novo link', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path.startsWith('/auth/validate-reset-token')) return mockValidacaoReset('expirado');
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);

    window.history.pushState({}, '', '/nova-senha?token=expirado-123');
    userEvent.setup();
    renderApp();

    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toContain('Este link de redefinição expirou. Solicite um novo link.'),
    );
    expect(screen.queryByLabelText('Senha')).toBeNull();
    expect(screen.getByRole('button', { name: 'Pedir novo link de redefinição' })).toBeTruthy();
  });

  it('nova senha token já usado ao abrir mostra erro e botão de novo link', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path.startsWith('/auth/validate-reset-token')) return mockValidacaoReset('ja-usado');
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);

    window.history.pushState({}, '', '/nova-senha?token=usado-123');
    userEvent.setup();
    renderApp();

    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toContain('Este link de redefinição já foi utilizado. Solicite um novo link.'),
    );
    expect(screen.queryByLabelText('Senha')).toBeNull();
    expect(screen.getByRole('button', { name: 'Pedir novo link de redefinição' })).toBeTruthy();
  });

  it('nova senha token válido ao abrir mostra o formulário', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path.startsWith('/auth/validate-reset-token')) return mockValidacaoReset('valido');
      if (path === '/auth/reset-password') return json(200, { status: 'verified', message: 'Sua senha foi redefinida com sucesso. Agora entre com a nova senha.' });
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);

    window.history.pushState({}, '', '/nova-senha?token=valido-123');
    const view = userEvent.setup();
    renderApp();

    await waitFor(() => expect(screen.getByLabelText('Senha')).toBeTruthy());
    expect(screen.queryByRole('alert')).toBeNull();

    await view.type(screen.getByLabelText('Senha'), SENHA_FORTE);
    await view.click(screen.getByRole('button', { name: 'Redefinir senha' }));
    await waitFor(() =>
      expect(screen.getByText(/Sua senha foi redefinida com sucesso/)).toBeTruthy(),
    );

    await view.click(screen.getByRole('button', { name: 'Entrar' }));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Seu próximo passo começa aqui.' })).toBeTruthy());
  });

  it('nova senha mantém checagem no envio: token expira enquanto a pessoa digita', async () => {
    let chamadas = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path.startsWith('/auth/validate-reset-token')) return mockValidacaoReset('valido');
      if (path === '/auth/reset-password') {
        chamadas += 1;
        if (chamadas === 1) return json(400, { status: 'expired', message: 'Este token de redefinição expirou. Solicite um novo link.' });
        return json(200, { status: 'verified', message: 'Sua senha foi redefinida com sucesso. Agora entre com a nova senha.' });
      }
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);

    window.history.pushState({}, '', '/nova-senha?token=valido-123');
    const view = userEvent.setup();
    renderApp();

    await waitFor(() => expect(screen.getByLabelText('Senha')).toBeTruthy());

    await view.type(screen.getByLabelText('Senha'), SENHA_FORTE);
    await view.click(screen.getByRole('button', { name: 'Redefinir senha' }));
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toContain('Este token de redefinição expirou. Solicite um novo link.'),
    );
    expect(screen.getByLabelText('Senha')).toBeTruthy();

    await view.click(screen.getByRole('button', { name: 'Redefinir senha' }));
    await waitFor(() =>
      expect(screen.getByText(/Sua senha foi redefinida com sucesso/)).toBeTruthy(),
    );

    await view.click(screen.getByRole('button', { name: 'Entrar' }));
    await waitFor(() => expect(screen.getByRole('heading', { name: 'Seu próximo passo começa aqui.' })).toBeTruthy());
  });
});

describe('login social', () => {
  beforeEach(() => {
    window.history.replaceState({}, '', '/login');
  });

  it('mostra botões apenas para provedores retornados por /auth/oauth/providers', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/oauth/providers') return json(200, ['google']);
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    renderApp();
    expect(await screen.findByRole('button', { name: 'Continuar com Google' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Continuar com LinkedIn' })).toBeNull();
  });

  it('mostra mensagem de erro para email_ja_cadastrado', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/oauth/providers') return json(200, []);
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    window.history.replaceState({}, '', '/login?erro=email_ja_cadastrado');
    renderApp();
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toContain('Já existe uma conta com este e-mail.'),
    );
    expect(window.location.href).not.toContain('erro=');
  });

  it('mostra mensagem de erro para falha_no_login_social', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/oauth/providers') return json(200, []);
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    window.history.replaceState({}, '', '/login?erro=falha_no_login_social');
    renderApp();
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toContain('Não foi possível completar o login com esta conta.'),
    );
  });

  it('mostra mensagem de erro para provedor_indisponivel', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/oauth/providers') return json(200, []);
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    window.history.replaceState({}, '', '/login?erro=provedor_indisponivel');
    renderApp();
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toContain('Este provedor não está disponível no momento.'),
    );
  });

  it('mostra mensagem de erro para email_nao_verificado_no_provedor', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const path = String(input);
      if (path === '/auth/me') return json(401, { detail: 'Autenticação necessária.' });
      if (path === '/auth/refresh') return json(401, { detail: 'Sessão inválida.' });
      if (path === '/auth/oauth/providers') return json(200, []);
      return json(404);
    });
    vi.stubGlobal('fetch', fetchMock);
    window.history.replaceState({}, '', '/login?erro=email_nao_verificado_no_provedor');
    renderApp();
    await waitFor(() =>
      expect(screen.getByRole('alert').textContent).toContain('O e-mail desta conta não foi verificado no provedor.'),
    );
  });
});
